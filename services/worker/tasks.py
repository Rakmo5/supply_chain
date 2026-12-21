"""End-to-end DB-backed Document Processing Pipeline with 3-Party Org Scoping."""

from __future__ import annotations

import base64
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from dockflow_contracts.events import (
    AIBriefReadyEvent,
    EventEnvelope,
    ExtractionCompletedEvent,
    GoodsReceiptPostedEvent,
    Topic,
    ValidationCompletedEvent,
)
from dockflow_contracts.models import (
    ExtractionRequest,
    GRItemPayload,
    GRPayload,
    ShipmentMapState,
    ValidationIssue,
)
from dockflow_contracts.protocols import EventBus, GSPProvider
from doclens_ocr.client import DocLensClient
from services.ai_ops.synthesizer import AIOpsSynthesizer
from services.audit.hash_chain import append_audit_event
from services.auth.policy import run_participant_org_ids
from services.compliance.gsp_and_rules import ComplianceEngine, HttpGspProvider, MockGspProvider
from services.crm_ledger.adapter import DbCrmLedgerConnector
from services.db.models import (
    AIBriefRow,
    ConfigRuleRow,
    DocumentRow,
    ExceptionRow,
    ExtractionRow,
    NotificationRow,
    PlantRow,
    PurchaseOrderRow,
    RunRow,
    ShipmentRow,
    ValidationRow,
)
from services.storage.blob_store import BlobStore

try:
    import dramatiq  # type: ignore
except Exception:  # pragma: no cover
    dramatiq = None  # type: ignore


def build_gsp_provider() -> GSPProvider:
    mode = os.getenv("GSP_PROVIDER", "mock_gsp").lower()
    if mode == "http":
        return HttpGspProvider()
    return MockGspProvider()


async def _load_critical_thresholds(session: AsyncSession, plant: str) -> dict[str, float]:
    defaults = {
        "po_number": 0.90,
        "quantity": 0.90,
        "material_code": 0.85,
        "vehicle_number": 0.88,
        "ewb_number": 0.92,
    }
    row = await session.scalar(
        select(ConfigRuleRow)
        .where(ConfigRuleRow.key == "confidence.critical_fields", ConfigRuleRow.plant.in_([plant, "*"]))
        .limit(1)
    )
    if row and isinstance(row.value, dict):
        return {str(k): float(v) for k, v in row.value.items()}
    return defaults


def _find_low_confidence_fields(
    doc_type: str,
    structured: dict[str, Any],
    confidences: dict[str, float],
    thresholds: dict[str, float],
) -> list[str]:
    low: list[str] = []
    if doc_type == "UNKNOWN":
        low.append("doc_type")
    if doc_type == "DELIVERY_CHALLAN":
        for field in ("po_number", "quantity", "material_code"):
            score = confidences.get(field, 0.0 if not structured.get(field) and field != "quantity" else 0.9)
            if field == "quantity" and not structured.get("line_items"):
                score = 0.0
            if score < thresholds.get(field, 0.90):
                low.append(field)
    elif doc_type == "EWAY_BILL":
        if confidences.get("ewb_number", 0.0) < thresholds.get("ewb_number", 0.92):
            low.append("ewb_number")
    return low


async def _bind_run_orgs_and_shipment(
    session: AsyncSession,
    run: RunRow,
    vehicle_number: str | None,
    po_number: str | None,
) -> ShipmentMapState | None:
    """Link run to Buyer, Seller, and Transporter organizations via PO / Plant / Shipment."""
    if po_number:
        po_row = await session.get(PurchaseOrderRow, po_number)
        if po_row is not None:
            run.buyer_org_id = run.buyer_org_id or po_row.buyer_org_id
            run.seller_org_id = run.seller_org_id or po_row.seller_org_id
            run.plant = po_row.plant_code

    if not run.buyer_org_id and run.plant:
        plant = await session.get(PlantRow, run.plant)
        if plant and plant.org_id:
            run.buyer_org_id = plant.org_id

    if not vehicle_number and not po_number:
        return None
    q = select(ShipmentRow)
    if vehicle_number:
        q = q.where(ShipmentRow.vehicle_number == vehicle_number.upper())
    elif po_number:
        q = q.where(ShipmentRow.po_number == po_number)
    sh = await session.scalar(q.limit(1))
    if sh is None:
        return None

    run.buyer_org_id = run.buyer_org_id or sh.buyer_org_id
    run.seller_org_id = run.seller_org_id or sh.seller_org_id
    run.transporter_org_id = run.transporter_org_id or sh.transporter_org_id
    if run.group_id and not sh.group_id:
        sh.group_id = run.group_id

    return ShipmentMapState(
        shipment_id=UUID(sh.shipment_id),
        vehicle_number=sh.vehicle_number or "",
        status=sh.status,  # type: ignore[arg-type]
        current_lat=sh.current_lat,
        current_lng=sh.current_lng,
        eta_minutes=sh.eta_minutes,
        distance_km=sh.distance_km,
        route_geojson=sh.route_geojson,
    )


async def _emit_brief_and_notify(
    session: AsyncSession,
    ai_ops: AIOpsSynthesizer,
    run: RunRow,
    doc_type: str,
    payload: dict[str, Any],
    issues: list[ValidationIssue],
    shipment: ShipmentMapState | None,
    needs_review: bool,
    bus: EventBus | None,
) -> AIBriefRow:
    brief_dto = await ai_ops.build_brief(doc_type, payload, issues, shipment=shipment, needs_review=needs_review)
    brief_row = AIBriefRow(
        run_id=run.run_id,
        shipment_id=str(shipment.shipment_id) if shipment else None,
        headline=brief_dto.headline,
        summary_bullets=brief_dto.summary_bullets,
        risk_level=brief_dto.risk_level,
        suggested_action=brief_dto.suggested_action,
        viz_payload_json=brief_dto.viz_payload,
        model_used=brief_dto.model_used,
    )
    session.add(brief_row)

    target_orgs = list(dict.fromkeys(run_participant_org_ids(run)))
    if brief_dto.risk_level in ("MEDIUM", "HIGH"):
        for org_id in target_orgs:
            session.add(
                NotificationRow(
                    org_id=org_id,
                    plant_code=run.plant,
                    event_type="EXCEPTION_RAISED" if brief_dto.risk_level == "HIGH" else "REVIEW_NEEDED",
                    title=brief_dto.headline,
                    body=" · ".join(brief_dto.summary_bullets[:2]),
                    deep_link=f"/runs/{run.run_id}/review",
                )
            )

    await session.flush()
    if bus:
        await bus.publish(
            EventEnvelope(
                event_type=Topic.AI_BRIEF_READY,
                correlation_id=UUID(run.group_id or run.run_id),
                run_id=UUID(run.run_id),
                plant_code=run.plant,
                target_org_ids=target_orgs,
                producer="ai-ops",
                payload=AIBriefReadyEvent(
                    headline=brief_dto.headline,
                    risk_level=brief_dto.risk_level,
                    summary_bullets=brief_dto.summary_bullets,
                ),
            )
        )
    return brief_row


async def process_run_pipeline(
    session: AsyncSession,
    blob_store: BlobStore,
    ocr_client: DocLensClient,
    ai_ops: AIOpsSynthesizer,
    run_id: str,
    bus: EventBus | None = None,
) -> RunRow:
    """Execute Extraction -> Org Binding -> Confidence Gate -> Validation -> AI Brief -> GR Posting."""
    run = await session.get(RunRow, run_id)
    if run is None:
        raise ValueError(f"Run {run_id} not found")
    doc = await session.scalar(select(DocumentRow).where(DocumentRow.run_id == run_id).limit(1))
    if doc is None:
        raise ValueError(f"Document for run {run_id} not found")

    raw_bytes = await blob_store.get_bytes(doc.blob_uri)
    ext_req = ExtractionRequest(
        pack_name="logistics",
        filename=doc.original_filename,
        mime_type=doc.mime_type,
        content_b64=base64.b64encode(raw_bytes).decode("ascii"),
    )
    ext_res = await ocr_client.extract(ext_req)

    doc.doc_type = ext_res.doc_type
    doc.classification_confidence = ext_res.classification_confidence
    run.status = "EXTRACTED"
    run.current_step = "CONFIDENCE_GATE"

    shipment = await _bind_run_orgs_and_shipment(
        session,
        run,
        ext_res.structured_data.get("vehicle_number"),
        ext_res.structured_data.get("po_number") or (doc.metadata_json or {}).get("po_hint"),
    )

    ext_row = ExtractionRow(
        document_id=doc.id,
        schema_version=f"{ext_res.doc_type.lower()}.v1",
        extractor_tier=ext_res.extractor_tier,
        payload_json=ext_res.structured_data,
        field_confidences_json=ext_res.field_confidences,
        bounding_boxes_json={k: v.model_dump() for k, v in ext_res.bounding_boxes.items()},
        qr_raw_payload=ext_res.qr_payloads or None,
    )
    session.add(ext_row)
    await append_audit_event(
        session,
        run_id=run.run_id,
        event_type="EXTRACTED",
        actor="system:doclens-ocr",
        input_sha256=doc.sha256,
        payload={"doc_type": ext_res.doc_type, "tier": ext_res.extractor_tier},
    )

    thresholds = await _load_critical_thresholds(session, run.plant or "1000")
    low_fields = _find_low_confidence_fields(
        ext_res.doc_type, ext_res.structured_data, ext_res.field_confidences, thresholds
    )
    target_orgs = list(dict.fromkeys(run_participant_org_ids(run)))

    if bus:
        await bus.publish(
            EventEnvelope(
                event_type=Topic.EXTRACTION_COMPLETED,
                correlation_id=UUID(run.group_id or run.run_id),
                run_id=UUID(run.run_id),
                plant_code=run.plant,
                target_org_ids=target_orgs,
                producer="doclens-ocr",
                payload=ExtractionCompletedEvent(
                    document_id=UUID(doc.id),
                    doc_type=ext_res.doc_type,
                    extractor_tier=ext_res.extractor_tier,
                    needs_human_review=bool(low_fields),
                ),
            )
        )

    if low_fields:
        run.status = "IN_REVIEW"
        run.current_step = "HUMAN_REVIEW"
        session.add(
            ExceptionRow(
                run_id=run.run_id,
                reason_code="LOW_CONFIDENCE",
                severity="MEDIUM",
                assigned_team=f"plant_{run.plant or '1000'}_doc_reviewers",
                status="OPEN",
                sla_due_at=datetime.now(timezone.utc) + timedelta(minutes=30),
                resolution=f"Low confidence fields: {', '.join(low_fields)}",
            )
        )
        await _emit_brief_and_notify(
            session, ai_ops, run, ext_res.doc_type, ext_res.structured_data, [], shipment, True, bus
        )
        await append_audit_event(
            session,
            run_id=run.run_id,
            event_type="ROUTED_TO_REVIEW",
            actor="system:confidence-gate",
            payload={"low_fields": low_fields},
        )
        await session.commit()
        return run

    return await validate_and_post_run(session, ai_ops, run_id, bus=bus)


async def validate_and_post_run(
    session: AsyncSession,
    ai_ops: AIOpsSynthesizer,
    run_id: str,
    override_reason: str | None = None,
    actor: str = "system:compliance",
    bus: EventBus | None = None,
) -> RunRow:
    """Run Step 5 Validation + Step 7 CRM/ERP Posting (or Supervisor Override)."""
    run = await session.get(RunRow, run_id)
    if run is None:
        raise ValueError(f"Run {run_id} not found")
    doc = await session.scalar(select(DocumentRow).where(DocumentRow.run_id == run_id).limit(1))
    ext = await session.scalar(
        select(ExtractionRow).where(ExtractionRow.document_id == doc.id).order_by(ExtractionRow.created_at.desc()).limit(1)
    )
    if doc is None or ext is None:
        raise ValueError("Document or extraction missing")

    payload = ext.corrected_payload_json or ext.payload_json
    run.status = "VALIDATING"
    run.current_step = "VALIDATION"

    erp = DbCrmLedgerConnector(session)
    compliance = ComplianceEngine(gsp_provider=build_gsp_provider())

    po_number = str(payload.get("po_number") or "").strip()
    po = await erp.get_purchase_order(po_number) if po_number else None
    shipment = await _bind_run_orgs_and_shipment(session, run, payload.get("vehicle_number"), po_number or None)
    target_orgs = list(dict.fromkeys(run_participant_org_ids(run)))

    challan_no = payload.get("challan_number")
    existing_gr = await erp.check_existing_gr(run.run_id, challan_no)

    if override_reason:
        issues = [
            ValidationIssue(
                rule_code="SUPERVISOR_OVERRIDE",
                result="PASS",
                message=f"Supervisor override: {override_reason}",
            )
        ]
    else:
        issues = await compliance.validate_bundle(payload, po, existing_challan_gr=existing_gr)

    await session.execute(delete(ValidationRow).where(ValidationRow.run_id == run.run_id))
    for issue in issues:
        session.add(
            ValidationRow(
                run_id=run.run_id,
                rule_code=issue.rule_code,
                result=issue.result,
                details_json={"message": issue.message, **issue.details},
            )
        )

    failed = [i for i in issues if i.result == "FAIL"]
    pending = [i for i in issues if i.result == "PENDING"]

    if bus:
        await bus.publish(
            EventEnvelope(
                event_type=Topic.VALIDATION_COMPLETED,
                correlation_id=UUID(run.group_id or run.run_id),
                run_id=UUID(run.run_id),
                plant_code=run.plant,
                target_org_ids=target_orgs,
                producer="compliance-engine",
                payload=ValidationCompletedEvent(
                    passed=not failed and not pending,
                    failed_rules=[i.rule_code for i in failed],
                    pending_external=bool(pending),
                ),
            )
        )

    if pending and not failed:
        run.status = "VALIDATION_PENDING"
        run.current_step = "GSP_RETRY_WAIT"
        await _emit_brief_and_notify(session, ai_ops, run, doc.doc_type, payload, issues, shipment, False, bus)
        await append_audit_event(session, run.run_id, "VALIDATION_PENDING", actor, {"issues": [i.rule_code for i in pending]})
        await session.commit()
        return run

    if failed:
        run.status = "EXCEPTION"
        run.current_step = "EXCEPTION_QUEUE"
        reason_code = failed[0].rule_code
        session.add(
            ExceptionRow(
                run_id=run.run_id,
                reason_code=reason_code,
                severity="HIGH",
                assigned_team=f"plant_{run.plant or '1000'}_receiving_leads",
                status="OPEN",
                sla_due_at=datetime.now(timezone.utc) + timedelta(minutes=30),
                resolution="; ".join(i.message for i in failed),
            )
        )
        await _emit_brief_and_notify(session, ai_ops, run, doc.doc_type, payload, issues, shipment, False, bus)
        await append_audit_event(
            session,
            run.run_id,
            "EXCEPTION_RAISED",
            actor,
            {"failed_rules": [i.rule_code for i in failed]},
        )
        await session.commit()
        return run

    run.status = "VALIDATED"
    run.current_step = "POSTING"

    if run.dry_run:
        run.status = "DRY_RUN_PASSED"
        run.completed_at = datetime.now(timezone.utc)
        await _emit_brief_and_notify(session, ai_ops, run, doc.doc_type, payload, issues, shipment, False, bus)
        await append_audit_event(session, run.run_id, "DRY_RUN_PASSED", actor, {"po_number": po_number})
        await session.commit()
        return run

    if po is not None:
        gr_items: list[GRItemPayload] = []
        raw_lines = payload.get("line_items") or []
        if raw_lines:
            for line in raw_lines:
                matched = next(
                    (
                        i
                        for i in po.items
                        if i.material_code == line.get("material_code")
                        or (i.supplier_material_no and i.supplier_material_no == line.get("material_code"))
                    ),
                    po.items[0] if po.items else None,
                )
                if matched:
                    gr_items.append(
                        GRItemPayload(
                            po_item_no=matched.item_no,
                            material_code=matched.material_code,
                            quantity=Decimal(str(line.get("quantity", matched.open_qty))),
                            uom=matched.uom,
                        )
                    )
        else:
            gr_items = [
                GRItemPayload(po_item_no=it.item_no, material_code=it.material_code, quantity=it.open_qty, uom=it.uom)
                for it in po.items
                if it.open_qty > 0
            ]

        posting = await erp.post_goods_receipt(
            GRPayload(
                run_id=UUID(run.run_id),
                idempotency_key=run.idempotency_key,
                po_number=po.po_number,
                plant_code=run.plant or po.plant_code,
                challan_number=payload.get("challan_number"),
                ewb_number=payload.get("ewb_number"),
                lr_number=payload.get("lr_number"),
                vehicle_number=payload.get("vehicle_number"),
                transporter_name=payload.get("transporter_name"),
                posted_by=actor,
                items=gr_items,
            )
        )
        run.sap_reference = posting.gr_reference
        run.status = "POSTED_FOLLOWUP_PENDING" if posting.external_sync_pending else "POSTED"
        run.current_step = "COMPLETED"
        run.completed_at = datetime.now(timezone.utc)

        if shipment:
            sh_row = await session.get(ShipmentRow, str(shipment.shipment_id))
            if sh_row:
                sh_row.status = "RECEIVED"

        for org_id in target_orgs:
            session.add(
                NotificationRow(
                    org_id=org_id,
                    plant_code=run.plant,
                    event_type="GR_POSTED",
                    title=f"Goods Receipt {posting.gr_reference} Posted",
                    body=f"PO {po.po_number} updated automatically.",
                    deep_link=f"/runs/{run.run_id}/audit",
                )
            )
        await append_audit_event(
            session,
            run.run_id,
            "GR_POSTED",
            actor,
            {"gr_reference": posting.gr_reference, "po_number": po.po_number, "override_reason": override_reason},
        )
        if bus:
            await bus.publish(
                EventEnvelope(
                    event_type=Topic.GR_POSTED,
                    correlation_id=UUID(run.group_id or run.run_id),
                    run_id=UUID(run.run_id),
                    plant_code=run.plant,
                    target_org_ids=target_orgs,
                    producer="erp-connector",
                    payload=GoodsReceiptPostedEvent(
                        gr_reference=posting.gr_reference,
                        po_number=po.po_number,
                        system=posting.system,
                    ),
                )
            )
    else:
        run.status = "VALIDATED"
        run.completed_at = datetime.now(timezone.utc)

    await _emit_brief_and_notify(session, ai_ops, run, doc.doc_type, payload, issues, shipment, False, bus)
    await session.commit()
    return run
