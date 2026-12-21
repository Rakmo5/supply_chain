"""Optional SAP S/4HANA OData V2/V4 adapter implementing ERPConnector with CSRF & Saga."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
from decimal import Decimal

import httpx

from dockflow_contracts.models import GRPayload, POItemDTO, PostingResult, PurchaseOrderDTO


class S4HanaODataConnector:
    """Connects to SAP S/4HANA or the built-in Mock SAP OData Server."""

    def __init__(self, base_url: str, username: str, password: str, timeout_s: float = 20.0) -> None:
        self.base_url = base_url.rstrip("/")
        self._auth = (username, password)
        self._timeout = timeout_s

    async def _fetch_csrf_and_cookies(self, client: httpx.AsyncClient, service_path: str) -> str:
        resp = await client.get(
            f"{self.base_url}{service_path}",
            headers={"x-csrf-token": "Fetch", "Accept": "application/json"},
        )
        resp.raise_for_status()
        return resp.headers.get("x-csrf-token", "")

    async def get_purchase_order(self, po_number: str) -> PurchaseOrderDTO | None:
        url = (
            f"{self.base_url}/sap/opu/odata/sap/API_PURCHASEORDER_PROCESS_SRV"
            f"/A_PurchaseOrder('{po_number}')"
        )
        async with httpx.AsyncClient(auth=self._auth, timeout=self._timeout) as client:
            resp = await client.get(url, params={"$expand": "to_PurchaseOrderItem", "$format": "json"})
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            d = resp.json().get("d", resp.json())

        raw_items = d.get("to_PurchaseOrderItem", {}).get("results", [])
        items = [
            POItemDTO(
                item_no=int(it["PurchaseOrderItem"]),
                material_code=it["Material"],
                description=it.get("PurchaseOrderItemText", it["Material"]),
                ordered_qty=Decimal(str(it["OrderQuantity"])),
                received_qty=Decimal(str(it.get("DeliveredQuantity", "0"))),
                uom=it.get("OrderQuantityUnit", "EA"),
                over_delivery_tol_pct=Decimal(str(it.get("OverdelivTolrtdLmtRatioInPct", "5.0"))),
            )
            for it in raw_items
        ]
        return PurchaseOrderDTO(
            po_number=d["PurchaseOrder"],
            vendor_code=d.get("Supplier", ""),
            vendor_gstin=d.get("SupplierGSTIN"),
            plant_code=d.get("Plant", "1000"),
            status="RELEASED",
            items=items,
        )

    async def check_existing_gr(self, idempotency_key: str, challan_no: str | None) -> str | None:
        url = f"{self.base_url}/sap/opu/odata/sap/API_MATERIAL_DOCUMENT_SRV/A_MaterialDocumentHeader"
        key_25 = idempotency_key[:25]
        async with httpx.AsyncClient(auth=self._auth, timeout=self._timeout) as client:
            resp = await client.get(
                url,
                params={"$filter": f"DocumentHeaderText eq '{key_25}'", "$format": "json"},
            )
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            results = resp.json().get("d", {}).get("results", [])
            if results:
                doc = results[0]
                return f"{doc['MaterialDocument']}-{doc['MaterialDocumentYear']}"
        return None

    async def post_goods_receipt(self, payload: GRPayload) -> PostingResult:
        if existing := await self.check_existing_gr(payload.idempotency_key, payload.challan_number):
            return PostingResult(
                gr_reference=existing,
                system="s4_odata",
                external_sync_pending=False,
                posted_at=datetime.now(timezone.utc),
            )

        svc_root = "/sap/opu/odata/sap/API_MATERIAL_DOCUMENT_SRV"
        async with httpx.AsyncClient(auth=self._auth, timeout=self._timeout) as client:
            csrf = await self._fetch_csrf_and_cookies(client, f"{svc_root}/")
            odata_payload = {
                "GoodsMovementCode": "01",
                "ReferenceDocument": payload.challan_number or "",
                "DocumentHeaderText": payload.idempotency_key[:25],
                "BillOfLading": payload.lr_number or "",
                "to_MaterialDocumentItem": [
                    {
                        "PurchaseOrder": payload.po_number,
                        "PurchaseOrderItem": str(it.po_item_no).zfill(5),
                        "Material": it.material_code,
                        "Plant": payload.plant_code,
                        "GoodsMovementType": "101",
                        "QuantityInEntryUnit": str(it.quantity),
                        "EntryUnit": it.uom,
                    }
                    for it in payload.items
                ],
            }
            resp = await client.post(
                f"{self.base_url}{svc_root}/A_MaterialDocumentHeader",
                json=odata_payload,
                headers={"x-csrf-token": csrf, "Accept": "application/json"},
            )
            resp.raise_for_status()
            d = resp.json().get("d", resp.json())
            gr_ref = f"{d['MaterialDocument']}-{d['MaterialDocumentYear']}"

        return PostingResult(
            gr_reference=gr_ref,
            system="s4_odata",
            external_sync_pending=False,
            posted_at=datetime.now(timezone.utc),
        )

    async def attach_original(self, gr_reference: str, blob_uri: str, filename: str) -> None:
        svc_root = "/sap/opu/odata/sap/API_CV_ATTACHMENT_SRV"
        async with httpx.AsyncClient(auth=self._auth, timeout=self._timeout) as client:
            csrf = await self._fetch_csrf_and_cookies(client, f"{svc_root}/")
            resp = await client.post(
                f"{self.base_url}{svc_root}/AttachmentContentSet",
                json={
                    "BusinessObjectTypeName": "BUS2017",
                    "LinkedSAPObjectKey": gr_reference,
                    "FileName": filename,
                    "DocumentContentBase64": base64.b64encode(blob_uri.encode()).decode(),
                },
                headers={"x-csrf-token": csrf, "Accept": "application/json"},
            )
            resp.raise_for_status()
