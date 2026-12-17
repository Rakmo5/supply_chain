"""Offline GSTIN Mod-36, EWB compliance, and PO tolerance rules engine."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from dockflow_contracts.models import PurchaseOrderDTO, ValidationIssue
from dockflow_contracts.protocols import GSPProvider

_GSTIN_REGEX = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_MOD36_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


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


class ComplianceEngine:
    """Validates extracted documents against GSTIN rules, GSP EWB API, and PO tolerances."""

    def __init__(self, gsp_provider: GSPProvider | None = None) -> None:
        self._gsp = gsp_provider

    async def validate_bundle(
        self,
        extracted: dict[str, Any],
        po: PurchaseOrderDTO | None,
    ) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []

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
            return issues

        if po.status not in ("RELEASED", "PARTIAL"):
            issues.append(
                ValidationIssue(
                    rule_code="PO_STATUS",
                    result="FAIL",
                    message=f"PO {po.po_number} status is {po.status}, expected RELEASED/PARTIAL",
                )
            )

        for line in extracted.get("line_items", []) or []:
            qty = Decimal(str(line.get("quantity", 0)))
            matched = next((i for i in po.items if i.material_code == line.get("material_code")), None)
            if not matched:
                issues.append(
                    ValidationIssue(
                        rule_code="MATERIAL_MATCH",
                        result="FAIL",
                        message=f"Material {line.get('material_code')} not found on PO {po.po_number}",
                    )
                )
                continue

            max_allowed = matched.open_qty * (Decimal("1") + matched.over_delivery_tol_pct / Decimal("100"))
            in_tol = qty <= max_allowed
            issues.append(
                ValidationIssue(
                    rule_code="QTY_TOLERANCE",
                    result="PASS" if in_tol else "FAIL",
                    message=(
                        f"Qty {qty} within limit {max_allowed}"
                        if in_tol
                        else f"Qty {qty} exceeds open PO limit {max_allowed}"
                    ),
                )
            )

        if self._gsp and (ewb_no := extracted.get("ewb_number")):
            ewb_details = await self._gsp.get_ewb_details(str(ewb_no))
            active = ewb_details.get("status") == "ACT"
            issues.append(
                ValidationIssue(
                    rule_code="GSP_EWB_ACTIVE",
                    result="PASS" if active else "FAIL",
                    message="E-Way Bill active" if active else "E-Way Bill inactive or expired",
                    details=ewb_details,
                )
            )

        return issues
