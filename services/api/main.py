"""DockFlow OSS FastAPI Gateway: Multi-Org Auth, 3-Party Isolation, CRM, AI Ops & Fleet Map."""

from __future__ import annotations

import hashlib
import json
import os
import re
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
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from dockflow_contracts.events import BillReceivedEvent, EventEnvelope, TelemetryUpdatedEvent, Topic
from dockflow_contracts.models import Principal, TelemetryPing
from doclens_ocr.client import DocLensClient
from doclens_ocr.llm_providers import build_llm_provider_from_env
from services.ai_ops.synthesizer import AIOpsSynthesizer
from services.alerts.notifier import verify_whatsapp_signature
from services.audit.hash_chain import append_audit_event, verify_run_audit_chain
from services.auth.policy import (
    assert_can_access_run,
    can_access_po,
    can_access_shipment,
    is_platform_admin,
    require_org_types,
    require_roles,
    run_participant_org_ids,
)
from services.auth.security import (
    create_access_token,
    decode_access_token,
    get_current_principal,
    hash_password,
    verify_password,
)
from services.db.models import (
    AIBriefRow,
    AuditEventRow,
    DocumentRow,
    ExceptionRow,
    ExtractionRow,
    GoodsReceiptRow,
    MaterialRow,
    NotificationRow,
    OrganizationRow,
    OrgMembershipRow,
    PlantRow,
    POItemRow,
    PurchaseOrderRow,
    RunGroupRow,
    RunRow,
    ShipmentRow,
    UserRow,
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
    title="DockFlow OSS — Multi-Org Supply Chain CRM, Document AI & Live Fleet API",
    version="0.3.0",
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


def _run_org_filter(principal: Principal):
    return or_(
        RunRow.buyer_org_id == principal.org_id,
        RunRow.seller_org_id == principal.org_id,
        RunRow.transporter_org_id == principal.org_id,
        RunRow.created_by_org_id == principal.org_id,
    )


def _shipment_org_filter(principal: Principal):
    return or_(
        ShipmentRow.buyer_org_id == principal.org_id,
        ShipmentRow.seller_org_id == principal.org_id,
        ShipmentRow.transporter_org_id == principal.org_id,
    )


def _po_org_filter(principal: Principal):
    return or_(
        PurchaseOrderRow.buyer_org_id == principal.org_id,
        PurchaseOrderRow.seller_org_id == principal.org_id,
    )


# ------------------------------------------------------------------
# Health, Auth & Organization Management
# ------------------------------------------------------------------

@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "dockflow-api"}


class LoginBody(BaseModel):
    email: str
    password: str
    org_id: str | None = None


class RegisterBody(BaseModel):
    email: str
    password: str
    full_name: str
    org_name: str
    org_type: str  # BUYER | SELLER | TRANSPORTER
    gstin: str | None = None


@app.get("/api/v1/auth/demo-accounts")
async def list_demo_accounts() -> list[dict[str, str]]:
    if os.getenv("APP_ENV", "local") == "production":
        return []
    return [
        {"email": "buyer@apex.local", "org_name": "Apex Manufacturing", "org_type": "BUYER", "role": "SUPERVISOR"},
        {"email": "seller@bharatsteel.local", "org_name": "Bharat Steel Works", "org_type": "SELLER", "role": "OPERATOR"},
        {"email": "driver@sahyadri.local", "org_name": "Sahyadri Cargo Fleet", "org_type": "TRANSPORTER", "role": "DRIVER"},
        {"email": "buyer@kaverimotors.local", "org_name": "Kaveri Motors (Org #2)", "org_type": "BUYER", "role": "SUPERVISOR"},
    ]


@app.post("/api/v1/auth/register", status_code=201)
async def register_user_and_org(body: RegisterBody, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    org_type = body.org_type.upper()
    if org_type not in ("BUYER", "SELLER", "TRANSPORTER"):
        raise HTTPException(status_code=422, detail="org_type must be BUYER, SELLER, or TRANSPORTER")
    if await session.scalar(select(UserRow).where(UserRow.email == body.email.lower().strip())):
        raise HTTPException(status_code=409, detail="Email already registered")

    slug_base = re.sub(r"[^a-z0-9]+", "-", body.org_name.lower()).strip("-") or "org"
    org = OrganizationRow(
        slug=f"{slug_base}-{str(uuid4())[:6]}",
        name=body.org_name.strip(),
        org_type=org_type,
        gstin=body.gstin.upper().strip() if body.gstin else None,
    )
    user = UserRow(
        email=body.email.lower().strip(),
        full_name=body.full_name.strip(),
        password_hash=hash_password(body.password),
    )
    session.add_all([org, user])
    await session.flush()

    default_role = "SUPERVISOR" if org_type == "BUYER" else ("DRIVER" if org_type == "TRANSPORTER" else "OPERATOR")
    session.add(OrgMembershipRow(user_id=user.id, org_id=org.id, role=default_role))
    await session.commit()

    principal = Principal(
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        org_id=org.id,
        org_name=org.name,
        org_type=org.org_type,  # type: ignore[arg-type]
        role=default_role,  # type: ignore[arg-type]
    )
    return {"access_token": create_access_token(principal), "token_type": "bearer", "principal": principal.model_dump()}


@app.post("/api/v1/auth/login")
async def login(body: LoginBody, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    user = await session.scalar(select(UserRow).where(UserRow.email == body.email.lower().strip()))
    if user is None or not user.is_active or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    memberships = (await session.scalars(select(OrgMembershipRow).where(OrgMembershipRow.user_id == user.id))).all()
    if not memberships:
        raise HTTPException(status_code=403, detail="User has no organization memberships")

    chosen = next((m for m in memberships if body.org_id and m.org_id == body.org_id), memberships[0])
    org = await session.get(OrganizationRow, chosen.org_id)
    if org is None:
        raise HTTPException(status_code=403, detail="Organization not found")

    principal = Principal(
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        org_id=org.id,
        org_name=org.name,
        org_type=org.org_type,  # type: ignore[arg-type]
        role=chosen.role,  # type: ignore[arg-type]
    )
    return {"access_token": create_access_token(principal), "token_type": "bearer", "principal": principal.model_dump()}


@app.get("/api/v1/auth/me")
async def auth_me(principal: Principal = Depends(get_current_principal)) -> dict[str, Any]:
    return principal.model_dump()


# ------------------------------------------------------------------
# Real-Time Org-Scoped Streams
# ------------------------------------------------------------------

@app.websocket("/ws/events")
async def ws_events(websocket: WebSocket, token: str | None = Query(default=None)) -> None:
    if not token:
        await websocket.close(code=4401)
        return
    try:
        principal = decode_access_token(token)
    except HTTPException:
        await websocket.close(code=4401)
        return

    await _ws_hub.connect_ws(websocket, principal.org_id)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        _ws_hub.disconnect_ws(websocket)


@app.get("/api/v1/events/stream")
async def sse_events(principal: Principal = Depends(get_current_principal)) -> StreamingResponse:
    return StreamingResponse(_ws_hub.subscribe_sse(principal.org_id), media_type="text/event-stream")


# ------------------------------------------------------------------
# Intake & Deduplication (Org-Scoped)
# ------------------------------------------------------------------

@app.post("/api/v1/intake/upload", status_code=202)
async def upload_documents(
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    plant: str = Form("1000"),
    dry_run: bool = Form(False),
    po_hint: str | None = Form(None),
    source_channel: str = Form("PORTAL"),
    sync_process: bool = Form(False),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    group = RunGroupRow(source_channel=source_channel, sender=principal.email, plant=plant)
    session.add(group)
    await session.flush()

    buyer_org_id = principal.org_id if principal.org_type == "BUYER" else None
    seller_org_id = principal.org_id if principal.org_type == "SELLER" else None
    transporter_org_id = principal.org_id if principal.org_type == "TRANSPORTER" else None

    if po_hint and (po := await session.get(PurchaseOrderRow, po_hint)):
        buyer_org_id = buyer_org_id or po.buyer_org_id
        seller_org_id = seller_org_id or po.seller_org_id
        plant = po.plant_code
    elif not buyer_org_id and (pl := await session.get(PlantRow, plant)):
        buyer_org_id = pl.org_id

    created_runs: list[dict[str, Any]] = []
    for file in files:
        content = await file.read()
        sha256 = hashlib.sha256(content).hexdigest()
        filename = file.filename or "document.pdf"
        ext = Path(filename).suffix or ".pdf"

        # Deduplicate scoped to buyer/creator organization so tenants never collide
        existing_doc = await session.scalar(
            select(DocumentRow)
            .join(RunRow, DocumentRow.run_id == RunRow.run_id)
            .where(
                DocumentRow.sha256 == sha256,
                RunRow.status.notin_(["REJECTED", "FAILED"]),
                or_(RunRow.buyer_org_id == buyer_org_id, RunRow.created_by_org_id == principal.org_id),
            )
            .limit(1)
        )

        if existing_doc is not None:
            dup_run = RunRow(
                group_id=group.group_id,
                parent_run_id=existing_doc.run_id,
                buyer_org_id=buyer_org_id,
                seller_org_id=seller_org_id,
                transporter_org_id=transporter_org_id,
                created_by_org_id=principal.org_id,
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
                principal.email,
                {"parent_run_id": existing_doc.run_id, "org_id": principal.org_id},
                input_sha256=sha256,
            )
            created_runs.append({"run_id": dup_run.run_id, "status": dup_run.status, "sha256": sha256})
            continue

        blob_uri = await _blob_store.put_immutable(sha256, ext, content)
        run = RunRow(
            group_id=group.group_id,
            buyer_org_id=buyer_org_id,
            seller_org_id=seller_org_id,
            transporter_org_id=transporter_org_id,
            created_by_org_id=principal.org_id,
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
            sender=principal.email,
            original_filename=filename,
            mime_type=file.content_type or "application/pdf",
            blob_uri=blob_uri,
            sha256=sha256,
            metadata_json={"po_hint": po_hint} if po_hint else {},
        )
        session.add(doc)
        target_orgs = list(dict.fromkeys(run_participant_org_ids(run)))
        for oid in target_orgs:
            session.add(
                NotificationRow(
                    org_id=oid,
                    plant_code=plant,
                    event_type="BILL_ARRIVED",
                    title=f"New Bill Arrived ({principal.org_name})",
                    body=f"{filename} uploaded by {principal.full_name}",
                    deep_link=f"/runs/{run.run_id}/review",
                )
            )
        await append_audit_event(
            session,
            run.run_id,
            "RECEIVED",
            principal.email,
            {"filename": filename, "channel": source_channel, "org_id": principal.org_id},
            input_sha256=sha256,
        )
        await session.commit()

        await _event_bus.publish(
            EventEnvelope(
                event_type=Topic.BILL_RECEIVED,
                correlation_id=UUID(group.group_id),
                run_id=UUID(run.run_id),
                plant_code=plant,
                target_org_ids=target_orgs,
                producer="intake-gateway",
                payload=BillReceivedEvent(
                    document_id=UUID(doc.id),
                    source_channel=source_channel,
                    sender=principal.email,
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
        plant_code = str(payload.get("plant", "1000"))
        plant = await session.get(PlantRow, plant_code)
        group = RunGroupRow(source_channel="WHATSAPP", sender=str(payload.get("from", "whatsapp-sender")), plant=plant_code)
        session.add(group)
        await session.flush()
        blob_uri = await _blob_store.put_immutable(sha256, ".txt", content)
        run = RunRow(
            group_id=group.group_id,
            buyer_org_id=plant.org_id if plant else None,
            plant=plant_code,
            status="RECEIVED",
            idempotency_key=str(uuid4()),
        )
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
# Runs, Document Viewer, Review & Exceptions (Org-Scoped)
# ------------------------------------------------------------------

async def _query_runs(
    session: AsyncSession,
    principal: Principal,
    status: str | None = None,
    plant: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    q = select(RunRow).order_by(RunRow.started_at.desc())
    if not is_platform_admin(principal):
        q = q.where(_run_org_filter(principal))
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
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items = await _query_runs(session, principal, status=status, plant=plant, limit=limit, offset=offset)
    return {"items": items, "total": len(items)}


@app.get("/api/v1/runs/{run_id}")
async def get_run_detail(
    run_id: str,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    run = await session.get(RunRow, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    assert_can_access_run(principal, run)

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
async def download_run_document(
    run_id: str,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> Response:
    run = await session.get(RunRow, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    assert_can_access_run(principal, run)
    doc = await session.scalar(select(DocumentRow).where(DocumentRow.run_id == run_id).limit(1))
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    data = await _blob_store.get_bytes(doc.blob_uri)
    return Response(content=data, media_type=doc.mime_type)


@app.get("/api/v1/runs/{run_id}/preview")
async def preview_run_document(
    run_id: str,
    page: int = Query(default=1, ge=1),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> Response:
    from doclens_ocr.preprocess import extract_pages

    run = await session.get(RunRow, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    assert_can_access_run(principal, run)

    doc = await session.scalar(select(DocumentRow).where(DocumentRow.run_id == run_id).limit(1))
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    data = await _blob_store.get_bytes(doc.blob_uri)
    pages = extract_pages(data, doc.mime_type, render_dpi=140)
    idx = min(page - 1, len(pages) - 1)
    if pages[idx].png_bytes:
        return Response(content=pages[idx].png_bytes, media_type="image/png")
    escaped = (pages[idx].raw_text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    lines_svg = "".join(
        f'<text x="24" y="{44 + i * 22}" font-family="monospace" font-size="13" fill="#1d1d1f">{ln[:80]}</text>'
        for i, ln in enumerate(escaped.splitlines()[:28])
    )
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="680" height="720" style="background:#ffffff">{lines_svg}</svg>'
    return Response(content=svg.encode("utf-8"), media_type="image/svg+xml")


class ReviewSubmitBody(BaseModel):
    corrected_payload: dict[str, Any]
    comment: str | None = None


@app.post("/api/v1/runs/{run_id}/review/submit")
async def submit_review_correction(
    run_id: str,
    body: ReviewSubmitBody,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    require_org_types(principal, "BUYER", "SELLER")
    run = await session.get(RunRow, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    assert_can_access_run(principal, run)

    doc = await session.scalar(select(DocumentRow).where(DocumentRow.run_id == run_id).limit(1))
    if doc is None:
        raise HTTPException(status_code=404, detail="Run document not found")
    ext = await session.scalar(
        select(ExtractionRow).where(ExtractionRow.document_id == doc.id).order_by(ExtractionRow.created_at.desc()).limit(1)
    )
    if ext is None:
        raise HTTPException(status_code=404, detail="Extraction not found")

    ext.corrected_payload_json = body.corrected_payload
    ext.corrected_by = principal.email
    ext.corrected_at = datetime.now(timezone.utc)

    open_excs = (
        await session.scalars(select(ExceptionRow).where(ExceptionRow.run_id == run_id, ExceptionRow.status == "OPEN"))
    ).all()
    for exc in open_excs:
        exc.status = "RESOLVED"
        exc.resolved_by = principal.email
        exc.resolved_at = datetime.now(timezone.utc)
        exc.resolution = body.comment or "Corrected in Review UI"

    await append_audit_event(
        session, run_id, "HUMAN_CORRECTED", principal.email, {"comment": body.comment, "keys": list(body.corrected_payload)}
    )
    updated_run = await validate_and_post_run(session, _ai_ops, run_id, actor=principal.email, bus=_event_bus)
    return {"run_id": updated_run.run_id, "status": updated_run.status, "sap_reference": updated_run.sap_reference}


class OverrideBody(BaseModel):
    override_reason: str


@app.post("/api/v1/runs/{run_id}/exceptions/override")
async def override_exception(
    run_id: str,
    body: OverrideBody,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    require_org_types(principal, "BUYER")
    require_roles(principal, "SUPERVISOR", "ADMIN")

    run = await session.get(RunRow, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    assert_can_access_run(principal, run)

    if len(body.override_reason.strip()) < 5:
        raise HTTPException(status_code=422, detail="Supervisor override_reason must be at least 5 characters")

    excs = (
        await session.scalars(select(ExceptionRow).where(ExceptionRow.run_id == run_id, ExceptionRow.status == "OPEN"))
    ).all()
    for exc in excs:
        exc.status = "OVERRIDDEN"
        exc.override_reason = body.override_reason
        exc.resolved_by = principal.email
        exc.resolved_at = datetime.now(timezone.utc)

    updated = await validate_and_post_run(
        session, _ai_ops, run_id, override_reason=body.override_reason, actor=principal.email, bus=_event_bus
    )
    return {"run_id": updated.run_id, "status": updated.status, "sap_reference": updated.sap_reference}


class RejectBody(BaseModel):
    reason: str


@app.post("/api/v1/runs/{run_id}/exceptions/reject")
async def reject_run(
    run_id: str,
    body: RejectBody,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    require_org_types(principal, "BUYER")
    run = await session.get(RunRow, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    assert_can_access_run(principal, run)

    run.status = "REJECTED"
    run.completed_at = datetime.now(timezone.utc)
    excs = (await session.scalars(select(ExceptionRow).where(ExceptionRow.run_id == run_id))).all()
    for exc in excs:
        exc.status = "REJECTED"
        exc.resolution = body.reason
        exc.resolved_by = principal.email
        exc.resolved_at = datetime.now(timezone.utc)
    await append_audit_event(session, run_id, "REJECTED", principal.email, {"reason": body.reason})
    await session.commit()
    return {"run_id": run_id, "status": "REJECTED"}


@app.post("/api/v1/runs/{run_id}/replay", status_code=202)
async def replay_run(
    run_id: str,
    background_tasks: BackgroundTasks,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    run = await session.get(RunRow, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    assert_can_access_run(principal, run)
    background_tasks.add_task(_run_pipeline_bg, run_id)
    return {"run_id": run_id, "status": "REPLAY_SCHEDULED"}


# ------------------------------------------------------------------
# Standalone Supply Chain CRM Endpoints (Buyer + Seller only; Hidden from Transporters)
# ------------------------------------------------------------------

@app.get("/api/v1/crm/vendors")
async def list_vendors(
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    require_org_types(principal, "BUYER", "SELLER")
    stmt = select(VendorRow).order_by(VendorRow.name.asc())
    if principal.org_type == "SELLER":
        stmt = stmt.where(VendorRow.seller_org_id == principal.org_id)
    rows = (await session.scalars(stmt)).all()
    return [{"id": v.id, "vendor_code": v.vendor_code, "name": v.name, "gstin": v.gstin, "city": v.city} for v in rows]


@app.get("/api/v1/crm/materials")
async def list_materials(
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    require_org_types(principal, "BUYER", "SELLER")
    rows = (await session.scalars(select(MaterialRow).order_by(MaterialRow.material_code.asc()))).all()
    return [
        {
            "material_code": m.material_code,
            "description": m.description,
            "base_uom": m.base_uom,
            "hsn_code": m.hsn_code,
            "stock_on_hand": float(m.stock_on_hand) if principal.org_type == "BUYER" else None,
        }
        for m in rows
    ]


@app.get("/api/v1/crm/purchase-orders")
async def list_purchase_orders(
    q: str | None = Query(default=None),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    require_org_types(principal, "BUYER", "SELLER")
    stmt = select(PurchaseOrderRow).order_by(PurchaseOrderRow.created_at.desc())
    if not is_platform_admin(principal):
        stmt = stmt.where(_po_org_filter(principal))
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
async def create_purchase_order(
    body: CreatePOBody,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    require_org_types(principal, "BUYER")
    vendor = await session.get(VendorRow, body.vendor_id)
    po = PurchaseOrderRow(
        po_number=body.po_number,
        buyer_org_id=principal.org_id,
        seller_org_id=vendor.seller_org_id if vendor else None,
        vendor_id=body.vendor_id,
        plant_code=body.plant_code,
        status="RELEASED",
    )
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
async def get_purchase_order_detail(
    po_number: str,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    require_org_types(principal, "BUYER", "SELLER")
    po = await session.get(PurchaseOrderRow, po_number)
    if po is None:
        raise HTTPException(status_code=404, detail="PO not found")
    if not can_access_po(principal, po):
        raise HTTPException(status_code=403, detail="Organization does not have access to this PO")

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
async def list_goods_receipts(
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    require_org_types(principal, "BUYER", "SELLER")
    stmt = select(GoodsReceiptRow).order_by(GoodsReceiptRow.posted_at.desc())
    if not is_platform_admin(principal):
        stmt = stmt.where(
            or_(GoodsReceiptRow.buyer_org_id == principal.org_id, GoodsReceiptRow.seller_org_id == principal.org_id)
        )
    rows = (await session.scalars(stmt)).all()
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
# Live Fleet Map, Telemetry & GPS Simulator (3-Party Scoped)
# ------------------------------------------------------------------

async def _query_shipments(
    session: AsyncSession, principal: Principal, plant: str | None = None
) -> list[dict[str, Any]]:
    stmt = select(ShipmentRow).order_by(ShipmentRow.created_at.desc())
    if not is_platform_admin(principal):
        stmt = stmt.where(_shipment_org_filter(principal))
    if plant:
        stmt = stmt.where(ShipmentRow.plant_code == plant)
    rows = (await session.scalars(stmt)).all()
    out: list[dict[str, Any]] = []
    for sh in rows:
        vendor = await session.get(VendorRow, sh.vendor_id) if sh.vendor_id else None
        out.append(
            {
                "shipment_id": sh.shipment_id,
                "po_number": None if principal.org_type == "TRANSPORTER" else sh.po_number,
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
async def list_shipments(
    plant: str | None = Query(default=None),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    return await _query_shipments(session, principal, plant=plant)


@app.post("/api/v1/fleet/telemetry/gps", status_code=202)
async def ingest_gps(
    ping: TelemetryPing,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    require_org_types(principal, "BUYER", "TRANSPORTER")
    q = (
        select(ShipmentRow).where(ShipmentRow.shipment_id == str(ping.shipment_id))
        if ping.shipment_id
        else select(ShipmentRow).where(ShipmentRow.vehicle_number == ping.vehicle_number.upper()).limit(1)
    )
    sh = await session.scalar(q)
    if sh is None:
        raise HTTPException(status_code=404, detail="Matching shipment not found")
    if not can_access_shipment(principal, sh):
        raise HTTPException(status_code=403, detail="Organization cannot update telemetry for this shipment")

    svc = DbFleetTelemetryService(session)
    state, arrived = await svc.ingest_ping(ping)
    await session.commit()
    if state is None:
        raise HTTPException(status_code=404, detail="Matching shipment not found")

    target_orgs = [o for o in (sh.buyer_org_id, sh.seller_org_id, sh.transporter_org_id) if o]
    await _event_bus.publish(
        EventEnvelope(
            event_type=Topic.TRUCK_ARRIVING if arrived else Topic.TELEMETRY_UPDATED,
            correlation_id=state.shipment_id,
            target_org_ids=target_orgs,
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
async def simulator_tick(
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    svc = DbFleetTelemetryService(session)
    updates = await svc.simulate_step(step_fraction=0.25, org_id=None if is_platform_admin(principal) else principal.org_id)
    await session.commit()
    for state, arrived, target_orgs in updates:
        await _event_bus.publish(
            EventEnvelope(
                event_type=Topic.TRUCK_ARRIVING if arrived else Topic.TELEMETRY_UPDATED,
                correlation_id=state.shipment_id,
                target_org_ids=target_orgs,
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
    return {"updated": [s.model_dump(mode="json") for s, _, _ in updates]}


# ------------------------------------------------------------------
# AI Ops Assistant, Notifications, KPIs, Audit & Feedback Export
# ------------------------------------------------------------------

class AskOpsBody(BaseModel):
    question: str


@app.post("/api/v1/ai/ask")
async def ask_ai_ops(
    body: AskOpsBody,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    runs = await _query_runs(session, principal, limit=50)
    shipments = await _query_shipments(session, principal)
    return await _ai_ops.answer_ops_question(body.question, runs, shipments)


@app.get("/api/v1/notifications")
async def list_notifications(
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = select(NotificationRow).order_by(NotificationRow.created_at.desc()).limit(30)
    if not is_platform_admin(principal):
        stmt = stmt.where(NotificationRow.org_id == principal.org_id)
    rows = (await session.scalars(stmt)).all()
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
async def mark_notification_read(
    notif_id: str,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    row = await session.get(NotificationRow, notif_id)
    if row and (is_platform_admin(principal) or row.org_id == principal.org_id):
        row.is_read = True
        await session.commit()
    return {"ok": True}


@app.get("/api/v1/kpis")
async def get_kpis(
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    run_q = select(RunRow).where(RunRow.status != "DUPLICATE_LINKED")
    sh_q = select(ShipmentRow).where(ShipmentRow.status.in_(["IN_TRANSIT", "ARRIVING_AT_GATE"]))
    if not is_platform_admin(principal):
        run_q = run_q.where(_run_org_filter(principal))
        sh_q = sh_q.where(_shipment_org_filter(principal))

    runs = (await session.scalars(run_q)).all()
    run_ids = [r.run_id for r in runs]
    excs = (
        (await session.scalars(select(ExceptionRow).where(ExceptionRow.status == "OPEN", ExceptionRow.run_id.in_(run_ids)))).all()
        if run_ids
        else []
    )
    shipments = (await session.scalars(sh_q)).all()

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
async def get_audit_timeline(
    run_id: str,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    run = await session.get(RunRow, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    assert_can_access_run(principal, run)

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
async def verify_audit(
    run_id: str,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    run = await session.get(RunRow, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    assert_can_access_run(principal, run)
    valid, count = await verify_run_audit_chain(session, run_id)
    return {"run_id": run_id, "valid": valid, "event_count": count}


@app.post("/api/v1/feedback/export")
async def export_golden_feedback(
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    require_org_types(principal, "BUYER")
    require_roles(principal, "SUPERVISOR", "ADMIN")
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
