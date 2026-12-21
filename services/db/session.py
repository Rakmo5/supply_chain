"""Async SQLAlchemy engine, session factory, and multi-org 3-party demo seed."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from services.auth.security import hash_password
from services.db.models import (
    Base,
    ConfigRuleRow,
    MaterialRow,
    OrganizationRow,
    OrgMembershipRow,
    PlantRow,
    POItemRow,
    PurchaseOrderRow,
    ShipmentRow,
    UserRow,
    VendorRow,
)

DEFAULT_SQLITE_URL = "sqlite+aiosqlite:///./data/dockflow.db"

ORG_BUYER_APEX = "00000000-0000-0000-0000-000000000001"
ORG_SELLER_BHARAT = "00000000-0000-0000-0000-000000000002"
ORG_TRANSPORTER_SAHYADRI = "00000000-0000-0000-0000-000000000003"
ORG_BUYER_KAVERI = "00000000-0000-0000-0000-000000000004"
ORG_SELLER_KAVERI_POLY = "00000000-0000-0000-0000-000000000005"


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
    """Create tables if missing and seed multi-org Buyer/Seller/Transporter accounts + CRM data."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with session_maker() as session:
        existing_org = await session.scalar(select(OrganizationRow.id).limit(1))
        if existing_org is not None:
            return

        orgs = [
            OrganizationRow(id=ORG_BUYER_APEX, slug="apex-mfg", name="Apex Manufacturing", org_type="BUYER", gstin="27AAACA1234A1ZK"),
            OrganizationRow(id=ORG_SELLER_BHARAT, slug="bharat-steel", name="Bharat Steel Works Pvt Ltd", org_type="SELLER", gstin="27AABCU9603R1ZN"),
            OrganizationRow(id=ORG_TRANSPORTER_SAHYADRI, slug="sahyadri-cargo", name="Sahyadri Cargo Fleet", org_type="TRANSPORTER", gstin="27AADCA4412K1ZU"),
            OrganizationRow(id=ORG_BUYER_KAVERI, slug="kaveri-motors", name="Kaveri Motors", org_type="BUYER", gstin="33AAACA1234A1ZR"),
            OrganizationRow(id=ORG_SELLER_KAVERI_POLY, slug="kaveri-polymers", name="Kaveri Polymers & Packaging", org_type="SELLER", gstin="33AAACK8890M1Z0"),
        ]

        pw_hash = hash_password("dockflow123")
        users = [
            UserRow(id="u-buyer-apex", email="buyer@apex.local", full_name="Aarav Mehta (Buyer Lead)", password_hash=pw_hash),
            UserRow(id="u-seller-bharat", email="seller@bharatsteel.local", full_name="Priya Deshmukh (Supplier)", password_hash=pw_hash),
            UserRow(id="u-driver-sahyadri", email="driver@sahyadri.local", full_name="Vikram Patil (Fleet Driver)", password_hash=pw_hash),
            UserRow(id="u-buyer-kaveri", email="buyer@kaverimotors.local", full_name="Karthik Iyer (Buyer #2)", password_hash=pw_hash),
        ]
        memberships = [
            OrgMembershipRow(user_id="u-buyer-apex", org_id=ORG_BUYER_APEX, role="SUPERVISOR"),
            OrgMembershipRow(user_id="u-seller-bharat", org_id=ORG_SELLER_BHARAT, role="OPERATOR"),
            OrgMembershipRow(user_id="u-driver-sahyadri", org_id=ORG_TRANSPORTER_SAHYADRI, role="DRIVER"),
            OrgMembershipRow(user_id="u-buyer-kaveri", org_id=ORG_BUYER_KAVERI, role="SUPERVISOR"),
        ]

        plants = [
            PlantRow(plant_code="1000", org_id=ORG_BUYER_APEX, name="Pune Chakan Plant", gstin="27AAACA1234A1ZK", lat=18.7606, lng=73.8636, geofence_m=500),
            PlantRow(plant_code="2000", org_id=ORG_BUYER_KAVERI, name="Chennai Sriperumbudur Hub", gstin="33AAACA1234A1ZR", lat=12.9675, lng=79.9419, geofence_m=500),
        ]
        vendors = [
            VendorRow(
                id="11111111-1111-1111-1111-111111111101",
                seller_org_id=ORG_SELLER_BHARAT,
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
                seller_org_id=ORG_SELLER_BHARAT,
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
                seller_org_id=ORG_SELLER_KAVERI_POLY,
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
            PurchaseOrderRow(po_number="4500019283", buyer_org_id=ORG_BUYER_APEX, seller_org_id=ORG_SELLER_BHARAT, vendor_id=vendors[0].id, plant_code="1000", status="RELEASED"),
            PurchaseOrderRow(po_number="4500019284", buyer_org_id=ORG_BUYER_APEX, seller_org_id=ORG_SELLER_BHARAT, vendor_id=vendors[1].id, plant_code="1000", status="RELEASED"),
            PurchaseOrderRow(po_number="4500019285", buyer_org_id=ORG_BUYER_KAVERI, seller_org_id=ORG_SELLER_KAVERI_POLY, vendor_id=vendors[2].id, plant_code="2000", status="RELEASED"),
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
                buyer_org_id=ORG_BUYER_APEX,
                seller_org_id=ORG_SELLER_BHARAT,
                transporter_org_id=ORG_TRANSPORTER_SAHYADRI,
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
                buyer_org_id=ORG_BUYER_APEX,
                seller_org_id=ORG_SELLER_BHARAT,
                transporter_org_id=ORG_TRANSPORTER_SAHYADRI,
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
            ShipmentRow(
                shipment_id="33333333-3333-3333-3333-333333333303",
                buyer_org_id=ORG_BUYER_KAVERI,
                seller_org_id=ORG_SELLER_KAVERI_POLY,
                transporter_org_id=None,
                po_number="4500019285",
                vendor_id=vendors[2].id,
                plant_code="2000",
                vehicle_number="TN09XY9001",
                status="IN_TRANSIT",
                origin_lat=12.7409,
                origin_lng=77.8253,
                current_lat=12.8800,
                current_lng=79.1000,
                eta_minutes=95,
                distance_km=92.0,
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

        session.add_all(orgs + users + memberships + plants + vendors + materials + pos + po_items + shipments + rules)
        await session.commit()


async def get_db_session(session_maker: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncSession]:
    async with session_maker() as session:
        yield session
