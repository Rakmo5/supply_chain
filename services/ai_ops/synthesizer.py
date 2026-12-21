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


class _OpsAnswerSchema(BaseModel):
    answer: str
    highlighted_run_ids: list[str] = []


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
        needs_review: bool = False,
    ) -> AIBriefDTO:
        failed = [i for i in issues if i.result == "FAIL"]
        pending = [i for i in issues if i.result == "PENDING"]
        risk = "HIGH" if failed else ("MEDIUM" if (needs_review or pending) else "LOW")
        eta_txt = (
            f"Truck {shipment.vehicle_number} ETA {shipment.eta_minutes} min."
            if shipment and shipment.eta_minutes is not None
            else ""
        )

        if self._llm is None:
            supplier = extracted.get("supplier_name") or extracted.get("consignor") or "Supplier"
            ref = extracted.get("po_number") or extracted.get("challan_number") or doc_type.replace("_", " ").title()
            if failed:
                headline = f"Action needed: {len(failed)} issue(s) on {supplier} ({ref})"
                bullets = [i.message for i in failed]
                action = "Review comparison & resolve or override"
            elif needs_review:
                headline = f"Quick check needed on {supplier} ({ref})"
                bullets = ["One or more critical fields had low extraction confidence."]
                action = "Confirm highlighted fields on document"
            elif pending:
                headline = f"Waiting on E-Way Bill check for {supplier} ({ref})"
                bullets = [i.message for i in pending]
                action = "Auto-retrying government GSP check"
            else:
                headline = f"{supplier} · {ref} verified. {eta_txt}".strip()
                bullets = ["All compliance, GSTIN, and PO quantity checks passed."]
                action = "Goods Receipt posted"

            if eta_txt and (failed or needs_review):
                bullets.append(eta_txt)

            return AIBriefDTO(
                headline=headline,
                summary_bullets=bullets,
                risk_level=risk,
                suggested_action=action,
                viz_payload={"failed_count": len(failed), "eta_minutes": shipment.eta_minutes if shipment else None},
                model_used="deterministic-synthesizer",
            )

        prompt = (
            "Summarize this inbound logistics consignment in plain, non-technical English.\n"
            f"DocType: {doc_type}\nExtracted: {extracted}\nNeedsReview: {needs_review}\n"
            f"Validations: {[i.model_dump() for i in issues]}\n"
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

    async def answer_ops_question(
        self,
        question: str,
        runs_summary: list[dict[str, Any]],
        shipments_summary: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Answer natural-language warehouse operations queries over live runs & trucks."""
        if self._llm is not None:
            prompt = (
                f"Question: {question}\n"
                f"Runs: {runs_summary[:25]}\n"
                f"Shipments: {shipments_summary[:25]}"
            )
            parsed = await self._llm.generate_structured(prompt, _OpsAnswerSchema)
            return parsed.model_dump()

        q = question.lower()
        exceptions = [r for r in runs_summary if r.get("status") in ("EXCEPTION", "IN_REVIEW")]
        arriving = [s for s in shipments_summary if s.get("status") in ("ARRIVING_AT_GATE", "IN_TRANSIT")]

        if "truck" in q or "map" in q or "eta" in q or "where" in q or "arrive" in q:
            if not arriving:
                return {"answer": "No active trucks are currently in transit.", "highlighted_run_ids": []}
            lines = [
                f"{s['vehicle_number']} (PO {s.get('po_number', 'N/A')}): {s['status']}, ETA {s.get('eta_minutes', '?')} min ({s.get('distance_km', '?')} km)"
                for s in arriving
            ]
            return {"answer": "Active fleet status:\n• " + "\n• ".join(lines), "highlighted_run_ids": []}

        if "exception" in q or "issue" in q or "fail" in q or "review" in q or "block" in q:
            if not exceptions:
                return {"answer": "Everything looks clear—there are 0 open exceptions or reviews.", "highlighted_run_ids": []}
            lines = [f"{r.get('doc_type')} ({r['status']}): {r.get('ai_headline', r['run_id'])}" for r in exceptions]
            return {
                "answer": f"{len(exceptions)} consignment(s) need attention:\n• " + "\n• ".join(lines),
                "highlighted_run_ids": [r["run_id"] for r in exceptions],
            }

        posted = sum(1 for r in runs_summary if r.get("status") == "POSTED")
        return {
            "answer": (
                f"Operations summary: {len(runs_summary)} total document runs "
                f"({posted} posted, {len(exceptions)} needing attention) and {len(arriving)} active trucks on the map."
            ),
            "highlighted_run_ids": [r["run_id"] for r in exceptions[:5]],
        }
