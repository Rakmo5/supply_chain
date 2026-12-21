"""Standalone FastAPI microservice wrapper around DocLensEngine."""

from __future__ import annotations

from fastapi import FastAPI
from pydantic import BaseModel

from dockflow_contracts.models import ExtractionRequest, ExtractionResult
from doclens_ocr.engine import DocLensEngine

app = FastAPI(title="doclens-ocr", version="0.1.0")
_engine = DocLensEngine()


class SplitSegmentDTO(BaseModel):
    page_range: str
    doc_type: str
    classification_confidence: float
    result: ExtractionResult


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "doclens-ocr"}


@app.post("/v1/ocr/extract", response_model=ExtractionResult)
async def extract_document(request: ExtractionRequest) -> ExtractionResult:
    return await _engine.extract(request)


@app.post("/v1/ocr/split-and-extract", response_model=list[SplitSegmentDTO])
async def split_and_extract(request: ExtractionRequest) -> list[SplitSegmentDTO]:
    segments = await _engine.split_and_extract(request)
    return [
        SplitSegmentDTO(
            page_range=s.page_range,
            doc_type=s.doc_type,
            classification_confidence=s.classification_confidence,
            result=s.result,
        )
        for s in segments
    ]
