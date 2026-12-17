"""Dual-mode doclens-ocr Engine (importable in Python AND exposed via FastAPI)."""

from __future__ import annotations

import base64
import hashlib
import time
from typing import Any

from dockflow_contracts.models import BoundingBox, ExtractionRequest, ExtractionResult
from dockflow_contracts.protocols import LLMProvider
from doclens_ocr.packs.logistics import LogisticsPack
from doclens_ocr.packs.nyaya_legal import NyayaLegalPack
from doclens_ocr.packs.registry import get_pack, register_pack

# Register built-in domain packs once at module load
register_pack(LogisticsPack())
register_pack(NyayaLegalPack())


class DocLensEngine:
    """Stateless 3-tier extraction orchestrator: QR -> Layout OCR -> Swappable LLM."""

    def __init__(self, llm_provider: LLMProvider | None = None) -> None:
        self._llm = llm_provider

    async def extract(self, request: ExtractionRequest) -> ExtractionResult:
        started = time.perf_counter()
        raw_bytes = base64.b64decode(request.content_b64) if request.content_b64 else b""
        sha256 = hashlib.sha256(raw_bytes).hexdigest()

        pack = get_pack(request.pack_name)
        qr_payloads = self._probe_qr(raw_bytes)
        raw_text, markdown_tables, bboxes = self._run_layout_ocr(raw_bytes, request.languages)

        doc_type, cls_conf = pack.classify_text(raw_text, qr_payloads)
        schema = pack.get_schema(doc_type)

        if qr_payloads and doc_type == "EWAY_BILL":
            tier = "QR"
            structured = dict(qr_payloads[0])
            confidences = {k: 0.99 for k in structured}
        elif self._llm is not None:
            tier = "HYBRID_VLM"
            prompt = (
                f"Extract fields for {doc_type} ({pack.name}) from the text/tables below.\n\n"
                f"TEXT:\n{raw_text}\n\nTABLES:\n" + "\n".join(markdown_tables)
            )
            parsed = await self._llm.generate_structured(prompt, schema)
            structured = parsed.model_dump(mode="json")
            confidences = {k: 0.90 for k in structured}
        else:
            tier = "DOCLING_PADDLE"
            structured = {}
            confidences = {}

        normalized = pack.normalize(doc_type, structured)
        elapsed_ms = int((time.perf_counter() - started) * 1000)

        return ExtractionResult(
            document_sha256=sha256,
            pack_name=pack.name,
            doc_type=doc_type,
            classification_confidence=cls_conf,
            extractor_tier=tier,
            raw_text=raw_text,
            markdown_tables=markdown_tables,
            qr_payloads=qr_payloads,
            structured_data=normalized,
            field_confidences=confidences,
            bounding_boxes=bboxes,
            processing_ms=elapsed_ms,
        )

    def _probe_qr(self, raw_bytes: bytes) -> list[dict[str, Any]]:
        """Hook for pyzbar/zxing-cpp QR decoding (returns empty if none found)."""
        return []

    def _run_layout_ocr(
        self, raw_bytes: bytes, languages: list[str]
    ) -> tuple[str, list[str], dict[str, BoundingBox]]:
        """Hook for OpenCV preprocess + IBM Docling + PaddleOCR stage."""
        return "", [], {}
