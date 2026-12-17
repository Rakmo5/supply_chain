"""Clean Dependency Injection Container & Pipeline Coordinator (zero circular imports)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from uuid import UUID

from dockflow_contracts.events import (
    AIBriefReadyEvent,
    EventEnvelope,
    ExtractionCompletedEvent,
    GoodsReceiptPostedEvent,
    Topic,
    ValidationCompletedEvent,
)
from dockflow_contracts.models import ExtractionRequest, GRItemPayload, GRPayload
from dockflow_contracts.protocols import ERPConnector, EventBus, OCRClient, TelemetryProvider
from doclens_ocr.engine import DocLensEngine
from services.ai_ops.synthesizer import AIOpsSynthesizer
from services.compliance.gsp_and_rules import ComplianceEngine
from services.crm_ledger.adapter import LocalCrmLedgerConnector
from services.erp_adapters.s4_odata import S4HanaODataConnector
from services.fleet_map.telemetry import FleetTelemetryService


@dataclass
class ModuleContainer:
    """Wires concrete adapters to Protocols based on environment configuration."""

    ocr: OCRClient
    erp: ERPConnector
    compliance: ComplianceEngine
    ai_ops: AIOpsSynthesizer
    telemetry: TelemetryProvider
    bus: EventBus | None = None

    @classmethod
    def from_env(cls, bus: EventBus | None = None) -> ModuleContainer:
        erp_mode = os.getenv("ERP_CONNECTOR", "local_crm")
        if erp_mode == "s4_odata":
            erp: ERPConnector = S4HanaODataConnector(
                base_url=os.getenv("SAP_ODATA_BASE_URL", "http://mock-sap:8080"),
                username=os.getenv("SAP_ODATA_USER", "Z_DOCKFLOW_TECH"),
                password=os.getenv("SAP_ODATA_PASSWORD", ""),
            )
        else:
            erp = LocalCrmLedgerConnector()

        return cls(
            ocr=DocLensEngine(),
            erp=erp,
            compliance=ComplianceEngine(),
            ai_ops=AIOpsSynthesizer(),
            telemetry=FleetTelemetryService(),
            bus=bus,
        )


async def run_document_pipeline(
    container: ModuleContainer,
    run_id: UUID,
    correlation_id: UUID,
    plant_code: str,
    request: ExtractionRequest,
) -> dict[str, object]:
    """Executes Intake -> OCR -> Validation -> AI Brief -> ERP Posting using Protocol boundaries."""
    extraction = await container.ocr.extract(request)
    if container.bus:
        await container.bus.publish(
            EventEnvelope(
                event_type=Topic.EXTRACTION_COMPLETED,
                correlation_id=correlation_id,
                run_id=run_id,
                plant_code=plant_code,
                producer="doclens-ocr",
                payload=ExtractionCompletedEvent(
                    document_id=run_id,
                    doc_type=extraction.doc_type,
                    extractor_tier=extraction.extractor_tier,
                    needs_human_review=False,
                ),
            )
        )

    po_number = str(extraction.structured_data.get("po_number") or "")
    po = await container.erp.get_purchase_order(po_number) if po_number else None
    issues = await container.compliance.validate_bundle(extraction.structured_data, po)
    failed_rules = [i.rule_code for i in issues if i.result == "FAIL"]

    if container.bus:
        await container.bus.publish(
            EventEnvelope(
                event_type=Topic.VALIDATION_COMPLETED,
                correlation_id=correlation_id,
                run_id=run_id,
                plant_code=plant_code,
                producer="compliance-engine",
                payload=ValidationCompletedEvent(passed=not failed_rules, failed_rules=failed_rules),
            )
        )

    brief = await container.ai_ops.build_brief(extraction.doc_type, extraction.structured_data, issues)
    if container.bus:
        await container.bus.publish(
            EventEnvelope(
                event_type=Topic.AI_BRIEF_READY,
                correlation_id=correlation_id,
                run_id=run_id,
                plant_code=plant_code,
                producer="ai-ops",
                payload=AIBriefReadyEvent(
                    headline=brief.headline,
                    risk_level=brief.risk_level,
                    summary_bullets=brief.summary_bullets,
                ),
            )
        )

    posting = None
    if not failed_rules and po is not None:
        gr_items = [
            GRItemPayload(
                po_item_no=item.item_no,
                material_code=item.material_code,
                quantity=item.open_qty,
                uom=item.uom,
            )
            for item in po.items
        ]
        posting = await container.erp.post_goods_receipt(
            GRPayload(
                run_id=run_id,
                idempotency_key=str(run_id),
                po_number=po.po_number,
                plant_code=plant_code,
                challan_number=extraction.structured_data.get("challan_number"),
                items=gr_items,
            )
        )
        if container.bus:
            await container.bus.publish(
                EventEnvelope(
                    event_type=Topic.GR_POSTED,
                    correlation_id=correlation_id,
                    run_id=run_id,
                    plant_code=plant_code,
                    producer="erp-connector",
                    payload=GoodsReceiptPostedEvent(
                        gr_reference=posting.gr_reference,
                        po_number=po.po_number,
                        system=posting.system,
                    ),
                )
            )

    return {"extraction": extraction, "issues": issues, "brief": brief, "posting": posting}
