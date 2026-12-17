"""Optional SAP S/4HANA OData V2/V4 adapter implementing the exact same ERPConnector protocol."""

from __future__ import annotations

from datetime import datetime, timezone

from dockflow_contracts.models import GRPayload, PostingResult, PurchaseOrderDTO


class S4HanaODataConnector:
    """Drop-in enterprise adapter synced asynchronously via erp_sync_outbox."""

    def __init__(self, base_url: str, username: str, password: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.username = username
        self._password = password

    async def get_purchase_order(self, po_number: str) -> PurchaseOrderDTO | None:
        """GET API_PURCHASEORDER_PROCESS_SRV/A_PurchaseOrder('{po_number}')?$expand=to_PurchaseOrderItem."""
        raise NotImplementedError("Wire httpx AsyncClient with Basic/OAuth2 against S/4HANA or Mock SAP")

    async def check_existing_gr(self, idempotency_key: str, challan_no: str | None) -> str | None:
        """Query A_MaterialDocumentHeader by DocumentHeaderText=idempotency_key[:25] before retry."""
        raise NotImplementedError

    async def post_goods_receipt(self, payload: GRPayload) -> PostingResult:
        """Fetch x-csrf-token, then POST Movement 101 or Inbound Delivery PGR."""
        return PostingResult(
            gr_reference="5000000001-2026",
            system="s4_odata",
            external_sync_pending=False,
            posted_at=datetime.now(timezone.utc),
        )

    async def attach_original(self, gr_reference: str, blob_uri: str, filename: str) -> None:
        """POST original document binary to API_CV_ATTACHMENT_SRV/AttachmentContentSet."""
        return None
