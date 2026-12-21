"""Preprocessing, PDF text/page rendering, optional QR decoding, and bundle splitting."""

from __future__ import annotations

import io
import json
import logging
from dataclasses import dataclass
from typing import Any

from PIL import Image, ImageOps
from pypdf import PdfReader, PdfWriter

logger = logging.getLogger(__name__)

try:
    import pypdfium2 as pdfium  # type: ignore
except Exception:  # pragma: no cover - optional runtime guard
    pdfium = None  # type: ignore

try:
    from pyzbar import pyzbar  # type: ignore
except Exception:
    pyzbar = None  # type: ignore


@dataclass
class PageContent:
    """Extracted text and rendered PNG image bytes for a single document page."""

    page_number: int
    raw_text: str
    png_bytes: bytes | None = None
    qr_payloads: list[dict[str, Any]] | None = None


def _decode_qr_from_pil(img: Image.Image) -> list[dict[str, Any]]:
    """Decode QR payloads when pyzbar is installed; returns parsed JSON or raw text dicts."""
    if pyzbar is None:
        return []
    payloads: list[dict[str, Any]] = []
    for obj in pyzbar.decode(img):
        raw = obj.data.decode("utf-8", errors="ignore").strip()
        if not raw:
            continue
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                payloads.append(parsed)
                continue
        except json.JSONDecodeError:
            pass
        payloads.append({"raw_qr": raw})
    return payloads


def _enhance_pil_image(img: Image.Image) -> Image.Image:
    """Normalize orientation and contrast for faded thermal/scanned documents."""
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    if img.mode == "RGB":
        return ImageOps.autocontrast(img, cutoff=1)
    return ImageOps.autocontrast(img, cutoff=1)


def extract_pages(raw_bytes: bytes, mime_type: str, render_dpi: int = 150) -> list[PageContent]:
    """Extract per-page text, PNG previews, and QR payloads from PDF or image bytes."""
    if not raw_bytes:
        return [PageContent(page_number=1, raw_text="", png_bytes=None, qr_payloads=[])]

    if mime_type.lower().startswith("text/"):
        text = raw_bytes.decode("utf-8", errors="ignore")
        return [PageContent(page_number=1, raw_text=text, png_bytes=None, qr_payloads=[])]

    is_pdf = "pdf" in mime_type.lower() or raw_bytes[:4] == b"%PDF"
    if not is_pdf:
        try:
            img = _enhance_pil_image(Image.open(io.BytesIO(raw_bytes)))
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            qrs = _decode_qr_from_pil(img)
            return [PageContent(page_number=1, raw_text="", png_bytes=buf.getvalue(), qr_payloads=qrs)]
        except Exception as exc:
            logger.warning("Image decode fallback to UTF-8 text: %s", exc)
            text = raw_bytes.decode("utf-8", errors="ignore")
            return [PageContent(page_number=1, raw_text=text, png_bytes=None, qr_payloads=[])]

    pages: list[PageContent] = []
    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
        pdf_doc = pdfium.PdfDocument(raw_bytes) if pdfium is not None else None
        scale = render_dpi / 72.0

        for idx, page in enumerate(reader.pages):
            text = page.extract_text() or ""
            png_bytes: bytes | None = None
            qrs: list[dict[str, Any]] = []
            if pdf_doc is not None and idx < len(pdf_doc):
                bitmap = pdf_doc[idx].render(scale=scale)
                pil_img = _enhance_pil_image(bitmap.to_pil())
                buf = io.BytesIO()
                pil_img.save(buf, format="PNG")
                png_bytes = buf.getvalue()
                qrs = _decode_qr_from_pil(pil_img)
            pages.append(
                PageContent(
                    page_number=idx + 1,
                    raw_text=text,
                    png_bytes=png_bytes,
                    qr_payloads=qrs,
                )
            )
    except Exception as exc:
        logger.warning("PDF parse fallback to plain text: %s", exc)
        text = raw_bytes.decode("utf-8", errors="ignore")
        pages.append(PageContent(page_number=1, raw_text=text, png_bytes=None, qr_payloads=[]))

    return pages or [PageContent(page_number=1, raw_text="", png_bytes=None, qr_payloads=[])]


def slice_pdf_pages(raw_bytes: bytes, page_numbers_1based: list[int]) -> bytes:
    """Create a sub-PDF containing only the specified 1-based pages."""
    reader = PdfReader(io.BytesIO(raw_bytes))
    writer = PdfWriter()
    for p in page_numbers_1based:
        if 1 <= p <= len(reader.pages):
            writer.add_page(reader.pages[p - 1])
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
