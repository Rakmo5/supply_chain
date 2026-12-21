"""DockFlow OSS FastAPI Gateway: Intake, CRM Ledger, AI Ops, Live Fleet Map & WebSockets."""

from __future__ import annotations

import base64
import hashlib
import json
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Response,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dockflow_contracts.events import BillReceivedEvent, EventEnvelope, TelemetryUpdatedEvent, Topic
from dockflow_contracts.models import TelemetryPing
from doclens_ocr.client import DocLensClient
from doclens_ocr.llm_providers import build_llm_provider_from_env
from services.ai_ops.synthesizer import AIOpsSynthesizer
from services.alerts.notifier import verify_whatsapp_signature
from services.audit.hash_chain import append_audit_event, verify_run_audit_chain
from services.db.models import (
    AIBriefRow,
    AuditEventRow,
    DocumentRow,
    ExceptionRow,
    ExtractionRow,
    GoodsReceiptRow,
    MaterialRow,
    NotificationRow,
    POItemRow,
    PurchaseOrderRow,
    RunGroupRow,
    RunRow,
    ShipmentRow,
    ValidationRow,
    VendorRow,
)
from services.db.session import create_engine_and_sessionmaker, init_db_and_seed
from services.fleet_map.telemetry import DbFleetTelemetryService
from services.orchestrator.event_bus import InMemoryEventBus, WebSocketHub
from services.storage.blob_store import LocalWormBlobStore
from services.worker.tasks import process_run_pipeline, validate_and_post_run

_engine, _session_maker = create_engine_and_sessionmaker()
_blob_store = LocalWormBlobStore()
_ws_hub = WebSocketHub()
_event_bus = InMemoryEventBus(_ws_hub)
_llm = build_llm_provider_from_env()
_ocr_client = DocLensClient()
_ai_ops = AIOpsSynthesizer(llm=_llm)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db_and_seed(_engine, _session_maker)
    yield
    await _engine.dispose()


app = FastAPI(
    title="DockFlow OSS — Supply Chain CRM, Document AI & Live Fleet API",
    version="0.2.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


async def get_db() -> AsyncSession:
    async with _session_maker() as session:
        yield session


async def _run_pipeline_bg(run_id: str) -> None:
    async with _session_maker() as session:
        await process_run_pipeline(session, _blob_store, _ocr_client, _ai_ops, run_id, bus=_event_bus)


# ------------------------------------------------------------------
# Health & Real-time Streams
# ------------------------------------------------------------------

@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "dockflow-api"}


@app.websocket("/ws/events")
async def ws_events(websocket: WebSocket) -> None:
    await _ws_hub.connect_ws(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        _ws_hub.disconnect_ws(websocket)


@app.get("/api/v1/events/stream")
async def sse_events() -> StreamingResponse:
    return StreamingResponse(_ws_hub.subscribe_sse(), media_type="text/event-stream")


# ------------------------------------------------------------------
# Intake & Deduplication
# ------------------------------------------------------------------

@app.post("/api/v1/intake/upload", status_code=202)
async def upload_documents(
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    plant: str = Form("1000"),
    dry_run: bool = Form(False),
    po_hint: str | None = Form(None),
    source_channel: str = Form("PORTAL"),
    sender: str = Form("warehouse-user@company.local"),
    sync_process: bool = Form(False),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    group = RunGroupRow(source_channel=source_channel, sender=sender, plant=plant)
    session.add(group)
    await session.flush()

    created_runs: list[dict[str, Any]] = []
    for file in files:
        content = await file.read()
        sha256 = hashlib.sha256(content).hexdigest()
        filename = file.filename or "document.pdf"
        ext = Path(filename).suffix or ".pdf"

        existing_doc = await session.scalar(
            select(DocumentRow)
            .join(RunRow, DocumentRow.run_id == RunRow.run_id)
            .where(DocumentRow.sha256 == sha256, RunRow.status.notin_(["REJECTED", "FAILED"]))
            .limit(1)
        )

        if existing_doc is not None:
            dup_run = RunRow(
                group_id=group.group_id,
                parent_run_id=existing_doc.run_id,
                plant=plant,
                status="DUPLICATE_LINKED",
                current_step="DEDUP_LINKED",
                dry_run=dry_run,
                idempotency_key=f"dup-{uuid4()}",
                completed_at=datetime.now(timezone.utc),
            )
            session.add(dup_run)
            await session.flush()
            await append_audit_event(
                session,
                dup_run.run_id,
                "DUPLICATE_LINKED",
                sender,
                {"parent_run_id": existing_doc.run_id},
                input_sha256=sha256,
            )
            created_runs.append({"run_id": dup_run.run_id, "status": dup_run.status, "sha256": sha256})
            continue

        blob_uri = await _blob_store.put_immutable(sha256, ext, content)
        run = RunRow(
            group_id=group.group_id,
            plant=plant,
            status="RECEIVED",
            current_step="INTAKE",
            dry_run=dry_run,
            idempotency_key=str(uuid4()),
        )
        session.add(run)
        await session.flush()

        doc = DocumentRow(
            run_id=run.run_id,
            source_channel=source_channel,
            sender=sender,
            original_filename=filename,
            mime_type=file.content_type or "application/pdf",
            blob_uri=blob_uri,
            sha256=sha256,
            metadata_json={"po_hint": po_hint} if po_hint else {},
        )
        session.add(doc)
        session.add(
            NotificationRow(
                plant_code=plant,
                event_type="BILL_ARRIVED",
                title=f"New Bill Arrived ({source_channel})",
                body=f"{filename} received from {sender}",
                deep_link=f"/runs/{run.run_id}/review",
            )
        )
        await append_audit_event(
            session,
            run.run_id,
            "RECEIVED",
            sender,
            {"filename": filename, "channel": source_channel},
            input_sha256=sha256,
        )
        await session.commit()

        await _event_bus.publish(
            EventEnvelope(
                event_type=Topic.BILL_RECEIVED,
                correlation_id=UUID(group.group_id),
                run_id=UUID(run.run_id),
                plant_code=plant,
                producer="intake-gateway",
                payload=BillReceivedEvent(
                    document_id=UUID(doc.id),
                    source_channel=source_channel,
                    sender=sender,
                    filename=filename,
                    sha256=sha256,
                ),
            )
        )

        if sync_process:
            async with _session_maker() as proc_session:
                processed = await process_run_pipeline(
                    proc_session, _blob_store, _ocr_client, _ai_ops, run.run_id, bus=_event_bus
                )
            created_runs.append({"run_id": processed.run_id, "status": processed.status, "sha256": sha256})
        else:
            background_tasks.add_task(_run_pipeline_bg, run.run_id)
            created_runs.append({"run_id": run.run_id, "status": run.status, "sha256": sha256})

    await session.commit()
    return {"group_id": group.group_id, "runs": created_runs}


@app.post("/api/v1/intake/whatsapp/webhook")
async def whatsapp_webhook(
    background_tasks: BackgroundTasks,
    x_hub_signature_256: str | None = Header(default=None),
    body: dict[str, Any] | None = None,
    session: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    raw = json.dumps(body or {}, separators=(",", ":")).encode("utf-8")
    if not verify_whatsapp_signature(raw, x_hub_signature_256):
        raise HTTPException(status_code=403, detail="Invalid WhatsApp webhook signature")

    payload = body or {}
    text_doc = payload.get("document_text")
    if text_doc:
        content = str(text_doc).encode("utf-8")
        sha256 = hashlib.sha256(content).hexdigest()
        group = RunGroupRow(source_channel="WHATSAPP", sender=str(payload.get("from", "whatsapp-sender")), plant="1000")
        session.add(group)
        await session.flush()
        blob_uri = await _blob_store.put_immutable(sha256, ".txt", content)
        run = RunRow(group_id=group.group_id, plant="1000", status="RECEIVED", idempotency_key=str(uuid4()))
        session.add(run)
        await session.flush()
        session.add(
            DocumentRow(
                run_id=run.run_id,
                source_channel="WHATSAPP",
                sender=str(payload.get("from", "whatsapp-sender")),
                original_filename="whatsapp_challan.txt",
                mime_type="text/plain",
                blob_uri=blob_uri,
                sha256=sha256,
            )
        )
        await session.commit()
        background_tasks.add_task(_run_pipeline_bg, run.run_id)

    return {"status": "acknowledged"}


# ------------------------------------------------------------------
# Runs, Document Viewer, Review & Exceptions
# ------------------------------------------------------------------

async def _query_runs(
    session: AsyncSession,
    status: str | None = None,
    plant: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    q = select(RunRow).order_by(RunRow.started_at.desc())
    if status:
        q = q.where(RunRow.status == status)
    if plant:
        q = q.where(RunRow.plant == plant)
    rows = (await session.scalars(q.offset(offset).limit(limit))).all()

    items: list[dict[str, Any]] = []
    for r in rows:
        doc = await session.scalar(select(DocumentRow).where(DocumentRow.run_id == r.run_id).limit(1))
        brief = await session.scalar(
            select(AIBriefRow).where(AIBriefRow.run_id == r.run_id).order_by(AIBriefRow.created_at.desc()).limit(1)
        )
        items.append(
            {
                "run_id": r.run_id,
                "group_id": r.group_id,
                "plant": r.plant,
                "status": r.status,
                "doc_type": doc.doc_type if doc else "UNKNOWN",
                "filename": doc.original_filename if doc else None,
                "source_channel": doc.source_channel if doc else None,
                "ai_headline": brief.headline if brief else None,
                "risk_level": brief.risk_level if brief else None,
                "sap_reference": r.sap_reference,
                "started_at": r.started_at.isoformat() if r.started_at else None,
            }
        )
    return items


@app.get("/api/v1/runs")
async def list_runs(
    status: str | None = Query(default=None),
    plant: str | None = Query(default=None),
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items = await _query_runs(session, status=status, plant=plant, limit=limit, offset=offset)
    return {"items": items, "total": len(items)}


@app.get("/api/v1/runs/{run_id}")
async def get_run_detail(run_id: str, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    run = await session.get(RunRow, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")

    doc = await session.scalar(select(DocumentRow).where(DocumentRow.run_id == run_id).limit(1))
    ext = (
        await session.scalar(
            select(ExtractionRow).where(ExtractionRow.document_id == doc.id).order_by(ExtractionRow.created_at.desc()).limit(1)
        )
        if doc
        else None
    )
    validations = (await session.scalars(select(ValidationRow).where(ValidationRow.run_id == run_id))).all()
    exceptions = (await session.scalars(select(ExceptionRow).where(ExceptionRow.run_id == run_id))).all()
    brief = await session.scalar(
        select(AIBriefRow).where(AIBriefRow.run_id == run_id).order_by(AIBriefRow.created_at.desc()).limit(1)
    )
    shipment = (
        await session.scalar(select(ShipmentRow).where(ShipmentRow.group_id == run.group_id).limit(1))
        if run.group_id
        else None
    )

    return {
        "run_id": run.run_id,
        "group_id": run.group_id,
        "plant": run.plant,
        "status": run.status,
        "current_step": run.current_step,
        "dry_run": run.dry_run,
        "sap_reference": run.sap_reference,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "doc_type": doc.doc_type if doc else "UNKNOWN",
        "filename": doc.original_filename if doc else None,
        "mime_type": doc.mime_type if doc else None,
        "document_url": f"/api/v1/runs/{run.run_id}/document",
        "extraction": (
            {
                "id": ext.id,
                "extractor_tier": ext.extractor_tier,
                "payload": ext.corrected_payload_json or ext.payload_json,
                "original_payload": ext.payload_json,
                "field_confidences": ext.field_confidences_json,
                "bounding_boxes": ext.bounding_boxes_json,
                "corrected_by": ext.corrected_by,
            }
            if ext
            else None
        ),
        "ai_brief": (
            {
                "headline": brief.headline,
                "summary_bullets": brief.summary_bullets,
                "risk_level": brief.risk_level,
                "suggested_action": brief.suggested_action,
                "model_used": brief.model_used,
            }
            if brief
            else None
        ),
        "validations": [
            {"rule_code": v.rule_code, "result": v.result, "details": v.details_json} for v in validations
        ],
        "exceptions": [
            {
                "id": e.id,
                "reason_code": e.reason_code,
                "severity": e.severity,
                "status": e.status,
                "resolution": e.resolution,
                "override_reason": e.override_reason,
            }
            for e in exceptions
        ],
        "shipment": (
            {
                "shipment_id": shipment.shipment_id,
                "vehicle_number": shipment.vehicle_number,
                "status": shipment.status,
                "eta_minutes": shipment.eta_minutes,
                "distance_km": shipment.distance_km,
            }
            if shipment
            else None
        ),
    }


@app.get("/api/v1/runs/{run_id}/document")
async def download_run_document(run_id: str, session: AsyncSession = Depends(get_db)) -> Response:
    doc = await session.scalar(select(DocumentRow).where(DocumentRow.run_id == run_id).limit(1))
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    data = await _blob_store.get_bytes(doc.blob_uri)
    return Response(content=data, media_type=doc.mime_type)


@app.get("/api/v1/runs/{run_id}/preview")
async def preview_run_document(run_id: str, page: int = Query(default=1, ge=1), session: AsyncSession = Depends(get_db)) -> Response:
    """Return PNG page preview for split-pane bounding-box overlay (works for PDFs & images)."""
    from doclens_ocr.preprocess import extract_pages

    doc = await session.scalar(select(DocumentRow).where(DocumentRow.run_id == run_id).limit(1))
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    data = await _blob_store.get_bytes(doc.blob_uri)
    pages = extract_pages(data, doc.mime_type, render_dpi=140)
    idx = min(page - 1, len(pages) - 1)
    if pages[idx].png_bytes:
        return Response(content=pages[idx].png_bytes, media_type="image/png")
    # Fallback clean SVG card for plain-text uploads
    escaped = (pages[idx].raw_text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    lines_svg = "".join(
        f'<text x="24" y="{44 + i * 22}" font-family="monospace" font-size="13" fill="#1d1d1f">{ln[:80]}</text>'
        for i, ln in enumerate(escaped.splitlines()[:28])
    )
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="680" height="720" style="background:#ffffff">{lines_svg}</svg>'
    return Response(content=svg.encode("utf-8"), media_type="image/svg+xml")


class ReviewSubmitBody(BaseModel):
    corrected_payload: dict[str, Any]
    reviewer: str = "operator@company.local"
    comment: str | None = None


@app.post("/api/v1/runs/{run_id}/review/submit")
async def submit_review_correction(
    run_id: str, body: ReviewSubmitBody, session: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    doc = await session.scalar(select(DocumentRow).where(DocumentRow.run_id == run_id).limit(1))
    if doc is None:
        raise HTTPException(status_code=404, detail="Run document not found")
    ext = await session.scalar(
        select(ExtractionRow).where(ExtractionRow.document_id == doc.id).order_by(ExtractionRow.created_at.desc()).limit(1)
    )
    if ext is None:
        raise HTTPException(status_code=404, detail="Extraction not found")

    ext.corrected_payload_json = body.corrected_payload
    ext.corrected_by = body.reviewer
    ext.corrected_at = datetime.now(timezone.utc)

    open_excs = (
        await session.scalars(select(ExceptionRow).where(ExceptionRow.run_id == run_id, ExceptionRow.status == "OPEN"))
    ).all()
    for exc in open_excs:
        exc.status = "RESOLVED"
        exc.resolved_by = body.reviewer
        exc.resolved_at = datetime.now(timezone.utc)
        exc.resolution = body.comment or "Corrected in Review UI"

    await append_audit_event(
        session, run_id, "HUMAN_CORRECTED", body.reviewer, {"comment": body.comment, "keys": list(body.corrected_payload)}
    )
    updated_run = await validate_and_post_run(session, _ai_ops, run_id, actor=body.reviewer, bus=_event_bus)
    return {"run_id": updated_run.run_id, "status": updated_run.status, "sap_reference": updated_run.sap_reference}


class OverrideBody(BaseModel):
    override_reason: str
    supervisor: str = "supervisor@company.local"


@app.post("/api/v1/runs/{run_id}/exceptions/override")
async def override_exception(
    run_id: str, body: OverrideBody, session: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    if len(body.override_reason.strip()) < 5:
        raise HTTPException(status_code=422, detail="Supervisor override_reason must be at least 5 characters")

    excs = (
        await session.scalars(select(ExceptionRow).where(ExceptionRow.run_id == run_id, ExceptionRow.status == "OPEN"))
    ).all()
    for exc in excs:
        exc.status = "OVERRIDDEN"
        exc.override_reason = body.override_reason
        exc.resolved_by = body.supervisor
        exc.resolved_at = datetime.now(timezone.utc)

    updated = await validate_and_post_run(
        session, _ai_ops, run_id, override_reason=body.override_reason, actor=body.supervisor, bus=_event_bus
    )
    return {"run_id": updated.run_id, "status": updated.status, "sap_reference": updated.sap_reference}


class RejectBody(BaseModel):
    reason: str
    actor: str = "operator@company.local"


@app.post("/api/v1/runs/{run_id}/exceptions/reject")
async def reject_run(run_id: str, body: RejectBody, session: AsyncSession = Depends(get_db)) -> dict[str, str]:
    run = await session.get(RunRow, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    run.status = "REJECTED"
    run.completed_at = datetime.now(timezone.utc)
    excs = (await session.scalars(select(ExceptionRow).where(ExceptionRow.run_id == run_id))).all()
    for exc in excs:
        exc.status = "REJECTED"
        exc.resolution = body.reason
        exc.resolved_by = body.actor
        exc.resolved_at = datetime.now(timezone.utc)
    await append_audit_event(session, run_id, "REJECTED", body.actor, {"reason": body.reason})
    await session.commit()
    return {"run_id": run_id, "status": "REJECTED"}


@app.post("/api/v1/runs/{run_id}/replay", status_code=202)
async def replay_run(run_id: str, background_tasks: BackgroundTasks) -> dict[str, str]:
    background_tasks.add_task(_run_pipeline_bg, run_id)
    return {"run_id": run_id, "status": "REPLAY_SCHEDULED"}


# ------------------------------------------------------------------
# Standalone Supply Chain CRM Endpoints
# ------------------------------------------------------------------

@app.get("/api/v1/crm/vendors")
async def list_vendors(session: AsyncSession = Depends(get_db)) -> list[dict[str, Any]]:
    rows = (await session.scalars(select(VendorRow).order_by(VendorRow.name.asc()))).all()
    return [
        {"id": v.id, "vendor_code": v.vendor_code, "name": v.name, "gstin": v.gstin, "city": v.city}
        for v in rows
    ]


@app.get("/api/v1/crm/materials")
async def list_materials(session: AsyncSession = Depends(get_db)) -> list[dict[str, Any]]:
    rows = (await session.scalars(select(MaterialRow).order_by(MaterialRow.material_code.asc()))).all()
    return [
        {
            "material_code": m.material_code,
            "description": m.description,
            "base_uom": m.base_uom,
            "hsn_code": m.hsn_code,
            "stock_on_hand": float(m.stock_on_hand),
        }
        for m in rows
    ]


@app.get("/api/v1/crm/purchase-orders")
async def list_purchase_orders(q: str | None = Query(default=None), session: AsyncSession = Depends(get_db)) -> list[dict[str, Any]]:
    stmt = select(PurchaseOrderRow).order_by(PurchaseOrderRow.created_at.desc())
    if q:
        stmt = stmt.where(PurchaseOrderRow.po_number.contains(q))
    pos = (await session.scalars(stmt)).all()
    out: list[dict[str, Any]] = []
    for po in pos:
        vendor = await session.get(VendorRow, po.vendor_id)
        items = (await session.scalars(select(POItemRow).where(POItemRow.po_number == po.po_number))).all()
        out.append(
            {
                "po_number": po.po_number,
                "vendor_name": vendor.name if vendor else "",
                "vendor_gstin": vendor.gstin if vendor else None,
                "plant_code": po.plant_code,
                "status": po.status,
                "items": [
                    {
                        "item_no": it.item_no,
                        "material_code": it.material_code,
                        "ordered_qty": float(it.ordered_qty),
                        "received_qty": float(it.received_qty),
                        "uom": it.uom,
                    }
                    for it in items
                ],
            }
        )
    return out


class CreatePOItem(BaseModel):
    material_code: str
    ordered_qty: Decimal
    uom: str = "EA"


class CreatePOBody(BaseModel):
    po_number: str
    vendor_id: str
    plant_code: str = "1000"
    items: list[CreatePOItem]


@app.post("/api/v1/crm/purchase-orders", status_code=201)
async def create_purchase_order(body: CreatePOBody, session: AsyncSession = Depends(get_db)) -> dict[str, str]:
    po = PurchaseOrderRow(po_number=body.po_number, vendor_id=body.vendor_id, plant_code=body.plant_code, status="RELEASED")
    session.add(po)
    for idx, item in enumerate(body.items, start=1):
        session.add(
            POItemRow(
                po_number=body.po_number,
                item_no=idx * 10,
                material_code=item.material_code,
                ordered_qty=item.ordered_qty,
                uom=item.uom,
            )
        )
    await session.commit()
    return {"po_number": po.po_number, "status": po.status}


@app.get("/api/v1/crm/purchase-orders/{po_number}")
async def get_purchase_order_detail(po_number: str, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    po = await session.get(PurchaseOrderRow, po_number)
    if po is None:
        raise HTTPException(status_code=404, detail="PO not found")
    vendor = await session.get(VendorRow, po.vendor_id)
    items = (await session.scalars(select(POItemRow).where(POItemRow.po_number == po_number))).all()
    return {
        "po_number": po.po_number,
        "vendor_name": vendor.name if vendor else "",
        "vendor_gstin": vendor.gstin if vendor else None,
        "plant_code": po.plant_code,
        "status": po.status,
        "items": [
            {
                "item_no": it.item_no,
                "material_code": it.material_code,
                "ordered_qty": float(it.ordered_qty),
                "received_qty": float(it.received_qty),
                "open_qty": float(max(Decimal("0"), Decimal(str(it.ordered_qty)) - Decimal(str(it.received_qty)))),
                "uom": it.uom,
            }
            for it in items
        ],
    }


@app.get("/api/v1/crm/goods-receipts")
async def list_goods_receipts(session: AsyncSession = Depends(get_db)) -> list[dict[str, Any]]:
    rows = (await session.scalars(select(GoodsReceiptRow).order_by(GoodsReceiptRow.posted_at.desc()))).all()
    return [
        {
            "gr_number": gr.gr_number,
            "run_id": gr.run_id,
            "po_number": gr.po_number,
            "plant_code": gr.plant_code,
            "challan_number": gr.challan_number,
            "vehicle_number": gr.vehicle_number,
            "posted_by": gr.posted_by,
            "posted_at": gr.posted_at.isoformat(),
        }
        for gr in rows
    ]


# ------------------------------------------------------------------
# Live Fleet Map, Telemetry & GPS Simulator
# ------------------------------------------------------------------

async def _query_shipments(session: AsyncSession, plant: str | None = None) -> list[dict[str, Any]]:
    stmt = select(ShipmentRow).order_by(ShipmentRow.created_at.desc())
    if plant:
        stmt = stmt.where(ShipmentRow.plant_code == plant)
    rows = (await session.scalars(stmt)).all()
    out: list[dict[str, Any]] = []
    for sh in rows:
        vendor = await session.get(VendorRow, sh.vendor_id) if sh.vendor_id else None
        out.append(
            {
                "shipment_id": sh.shipment_id,
                "po_number": sh.po_number,
                "vendor_name": vendor.name if vendor else None,
                "plant_code": sh.plant_code,
                "vehicle_number": sh.vehicle_number,
                "status": sh.status,
                "origin_lat": sh.origin_lat,
                "origin_lng": sh.origin_lng,
                "current_lat": sh.current_lat,
                "current_lng": sh.current_lng,
                "eta_minutes": sh.eta_minutes,
                "distance_km": sh.distance_km,
                "route_geojson": sh.route_geojson,
            }
        )
    return out


@app.get("/api/v1/fleet/shipments")
async def list_shipments(plant: str | None = Query(default=None), session: AsyncSession = Depends(get_db)) -> list[dict[str, Any]]:
    return await _query_shipments(session, plant=plant)


@app.post("/api/v1/fleet/telemetry/gps", status_code=202)
async def ingest_gps(ping: TelemetryPing, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    svc = DbFleetTelemetryService(session)
    state, arrived = await svc.ingest_ping(ping)
    await session.commit()
    if state is None:
        raise HTTPException(status_code=404, detail="Matching shipment not found")
    await _event_bus.publish(
        EventEnvelope(
            event_type=Topic.TRUCK_ARRIVING if arrived else Topic.TELEMETRY_UPDATED,
            correlation_id=state.shipment_id,
            producer="fleet-map",
            payload=TelemetryUpdatedEvent(
                shipment_id=state.shipment_id,
                vehicle_number=state.vehicle_number,
                lat=state.current_lat or ping.lat,
                lng=state.current_lng or ping.lng,
                eta_minutes=state.eta_minutes,
                arriving_at_gate=arrived,
            ),
        )
    )
    return state.model_dump(mode="json")


@app.post("/api/v1/fleet/simulator/tick")
async def simulator_tick(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    svc = DbFleetTelemetryService(session)
    updates = await svc.simulate_step(step_fraction=0.25)
    await session.commit()
    for state, arrived in updates:
        await _event_bus.publish(
            EventEnvelope(
                event_type=Topic.TRUCK_ARRIVING if arrived else Topic.TELEMETRY_UPDATED,
                correlation_id=state.shipment_id,
                producer="fleet-simulator",
                payload=TelemetryUpdatedEvent(
                    shipment_id=state.shipment_id,
                    vehicle_number=state.vehicle_number,
                    lat=state.current_lat or 0.0,
                    lng=state.current_lng or 0.0,
                    eta_minutes=state.eta_minutes,
                    arriving_at_gate=arrived,
                ),
            )
        )
    return {"updated": [s.model_dump(mode="json") for s, _ in updates]}


# ------------------------------------------------------------------
# AI Ops Assistant, Notifications, KPIs, Audit & Feedback Export
# ------------------------------------------------------------------

class AskOpsBody(BaseModel):
    question: str


@app.post("/api/v1/ai/ask")
async def ask_ai_ops(body: AskOpsBody, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    runs = await _query_runs(session, limit=50)
    shipments = await _query_shipments(session)
    return await _ai_ops.answer_ops_question(body.question, runs, shipments)


@app.get("/api/v1/notifications")
async def list_notifications(session: AsyncSession = Depends(get_db)) -> list[dict[str, Any]]:
    rows = (await session.scalars(select(NotificationRow).order_by(NotificationRow.created_at.desc()).limit(30))).all()
    return [
        {
            "id": n.id,
            "event_type": n.event_type,
            "title": n.title,
            "body": n.body,
            "deep_link": n.deep_link,
            "is_read": n.is_read,
            "created_at": n.created_at.isoformat(),
        }
        for n in rows
    ]


@app.post("/api/v1/notifications/{notif_id}/read")
async def mark_notification_read(notif_id: str, session: AsyncSession = Depends(get_db)) -> dict[str, bool]:
    row = await session.get(NotificationRow, notif_id)
    if row:
        row.is_read = True
        await session.commit()
    return {"ok": True}


@app.get("/api/v1/kpis")
async def get_kpis(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    runs = (await session.scalars(select(RunRow).where(RunRow.status != "DUPLICATE_LINKED"))).all()
    excs = (await session.scalars(select(ExceptionRow).where(ExceptionRow.status == "OPEN"))).all()
    shipments = (await session.scalars(select(ShipmentRow).where(ShipmentRow.status.in_(["IN_TRANSIT", "ARRIVING_AT_GATE"])))).all()

    terminal = [r for r in runs if r.status in ("POSTED", "POSTED_FOLLOWUP_PENDING", "REJECTED", "FAILED", "DRY_RUN_PASSED")]
    auto_posted = [r for r in runs if r.status == "POSTED"]
    dwells = [
        (r.completed_at - r.started_at).total_seconds() / 60.0
        for r in auto_posted
        if r.completed_at and r.started_at
    ]
    return {
        "total_runs": len(runs),
        "auto_post_rate": round(len(auto_posted) / len(terminal), 3) if terminal else 0.0,
        "avg_dwell_minutes": round(sum(dwells) / len(dwells), 2) if dwells else 0.0,
        "open_exceptions": len(excs),
        "active_trucks": len(shipments),
    }


@app.get("/api/v1/audit/{run_id}")
async def get_audit_timeline(run_id: str, session: AsyncSession = Depends(get_db)) -> list[dict[str, Any]]:
    rows = (
        await session.scalars(
            select(AuditEventRow).where(AuditEventRow.run_id == run_id).order_by(AuditEventRow.seq_id.asc())
        )
    ).all()
    return [
        {
            "seq_id": r.seq_id,
            "event_type": r.event_type,
            "actor": r.actor,
            "payload": r.payload_json,
            "event_hash": r.event_hash,
            "prev_event_hash": r.prev_event_hash,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@app.get("/api/v1/audit/{run_id}/verify")
async def verify_audit(run_id: str, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    valid, count = await verify_run_audit_chain(session, run_id)
    return {"run_id": run_id, "valid": valid, "event_count": count}


@app.post("/api/v1/feedback/export")
async def export_golden_feedback(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    rows = (
        await session.scalars(select(ExtractionRow).where(ExtractionRow.corrected_payload_json.is_not(None)))
    ).all()
    export_dir = Path("./data/exports")
    export_dir.mkdir(parents=True, exist_ok=True)
    batch_id = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    out_file = export_dir / f"golden_feedback_{batch_id}.jsonl"
    lines = [
        json.dumps(
            {
                "extraction_id": r.id,
                "document_id": r.document_id,
                "predicted": r.payload_json,
                "corrected": r.corrected_payload_json,
                "corrected_by": r.corrected_by,
            }
        )
        for r in rows
    ]
    out_file.write_text("\n".join(lines), encoding="utf-8")
    return {"batch_id": batch_id, "count": len(lines), "path": str(out_file)}
