"""Canonical Pydantic v2 data transfer objects shared across modules."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class BoundingBox(BaseModel):
    """Normalized page coordinates (0.0..1.0) for UI highlight overlays."""

    page: int = Field(ge=1)
    x1: float = Field(ge=0.0, le=1.0)
    y1: float = Field(ge=0.0, le=1.0)
    x2: float = Field(ge=0.0, le=1.0)
    y2: float = Field(ge=0.0, le=1.0)


class ExtractionRequest(BaseModel):
    """Input contract accepted by doclens-ocr (embedded or HTTP)."""

    pack_name: str = Field(default="logistics", description="Domain pack key, e.g. 'logistics' or 'nyaya_legal'")
    filename: str
    mime_type: str
    content_b64: str | None = None
    blob_uri: str | None = None
    languages: list[str] = Field(default_factory=lambda: ["en"])


class ExtractionResult(BaseModel):
    """Domain-agnostic output emitted by doclens-ocr."""

    document_sha256: str
    pack_name: str
    doc_type: str
    classification_confidence: float = Field(ge=0.0, le=1.0)
    extractor_tier: Literal["QR", "DOCLING_PADDLE", "HYBRID_VLM"]
    raw_text: str
    markdown_tables: list[str] = Field(default_factory=list)
    qr_payloads: list[dict[str, Any]] = Field(default_factory=list)
    structured_data: dict[str, Any]
    field_confidences: dict[str, float] = Field(default_factory=dict)
    bounding_boxes: dict[str, BoundingBox] = Field(default_factory=dict)
    page_range: str | None = None
    warnings: list[str] = Field(default_factory=list)
    processing_ms: int = 0


class POItemDTO(BaseModel):
    """Purchase order line item from CRM Ledger or external ERP."""

    item_no: int
    material_code: str
    description: str
    supplier_material_no: str | None = None
    ordered_qty: Decimal
    received_qty: Decimal
    uom: str
    over_delivery_tol_pct: Decimal = Decimal("5.00")

    @property
    def open_qty(self) -> Decimal:
        return max(Decimal("0"), self.ordered_qty - self.received_qty)


class PurchaseOrderDTO(BaseModel):
    """Purchase order header + line items returned by ERPConnector."""

    po_number: str
    vendor_code: str
    vendor_gstin: str | None = None
    plant_code: str
    status: Literal["DRAFT", "RELEASED", "PARTIAL", "CLOSED"]
    items: list[POItemDTO]


class GRItemPayload(BaseModel):
    """Line item for Goods Receipt posting."""

    po_item_no: int
    material_code: str
    quantity: Decimal
    uom: str


class GRPayload(BaseModel):
    """Idempotent Goods Receipt posting request."""

    run_id: UUID
    idempotency_key: str
    po_number: str
    plant_code: str
    challan_number: str | None = None
    ewb_number: str | None = None
    lr_number: str | None = None
    vehicle_number: str | None = None
    transporter_name: str | None = None
    posted_by: str = "system:dockflow"
    items: list[GRItemPayload]


class PostingResult(BaseModel):
    """Result returned by ERPConnector after GR creation."""

    gr_reference: str
    system: str  # "local_crm" | "s4_odata" | "sap_ecc_rfc"
    external_sync_pending: bool = False
    posted_at: datetime


class ValidationIssue(BaseModel):
    """Single rule evaluation outcome."""

    rule_code: str
    result: Literal["PASS", "FAIL", "WARNING", "SKIPPED", "PENDING"]
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class AIBriefDTO(BaseModel):
    """Structured summary consumed directly by the Experience Layer."""

    headline: str
    summary_bullets: list[str]
    risk_level: Literal["LOW", "MEDIUM", "HIGH"]
    suggested_action: str | None = None
    viz_payload: dict[str, Any] = Field(default_factory=dict)
    model_used: str


class TelemetryPing(BaseModel):
    """Normalized GPS ping accepted from webhooks, driver PWA, or simulator."""

    vehicle_number: str
    shipment_id: UUID | None = None
    lat: float = Field(ge=-90.0, le=90.0)
    lng: float = Field(ge=-180.0, le=180.0)
    speed_kmph: float | None = None
    heading_deg: float | None = None
    source: Literal["SIMULATOR", "GPS_WEBHOOK", "DRIVER_PWA", "FASTAG"]
    recorded_at: datetime


class ShipmentMapState(BaseModel):
    """Current vehicle & route state rendered by MapLibre GL."""

    shipment_id: UUID
    vehicle_number: str
    status: Literal["DISPATCHED", "IN_TRANSIT", "ARRIVING_AT_GATE", "AT_DOCK", "RECEIVED", "DELAYED"]
    current_lat: float | None = None
    current_lng: float | None = None
    eta_minutes: int | None = None
    distance_km: float | None = None
    route_geojson: dict[str, Any] | None = None


class Principal(BaseModel):
    """Authenticated user + active organization context."""

    user_id: str
    email: str
    full_name: str
    org_id: str
    org_name: str
    org_type: Literal["BUYER", "SELLER", "TRANSPORTER", "PLATFORM_ADMIN"]
    role: Literal["ADMIN", "SUPERVISOR", "OPERATOR", "DRIVER", "AUDITOR"]

