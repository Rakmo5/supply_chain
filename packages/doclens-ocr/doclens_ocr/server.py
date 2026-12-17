"""Standalone FastAPI microservice wrapper around DocLensEngine."""

from fastapi import FastAPI

from dockflow_contracts.models import ExtractionRequest, ExtractionResult
from doclens_ocr.engine import DocLensEngine

app = FastAPI(title="doclens-ocr", version="0.1.0")
_engine = DocLensEngine()


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "doclens-ocr"}


@app.post("/v1/ocr/extract", response_model=ExtractionResult)
async def extract_document(request: ExtractionRequest) -> ExtractionResult:
    return await _engine.extract(request)
