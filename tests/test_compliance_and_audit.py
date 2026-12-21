"""Tests for ComplianceEngine, GSTIN Mod-36, UoM conversion, and Audit Hash Chain."""

from __future__ import annotations

import asyncio
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from dockflow_contracts.models import POItemDTO, PurchaseOrderDTO
from services.audit.hash_chain import append_audit_event, verify_run_audit_chain
from services.compliance.gsp_and_rules import (
    ComplianceEngine,
    MockGspProvider,
    convert_uom,
    validate_gstin_checksum,
)
from services.db.models import RunRow
from services.db.session import create_engine_and_sessionmaker, init_db_and_seed


def test_gstin_mod36_and_uom_conversion() -> None:
    assert validate_gstin_checksum("27AABCU9603R1ZN") is True
    assert validate_gstin_checksum("27AABCU9603R1Z0") is False
    assert convert_uom(Decimal("2"), "MT", "KG") == Decimal("2000")
    assert convert_uom(Decimal("50"), "NOS", "EA") == Decimal("50")


def test_compliance_tolerance_and_gsp_outage() -> None:
    po = PurchaseOrderDTO(
        po_number="4500019283",
        vendor_code="V-BHARAT",
        vendor_gstin="27AABCU9603R1ZN",
        plant_code="1000",
        status="RELEASED",
        items=[
            POItemDTO(
                item_no=10,
                material_code="MAT-ROD-10",
                description="TMT Steel Rod 10mm",
                ordered_qty=Decimal("100"),
                received_qty=Decimal("0"),
                uom="EA",
                over_delivery_tol_pct=Decimal("5.00"),
            )
        ],
    )
    engine = ComplianceEngine(gsp_provider=MockGspProvider())

    # Over-tolerance fails
    bad = asyncio.run(
        engine.validate_bundle(
            {
                "supplier_gstin": "27AABCU9603R1ZN",
                "vehicle_number": "MH12AB1234",
                "ewb_number": "341008921123",
                "line_items": [{"material_code": "MAT-ROD-10", "quantity": "120", "uom": "EA"}],
            },
            po,
        )
    )
    assert any(i.rule_code == "QTY_TOLERANCE" and i.result == "FAIL" for i in bad)

    # Simulated GSP 503 outage -> PENDING (never blind approval)
    pending = asyncio.run(
        engine.validate_bundle(
            {
                "supplier_gstin": "27AABCU9603R1ZN",
                "vehicle_number": "MH12AB1234",
                "ewb_number": "000000000503",
                "line_items": [{"material_code": "MAT-ROD-10", "quantity": "100", "uom": "EA"}],
            },
            po,
        )
    )
    assert any(i.rule_code == "GSP_UNAVAILABLE" and i.result == "PENDING" for i in pending)


def test_audit_hash_chain_tamper_detection(tmp_path: Path) -> None:
    db_path = tmp_path / "audit_test.db"
    engine, session_maker = create_engine_and_sessionmaker(f"sqlite+aiosqlite:///{db_path}")

    async def _run() -> None:
        await init_db_and_seed(engine, session_maker)
        run_id = str(uuid4())
        async with session_maker() as session:
            session.add(RunRow(run_id=run_id, plant="1000", status="RECEIVED", idempotency_key=run_id))
            await session.flush()
            e1 = await append_audit_event(session, run_id, "RECEIVED", "system:test", {"step": 1})
            await append_audit_event(session, run_id, "POSTED", "system:test", {"step": 2})
            await session.commit()

            ok, count = await verify_run_audit_chain(session, run_id)
            assert ok is True
            assert count == 2

            # Tamper with event payload and confirm verification fails
            e1.payload_json = {"step": 999}
            await session.flush()
            ok_tampered, _ = await verify_run_audit_chain(session, run_id)
            assert ok_tampered is False
        await engine.dispose()

    asyncio.run(_run())
