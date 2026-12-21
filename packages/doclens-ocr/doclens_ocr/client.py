"""Dual-mode OCRClient allowing embedded or HTTP invocation (shared by DockFlow and NyaAi)."""

from __future__ import annotations

import os

import httpx

from dockflow_contracts.models import ExtractionRequest, ExtractionResult
from doclens_ocr.engine import DocLensEngine


class DocLensClient:
    """Implements OCRClient; calls local DocLensEngine or remote FastAPI server."""

    def __init__(
        self,
        mode: str | None = None,
        base_url: str | None = None,
        engine: DocLensEngine | None = None,
    ) -> None:
        self.mode = (mode or os.getenv("DOCLENS_MODE", "embedded")).lower()
        self.base_url = (base_url or os.getenv("DOCLENS_BASE_URL", "http://localhost:8090")).rstrip("/")
        self._engine = engine or DocLensEngine()

    async def extract(self, request: ExtractionRequest) -> ExtractionResult:
        if self.mode == "http":
            async with httpx.AsyncClient(timeout=60.0) as client:
                resp = await client.post(f"{self.base_url}/v1/ocr/extract", json=request.model_dump(mode="json"))
                resp.raise_for_status()
                return ExtractionResult.model_validate(resp.json())
        return await self._engine.extract(request)
