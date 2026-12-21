"""Standalone Supply Chain CRM Ledger implementing ERPConnector (default)."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dockflow_contracts.models import GRPayload, POItemDTO, PostingResult, PurchaseOrderDTO
from services.db.models import (
    ErpSyncOutboxRow,
    GoodsReceiptRow,
    GRItemRow,
    MaterialRow,
    POItemRow,
    PurchaseOrderRow,
    VendorRow,
)


class DbCrmLedgerConnector:
    """Postgres/SQLite-backed Supply Chain CRM Ledger implementing ERPConnector."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_purchase_order(self, po_number: str) -> PurchaseOrderDTO | None:
        po = await self._session.get(PurchaseOrderRow, po_number)
        if po is None:
            return None

        vendor = await self._session.get(VendorRow, po.vendor_id)
        item_rows = (
            await self._session.scalars(
                select(POItemRow).where(POItemRow.po_number == po_number).order_by(POItemRow.item_no.asc())
            )
        ).all()

        items: list[POItemDTO] = []
        for row in item_rows:
            mat = await self._session.get(MaterialRow, row.material_code)
            items.append(
                POItemDTO(
                    item_no=row.item_no,
                    material_code=row.material_code,
                    description=mat.description if mat else row.material_code,
                    supplier_material_no=row.supplier_material_no,
                    ordered_qty=Decimal(str(row.ordered_qty)),
                    received_qty=Decimal(str(row.received_qty)),
                    uom=row.uom,
                    over_delivery_tol_pct=Decimal(str(row.over_delivery_tol_pct)),
                )
            )

        return PurchaseOrderDTO(
            po_number=po.po_number,
            vendor_code=vendor.vendor_code if vendor else "",
            vendor_gstin=vendor.gstin if vendor else None,
            plant_code=po.plant_code,
            status=po.status,  # type: ignore[arg-type]
            items=items,
        )

    async def check_existing_gr(self, idempotency_key: str, challan_no: str | None) -> str | None:
        existing = await self._session.scalar(
            select(GoodsReceiptRow.gr_number).where(GoodsReceiptRow.run_id == idempotency_key).limit(1)
        )
        if existing:
            return existing
        if challan_no:
            by_challan = await self._session.scalar(
                select(GoodsReceiptRow.gr_number).where(GoodsReceiptRow.challan_number == challan_no).limit(1)
            )
            if by_challan:
                return by_challan
        return None

    async def post_goods_receipt(self, payload: GRPayload) -> PostingResult:
        existing = await self._session.scalar(
            select(GoodsReceiptRow).where(GoodsReceiptRow.run_id == str(payload.run_id)).limit(1)
        )
        if existing is not None:
            return PostingResult(
                gr_reference=existing.gr_number,
                system="local_crm",
                external_sync_pending=False,
                posted_at=existing.posted_at,
            )

        now = datetime.now(timezone.utc)
        gr_number = f"GR-{now:%Y%m%d}-{str(uuid4())[:6].upper()}"
        po = await self._session.get(PurchaseOrderRow, payload.po_number)
        gr_row = GoodsReceiptRow(
            gr_number=gr_number,
            run_id=str(payload.run_id),
            buyer_org_id=po.buyer_org_id if po else None,
            seller_org_id=po.seller_org_id if po else None,
            po_number=payload.po_number,
            plant_code=payload.plant_code,
            challan_number=payload.challan_number,
            ewb_number=payload.ewb_number,
            lr_number=payload.lr_number,
            vehicle_number=payload.vehicle_number,
            transporter_name=payload.transporter_name,
            posted_by=payload.posted_by,
            posted_at=now,
        )
        self._session.add(gr_row)

        po_items = (
            await self._session.scalars(select(POItemRow).where(POItemRow.po_number == payload.po_number))
        ).all()
        by_item_no = {item.item_no: item for item in po_items}

        for req_item in payload.items:
            po_item = by_item_no.get(req_item.po_item_no)
            if po_item is None:
                continue
            self._session.add(
                GRItemRow(
                    gr_number=gr_number,
                    po_item_id=po_item.id,
                    material_code=req_item.material_code,
                    received_qty=req_item.quantity,
                    uom=req_item.uom,
                )
            )
            po_item.received_qty = Decimal(str(po_item.received_qty)) + req_item.quantity
            mat = await self._session.get(MaterialRow, req_item.material_code)
            if mat is not None:
                mat.stock_on_hand = Decimal(str(mat.stock_on_hand)) + req_item.quantity

        if po is not None:
            all_received = all(Decimal(str(i.received_qty)) >= Decimal(str(i.ordered_qty)) for i in po_items)
            po.status = "CLOSED" if all_received else "PARTIAL"

        sync_enabled = os.getenv("ERP_SYNC_ENABLED", "false").lower() == "true"
        if sync_enabled:
            self._session.add(
                ErpSyncOutboxRow(
                    gr_number=gr_number,
                    target_erp=os.getenv("ERP_SYNC_TARGET", "s4_odata"),
                    status="PENDING",
                )
            )

        await self._session.flush()
        return PostingResult(
            gr_reference=gr_number,
            system="local_crm",
            external_sync_pending=sync_enabled,
            posted_at=now,
        )

    async def attach_original(self, gr_reference: str, blob_uri: str, filename: str) -> None:
        return None


class LocalCrmLedgerConnector:
    """In-memory ERPConnector retained for fast unit tests without DB setup."""

    def __init__(self, po_store: dict[str, PurchaseOrderDTO] | None = None) -> None:
        self._po_store = po_store or {}
        self._gr_by_idempotency: dict[str, PostingResult] = {}

    async def get_purchase_order(self, po_number: str) -> PurchaseOrderDTO | None:
        return self._po_store.get(po_number)

    async def check_existing_gr(self, idempotency_key: str, challan_no: str | None) -> str | None:
        if existing := self._gr_by_idempotency.get(idempotency_key):
            return existing.gr_reference
        return None

    async def post_goods_receipt(self, payload: GRPayload) -> PostingResult:
        if existing := self._gr_by_idempotency.get(payload.idempotency_key):
            return existing
        gr_number = f"GR-{datetime.now(timezone.utc):%Y%m%d}-{str(uuid4())[:6].upper()}"
        result = PostingResult(
            gr_reference=gr_number,
            system="local_crm",
            external_sync_pending=False,
            posted_at=datetime.now(timezone.utc),
        )
        self._gr_by_idempotency[payload.idempotency_key] = result
        return result

    async def attach_original(self, gr_reference: str, blob_uri: str, filename: str) -> None:
        return None
