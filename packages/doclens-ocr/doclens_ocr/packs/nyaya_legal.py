"""Legal DomainPack allowing NyaAi to reuse doclens-ocr directly."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field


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

    def normalize(self, doc_type: str, data: dict[str, Any]) -> dict[str, Any]:
        normalized = dict(data)
        if sections := normalized.get("sections_cited"):
            normalized["sections_cited"] = [re.sub(r"\s+", " ", s.strip().upper()) for s in sections]
        return normalized
