"""Built-in Mock Indian GSP (E-Way Bill Verification) Server for local E2E testing."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import FastAPI, HTTPException

app = FastAPI(title="Mock GSP E-Way Bill Server", version="0.1.0")


def _sample_ewbs() -> dict[str, dict[str, Any]]:
    now = datetime.now(timezone.utc)
    return {
        "341008921123": {
            "ewbNo": "341008921123",
            "status": "ACT",
            "fromGstin": "27AABCU9603R1ZN",
            "toGstin": "27AAACA1234A1ZK",
            "docNo": "DC-8821",
            "vehicleNo": "MH12AB1234",
            "totalValue": 250000.0,
            "validUpto": (now + timedelta(hours=18)).isoformat(),
        },
        "341008929999": {
            "ewbNo": "341008929999",
            "status": "CNL",
            "fromGstin": "27AABCU9603R1ZN",
            "toGstin": "27AAACA1234A1ZK",
            "docNo": "DC-9999",
            "vehicleNo": "MH12AB9999",
            "totalValue": 120000.0,
            "validUpto": (now - timedelta(hours=5)).isoformat(),
        },
    }


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "mock-gsp"}


@app.get("/gsp/v1/ewaybill/{ewb_number}")
async def get_ewb_details(ewb_number: str) -> dict[str, Any]:
    ewbs = _sample_ewbs()
    if ewb_number not in ewbs:
        raise HTTPException(status_code=404, detail=f"E-Way Bill {ewb_number} not found")
    return ewbs[ewb_number]
