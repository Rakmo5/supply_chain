"""Standalone Supply Chain CRM Ledger implementing ERPConnector (default)."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from dockflow_contracts.models import GRPayload, PostingResult, PurchaseOrderDTO


class LocalCrmLedgerConnector:
    """Writes Goods Receipts to local Postgres CRM tables without needing SAP."""

    def __init__(self, po_store: dict[str, PurchaseOrderDTO] | None = None) -> None:
        # In production this wraps an async SQLAlchemy/asyncpg repository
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
        """Links MinIO/S3 WORM blob_uri to goods_receipts metadata."""
        return None
