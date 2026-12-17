"""AI Operations Synthesizer layer sitting right before the Experience Layer."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from dockflow_contracts.models import AIBriefDTO, ShipmentMapState, ValidationIssue
from dockflow_contracts.protocols import LLMProvider


class _BriefSchema(BaseModel):
    headline: str
    summary_bullets: list[str]
    risk_level: str
    suggested_action: str | None = None


class AIOpsSynthesizer:
    """Turns raw extraction + validation + GPS telemetry into calm, plain-English UI cards."""

    def __init__(self, llm: LLMProvider | None = None) -> None:
        self._llm = llm

    async def build_brief(
        self,
        doc_type: str,
        extracted: dict[str, Any],
        issues: list[ValidationIssue],
        shipment: ShipmentMapState | None = None,
    ) -> AIBriefDTO:
        failed = [i for i in issues if i.result == "FAIL"]
        risk = "HIGH" if failed else "LOW"
        eta_txt = f"Truck {shipment.vehicle_number} ETA {shipment.eta_minutes} min." if shipment and shipment.eta_minutes else ""

        if self._llm is None:
            supplier = extracted.get("supplier_name") or extracted.get("consignor") or "Supplier"
            ref = extracted.get("po_number") or extracted.get("challan_number") or doc_type
            headline = (
                f"Action needed: {len(failed)} issue(s) on {supplier} ({ref})"
                if failed
                else f"{supplier} · {ref} verified. {eta_txt}".strip()
            )
            bullets = [i.message for i in failed] or ["All compliance and quantity checks passed."]
            if eta_txt and failed:
                bullets.append(eta_txt)
            return AIBriefDTO(
                headline=headline,
                summary_bullets=bullets,
                risk_level=risk,
                suggested_action="Review highlighted fields" if failed else "Ready to auto-post GR",
                viz_payload={"failed_count": len(failed), "eta_minutes": shipment.eta_minutes if shipment else None},
                model_used="deterministic-fallback",
            )

        prompt = (
            "Summarize this inbound logistics consignment in plain, non-technical English.\n"
            f"DocType: {doc_type}\nExtracted: {extracted}\nValidations: {[i.model_dump() for i in issues]}\n"
            f"Shipment: {shipment.model_dump() if shipment else None}"
        )
        parsed = await self._llm.generate_structured(prompt, _BriefSchema)
        return AIBriefDTO(
            headline=parsed.headline,
            summary_bullets=parsed.summary_bullets,
            risk_level=parsed.risk_level if parsed.risk_level in ("LOW", "MEDIUM", "HIGH") else risk,  # type: ignore[arg-type]
            suggested_action=parsed.suggested_action,
            viz_payload={"failed_count": len(failed), "eta_minutes": shipment.eta_minutes if shipment else None},
            model_used=self._llm.model_name,
        )
