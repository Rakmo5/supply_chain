"""Multi-Organization & 3-Party (BUYER / SELLER / TRANSPORTER) Authorization Policies."""

from __future__ import annotations

from fastapi import HTTPException, status

from dockflow_contracts.models import Principal
from services.db.models import PurchaseOrderRow, RunRow, ShipmentRow


def is_platform_admin(principal: Principal) -> bool:
    return principal.org_type == "PLATFORM_ADMIN"


def run_participant_org_ids(run: RunRow) -> list[str]:
    return [oid for oid in (run.buyer_org_id, run.seller_org_id, run.transporter_org_id, run.created_by_org_id) if oid]


def can_access_run(principal: Principal, run: RunRow) -> bool:
    if is_platform_admin(principal):
        return True
    return principal.org_id in run_participant_org_ids(run)


def assert_can_access_run(principal: Principal, run: RunRow) -> None:
    if not can_access_run(principal, run):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization does not have access to this run")


def can_access_po(principal: Principal, po: PurchaseOrderRow) -> bool:
    if is_platform_admin(principal):
        return True
    # Transporters NEVER see commercial PO pricing/items
    if principal.org_type == "TRANSPORTER":
        return False
    return principal.org_id in (po.buyer_org_id, po.seller_org_id)


def can_access_shipment(principal: Principal, shipment: ShipmentRow) -> bool:
    if is_platform_admin(principal):
        return True
    return principal.org_id in (shipment.buyer_org_id, shipment.seller_org_id, shipment.transporter_org_id)


def require_org_types(principal: Principal, *allowed: str) -> None:
    if is_platform_admin(principal):
        return
    if principal.org_type not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Action restricted to organization types: {', '.join(allowed)}",
        )


def require_roles(principal: Principal, *allowed: str) -> None:
    if is_platform_admin(principal):
        return
    if principal.role not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Action restricted to roles: {', '.join(allowed)}",
        )
