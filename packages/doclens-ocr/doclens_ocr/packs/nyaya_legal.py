"""Legal DomainPack allowing NyaAi to reuse doclens-ocr directly."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field

from dockflow_contracts.models import BoundingBox


class LegalCaseDocPayload(BaseModel):
    doc_category: str  # FIR | COURT_ORDER | JUDGMENT | CONTRACT | AFFIDAVIT
    court_or_station: str | None = None
    case_or_fir_number: str | None = None
    filing_date: str | None = None
    parties: list[str] = Field(default_factory=list)
    sections_cited: list[str] = Field(default_factory=list)
    jurisdiction: str | None = None
    summary_text: str = ""


class NyayaLegalPack:
    """DomainPack plugin for NyaAi legal document intake (EN + HI)."""

    name = "nyaya_legal"

    def classify_text(self, raw_text: str, qr_payloads: list[dict[str, Any]]) -> tuple[str, float]:
        text = raw_text.lower()
        if "first information report" in text or "fir no" in text:
            return "FIR", 0.92
        if "in the high court" in text or "in the supreme court" in text or "order" in text:
            return "COURT_ORDER", 0.85
        if "affidavit" in text or "solemnly affirm" in text:
            return "AFFIDAVIT", 0.88
        if "agreement" in text or "whereas" in text:
            return "CONTRACT", 0.84
        return "LEGAL_DOCUMENT", 0.60

    def get_schema(self, doc_type: str) -> type[BaseModel]:
        return LegalCaseDocPayload

    def extract_deterministic(
        self, doc_type: str, raw_text: str, qr_payloads: list[dict[str, Any]]
    ) -> tuple[dict[str, Any], dict[str, float], dict[str, BoundingBox]]:
        """Extract citations, FIR/case numbers, court, and summary for NyaAi."""
        lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
        data: dict[str, Any] = {"doc_category": doc_type, "summary_text": " ".join(lines[:4])[:400]}
        conf: dict[str, float] = {"doc_category": 0.90}
        bboxes: dict[str, BoundingBox] = {}

        if m := re.search(r"(?:FIR\s*No|Case\s*No|Writ\s*Petition\s*No)[:.\s#-]*([A-Z0-9/-]{3,32})", raw_text, re.I):
            data["case_or_fir_number"] = m.group(1).strip()
            conf["case_or_fir_number"] = 0.92
            bboxes["case_or_fir_number"] = BoundingBox(page=1, x1=0.05, y1=0.05, x2=0.95, y2=0.2)

        if m := re.search(r"(?:IN THE [A-Z ]+COURT[^\n]*|Police Station[:\s]+[^\n]+)", raw_text, re.I):
            data["court_or_station"] = m.group(0).strip()
            conf["court_or_station"] = 0.89

        sections = re.findall(r"(?:Section|Sec\.?|u/s)\s*\d+[A-Z]?(?:\s*(?:IPC|BNS|CrPC|BNSS|CPC))?", raw_text, re.I)
        if sections:
            data["sections_cited"] = sorted(set(s.strip() for s in sections))
            conf["sections_cited"] = 0.91

        return data, conf, bboxes

    def normalize(self, doc_type: str, data: dict[str, Any]) -> dict[str, Any]:
        normalized = dict(data)
        if sections := normalized.get("sections_cited"):
            normalized["sections_cited"] = [re.sub(r"\s+", " ", s.strip().upper()) for s in sections]
        return normalized
