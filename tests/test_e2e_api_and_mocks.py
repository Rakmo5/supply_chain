"""End-to-End tests for DockFlow FastAPI App, Mock SAP OData Server, and Mock GSP Server."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from services.mocks.mock_gsp import app as mock_gsp_app
from services.mocks.mock_sap import app as mock_sap_app


def test_full_e2e_intake_auto_post_exception_override_and_fleet(tmp_path: Path, monkeypatch) -> None:
    db_file = tmp_path / "e2e.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")
    monkeypatch.setenv("BLOB_LOCAL_DIR", str(tmp_path / "originals"))

    # Import after env vars so engine targets isolated temp DB
    import importlib
    import services.api.main as api_main

    importlib.reload(api_main)

    with TestClient(api_main.app) as client:
        # 0. Authenticate as Buyer (Apex Manufacturing)
        login_resp = client.post(
            "/api/v1/auth/login",
            json={"email": "buyer@apex.local", "password": "dockflow123"},
        )
        assert login_resp.status_code == 200
        headers = {"Authorization": f"Bearer {login_resp.json()['access_token']}"}

        # 1. Seeded POs & Shipments available immediately
        pos = client.get("/api/v1/crm/purchase-orders", headers=headers).json()
        assert any(p["po_number"] == "4500019283" for p in pos)

        # 2. Upload valid Delivery Challan -> Auto-Posts GR to CRM Ledger
        challan_txt = (
            "DELIVERY CHALLAN\n"
            "Challan No: DC-8821\n"
            "Date: 17/12/2026\n"
            "Supplier: Bharat Steel Works Pvt Ltd\n"
            "GSTIN: 27AABCU9603R1ZN\n"
            "PO Number: 4500019283\n"
            "Vehicle No: MH12AB1234\n"
            "1 MAT-ROD-10 TMT Steel Rod 10mm 200 NOS\n"
        ).encode("utf-8")

        up = client.post(
            "/api/v1/intake/upload",
            headers=headers,
            data={"plant": "1000", "sync_process": "true"},
            files={"files": ("challan_8821.txt", challan_txt, "text/plain")},
        )
        assert up.status_code == 202
        run_id = up.json()["runs"][0]["run_id"]
        assert up.json()["runs"][0]["status"] == "POSTED"

        # 3. Duplicate upload -> DUPLICATE_LINKED
        dup = client.post(
            "/api/v1/intake/upload",
            headers=headers,
            data={"plant": "1000", "sync_process": "true"},
            files={"files": ("challan_8821_copy.txt", challan_txt, "text/plain")},
        )
        assert dup.json()["runs"][0]["status"] == "DUPLICATE_LINKED"

        # 4. Verify Audit Chain & Document Preview
        verify = client.get(f"/api/v1/audit/{run_id}/verify", headers=headers).json()
        assert verify["valid"] is True
        assert verify["event_count"] >= 3
        prev = client.get(f"/api/v1/runs/{run_id}/preview", headers=headers)
        assert prev.status_code == 200

        # 5. Over-tolerance Challan -> EXCEPTION -> Supervisor Override -> POSTED
        over_txt = challan_txt.replace(b"DC-8821", b"DC-9900").replace(b"200 NOS", b"999 NOS")
        up2 = client.post(
            "/api/v1/intake/upload",
            headers=headers,
            data={"plant": "1000", "sync_process": "true"},
            files={"files": ("challan_over.txt", over_txt, "text/plain")},
        )
        run2_id = up2.json()["runs"][0]["run_id"]
        assert up2.json()["runs"][0]["status"] == "EXCEPTION"

        ov = client.post(
            f"/api/v1/runs/{run2_id}/exceptions/override",
            headers=headers,
            json={"override_reason": "Plant manager approved emergency extra rods"},
        )
        assert ov.status_code == 200
        assert ov.json()["status"] == "POSTED"

        # 6. Fleet GPS Simulator tick + AI Ops natural-language query
        tick = client.post("/api/v1/fleet/simulator/tick", headers=headers)
        assert tick.status_code == 200
        assert len(tick.json()["updated"]) >= 1

        ai = client.post("/api/v1/ai/ask", headers=headers, json={"question": "Which trucks are active?"})
        assert ai.status_code == 200
        assert "MH15CD5678" in ai.json()["answer"]

        fleet = client.get("/api/v1/fleet/shipments", headers=headers).json()
        mh12 = next(s for s in fleet if s["vehicle_number"] == "MH12AB1234")
        assert mh12["status"] == "RECEIVED"


def test_mock_sap_csrf_and_idempotency_and_mock_gsp() -> None:
    sap = TestClient(mock_sap_app)
    po_resp = sap.get("/sap/opu/odata/sap/API_PURCHASEORDER_PROCESS_SRV/A_PurchaseOrder('4500019283')")
    assert po_resp.status_code == 200

    # Missing CSRF is rejected
    bad_post = sap.post(
        "/sap/opu/odata/sap/API_MATERIAL_DOCUMENT_SRV/A_MaterialDocumentHeader",
        json={"GoodsMovementCode": "01", "DocumentHeaderText": "key-1", "to_MaterialDocumentItem": []},
    )
    assert bad_post.status_code == 403

    # Fetch CSRF token then post idempotently
    csrf_resp = sap.get("/sap/opu/odata/sap/API_MATERIAL_DOCUMENT_SRV/", headers={"x-csrf-token": "Fetch"})
    token = csrf_resp.headers["x-csrf-token"]
    ok1 = sap.post(
        "/sap/opu/odata/sap/API_MATERIAL_DOCUMENT_SRV/A_MaterialDocumentHeader",
        headers={"x-csrf-token": token},
        json={
            "GoodsMovementCode": "01",
            "DocumentHeaderText": "key-1",
            "to_MaterialDocumentItem": [
                {"PurchaseOrder": "4500019283", "PurchaseOrderItem": "00010", "QuantityInEntryUnit": "10"}
            ],
        },
    )
    ok2 = sap.post(
        "/sap/opu/odata/sap/API_MATERIAL_DOCUMENT_SRV/A_MaterialDocumentHeader",
        headers={"x-csrf-token": token},
        json={
            "GoodsMovementCode": "01",
            "DocumentHeaderText": "key-1",
            "to_MaterialDocumentItem": [
                {"PurchaseOrder": "4500019283", "PurchaseOrderItem": "00010", "QuantityInEntryUnit": "10"}
            ],
        },
    )
    assert ok1.status_code == 200
    assert ok1.json()["d"]["MaterialDocument"] == ok2.json()["d"]["MaterialDocument"]

    gsp = TestClient(mock_gsp_app)
    assert gsp.get("/gsp/v1/ewaybill/341008921123").json()["status"] == "ACT"
    assert gsp.get("/gsp/v1/ewaybill/341008929999").json()["status"] == "CNL"
