"""Cryptographically hash-chained append-only audit log."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from services.db.models import AuditEventRow

GENESIS_HASH = "0" * 64


def _utc_iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _compute_event_hash(
    prev_hash: str,
    run_id: str,
    event_type: str,
    actor: str,
    payload_json: dict[str, Any],
    created_at: datetime,
) -> str:
    canonical = json.dumps(
        {
            "prev": prev_hash,
            "run_id": run_id,
            "event_type": event_type,
            "actor": actor,
            "payload": payload_json,
            "created_at": _utc_iso(created_at),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def append_audit_event(
    session: AsyncSession,
    run_id: str,
    event_type: str,
    actor: str,
    payload: dict[str, Any] | None = None,
    input_sha256: str | None = None,
) -> AuditEventRow:
    """Append an immutable audit event linked to the previous event hash for this run."""
    last = await session.scalar(
        select(AuditEventRow)
        .where(AuditEventRow.run_id == run_id)
        .order_by(AuditEventRow.seq_id.desc())
        .limit(1)
    )
    prev_hash = last.event_hash if last is not None else GENESIS_HASH
    now = datetime.now(timezone.utc)
    payload_data = payload or {}
    event_hash = _compute_event_hash(prev_hash, run_id, event_type, actor, payload_data, now)

    row = AuditEventRow(
        run_id=run_id,
        event_type=event_type,
        actor=actor,
        input_sha256=input_sha256,
        payload_json=payload_data,
        prev_event_hash=prev_hash,
        event_hash=event_hash,
        created_at=now,
    )
    session.add(row)
    await session.flush()
    return row


async def verify_run_audit_chain(session: AsyncSession, run_id: str) -> tuple[bool, int]:
    """Recompute and verify every event_hash in a run's audit timeline."""
    rows = (
        await session.scalars(
            select(AuditEventRow).where(AuditEventRow.run_id == run_id).order_by(AuditEventRow.seq_id.asc())
        )
    ).all()
    expected_prev = GENESIS_HASH
    for row in rows:
        if row.prev_event_hash != expected_prev:
            return False, len(rows)
        recomputed = _compute_event_hash(
            row.prev_event_hash,
            row.run_id,
            row.event_type,
            row.actor,
            row.payload_json,
            row.created_at,
        )
        if recomputed != row.event_hash:
            return False, len(rows)
        expected_prev = row.event_hash
    return True, len(rows)
