"""Offline GSTIN Mod-36, UoM conversion, fuzzy matching, bundle validation, and GSP checks."""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Any

import httpx

from dockflow_contracts.models import PurchaseOrderDTO, ValidationIssue
from dockflow_contracts.protocols import GSPProvider

_GSTIN_REGEX = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_MOD36_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

_UOM_FACTORS: dict[tuple[str, str], Decimal] = {
    ("EA", "EA"): Decimal("1"),
    ("NOS", "EA"): Decimal("1"),
    ("PCS", "EA"): Decimal("1"),
    ("KG", "KG"): Decimal("1"),
    ("KGS", "KG"): Decimal("1"),
    ("TO", "KG"): Decimal("1000"),
    ("MT", "KG"): Decimal("1000"),
    ("KG", "TO"): Decimal("0.001"),
}


class GspUnavailableError(RuntimeError):
    """Raised when GSP API times out or returns 5xx -> triggers VALIDATION_PENDING."""


def validate_gstin_checksum(gstin: str | None) -> bool:
    """Offline regex + Mod-36 check digit verification for Indian GSTIN."""
    cleaned = (gstin or "").strip().upper()
    if not _GSTIN_REGEX.match(cleaned):
        return False

    total = 0
    for idx, ch in enumerate(cleaned[:14]):
        product = _MOD36_CHARS.index(ch) * (2 if idx % 2 else 1)
        total += product // 36 + product % 36

    expected = _MOD36_CHARS[(36 - total % 36) % 36]
    return expected == cleaned[14]


def convert_uom(qty: Decimal, from_uom: str, to_uom: str) -> Decimal | None:
    """Convert quantity between compatible logistics units of measure."""
    src = from_uom.strip().upper()
    dst = to_uom.strip().upper()
    if src == dst:
        return qty
    factor = _UOM_FACTORS.get((src, dst))
    return qty * factor if factor is not None else None


def description_similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower().strip(), b.lower().strip()).ratio()


class MockGspProvider:
    """In-process Mock GSP for local E2E runs without external GSP credentials."""

    async def get_ewb_details(self, ewb_number: str) -> dict[str, Any]:
        if ewb_number == "341008929999":
            return {"ewbNo": ewb_number, "status": "CNL", "vehicleNo": "MH12AB9999", "totalValue": 120000}
        if ewb_number == "000000000503":
            raise GspUnavailableError("Simulated GSP 503 outage")
        return {
            "ewbNo": ewb_number,
            "status": "ACT",
            "fromGstin": "27AABCU9603R1ZN",
            "toGstin": "27AAACA1234A1ZK",
            "vehicleNo": "MH12AB1234",
            "totalValue": 250000.0,
        }


class HttpGspProvider:
    """HTTP GSP adapter (talks to Mock GSP server or configured ClearTax/MastersIndia gateway)."""

    def __init__(self, base_url: str | None = None) -> None:
        self.base_url = (base_url or os.getenv("GSP_BASE_URL", "http://localhost:8081")).rstrip("/")

    async def get_ewb_details(self, ewb_number: str) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(f"{self.base_url}/gsp/v1/ewaybill/{ewb_number}")
                if resp.status_code >= 500:
                    raise GspUnavailableError(f"GSP server error {resp.status_code}")
                if resp.status_code == 404:
                    return {"ewbNo": ewb_number, "status": "NOT_FOUND"}
                resp.raise_for_status()
                return resp.json()
        except httpx.HTTPError as exc:
            raise GspUnavailableError(f"GSP unreachable: {exc}") from exc


class ComplianceEngine:
    """Validates extracted documents against GSTIN rules, GSP EWB API, and PO tolerances."""

    def __init__(self, gsp_provider: GSPProvider | None = None, ewb_threshold_inr: Decimal = Decimal("50000")) -> None:
        self._gsp = gsp_provider
        self._ewb_threshold_inr = ewb_threshold_inr

    async def validate_bundle(
        self,
        extracted: dict[str, Any],
        po: PurchaseOrderDTO | None,
        existing_challan_gr: str | None = None,
    ) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []

        if existing_challan_gr:
            issues.append(
                ValidationIssue(
                    rule_code="DUPLICATE_CHALLAN",
                    result="FAIL",
                    message=f"Challan already posted under {existing_challan_gr}",
                    details={"existing_gr": existing_challan_gr},
                )
            )

        gstin = extracted.get("supplier_gstin") or extracted.get("from_gstin")
        if gstin:
            valid_gstin = validate_gstin_checksum(gstin)
            issues.append(
                ValidationIssue(
                    rule_code="GSTIN_CHECKSUM",
                    result="PASS" if valid_gstin else "FAIL",
                    message="Valid GSTIN checksum" if valid_gstin else f"Invalid GSTIN checksum: {gstin}",
                )
            )

        if po is None:
            issues.append(
                ValidationIssue(
                    rule_code="PO_EXISTS",
                    result="FAIL",
                    message="Purchase Order not found or not linked",
                )
            )
        else:
            if po.status not in ("RELEASED", "PARTIAL"):
                issues.append(
                    ValidationIssue(
                        rule_code="PO_STATUS",
                        result="FAIL",
                        message=f"PO {po.po_number} status is {po.status}, expected RELEASED/PARTIAL",
                    )
                )
            else:
                issues.append(ValidationIssue(rule_code="PO_EXISTS", result="PASS", message=f"PO {po.po_number} active"))

            if gstin and po.vendor_gstin and gstin.upper() != po.vendor_gstin.upper():
                issues.append(
                    ValidationIssue(
                        rule_code="VENDOR_GSTIN_MATCH",
                        result="FAIL",
                        message=f"Document GSTIN {gstin} does not match PO vendor GSTIN {po.vendor_gstin}",
                    )
                )

            for line in extracted.get("line_items", []) or []:
                raw_qty = Decimal(str(line.get("quantity", 0)))
                line_uom = str(line.get("uom") or "EA")
                matched = next(
                    (
                        i
                        for i in po.items
                        if i.material_code == line.get("material_code")
                        or (i.supplier_material_no and i.supplier_material_no == line.get("material_code"))
                    ),
                    None,
                )
                fuzzy_used = False
                if matched is None and line.get("description"):
                    best = max(
                        ((description_similarity(str(line["description"]), i.description), i) for i in po.items),
                        key=lambda pair: pair[0],
                        default=(0.0, None),
                    )
                    if best[0] >= 0.50 and best[1] is not None:
                        matched = best[1]
                        fuzzy_used = True

                if matched is None:
                    issues.append(
                        ValidationIssue(
                            rule_code="MATERIAL_MATCH",
                            result="FAIL",
                            message=f"Line '{line.get('description') or line.get('material_code')}' not found on PO {po.po_number}",
                        )
                    )
                    continue

                if fuzzy_used:
                    issues.append(
                        ValidationIssue(
                            rule_code="MATERIAL_FUZZY_MATCH",
                            result="WARNING",
                            message=f"Fuzzy matched '{line.get('description')}' to {matched.material_code}",
                        )
                    )

                converted_qty = convert_uom(raw_qty, line_uom, matched.uom)
                if converted_qty is None:
                    issues.append(
                        ValidationIssue(
                            rule_code="UOM_MISMATCH",
                            result="FAIL",
                            message=f"Cannot convert {line_uom} to PO unit {matched.uom}",
                        )
                    )
                    continue

                max_allowed = matched.open_qty * (Decimal("1") + matched.over_delivery_tol_pct / Decimal("100"))
                in_tol = converted_qty <= max_allowed
                issues.append(
                    ValidationIssue(
                        rule_code="QTY_TOLERANCE",
                        result="PASS" if in_tol else "FAIL",
                        message=(
                            f"Qty {converted_qty} {matched.uom} within limit {max_allowed}"
                            if in_tol
                            else f"Qty {converted_qty} {matched.uom} exceeds open PO limit {max_allowed}"
                        ),
                    )
                )

        if self._gsp and (ewb_no := extracted.get("ewb_number")):
            total_val = Decimal(str(extracted.get("total_value", self._ewb_threshold_inr)))
            if total_val >= self._ewb_threshold_inr:
                try:
                    ewb_details = await self._gsp.get_ewb_details(str(ewb_no))
                    active = ewb_details.get("status") == "ACT"
                    expired = False
                    if valid_upto := ewb_details.get("validUpto"):
                        try:
                            exp_dt = datetime.fromisoformat(str(valid_upto).replace("Z", "+00:00"))
                            expired = exp_dt < datetime.now(timezone.utc)
                        except ValueError:
                            pass
                    if not active or expired:
                        issues.append(
                            ValidationIssue(
                                rule_code="EWB_EXPIRED" if expired else "EWB_INACTIVE",
                                result="FAIL",
                                message="E-Way Bill expired" if expired else f"E-Way Bill status is {ewb_details.get('status')}",
                                details=ewb_details,
                            )
                        )
                    else:
                        doc_veh = re.sub(r"[^A-Z0-9]", "", str(extracted.get("vehicle_number") or "").upper())
                        gsp_veh = re.sub(r"[^A-Z0-9]", "", str(ewb_details.get("vehicleNo") or "").upper())
                        if doc_veh and gsp_veh and doc_veh != gsp_veh:
                            issues.append(
                                ValidationIssue(
                                    rule_code="VEHICLE_MISMATCH",
                                    result="FAIL",
                                    message=f"Document vehicle {doc_veh} differs from EWB vehicle {gsp_veh}",
                                    details=ewb_details,
                                )
                            )
                        else:
                            issues.append(
                                ValidationIssue(
                                    rule_code="GSP_EWB_ACTIVE",
                                    result="PASS",
                                    message="E-Way Bill active and vehicle verified",
                                    details=ewb_details,
                                )
                            )
                except GspUnavailableError as exc:
                    issues.append(
                        ValidationIssue(
                            rule_code="GSP_UNAVAILABLE",
                            result="PENDING",
                            message=str(exc),
                        )
                    )

        return issues

    def validate_run_group_consistency(self, payloads: list[dict[str, Any]]) -> list[ValidationIssue]:
        """Cross-validate vehicle number and document references across a multi-doc bundle."""
        issues: list[ValidationIssue] = []
        vehicles = {
            re.sub(r"[^A-Z0-9]", "", str(p["vehicle_number"]).upper())
            for p in payloads
            if p.get("vehicle_number")
        }
        if len(vehicles) > 1:
            issues.append(
                ValidationIssue(
                    rule_code="VEHICLE_BUNDLE_MISMATCH",
                    result="FAIL",
                    message=f"Conflicting vehicle numbers in bundle: {sorted(vehicles)}",
                )
            )
        return issues
