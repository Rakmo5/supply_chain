"""SQLAlchemy 2.0 ORM models compatible with both PostgreSQL and SQLite."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _uuid() -> str:
    return str(uuid4())


class Base(DeclarativeBase):
    pass


# ==========================================
# IDENTITY & MULTI-ORGANIZATION TENANCY
# ==========================================

class OrganizationRow(Base):
    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    org_type: Mapped[str] = mapped_column(String(24), nullable=False)  # BUYER | SELLER | TRANSPORTER | PLATFORM_ADMIN
    gstin: Mapped[str | None] = mapped_column(String(15))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class UserRow(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    full_name: Mapped[str] = mapped_column(Text, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class OrgMembershipRow(Base):
    __tablename__ = "org_memberships"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id"), nullable=False)
    role: Mapped[str] = mapped_column(String(24), default="OPERATOR", nullable=False)


# ==========================================
# CRM & LOGISTICS ENTITIES (ORG-SCOPED)
# ==========================================

class PlantRow(Base):
    __tablename__ = "plants"

    plant_code: Mapped[str] = mapped_column(String(10), primary_key=True)
    org_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("organizations.id"))
    name: Mapped[str] = mapped_column(Text, nullable=False)
    gstin: Mapped[str | None] = mapped_column(String(15))
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    geofence_m: Mapped[int] = mapped_column(Integer, default=500, nullable=False)


class VendorRow(Base):
    __tablename__ = "vendors"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    seller_org_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("organizations.id"))
    vendor_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    gstin: Mapped[str | None] = mapped_column(String(15), unique=True)
    phone: Mapped[str | None] = mapped_column(String(24))
    email: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(Text)
    lat: Mapped[float | None] = mapped_column(Float)
    lng: Mapped[float | None] = mapped_column(Float)
    external_sap_id: Mapped[str | None] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class MaterialRow(Base):
    __tablename__ = "materials"

    material_code: Mapped[str] = mapped_column(String(40), primary_key=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    base_uom: Mapped[str] = mapped_column(String(10), default="EA", nullable=False)
    hsn_code: Mapped[str | None] = mapped_column(String(16))
    stock_on_hand: Mapped[Decimal] = mapped_column(Numeric(14, 3), default=Decimal("0"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class PurchaseOrderRow(Base):
    __tablename__ = "purchase_orders"

    po_number: Mapped[str] = mapped_column(String(20), primary_key=True)
    buyer_org_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("organizations.id"))
    seller_org_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("organizations.id"))
    vendor_id: Mapped[str] = mapped_column(String(36), ForeignKey("vendors.id"), nullable=False)
    plant_code: Mapped[str] = mapped_column(String(10), ForeignKey("plants.plant_code"), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="RELEASED", nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class POItemRow(Base):
    __tablename__ = "po_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    po_number: Mapped[str] = mapped_column(String(20), ForeignKey("purchase_orders.po_number"), nullable=False)
    item_no: Mapped[int] = mapped_column(Integer, nullable=False)
    material_code: Mapped[str] = mapped_column(String(40), ForeignKey("materials.material_code"), nullable=False)
    supplier_material_no: Mapped[str | None] = mapped_column(String(40))
    ordered_qty: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    received_qty: Mapped[Decimal] = mapped_column(Numeric(14, 3), default=Decimal("0"), nullable=False)
    uom: Mapped[str] = mapped_column(String(10), nullable=False)
    over_delivery_tol_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("5.00"), nullable=False)


class RunGroupRow(Base):
    __tablename__ = "run_groups"

    group_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    source_channel: Mapped[str] = mapped_column(String(32), nullable=False)
    sender: Mapped[str] = mapped_column(Text, nullable=False)
    plant: Mapped[str | None] = mapped_column(String(10))
    correlation_key: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class RunRow(Base):
    __tablename__ = "runs"

    run_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    group_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("run_groups.group_id"))
    parent_run_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("runs.run_id"))
    buyer_org_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("organizations.id"))
    seller_org_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("organizations.id"))
    transporter_org_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("organizations.id"))
    created_by_org_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("organizations.id"))
    plant: Mapped[str | None] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(32), default="RECEIVED", nullable=False)
    current_step: Mapped[str] = mapped_column(String(64), default="INTAKE", nullable=False)
    dry_run: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    sap_reference: Mapped[str | None] = mapped_column(String(64))
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class DocumentRow(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(String(36), ForeignKey("runs.run_id"), nullable=False)
    parent_document_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("documents.id"))
    source_channel: Mapped[str] = mapped_column(String(32), nullable=False)
    sender: Mapped[str] = mapped_column(Text, nullable=False)
    original_filename: Mapped[str] = mapped_column(Text, nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    blob_uri: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    page_range: Mapped[str | None] = mapped_column(String(32))
    doc_type: Mapped[str] = mapped_column(String(32), default="UNKNOWN", nullable=False)
    classification_confidence: Mapped[float | None] = mapped_column(Float)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ExtractionRow(Base):
    __tablename__ = "extractions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    document_id: Mapped[str] = mapped_column(String(36), ForeignKey("documents.id"), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(32), nullable=False)
    extractor_tier: Mapped[str] = mapped_column(String(32), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    field_confidences_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    bounding_boxes_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    qr_raw_payload: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    corrected_payload_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    corrected_by: Mapped[str | None] = mapped_column(Text)
    corrected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ValidationRow(Base):
    __tablename__ = "validations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(String(36), ForeignKey("runs.run_id"), nullable=False)
    rule_code: Mapped[str] = mapped_column(String(64), nullable=False)
    result: Mapped[str] = mapped_column(String(16), nullable=False)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ExceptionRow(Base):
    __tablename__ = "exceptions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(String(36), ForeignKey("runs.run_id"), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), default="MEDIUM", nullable=False)
    assignee: Mapped[str | None] = mapped_column(Text)
    assigned_team: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(24), default="OPEN", nullable=False)
    sla_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution: Mapped[str | None] = mapped_column(Text)
    override_reason: Mapped[str | None] = mapped_column(Text)
    resolved_by: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GoodsReceiptRow(Base):
    __tablename__ = "goods_receipts"

    gr_number: Mapped[str] = mapped_column(String(32), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(36), ForeignKey("runs.run_id"), unique=True, nullable=False)
    buyer_org_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("organizations.id"))
    seller_org_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("organizations.id"))
    po_number: Mapped[str] = mapped_column(String(20), ForeignKey("purchase_orders.po_number"), nullable=False)
    plant_code: Mapped[str] = mapped_column(String(10), ForeignKey("plants.plant_code"), nullable=False)
    challan_number: Mapped[str | None] = mapped_column(String(64))
    ewb_number: Mapped[str | None] = mapped_column(String(16))
    lr_number: Mapped[str | None] = mapped_column(String(64))
    vehicle_number: Mapped[str | None] = mapped_column(String(20))
    transporter_name: Mapped[str | None] = mapped_column(Text)
    posted_by: Mapped[str] = mapped_column(Text, nullable=False)
    posted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class GRItemRow(Base):
    __tablename__ = "gr_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    gr_number: Mapped[str] = mapped_column(String(32), ForeignKey("goods_receipts.gr_number"), nullable=False)
    po_item_id: Mapped[str] = mapped_column(String(36), ForeignKey("po_items.id"), nullable=False)
    material_code: Mapped[str] = mapped_column(String(40), ForeignKey("materials.material_code"), nullable=False)
    received_qty: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    uom: Mapped[str] = mapped_column(String(10), nullable=False)


class ErpSyncOutboxRow(Base):
    __tablename__ = "erp_sync_outbox"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    gr_number: Mapped[str] = mapped_column(String(32), ForeignKey("goods_receipts.gr_number"), nullable=False)
    target_erp: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="PENDING", nullable=False)
    external_ref: Mapped[str | None] = mapped_column(String(64))
    last_error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ShipmentRow(Base):
    __tablename__ = "shipments"

    shipment_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    group_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("run_groups.group_id"))
    buyer_org_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("organizations.id"))
    seller_org_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("organizations.id"))
    transporter_org_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("organizations.id"))
    po_number: Mapped[str | None] = mapped_column(String(20), ForeignKey("purchase_orders.po_number"))
    vendor_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("vendors.id"))
    plant_code: Mapped[str | None] = mapped_column(String(10), ForeignKey("plants.plant_code"))
    vehicle_number: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(24), default="IN_TRANSIT", nullable=False)
    origin_lat: Mapped[float | None] = mapped_column(Float)
    origin_lng: Mapped[float | None] = mapped_column(Float)
    current_lat: Mapped[float | None] = mapped_column(Float)
    current_lng: Mapped[float | None] = mapped_column(Float)
    eta_minutes: Mapped[int | None] = mapped_column(Integer)
    distance_km: Mapped[float | None] = mapped_column(Float)
    route_geojson: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    last_ping_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class VehicleTelemetryRow(Base):
    __tablename__ = "vehicle_telemetry"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shipment_id: Mapped[str] = mapped_column(String(36), ForeignKey("shipments.shipment_id"), nullable=False)
    vehicle_number: Mapped[str] = mapped_column(String(20), nullable=False)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    speed_kmph: Mapped[float | None] = mapped_column(Float)
    heading_deg: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(24), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class AIBriefRow(Base):
    __tablename__ = "ai_briefs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    run_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("runs.run_id"))
    shipment_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("shipments.shipment_id"))
    headline: Mapped[str] = mapped_column(Text, nullable=False)
    summary_bullets: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False)
    suggested_action: Mapped[str | None] = mapped_column(Text)
    viz_payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    model_used: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class NotificationRow(Base):
    __tablename__ = "notifications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    org_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("organizations.id"))
    plant_code: Mapped[str | None] = mapped_column(String(10))
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    deep_link: Mapped[str] = mapped_column(Text, nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class AuditEventRow(Base):
    __tablename__ = "audit_events"

    seq_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    id: Mapped[str] = mapped_column(String(36), unique=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(String(36), ForeignKey("runs.run_id"), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    actor: Mapped[str] = mapped_column(Text, nullable=False)
    input_sha256: Mapped[str | None] = mapped_column(String(64))
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    prev_event_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    event_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ConfigRuleRow(Base):
    __tablename__ = "config_rules"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    key: Mapped[str] = mapped_column(String(128), nullable=False)
    plant: Mapped[str] = mapped_column(String(10), default="*", nullable=False)
    doc_type: Mapped[str | None] = mapped_column(String(32))
    value: Mapped[dict[str, Any] | list[Any] | float | int | bool | str] = mapped_column(JSON, nullable=False)
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GspEwbCacheRow(Base):
    __tablename__ = "gsp_ewb_cache"

    ewb_number: Mapped[str] = mapped_column(String(16), primary_key=True)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
