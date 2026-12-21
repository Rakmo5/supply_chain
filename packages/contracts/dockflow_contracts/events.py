"""Versioned async event envelope & domain event schemas for Redis Streams / WebSockets."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, Generic, TypeVar
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

T = TypeVar("T", bound=BaseModel)


class Topic(StrEnum):
    """Canonical event topics shared by workers, API, and Experience UI."""

    BILL_RECEIVED = "bill.received"
    EXTRACTION_COMPLETED = "ocr.completed"
    VALIDATION_COMPLETED = "validation.completed"
    AI_BRIEF_READY = "ai_brief.ready"
    GR_POSTED = "gr.posted"
    TELEMETRY_UPDATED = "telemetry.vehicle_updated"
    TRUCK_ARRIVING = "shipment.arriving_at_gate"
    EXCEPTION_RAISED = "exception.raised"


class EventEnvelope(BaseModel, Generic[T]):
    """Standard wrapper enabling tracing, idempotency, and schema evolution."""

    event_id: UUID = Field(default_factory=uuid4)
    schema_version: str = "1.0"
    event_type: Topic
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    correlation_id: UUID
    run_id: UUID | None = None
    plant_code: str | None = None
    target_org_ids: list[str] = Field(default_factory=list)
    producer: str
    payload: T


class BillReceivedEvent(BaseModel):
    document_id: UUID
    source_channel: str
    sender: str
    filename: str
    sha256: str


class ExtractionCompletedEvent(BaseModel):
    document_id: UUID
    doc_type: str
    extractor_tier: str
    needs_human_review: bool


class ValidationCompletedEvent(BaseModel):
    passed: bool
    failed_rules: list[str] = Field(default_factory=list)
    pending_external: bool = False


class AIBriefReadyEvent(BaseModel):
    headline: str
    risk_level: str
    summary_bullets: list[str]


class GoodsReceiptPostedEvent(BaseModel):
    gr_reference: str
    po_number: str
    system: str


class TelemetryUpdatedEvent(BaseModel):
    shipment_id: UUID
    vehicle_number: str
    lat: float
    lng: float
    eta_minutes: int | None = None
    arriving_at_gate: bool = False
    extra: dict[str, Any] = Field(default_factory=dict)
