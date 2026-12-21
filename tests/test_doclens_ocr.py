"""Tests for shared doclens-ocr core (LogisticsPack, NyayaLegalPack, normalization, FastAPI server)."""

from __future__ import annotations

import asyncio
import base64

from fastapi.testclient import TestClient

from dockflow_contracts.models import ExtractionRequest
from doclens_ocr.engine import DocLensEngine
from doclens_ocr.server import app as ocr_app


def test_logistics_challan_extraction_and_normalization() -> None:
    text = (
        "DELIVERY CHALLAN\n"
        "Challan No: DC-8821\n"
        "Date: 17/12/2026\n"
        "Supplier: Bharat Steel Works Pvt Ltd\n"
        "GSTIN: 27AABCU9603R1ZM\n"
        "PO Number: 4500019283\n"
        "Vehicle No: mh-12 ab 1234\n"
        "1 MAT-ROD-10 TMT Steel Rod 10mm 500 NOS\n"
    )
    req = ExtractionRequest(
        pack_name="logistics",
        filename="dc.txt",
        mime_type="text/plain",
        content_b64=base64.b64encode(text.encode()).decode(),
    )
    res = asyncio.run(DocLensEngine(llm_provider=None).extract(req))
    assert res.doc_type == "DELIVERY_CHALLAN"
    assert res.structured_data["challan_number"] == "DC-8821"
    assert res.structured_data["po_number"] == "4500019283"
    assert res.structured_data["vehicle_number"] == "MH12AB1234"
    assert res.structured_data["line_items"][0]["uom"] == "EA"
    assert "po_number" in res.bounding_boxes


def test_nyaya_legal_pack_extraction() -> None:
    text = (
        "FIRST INFORMATION REPORT\n"
        "Police Station: Shivajinagar Pune\n"
        "FIR No: 0142/2026\n"
        "Offence u/s Section 318 BNS and Section 66D\n"
    )
    req = ExtractionRequest(
        pack_name="nyaya_legal",
        filename="fir.txt",
        mime_type="text/plain",
        content_b64=base64.b64encode(text.encode()).decode(),
    )
    res = asyncio.run(DocLensEngine(llm_provider=None).extract(req))
    assert res.doc_type == "FIR"
    assert res.structured_data["case_or_fir_number"] == "0142/2026"
    assert "SECTION 318 BNS" in res.structured_data["sections_cited"]


def test_doclens_http_server() -> None:
    client = TestClient(ocr_app)
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["service"] == "doclens-ocr"

    payload = {
        "pack_name": "logistics",
        "filename": "ewb.txt",
        "mime_type": "text/plain",
        "content_b64": base64.b64encode(b"E-Way Bill\nEWB No: 341008921123\nVehicle No: MH12AB1234").decode(),
    }
    resp = client.post("/v1/ocr/extract", json=payload)
    assert resp.status_code == 200
    assert resp.json()["doc_type"] == "EWAY_BILL"
    assert resp.json()["structured_data"]["ewb_number"] == "341008921123"
