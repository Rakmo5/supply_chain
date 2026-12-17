"""Reusable Document OCR & Extraction Core shared across DockFlow and NyaAi."""

from doclens_ocr.engine import DocLensEngine
from doclens_ocr.packs.registry import get_pack, register_pack

__all__ = ["DocLensEngine", "get_pack", "register_pack"]
