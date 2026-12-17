"""Python Protocol interfaces enforcing clean boundaries between modules."""

from __future__ import annotations

from typing import Any, Protocol
from uuid import UUID

from pydantic import BaseModel

from dockflow_contracts.events import EventEnvelope
from dockflow_contracts.models import (
    ExtractionRequest,
    ExtractionResult,
    GRPayload,
    PostingResult,
    PurchaseOrderDTO,
    ShipmentMapState,
    TelemetryPing,
)


class DomainPack(Protocol):
    """Plugin interface allowing doclens-ocr to power both DockFlow and NyaAi."""

    name: str

    def classify_text(self, raw_text: str, qr_payloads: list[dict[str, Any]]) -> tuple[str, float]:
        """Return (doc_type, confidence) from fast heuristics / QR hints."""
        ...

    def get_schema(self, doc_type: str) -> type[BaseModel]:
        """Return the Pydantic schema class for structured extraction."""
        ...

    def normalize(self, doc_type: str, data: dict[str, Any]) -> dict[str, Any]:
        """Apply domain-specific field normalization (dates, GSTIN, vehicle plates, etc.)."""
        ...


class OCRClient(Protocol):
    """Embedded or HTTP client to doclens-ocr."""

    async def extract(self, request: ExtractionRequest) -> ExtractionResult:
        ...


class ERPConnector(Protocol):
    """Abstract System-of-Record interface (Local CRM default; SAP/Odoo optional)."""

    async def get_purchase_order(self, po_number: str) -> PurchaseOrderDTO | None:
        ...

    async def check_existing_gr(self, idempotency_key: str, challan_no: str | None) -> str | None:
        ...

    async def post_goods_receipt(self, payload: GRPayload) -> PostingResult:
        ...

    async def attach_original(self, gr_reference: str, blob_uri: str, filename: str) -> None:
        ...


class GSPProvider(Protocol):
    """Indian E-Way Bill verification provider (MockGSP, ClearTax, Masters India)."""

    async def get_ewb_details(self, ewb_number: str) -> dict[str, Any]:
        ...


class LLMProvider(Protocol):
    """Swappable LLM interface (Ollama local, Gemini, Groq, OpenAI)."""

    model_name: str

    async def generate_structured(self, prompt: str, response_model: type[BaseModel]) -> BaseModel:
        ...


class TelemetryProvider(Protocol):
    """Live GPS / vehicle tracking & ETA interface."""

    async def ingest_ping(self, ping: TelemetryPing) -> ShipmentMapState | None:
        ...

    async def get_shipment_state(self, shipment_id: UUID) -> ShipmentMapState | None:
        ...


class EventBus(Protocol):
    """Async event publisher for Redis Streams / PubSub -> WebSockets & Workers."""

    async def publish(self, event: EventEnvelope[Any]) -> None:
        ...
