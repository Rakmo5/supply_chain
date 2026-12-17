# 05 — Validation, Compliance & ERP / CRM Ledger Integration

## 1. Step 5: Validation & Compliance Engine

Every document passing Confidence Gating runs through deterministic validation checks (persisted to `validations`):

### 1.1 Step 5a — Purchase Order & Vendor Verification
- Look up `po_number` via the active **`ERPConnector`** (by default, queries the **Standalone Supply Chain CRM** `purchase_orders` + `po_items` + `vendors` tables in Postgres; if SAP mode is enabled, queries `API_PURCHASEORDER_PROCESS_SRV` / `API_INBOUND_DELIVERY_SRV`).
- Confirm PO exists, status is `RELEASED` or `PARTIAL`, open quantity > 0, and extracted `supplier_gstin` matches the PO vendor's GSTIN.

### 1.2 Step 5b — Line-Item, UoM, Tolerance & Duplicate Checks
1. **Material Matching**: Exact `material_code` -> `supplier_material_no` -> Postgres `pg_trgm` fuzzy description match (`similarity >= 0.45`, flagged `WARNING` for confirmation if fuzzy).
2. **UoM Conversion**: Normalize and convert extracted UoM to PO order unit.
3. **Over-Delivery Tolerance**: `max_allowed = open_qty * (1 + COALESCE(po_item.over_delivery_tol_pct, config_tol_pct) / 100.0)`. Exceeding raises `QTY_OUT_OF_TOLERANCE`.
4. **Duplicate Challan**: Rejects if `(challan_number, vendor_gstin)` already exists on a `POSTED` Goods Receipt.

### 1.3 Step 5c — Offline GSTIN + QR + GSP E-Way Bill Verification
1. **Applicability Gate**: Enforce when consignment value `>= ₹50,000` (configurable).
2. **Offline Pre-Checks**: Verify 12-digit EWB, Mod-36 GSTIN checksums on `from_gstin`/`to_gstin`, and **QR-vs-OCR self-consistency** before calling GSP.
3. **GSP API + Cache + Backoff**:
   - Check `gsp_ewb_cache` (15-min TTL).
   - Verify active status (`ACT`), non-expired `valid_upto`, matching `vehicle_number`, matching `from_gstin`/`to_gstin`, and consistent total value.
   - **GSP Outage Handling**: Set `status = 'VALIDATION_PENDING'` and schedule a delayed **Dramatiq retry** (`5m -> 15m -> 30m`) rather than blind approval.

### 1.4 Cross-Document Bundle & Fleet Consistency
- Reconciles all documents in `run_groups`: `Challan.vehicle_number == EWB.vehicle_number == LR.vehicle_number` and `Challan.challan_number == EWB.document_number`.
- Cross-references `shipments.vehicle_number` so live GPS arrival status appears alongside validation results.

---

## 2. Step 7: Pluggable `ERPConnector` (CRM Default + Optional SAP)

```python
class ERPConnector(Protocol):
    async def get_purchase_order(self, po_number: str) -> PurchaseOrderDTO | None: ...
    async def check_existing_gr(self, idempotency_key: str, challan_no: str) -> str | None: ...
    async def post_goods_receipt(self, payload: GRPayload) -> PostingResult: ...
    async def attach_original(self, gr_ref: str, blob_uri: str, content: bytes) -> None: ...
```

### 2.1 Default Connector: `LocalCrmLedgerConnector` (Decision 1A)
Zero external ERP needed:
1. Inside a single Postgres transaction:
   - Generates `GR-YYYYMMDD-XXXX`, inserts `goods_receipts` & `gr_items`.
   - Increments `po_items.received_qty` and updates `purchase_orders.status` (`PARTIAL` / `CLOSED`).
   - Increments `materials.stock_on_hand`.
   - Marks linked `shipments.status = 'RECEIVED'`.
   - If optional external ERP sync is enabled, writes an `erp_sync_outbox` record (`PENDING`).
2. Updates `runs.status = 'POSTED'` and appends a hash-chained `audit_events` record.

### 2.2 Optional Enterprise Adapters (Drop-In Sync)
When an enterprise wants **SAP S/4HANA**, **SAP ECC**, or **Odoo** synced automatically from `erp_sync_outbox`:

1. **`S4HanaODataConnector`**:
   - Handles `x-csrf-token: Fetch` + session cookies.
   - Posts Inbound Delivery PGR (`API_INBOUND_DELIVERY_SRV`) or Direct PO Goods Receipt Movement Type `101` (`API_MATERIAL_DOCUMENT_SRV`).
   - Executes **Steps 7a -> 7b -> 7c as a Saga**: if `7a` (GR post) succeeds and `7b` (LR/vehicle update) or `7c` (`API_CV_ATTACHMENT_SRV`) fails, marks `POSTED_FOLLOWUP_PENDING` and retries follow-ups via Dramatiq—**never** auto-reverses movement `102`.
2. **`SapEccRfcConnector`**: Optional `PyRFC` (`BAPI_GOODSMVT_CREATE`) for legacy ECC 6.0.
3. **`MockSapODataServer`**: Included in `docker-compose.yml` for local testing of SAP OData sync, CSRF tokens, and idempotency without an SAP license.

### 2.3 Dry-Run Mode
Setting `dry_run = true` runs the entire extraction, compliance, AI brief, and validation flow, logs the exact GR / SAP OData payload to `audit_events`, and finishes in `DRY_RUN_PASSED` without mutating inventory or external ERPs.
