"""Logistics DomainPack for DockFlow (Delivery Challan, E-Way Bill, LR, B/L)."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field


class ChallanLineItem(BaseModel):
    line_no: int | None = None
    material_code: str | None = None
    description: str
    hsn_code: str | None = None
    quantity: Decimal
    uom: str = "EA"
    batch_number: str | None = None


class DeliveryChallanPayload(BaseModel):
    challan_number: str
    challan_date: date | None = None
    supplier_name: str | None = None
    supplier_gstin: str | None = None
    po_number: str | None = None
    delivery_number: str | None = None
    vehicle_number: str | None = None
    transporter_name: str | None = None
    line_items: list[ChallanLineItem] = Field(default_factory=list)


class EWayBillPayload(BaseModel):
    ewb_number: str
    generated_date: datetime | None = None
    valid_until_date: datetime | None = None
    from_gstin: str
    to_gstin: str
    document_number: str
    vehicle_number: str | None = None
    transporter_id: str | None = None
    total_value: Decimal = Decimal("0")


class LorryReceiptPayload(BaseModel):
    lr_number: str
    lr_date: date | None = None
    consignor: str
    consignee: str
    vehicle_number: str | None = None
    transporter_name: str
    origin: str | None = None
    destination: str | None = None
    freight_amount: Decimal | None = None


class BillOfLadingPayload(BaseModel):
    bl_number: str
    vessel_or_voyage: str | None = None
    shipper: str
    consignee: str
    port_of_loading: str | None = None
    port_of_discharge: str | None = None
    container_numbers: list[str] = Field(default_factory=list)


_SCHEMA_MAP: dict[str, type[BaseModel]] = {
    "DELIVERY_CHALLAN": DeliveryChallanPayload,
    "EWAY_BILL": EWayBillPayload,
    "LORRY_RECEIPT": LorryReceiptPayload,
    "BILL_OF_LADING": BillOfLadingPayload,
}

_UOM_ALIASES = {"NOS": "EA", "PCS": "EA", "UNIT": "EA", "UNITS": "EA", "KGS": "KG", "MTS": "TO", "MT": "TO"}


class LogisticsPack:
    """DomainPack plugin for inbound supply chain documents."""

    name = "logistics"

    def classify_text(self, raw_text: str, qr_payloads: list[dict[str, Any]]) -> tuple[str, float]:
        if any("ewbNo" in q or "EwbNo" in q for q in qr_payloads):
            return "EWAY_BILL", 0.99

        text = raw_text.lower()
        if "e-way bill" in text or re.search(r"\b\d{12}\b", text) and "eway" in text:
            return "EWAY_BILL", 0.92
        if "lorry receipt" in text or re.search(r"\blr\s*no\b", text) or "consignment note" in text:
            return "LORRY_RECEIPT", 0.90
        if "bill of lading" in text or "port of loading" in text:
            return "BILL_OF_LADING", 0.90
        if "delivery challan" in text or "challan no" in text:
            return "DELIVERY_CHALLAN", 0.90
        return "UNKNOWN", 0.25

    def get_schema(self, doc_type: str) -> type[BaseModel]:
        return _SCHEMA_MAP.get(doc_type, DeliveryChallanPayload)

    def normalize(self, doc_type: str, data: dict[str, Any]) -> dict[str, Any]:
        normalized = dict(data)
        if vehicle := normalized.get("vehicle_number"):
            normalized["vehicle_number"] = re.sub(r"[^A-Z0-9]", "", str(vehicle).upper())
        for gstin_key in ("supplier_gstin", "from_gstin", "to_gstin"):
            if val := normalized.get(gstin_key):
                normalized[gstin_key] = re.sub(r"\s+", "", str(val).upper())
        for item in normalized.get("line_items", []) or []:
            if uom := item.get("uom"):
                item["uom"] = _UOM_ALIASES.get(str(uom).upper().strip(), str(uom).upper().strip())
        return normalized
