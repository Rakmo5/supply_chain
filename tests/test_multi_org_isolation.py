"""Tests proving strict multi-tenant & 3-party (Buyer / Seller / Transporter) isolation."""

from __future__ import annotations

import importlib
from pathlib import Path

from fastapi.testclient import TestClient


def _auth_header(client: TestClient, email: str) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": "dockflow123"})
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_three_party_and_cross_tenant_isolation(tmp_path: Path, monkeypatch) -> None:
    db_file = tmp_path / "isolation.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")
    monkeypatch.setenv("BLOB_LOCAL_DIR", str(tmp_path / "originals"))

    import services.api.main as api_main

    importlib.reload(api_main)

    with TestClient(api_main.app) as client:
        # Unauthenticated requests are rejected
        assert client.get("/api/v1/runs").status_code == 401

        apex_buyer = _auth_header(client, "buyer@apex.local")
        bharat_seller = _auth_header(client, "seller@bharatsteel.local")
        sahyadri_driver = _auth_header(client, "driver@sahyadri.local")
        kaveri_buyer2 = _auth_header(client, "buyer@kaverimotors.local")

        # 1. Seller (Bharat Steel) uploads Delivery Challan for Apex PO 4500019283 (Vehicle MH12AB1234)
        challan = (
            "DELIVERY CHALLAN\n"
            "Challan No: DC-7001\n"
            "Date: 21/12/2026\n"
            "Supplier: Bharat Steel Works Pvt Ltd\n"
            "GSTIN: 27AABCU9603R1ZN\n"
            "PO Number: 4500019283\n"
            "Vehicle No: MH12AB1234\n"
            "1 MAT-ROD-10 TMT Steel Rod 10mm 999 NOS\n"  # over tolerance -> EXCEPTION
        ).encode("utf-8")

        up = client.post(
            "/api/v1/intake/upload",
            headers=bharat_seller,
            data={"plant": "1000", "sync_process": "true"},
            files={"files": ("seller_challan.txt", challan, "text/plain")},
        )
        assert up.status_code == 202
        run_id = up.json()["runs"][0]["run_id"]

        # 2. All 3 parties on PO 4500019283 see the run; Buyer #2 (Kaveri Motors) sees ZERO
        assert any(r["run_id"] == run_id for r in client.get("/api/v1/runs", headers=apex_buyer).json()["items"])
        assert any(r["run_id"] == run_id for r in client.get("/api/v1/runs", headers=bharat_seller).json()["items"])
        assert any(r["run_id"] == run_id for r in client.get("/api/v1/runs", headers=sahyadri_driver).json()["items"])
        assert client.get("/api/v1/runs", headers=kaveri_buyer2).json()["items"] == []
        assert client.get(f"/api/v1/runs/{run_id}", headers=kaveri_buyer2).status_code == 403
        assert client.get(f"/api/v1/runs/{run_id}/preview", headers=kaveri_buyer2).status_code == 403

        # 3. Transporter cannot view commercial POs or override exceptions
        assert client.get("/api/v1/crm/purchase-orders", headers=sahyadri_driver).status_code == 403
        assert (
            client.post(
                f"/api/v1/runs/{run_id}/exceptions/override",
                headers=sahyadri_driver,
                json={"override_reason": "Driver cannot self-approve"},
            ).status_code
            == 403
        )
        # Transporter sees assigned truck on fleet map, with PO number masked
        driver_fleet = client.get("/api/v1/fleet/shipments", headers=sahyadri_driver).json()
        assert len(driver_fleet) == 2
        assert all(s["po_number"] is None for s in driver_fleet)
        assert all(s["vehicle_number"] != "TN09XY9001" for s in driver_fleet)

        # 4. Seller cannot override Buyer exception, only Buyer Supervisor can
        assert (
            client.post(
                f"/api/v1/runs/{run_id}/exceptions/override",
                headers=bharat_seller,
                json={"override_reason": "Seller trying to override"},
            ).status_code
            == 403
        )
        ok_ov = client.post(
            f"/api/v1/runs/{run_id}/exceptions/override",
            headers=apex_buyer,
            json={"override_reason": "Apex plant head approved extra delivery"},
        )
        assert ok_ov.status_code == 200
        assert ok_ov.json()["status"] == "POSTED"

        # 5. New organization self-registration starts completely isolated
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "ops@newco.local",
                "password": "securepassword1",
                "full_name": "Rohan Kulkarni",
                "org_name": "NewCo Logistics",
                "org_type": "BUYER",
            },
        )
        assert reg.status_code == 201
        new_headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
        assert client.get("/api/v1/runs", headers=new_headers).json()["items"] == []
        assert client.get("/api/v1/crm/purchase-orders", headers=new_headers).json() == []
