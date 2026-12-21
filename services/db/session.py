"""Async SQLAlchemy engine, session factory, and demo CRM seed initializer."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from services.db.models import (
    Base,
    ConfigRuleRow,
    MaterialRow,
    PlantRow,
    POItemRow,
    PurchaseOrderRow,
    ShipmentRow,
    VendorRow,
)

DEFAULT_SQLITE_URL = "sqlite+aiosqlite:///./data/dockflow.db"


def get_database_url() -> str:
    url = os.getenv("DATABASE_URL") or os.getenv("POSTGRES_DSN") or DEFAULT_SQLITE_URL
    if url.startswith("sqlite"):
        db_file = url.split("///", 1)[-1]
        if db_file and db_file != ":memory:":
            Path(db_file).parent.mkdir(parents=True, exist_ok=True)
    return url


def create_engine_and_sessionmaker(db_url: str | None = None) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    url = db_url or get_database_url()
    engine = create_async_engine(url, echo=False, future=True)
    session_maker = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    return engine, session_maker


async def init_db_and_seed(engine: AsyncEngine, session_maker: async_sessionmaker[AsyncSession]) -> None:
    """Create tables if missing and seed realistic plants, vendors, POs, and demo shipments."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with session_maker() as session:
        existing_plant = await session.scalar(select(PlantRow.plant_code).limit(1))
        if existing_plant is not None:
            return

        plants = [
            PlantRow(plant_code="1000", name="Pune Chakan Plant", gstin="27AAACA1234A1ZK", lat=18.7606, lng=73.8636, geofence_m=500),
            PlantRow(plant_code="2000", name="Chennai Sriperumbudur Hub", gstin="33AAACA1234A1ZR", lat=12.9675, lng=79.9419, geofence_m=500),
        ]
        vendors = [
            VendorRow(
                id="11111111-1111-1111-1111-111111111101",
                vendor_code="V-BHARAT",
                name="Bharat Steel Works Pvt Ltd",
                gstin="27AABCU9603R1ZN",
                phone="+919820011223",
                email="dispatch@bharatsteel.example",
                city="Mumbai",
                lat=19.0760,
                lng=72.8777,
            ),
            VendorRow(
                id="11111111-1111-1111-1111-111111111102",
                vendor_code="V-APEX",
                name="Apex Industrial Fasteners",
                gstin="27AADCA4412K1ZU",
                phone="+919820044556",
                email="logistics@apexfasteners.example",
                city="Nashik",
                lat=19.9975,
                lng=73.7898,
            ),
            VendorRow(
                id="11111111-1111-1111-1111-111111111103",
                vendor_code="V-KAVERI",
                name="Kaveri Polymers & Packaging",
                gstin="33AAACK8890M1Z0",
                phone="+919840077889",
                email="ops@kaveripolymers.example",
                city="Hosur",
                lat=12.7409,
                lng=77.8253,
            ),
        ]
        materials = [
            MaterialRow(material_code="MAT-ROD-10", description="TMT Steel Rod 10mm Grade Fe550", base_uom="EA", hsn_code="72142090", stock_on_hand=Decimal("1200")),
            MaterialRow(material_code="MAT-PLATE-8", description="Hot Rolled Steel Plate 8mm", base_uom="KG", hsn_code="72085110", stock_on_hand=Decimal("4500")),
            MaterialRow(material_code="MAT-BOLT-M12", description="Hex Flange Bolt M12 High Tensile", base_uom="EA", hsn_code="73181500", stock_on_hand=Decimal("25000")),
            MaterialRow(material_code="MAT-WRAP-500", description="Industrial Stretch Wrap Film 500mm", base_uom="EA", hsn_code="39201099", stock_on_hand=Decimal("320")),
        ]
        pos = [
            PurchaseOrderRow(po_number="4500019283", vendor_id=vendors[0].id, plant_code="1000", status="RELEASED"),
            PurchaseOrderRow(po_number="4500019284", vendor_id=vendors[1].id, plant_code="1000", status="RELEASED"),
            PurchaseOrderRow(po_number="4500019285", vendor_id=vendors[2].id, plant_code="2000", status="RELEASED"),
        ]
        po_items = [
            POItemRow(
                id="22222222-2222-2222-2222-222222222201",
                po_number="4500019283",
                item_no=10,
                material_code="MAT-ROD-10",
                supplier_material_no="BSW-ROD-10",
                ordered_qty=Decimal("500"),
                received_qty=Decimal("0"),
                uom="EA",
                over_delivery_tol_pct=Decimal("5.00"),
            ),
            POItemRow(
                id="22222222-2222-2222-2222-222222222202",
                po_number="4500019283",
                item_no=20,
                material_code="MAT-PLATE-8",
                supplier_material_no="BSW-PLT-8",
                ordered_qty=Decimal("1000"),
                received_qty=Decimal("0"),
                uom="KG",
                over_delivery_tol_pct=Decimal("5.00"),
            ),
            POItemRow(
                id="22222222-2222-2222-2222-222222222203",
                po_number="4500019284",
                item_no=10,
                material_code="MAT-BOLT-M12",
                ordered_qty=Decimal("2000"),
                received_qty=Decimal("0"),
                uom="EA",
                over_delivery_tol_pct=Decimal("2.00"),
            ),
            POItemRow(
                id="22222222-2222-2222-2222-222222222204",
                po_number="4500019285",
                item_no=10,
                material_code="MAT-WRAP-500",
                ordered_qty=Decimal("150"),
                received_qty=Decimal("0"),
                uom="EA",
                over_delivery_tol_pct=Decimal("5.00"),
            ),
        ]
        shipments = [
            ShipmentRow(
                shipment_id="33333333-3333-3333-3333-333333333301",
                po_number="4500019283",
                vendor_id=vendors[0].id,
                plant_code="1000",
                vehicle_number="MH12AB1234",
                status="IN_TRANSIT",
                origin_lat=19.0760,
                origin_lng=72.8777,
                current_lat=18.8850,
                current_lng=73.5410,
                eta_minutes=38,
                distance_km=36.4,
            ),
            ShipmentRow(
                shipment_id="33333333-3333-3333-3333-333333333302",
                po_number="4500019284",
                vendor_id=vendors[1].id,
                plant_code="1000",
                vehicle_number="MH15CD5678",
                status="IN_TRANSIT",
                origin_lat=19.9975,
                origin_lng=73.7898,
                current_lat=19.1200,
                current_lng=73.8500,
                eta_minutes=52,
                distance_km=40.1,
            ),
        ]
        rules = [
            ConfigRuleRow(
                key="confidence.critical_fields",
                plant="*",
                value={"po_number": 0.90, "quantity": 0.90, "material_code": 0.85, "vehicle_number": 0.88, "ewb_number": 0.92},
            ),
            ConfigRuleRow(key="confidence.non_critical_default", plant="*", value=0.75),
            ConfigRuleRow(key="ewb.mandatory_threshold_inr", plant="*", value=50000),
            ConfigRuleRow(key="sla.exception_minutes", plant="*", value=30),
        ]

        session.add_all(plants + vendors + materials + pos + po_items + shipments + rules)
        await session.commit()


async def get_db_session(session_maker: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncSession]:
    async with session_maker() as session:
        yield session
