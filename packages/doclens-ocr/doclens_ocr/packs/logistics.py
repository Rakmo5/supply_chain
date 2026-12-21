"""Logistics DomainPack for DockFlow (Delivery Challan, E-Way Bill, LR, B/L)."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel, Field

from dockflow_contracts.models import BoundingBox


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
    from_gstin: str = ""
    to_gstin: str = ""
    document_number: str = ""
    vehicle_number: str | None = None
    transporter_id: str | None = None
    total_value: Decimal = Decimal("0")


class LorryReceiptPayload(BaseModel):
    lr_number: str
    lr_date: date | None = None
    consignor: str = ""
    consignee: str = ""
    vehicle_number: str | None = None
    transporter_name: str = ""
    origin: str | None = None
    destination: str | None = None
    freight_amount: Decimal | None = None


class BillOfLadingPayload(BaseModel):
    bl_number: str
    vessel_or_voyage: str | None = None
    shipper: str = ""
    consignee: str = ""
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
_GSTIN_RE = re.compile(r"\b[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
_VEHICLE_RE = re.compile(r"\b([A-Z]{2}[-\s]?\d{1,2}[-\s]?[A-Z]{1,3}[-\s]?\d{3,4})\b")
_DATE_RE = re.compile(r"\b(\d{2}[/-]\d{2}[/-]\d{4}|\d{4}-\d{2}-\d{2})\b")


def _parse_iso_date(raw: str | None) -> str | None:
    if not raw:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(raw.strip(), fmt).date().isoformat()
        except ValueError:
            continue
    return raw


def _find_line_bbox(lines: list[str], needle: str, page: int = 1) -> BoundingBox | None:
    if not lines or not needle:
        return None
    needle_l = needle.lower()
    total = max(len(lines), 1)
    for idx, line in enumerate(lines):
        if needle_l in line.lower():
            y1 = round(idx / total, 3)
            y2 = round(min(1.0, (idx + 1) / total), 3)
            return BoundingBox(page=page, x1=0.05, y1=y1, x2=0.95, y2=y2)
    return None


class LogisticsPack:
    """DomainPack plugin for inbound supply chain documents."""

    name = "logistics"

    def classify_text(self, raw_text: str, qr_payloads: list[dict[str, Any]]) -> tuple[str, float]:
        if any("ewbNo" in q or "EwbNo" in q for q in qr_payloads):
            return "EWAY_BILL", 0.99

        text = raw_text.lower()
        if "e-way bill" in text or "eway bill" in text or ("ewb no" in text and re.search(r"\b\d{12}\b", text)):
            return "EWAY_BILL", 0.94
        if "lorry receipt" in text or re.search(r"\blr\s*(no|number)\b", text) or "consignment note" in text:
            return "LORRY_RECEIPT", 0.92
        if "bill of lading" in text or "port of loading" in text or re.search(r"\bb/l\s*(no|number)\b", text):
            return "BILL_OF_LADING", 0.92
        if "delivery challan" in text or re.search(r"\bchallan\s*(no|number)\b", text):
            return "DELIVERY_CHALLAN", 0.93
        return "UNKNOWN", 0.25

    def get_schema(self, doc_type: str) -> type[BaseModel]:
        return _SCHEMA_MAP.get(doc_type, DeliveryChallanPayload)

    def extract_deterministic(
        self, doc_type: str, raw_text: str, qr_payloads: list[dict[str, Any]]
    ) -> tuple[dict[str, Any], dict[str, float], dict[str, BoundingBox]]:
        """Fast regex + line-item parser providing structured fields, confidences, and bboxes."""
        lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
        data: dict[str, Any] = {}
        conf: dict[str, float] = {}
        bboxes: dict[str, BoundingBox] = {}

        def _set(key: str, val: Any, score: float, needle: str | None = None) -> None:
            if val is None or val == "":
                return
            data[key] = val
            conf[key] = score
            if box := _find_line_bbox(lines, needle or str(val)):
                bboxes[key] = box

        gstins = _GSTIN_RE.findall(raw_text.upper())
        if gstins:
            _set("supplier_gstin" if doc_type == "DELIVERY_CHALLAN" else "from_gstin", gstins[0], 0.95)
            if len(gstins) > 1 and doc_type == "EWAY_BILL":
                _set("to_gstin", gstins[1], 0.94)

        if m := re.search(r"(?:Vehicle\s*(?:No|Number)|Truck\s*No)[:\s#-]*([A-Z0-9 -]{6,15})", raw_text, re.I):
            _set("vehicle_number", m.group(1).strip(), 0.93, m.group(0))
        elif m := _VEHICLE_RE.search(raw_text.upper()):
            _set("vehicle_number", m.group(1), 0.88)

        if m := re.search(r"(?:PO\s*(?:No|Number)|Purchase\s*Order)[:\s#-]*([A-Z0-9-]{4,20})", raw_text, re.I):
            _set("po_number", m.group(1).strip(), 0.94, m.group(0))

        if m := re.search(r"(?:Supplier|Vendor|Consignor)[:\s-]+([^\n]{3,60})", raw_text, re.I):
            key = "consignor" if doc_type == "LORRY_RECEIPT" else "supplier_name"
            _set(key, m.group(1).strip(), 0.88, m.group(0))

        if m := re.search(r"(?:Transporter|Carrier)[:\s-]+([^\n]{3,60})", raw_text, re.I):
            _set("transporter_name", m.group(1).strip(), 0.86, m.group(0))

        if doc_type == "DELIVERY_CHALLAN":
            if m := re.search(r"(?:Challan\s*(?:No|Number)|DC\s*No)[:\s#-]*([A-Z0-9/-]{3,32})", raw_text, re.I):
                _set("challan_number", m.group(1).strip(), 0.94, m.group(0))
            if dm := _DATE_RE.search(raw_text):
                _set("challan_date", _parse_iso_date(dm.group(1)), 0.90, dm.group(1))
            items = self._extract_line_items(lines)
            if items:
                data["line_items"] = items
                conf["quantity"] = 0.92
                conf["material_code"] = 0.91 if items[0].get("material_code") else 0.72
                if box := _find_line_bbox(lines, str(items[0]["description"])):
                    bboxes["line_items"] = box

        elif doc_type == "EWAY_BILL":
            if m := re.search(r"(?:E-?Way\s*Bill\s*No|EWB\s*No)[:\s#-]*(\d{12})", raw_text, re.I):
                _set("ewb_number", m.group(1), 0.96, m.group(0))
            elif m := re.search(r"\b(\d{12})\b", raw_text):
                _set("ewb_number", m.group(1), 0.86)
            if m := re.search(r"(?:Doc(?:ument)?\s*No)[:\s#-]*([A-Z0-9/-]{3,32})", raw_text, re.I):
                _set("document_number", m.group(1).strip(), 0.91, m.group(0))
            if m := re.search(r"(?:Total\s*Value|Taxable\s*Value)[:\s₹Rs.]*([0-9,]+\.?\d*)", raw_text, re.I):
                try:
                    _set("total_value", str(Decimal(m.group(1).replace(",", ""))), 0.90, m.group(0))
                except InvalidOperation:
                    pass
            if m := re.search(r"(?:Valid\s*Until|Valid\s*Upto)[:\s-]*(\d{2}[/-]\d{2}[/-]\d{4}|\d{4}-\d{2}-\d{2})", raw_text, re.I):
                _set("valid_until_date", f"{_parse_iso_date(m.group(1))}T23:59:59Z", 0.89, m.group(0))

        elif doc_type == "LORRY_RECEIPT":
            if m := re.search(r"(?:LR\s*(?:No|Number)|GC\s*No)[:\s#-]*([A-Z0-9/-]{3,32})", raw_text, re.I):
                _set("lr_number", m.group(1).strip(), 0.93, m.group(0))
            if dm := _DATE_RE.search(raw_text):
                _set("lr_date", _parse_iso_date(dm.group(1)), 0.88, dm.group(1))

        elif doc_type == "BILL_OF_LADING":
            if m := re.search(r"(?:B/L\s*(?:No|Number)|Bill\s*of\s*Lading\s*No)[:\s#-]*([A-Z0-9/-]{4,32})", raw_text, re.I):
                _set("bl_number", m.group(1).strip(), 0.93, m.group(0))
            containers = re.findall(r"\b[A-Z]{4}\d{7}\b", raw_text.upper())
            if containers:
                _set("container_numbers", sorted(set(containers)), 0.94, containers[0])

        return data, conf, bboxes

    def _extract_line_items(self, lines: list[str]) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        row_re = re.compile(
            r"^(?:(\d+)\s+)?([A-Z]{2,6}-[A-Z0-9-]+)?\s*([A-Za-z0-9 ,./()-]{3,60}?)\s+(\d+(?:\.\d+)?)\s+(EA|NOS|PCS|KG|KGS|MT|MTS|TO|BOX|UNIT|UNITS)\b",
            re.I,
        )
        for ln in lines:
            if m := row_re.match(ln):
                items.append(
                    {
                        "line_no": int(m.group(1)) if m.group(1) else len(items) + 1,
                        "material_code": m.group(2),
                        "description": m.group(3).strip(" -|"),
                        "quantity": m.group(4),
                        "uom": m.group(5).upper(),
                    }
                )
        return items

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
