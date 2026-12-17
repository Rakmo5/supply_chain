# 09 — Module Boundaries & Clean Inter-Module Interaction

## 1. The Golden Rule of Modularity

**Modules NEVER import each other's internal code or touch each other's database tables directly.**

Every module depends **only** on [`packages/contracts`](../packages/contracts/dockflow_contracts/__init__.py) (`dockflow-contracts`), which contains:
1. **Pydantic v2 DTOs** (`models.py`)
2. **Python `Protocol` Interfaces** (`protocols.py`)
3. **Versioned Async Event Envelopes** (`events.py`)

```text
               ┌──────────────────────────────────────┐
               │       packages/contracts             │
               │ (DTOs + Protocols + EventEnvelope)   │
               └──────────────────┬───────────────────┘
        ┌──────────┬──────────┬───┴───────┬──────────┬──────────┐
        ▼          ▼          ▼           ▼          ▼          ▼
  doclens-ocr  compliance  crm_ledger  erp_adapters ai_ops   fleet_map
  (Shared w/
    NyaAi!)
        └──────────┴──────────┴─────┬─────┴──────────┴──────────┘
                                    ▼
                        services/orchestrator/wiring.py
                        (Dependency Injection + Router)
```

---

## 2. Three Ways Modules Interact Cleanly

### Pattern 1 — Synchronous Calls via `Protocol` + Dependency Injection
Instead of `compliance` importing `crm_ledger` or `s4_odata`, it accepts an `ERPConnector` (or `GSPProvider`) Protocol injected at startup by [`services/orchestrator/wiring.py`](../services/orchestrator/wiring.py).
- Swap `ERP_CONNECTOR=local_crm` <-> `ERP_CONNECTOR=s4_odata` with **zero changes** to validation, AI, or UI code.
- Swap `DOCLENS_MODE=embedded` <-> `DOCLENS_MODE=http` with **zero changes** to intake or compliance.

### Pattern 2 — Asynchronous Events via `EventEnvelope` (Redis Streams / PubSub -> WebSockets)
Every significant state transition emits a versioned `EventEnvelope`:
```json
{
  "event_id": "5b1f0c3a-...",
  "schema_version": "1.0",
  "event_type": "ai_brief.ready",
  "occurred_at": "2026-12-17T07:30:00Z",
  "correlation_id": "9a8e112d-...",
  "run_id": "2c4d9f10-...",
  "plant_code": "1000",
  "producer": "ai-ops",
  "payload": {
    "headline": "Bharat Steel · PO-45001 verified. Truck MH12AB1234 ETA 12 min.",
    "risk_level": "LOW",
    "summary_bullets": ["All compliance and quantity checks passed."]
  }
}
```
- **Workers** subscribe via Redis Streams (at-least-once delivery with retries).
- **Experience UI** subscribes via WebSocket (`/ws/events`) to show instant "New bill arrived" toasts and live map pin updates.

### Pattern 3 — Transactional Outbox for External ERPs (`erp_sync_outbox`)
When posting a Goods Receipt:
1. `LocalCrmLedgerConnector` commits the GR + `erp_sync_outbox` row atomically in Postgres.
2. A background Dramatiq worker drains `erp_sync_outbox` to `S4HanaODataConnector` (or Odoo/ECC) idempotently—so an SAP network hiccup never blocks gate operations.

---

## 3. Reusing `doclens-ocr` Across `supply_chain_CRM` and `NyaAi`

[`packages/doclens-ocr`](../packages/doclens-ocr/doclens_ocr/engine.py) uses the `DomainPack` Protocol:
- `pack_name="logistics"` -> [`LogisticsPack`](../packages/doclens-ocr/doclens_ocr/packs/logistics.py) (Challan, E-Way Bill, LR, B/L)
- `pack_name="nyaya_legal"` -> [`NyayaLegalPack`](../packages/doclens-ocr/doclens_ocr/packs/nyaya_legal.py) (FIR, Court Orders, Judgments, Contracts, Affidavits)

**Two ways `NyaAi` can consume it**:
- **Embedded**: `pip install -e ../../supply_chain_CRM/packages/contracts -e ../../supply_chain_CRM/packages/doclens-ocr`
- **Microservice**: Run `uvicorn doclens_ocr.server:app --port 8090` and `POST /v1/ocr/extract` with `pack_name="nyaya_legal"`.
