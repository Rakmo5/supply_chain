"""Dual-mode doclens-ocr Engine (importable in Python AND exposed via FastAPI)."""

from __future__ import annotations

import base64
import hashlib
import time
from dataclasses import dataclass
from typing import Any

from dockflow_contracts.models import BoundingBox, ExtractionRequest, ExtractionResult
from dockflow_contracts.protocols import LLMProvider
from doclens_ocr.llm_providers import build_llm_provider_from_env
from doclens_ocr.packs.logistics import LogisticsPack
from doclens_ocr.packs.nyaya_legal import NyayaLegalPack
from doclens_ocr.packs.registry import get_pack, register_pack
from doclens_ocr.preprocess import PageContent, extract_pages, slice_pdf_pages

# Register built-in domain packs once at module load
register_pack(LogisticsPack())
register_pack(NyayaLegalPack())


@dataclass
class SplitBundleSegment:
    """Logical document segment split out of a multi-page PDF."""

    page_range: str
    doc_type: str
    classification_confidence: float
    segment_bytes: bytes
    result: ExtractionResult


class DocLensEngine:
    """Stateless 3-tier extraction orchestrator: QR/PDF -> Layout/Heuristic OCR -> Swappable LLM."""

    def __init__(self, llm_provider: LLMProvider | None = None) -> None:
        self._llm = llm_provider if llm_provider is not None else build_llm_provider_from_env()

    async def extract(self, request: ExtractionRequest) -> ExtractionResult:
        started = time.perf_counter()
        raw_bytes = base64.b64decode(request.content_b64) if request.content_b64 else b""
        sha256 = hashlib.sha256(raw_bytes).hexdigest()

        pages = extract_pages(raw_bytes, request.mime_type)
        return await self._extract_from_pages(
            pack_name=request.pack_name,
            sha256=sha256,
            pages=pages,
            page_range=f"1-{len(pages)}" if len(pages) > 1 else "1",
            started=started,
        )

    async def split_and_extract(self, request: ExtractionRequest) -> list[SplitBundleSegment]:
        """Split a multi-page PDF into logical documents (e.g. Challan + EWB + LR) and extract each."""
        raw_bytes = base64.b64decode(request.content_b64) if request.content_b64 else b""
        pages = extract_pages(raw_bytes, request.mime_type)
        pack = get_pack(request.pack_name)

        if len(pages) <= 1:
            single = await self.extract(request)
            return [
                SplitBundleSegment(
                    page_range="1",
                    doc_type=single.doc_type,
                    classification_confidence=single.classification_confidence,
                    segment_bytes=raw_bytes,
                    result=single,
                )
            ]

        groups: list[tuple[str, list[PageContent]]] = []
        for page in pages:
            p_type, _ = pack.classify_text(page.raw_text, page.qr_payloads or [])
            if groups and (groups[-1][0] == p_type or p_type == "UNKNOWN"):
                groups[-1][1].append(page)
            else:
                groups.append((p_type, [page]))

        segments: list[SplitBundleSegment] = []
        is_pdf = "pdf" in request.mime_type.lower() or raw_bytes[:4] == b"%PDF"
        for _, grp_pages in groups:
            p_nums = [p.page_number for p in grp_pages]
            page_range = f"{p_nums[0]}-{p_nums[-1]}" if len(p_nums) > 1 else str(p_nums[0])
            seg_bytes = slice_pdf_pages(raw_bytes, p_nums) if is_pdf else raw_bytes
            seg_sha = hashlib.sha256(seg_bytes).hexdigest()
            res = await self._extract_from_pages(
                pack_name=request.pack_name,
                sha256=seg_sha,
                pages=grp_pages,
                page_range=page_range,
                started=time.perf_counter(),
            )
            segments.append(
                SplitBundleSegment(
                    page_range=page_range,
                    doc_type=res.doc_type,
                    classification_confidence=res.classification_confidence,
                    segment_bytes=seg_bytes,
                    result=res,
                )
            )
        return segments

    async def _extract_from_pages(
        self,
        pack_name: str,
        sha256: str,
        pages: list[PageContent],
        page_range: str,
        started: float,
    ) -> ExtractionResult:
        pack = get_pack(pack_name)
        raw_text = "\n\n".join(p.raw_text for p in pages if p.raw_text).strip()
        qr_payloads: list[dict[str, Any]] = []
        for p in pages:
            if p.qr_payloads:
                qr_payloads.extend(p.qr_payloads)

        doc_type, cls_conf = pack.classify_text(raw_text, qr_payloads)
        schema = pack.get_schema(doc_type)

        structured: dict[str, Any] = {}
        confidences: dict[str, float] = {}
        bboxes: dict[str, BoundingBox] = {}
        warnings: list[str] = []

        if qr_payloads and doc_type == "EWAY_BILL" and ("ewbNo" in qr_payloads[0] or "EwbNo" in qr_payloads[0]):
            tier = "QR"
            structured = dict(qr_payloads[0])
            confidences = {k: 0.99 for k in structured}
        else:
            tier = "DOCLING_PADDLE"
            if hasattr(pack, "extract_deterministic"):
                structured, confidences, bboxes = pack.extract_deterministic(doc_type, raw_text, qr_payloads)

            if self._llm is not None and (not structured or len(structured) < 2):
                try:
                    tier = "HYBRID_VLM"
                    prompt = (
                        f"Extract fields for {doc_type} ({pack.name}) from the text below.\n\n"
                        f"TEXT:\n{raw_text}"
                    )
                    parsed = await self._llm.generate_structured(prompt, schema)
                    llm_data = parsed.model_dump(mode="json")
                    for k, v in llm_data.items():
                        if v not in (None, "", []) and k not in structured:
                            structured[k] = v
                            confidences.setdefault(k, 0.86)
                except Exception as exc:
                    warnings.append(f"LLM fallback skipped: {exc}")

        if not raw_text and not qr_payloads:
            warnings.append("No digital text or QR decoded; image routed with low confidence for review/OCR.")

        normalized = pack.normalize(doc_type, structured)
        elapsed_ms = int((time.perf_counter() - started) * 1000)

        return ExtractionResult(
            document_sha256=sha256,
            pack_name=pack.name,
            doc_type=doc_type,
            classification_confidence=cls_conf,
            extractor_tier=tier,
            raw_text=raw_text,
            markdown_tables=[],
            qr_payloads=qr_payloads,
            structured_data=normalized,
            field_confidences=confidences,
            bounding_boxes=bboxes,
            page_range=page_range,
            warnings=warnings,
            processing_ms=elapsed_ms,
        )
