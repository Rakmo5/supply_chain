"""Test path setup so contracts, doclens-ocr, and services import cleanly."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for p in (
    str(ROOT),
    str(ROOT / "packages" / "contracts"),
    str(ROOT / "packages" / "doclens-ocr"),
):
    if p not in sys.path:
        sys.path.insert(0, p)
