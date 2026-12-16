# 05 — Validation, Compliance & SAP Integration

## 1. Step 5: Validation & Compliance Engine

Every document passing Confidence Gating (or returned from Human Review) executes the deterministic Validation Suite. Each rule persists a row in `validations` (`PASS`, `FAIL`, `WARNING`, `SKIPPED`, `PENDING`).

### 1.1 Step 5a — SAP PO & Inbound Delivery Lookup
1. **Supplier Match**: Map extracted `supplier_gstin` via `sap_vendor_gstin_map` (or SAP Business Partner lookup) to `vendor_number`. Confirm `PO.Supplier == mapped_vendor` (if GSTIN is present).
2. **PO Lookup**: Query `API_PURCHASEORDER_PROCESS_SRV` (`A_PurchaseOrder` + `to_PurchaseOrderItem`):
   - Confirm PO exists, release status is released (`PurchasingDocumentDeletionCode == ''`, release not blocked), and open quantity > 0.
3. **Inbound Delivery Resolution**:
   - If `delivery_number` is extracted, query `API_INBOUND_DELIVERY_SRV` (`A_InbDeliveryHeader` + `to_DeliveryDocumentItem`).
   - If only `po_number` is extracted, query open inbound deliveries referencing that PO.
   - If no open inbound delivery exists: check `config_rules['posting.allow_direct_po_gr']` — either allow direct PO Goods Receipt (`101`) or raise `NO_INBOUND_DELIVERY` exception.

### 1.2 Step 5b — Line-Item, Tolerance & Duplicate Checks
1. **Material Matching Cascade**:
   - Exact match on `POItem.Material`
   - Exact match on `POItem.SupplierMaterialNumber`
   - Fallback: Postgres `pg_trgm` `similarity(description, sap_material_cache.description) >= 0.45` (if matched via fuzzy fallback, mark `WARNING` or route to review depending on plant strictness).
2. **UoM Conversion**: Convert extracted UoM to PO order/base unit using SAP material alternate UoM factors; fail with `UOM_MISMATCH` if incompatible.
3. **Quantity Tolerance**:
   - `max_allowed = open_qty * (1 + COALESCE(po_item.over_delivery_tol_pct, config.over_delivery_pct) / 100.0)`
   - Fail with `QTY_OUT_OF_TOLERANCE` if `extracted_qty > max_allowed`.
4. **Duplicate Challan Detection**:
   - Query historical `extractions` + `runs` where `challan_number` + `supplier_gstin` matches and status is `POSTED` or `POSTED_FOLLOWUP_PENDING` -> fail with `DUPLICATE_CHALLAN`.

### 1.3 Step 5c — Offline GSTIN + QR + GSP E-Way Bill Compliance
> **Open-Source Improvement**: Run offline checks *before* calling external paid GSP APIs.

1. **Applicability Gate**: Skip EWB check only if document value < `config_rules['ewb.mandatory_threshold_inr']` (default ₹50,000) and plant rule allows exemption.
2. **Offline Checks**:
   - Validate 12-digit EWB format, 15-char `from_gstin` and `to_gstin` via **Mod-36 checksum**.
   - If EWB QR was decoded in Step 2, verify QR `ewb_number`, `from_gstin`, and `doc_number` match OCR text.
3. **GSP API Check (with Redis/Postgres Cache & Circuit Breaker)**:
   - Check `gsp_ewb_cache` (TTL: 15 minutes).
   - On miss, call configured `GSPProvider.get_ewb_details(ewb_number)` (adapters: `ClearTaxAdapter`, `MastersIndiaAdapter`, `CygnetAdapter`, `MockGSPAdapter`).
   - Verify:
     - `status == 'ACT'` (Active) -> else `EWB_CANCELLED` / `EWB_INACTIVE`
     - `valid_upto > NOW()` -> else `EWB_EXPIRED`
     - Normalized `vehicle_no == extracted.vehicle_number` -> else `VEHICLE_MISMATCH`
     - `from_gstin == supplier_gstin` and `to_gstin == plant_gstin` -> else `GSTIN_MISMATCH`
     - `total_value` within ±1% / rounding tolerance -> else `VALUE_MISMATCH`
   - **GSP Outage Resilience**: On HTTP 5xx / timeout after short retry, transition run to **`VALIDATION_PENDING`** (not blind approval!). Temporal sleeps with exponential backoff (5m -> 15m -> 30m) and re-validates automatically when GSP recovers.

### 1.4 Cross-Document Bundle Validation (`run_groups`)
When multiple documents share a `group_id` (e.g., Challan + EWB + LR):
- Verify all documents with a `vehicle_number` normalize to the same plate (`VEHICLE_BUNDLE_MISMATCH`).
- Verify `Challan.challan_number == EWB.document_number` (`DOC_NUM_BUNDLE_MISMATCH`).
- Verify `Challan.total_qty` aligns with `EWB` / `LR` declared quantity/packages (`QTY_BUNDLE_MISMATCH`).

---

## 2. Step 7: SAP Integration & Goods Receipt Saga

### 2.1 Pluggable `ERPConnector` Protocol
```python
class ERPConnector(Protocol):
    async def get_purchase_order(self, po_number: str) -> PurchaseOrderDTO | None: ...
    async def get_inbound_deliveries_by_po(self, po_number: str) -> list[InboundDeliveryDTO]: ...
    async def check_existing_gr_by_idempotency(self, idempotency_key: str, challan_no: str) -> str | None: ...
    async def post_inbound_delivery_pgr(self, delivery_no: str, payload: GRPayload) -> PostingResult: ...
    async def post_direct_po_gr(self, payload: GRPayload) -> PostingResult: ...
    async def update_delivery_logistics_fields(self, delivery_no: str, lr_no: str, vehicle_no: str, transporter: str) -> None: ...
    async def attach_original_document(self, sap_object_type: str, sap_object_key: str, filename: str, content: bytes) -> None: ...
```

**Supported Adapters**:
1. **`S4HanaODataConnector`** *(Production SAP S/4HANA Cloud / On-Prem)*:
   - `GET/POST` with automatic `x-csrf-token: Fetch` + `Set-Cookie` session management.
   - Reads:
     - `API_PURCHASEORDER_PROCESS_SRV`
     - `API_INBOUND_DELIVERY_SRV`
   - Writes:
     - **Path A (Inbound Delivery)**: `POST /sap/opu/odata/sap/API_INBOUND_DELIVERY_SRV;v=0002/PostGoodsReceipt?DeliveryDocument='{delivery_no}'` (action name verified per S/4 release during discovery).
     - **Path B (Direct PO GR 101)**: `POST /sap/opu/odata/sap/API_MATERIAL_DOCUMENT_SRV/A_MaterialDocumentHeader` with `GoodsMovementCode: "01"`, `GoodsMovementType: "101"`, `ReferenceDocument: challan_number`, `DocumentHeaderText: idempotency_key[:25]`, and `to_MaterialDocumentItem`.
     - **Attachments**: `POST /sap/opu/odata/sap/API_CV_ATTACHMENT_SRV/AttachmentContentSet` linked to `BUS2017` (Material Document) or `LIKP` (Inbound Delivery) using `BusinessObjectTypeName` + `LinkedSAPObjectKey`.
2. **`SapEccRfcConnector`** *(Optional SAP ECC 6.0 via `PyRFC`)*:
   - Uses `BAPI_PO_GETDETAIL1`, `BAPI_GOODSMVT_CREATE` (`GOODSMVT_CODE='01'`), `BAPI_TRANSACTION_COMMIT`.
3. **`MockSapODataServer`** *(Built-in Open-Source Sandbox)*:
   - FastAPI service mimicking S/4HANA OData V2 endpoints, enforcing `x-csrf-token` validation, stateful PO open-quantity deduction, idempotent reference checks, and attachment storage.

### 2.2 Transaction Saga (Steps 7a -> 7b -> 7c)

| Step | Action | On Failure |
| :--- | :--- | :--- |
| **Pre-check** | Check `check_existing_gr_by_idempotency(run_id, challan_no)` | If already posted in SAP, reconcile `sap_reference` and proceed to 7b/7c without re-posting! |
| **Dry-Run Gate** | If `runs.dry_run == true` | Log exact OData JSON payload to `audit_events`, set `status = 'DRY_RUN_PASSED'`, stop before SAP write. |
| **7a: Post GR** | Execute `post_inbound_delivery_pgr` or `post_direct_po_gr` | Retry transient HTTP 5xx/429 with backoff; on 4xx business error, move to `EXCEPTION`. |
| **7b: Update Metadata** | Patch LR number (`BillOfLading`), Vehicle No, Transporter (standard or Key User Custom Fields `YY1_VehicleNo_DLH`) | **Do NOT reverse GR!** Set `status = 'POSTED_FOLLOWUP_PENDING'` and schedule Temporal retry. |
| **7c: Attach Original** | Upload PDF/image via `API_CV_ATTACHMENT_SRV` (or store blob URI custom link if policy prohibits binary attachment) | **Do NOT reverse GR!** Set `status = 'POSTED_FOLLOWUP_PENDING'` and retry independently. |

> **Safety Rule**: Movement type `102` (GR reversal) is **never** triggered automatically. Reversals require an explicit supervisor-approved action inside SAP or gated reversal flow.
