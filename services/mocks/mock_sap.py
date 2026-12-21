"""Built-in Mock SAP S/4HANA OData V2 Server for zero-license local E2E testing."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Query, Response
from pydantic import BaseModel

app = FastAPI(title="Mock SAP S/4HANA OData V2 Server", version="0.1.0")

_CSRF_TOKENS: set[str] = set()
_POS: dict[str, dict[str, Any]] = {
    "4500019283": {
        "PurchaseOrder": "4500019283",
        "Supplier": "V-BHARAT",
        "SupplierGSTIN": "27AABCU9603R1ZN",
        "Plant": "1000",
        "to_PurchaseOrderItem": {
            "results": [
                {
                    "PurchaseOrderItem": "00010",
                    "Material": "MAT-ROD-10",
                    "PurchaseOrderItemText": "TMT Steel Rod 10mm Grade Fe550",
                    "OrderQuantity": "500",
                    "DeliveredQuantity": "0",
                    "OrderQuantityUnit": "EA",
                    "OverdelivTolrtdLmtRatioInPct": "5.0",
                }
            ]
        },
    }
}
_MATERIAL_DOCS: list[dict[str, Any]] = []
_ATTACHMENTS: list[dict[str, Any]] = []


class MaterialDocRequest(BaseModel):
    GoodsMovementCode: str
    ReferenceDocument: str = ""
    DocumentHeaderText: str = ""
    BillOfLading: str = ""
    to_MaterialDocumentItem: list[dict[str, Any]]


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "mock-sap"}


@app.get("/sap/opu/odata/sap/API_PURCHASEORDER_PROCESS_SRV/A_PurchaseOrder('{po_number}')")
async def get_po(po_number: str) -> dict[str, Any]:
    po = _POS.get(po_number)
    if po is None:
        raise HTTPException(status_code=404, detail=f"PurchaseOrder {po_number} not found")
    return {"d": po}


@app.get("/sap/opu/odata/sap/API_MATERIAL_DOCUMENT_SRV/")
@app.get("/sap/opu/odata/sap/API_CV_ATTACHMENT_SRV/")
async def fetch_csrf(response: Response, x_csrf_token: str | None = Header(default=None)) -> dict[str, str]:
    if x_csrf_token and x_csrf_token.lower() == "fetch":
        token = f"csrf-{str(uuid4())[:12]}"
        _CSRF_TOKENS.add(token)
        response.headers["x-csrf-token"] = token
    return {"status": "ok"}


@app.get("/sap/opu/odata/sap/API_MATERIAL_DOCUMENT_SRV/A_MaterialDocumentHeader")
async def query_material_docs(filter_expr: str | None = Query(default=None, alias="$filter")) -> dict[str, Any]:
    if filter_expr and "DocumentHeaderText eq '" in filter_expr:
        target = filter_expr.split("DocumentHeaderText eq '", 1)[1].split("'", 1)[0]
        matches = [d for d in _MATERIAL_DOCS if d.get("DocumentHeaderText") == target]
        return {"d": {"results": matches}}
    return {"d": {"results": _MATERIAL_DOCS}}


@app.post("/sap/opu/odata/sap/API_MATERIAL_DOCUMENT_SRV/A_MaterialDocumentHeader")
async def post_material_doc(
    payload: MaterialDocRequest,
    x_csrf_token: str | None = Header(default=None),
) -> dict[str, Any]:
    if not x_csrf_token or x_csrf_token not in _CSRF_TOKENS:
        raise HTTPException(status_code=403, detail="CSRF token validation failed")

    # Idempotency check on DocumentHeaderText
    if payload.DocumentHeaderText:
        for existing in _MATERIAL_DOCS:
            if existing["DocumentHeaderText"] == payload.DocumentHeaderText:
                return {"d": existing}

    doc_no = f"5000{len(_MATERIAL_DOCS) + 1:06d}"
    year = str(datetime.now(timezone.utc).year)
    record = {
        "MaterialDocument": doc_no,
        "MaterialDocumentYear": year,
        "DocumentHeaderText": payload.DocumentHeaderText,
        "ReferenceDocument": payload.ReferenceDocument,
        "BillOfLading": payload.BillOfLading,
    }
    for item in payload.to_MaterialDocumentItem:
        po = _POS.get(item["PurchaseOrder"])
        if po:
            for po_it in po["to_PurchaseOrderItem"]["results"]:
                if int(po_it["PurchaseOrderItem"]) == int(item["PurchaseOrderItem"]):
                    new_deliv = Decimal(po_it["DeliveredQuantity"]) + Decimal(str(item["QuantityInEntryUnit"]))
                    po_it["DeliveredQuantity"] = str(new_deliv)

    _MATERIAL_DOCS.append(record)
    return {"d": record}


@app.post("/sap/opu/odata/sap/API_CV_ATTACHMENT_SRV/AttachmentContentSet")
async def attach_doc(payload: dict[str, Any], x_csrf_token: str | None = Header(default=None)) -> dict[str, Any]:
    if not x_csrf_token or x_csrf_token not in _CSRF_TOKENS:
        raise HTTPException(status_code=403, detail="CSRF token validation failed")
    _ATTACHMENTS.append(payload)
    return {"d": {"AttachmentId": str(uuid4())}}
