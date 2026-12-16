# 04 — Document Intake & AI Extraction Pipeline

## 1. Step 1: Multi-Channel Intake & Preprocessing

### 1.1 Supported Intake Channels
| Channel | Adapter | Metadata Captured |
| :--- | :--- | :--- |
| **Email** | IMAP IDLE / Microsoft Graph delta poller on `grn@company.com` | `message_id`, `from_email`, `subject`, `body_excerpt`, `received_at` |
| **WhatsApp** | Meta WhatsApp Cloud API Webhook (`/v1/intake/whatsapp`) | `sender_phone`, `wa_message_id`, `media_id`, mapped `transporter_id` / `warehouse_user` |
| **Upload Portal** | Authenticated `POST /v1/intake/upload` (multipart/form-data) | `uploaded_by`, `plant`, `dry_run` flag, optional `po_hint` |
| **Warehouse Scanner** | Watchdog daemon on SMB/SFTP drop folder -> `POST /v1/intake/upload` | `scanner_id`, `dock_gate`, `plant` |

### 1.2 Deduplication & Immutable Storage
1. Stream incoming bytes and compute **SHA-256** digest.
2. Query `documents.sha256`.
   - If an exact match exists and its run is not `REJECTED`/`FAILED`, create a lightweight `runs` record with `status = 'DUPLICATE_LINKED'`, `parent_run_id = <existing_run_id>`, and emit an audit event. Do **not** re-extract or re-post.
3. Upload original binary to MinIO/S3 at `s3://dockflow-originals/{yyyy}/{mm}/{dd}/{run_group_id}/{sha256}.{ext}` with **Object Lock (COMPLIANCE/GOVERNANCE)** enabled.

### 1.3 Image Preprocessing & Format Normalization (OpenCV + `pypdfium2`)
Warehouse scans and WhatsApp photos frequently arrive skewed, shadowed, or rotated. Before OCR:
1. **PDF Rasterization**: Render PDF pages at `300 DPI` via `pypdfium2` (also extract native PDF text layer if present—skip heavy OCR if digital text density is high).
2. **Orientation & Deskew**: Detect 0°/90°/180°/270° rotation via PaddleOCR angle classifier (`use_angle_cls=True`) and deskew fine tilt (`±15°`) using Hough/minAreaRect.
3. **Thermal & Dot-Matrix Enhancement** (crucial for Lorry Receipts): CLAHE contrast normalization + gentle bilateral denoise (preserving thin dot-matrix strokes; avoid aggressive binary thresholding before neural OCR).

---

## 2. Step 2: Page-Level Classification & Bundle Splitting

A single PDF or WhatsApp photo batch often bundles multiple logistics documents (e.g., Page 1: Delivery Challan, Page 2: E-Way Bill, Page 3: LR Copy).

### 2.1 Classification Cascade (Per Page)
1. **Tier 0 — QR / Barcode Probe (`pyzbar` + `zxing-cpp`)**:
   - Decodes E-Way Bill / GST e-Invoice QR payloads directly -> classifies as `EWAY_BILL` (confidence `0.99`) when EWB schema keys match.
2. **Tier 1 — Fast Heuristic Rules**:
   - Regex patterns on native/OCR text:
     - `E-Way Bill No` + 12-digit numeric -> `EWAY_BILL`
     - `Lorry Receipt` / `LR No` / `Consignment Note` / `G.C. Note` -> `LORRY_RECEIPT`
     - `Bill of Lading` / `B/L No` / `Vessel` / `Port of Loading` -> `BILL_OF_LADING`
     - `Delivery Challan` / `Challan No` / `DC No` -> `DELIVERY_CHALLAN`
3. **Tier 2 — Zero-Shot LLM/VLM Page Classifier**:
   - Triggered only when Tier 0 & Tier 1 yield `UNKNOWN` or conflicting signals. Returns `(doc_type, confidence, rationale)`.

### 2.2 Bundle Grouping (`run_groups`)
- Consecutive pages classified as the same document type without a new header document number are grouped into one logical `documents` row (`page_range = "1-2"`).
- Distinct document types within the same upload share a `group_id` in `run_groups` so Step 5 can run **Cross-Document Bundle Validation**.

---

## 3. Step 3: 3-Tier Open-Source Extraction Cascade

Rather than paying per page for SAP Document AI, DockFlow uses a progressive open-source pipeline:

```text
Page Image / PDF
   ├──► Tier 0: QR Decoder + Digital PDF Text (0 ms GPU, 100% deterministic)
   ├──► Tier 1: IBM Docling (Layout + TableFormer) + PaddleOCR (CPU-friendly, emits BBoxes)
   └──► Tier 2: VLM / Structured LLM (Qwen2.5-VL / Ollama / OpenAI-compat + Pydantic)
                  └── Called when Tier 1 table/field confidence < threshold or handwriting/unseen layout
```

### 3.1 Canonical Pydantic Extraction Schemas

#### A. Delivery Challan (`schema_version = "challan.v1"`)
```python
class ChallanLineItem(BaseModel):
    line_no: int | None
    material_code: str | None
    description: str
    hsn_code: str | None
    quantity: Decimal
    uom: str
    batch_number: str | None

class DeliveryChallanPayload(BaseModel):
    challan_number: str
    challan_date: date
    supplier_name: str
    supplier_gstin: str | None
    po_number: str | None
    delivery_number: str | None
    vehicle_number: str | None
    transporter_name: str | None
    line_items: list[ChallanLineItem]
```

#### B. E-Way Bill (`schema_version = "ewb.v1"`)
```python
class EWayBillLineItem(BaseModel):
    hsn_code: str
    quantity: Decimal | None
    taxable_value: Decimal | None

class EWayBillPayload(BaseModel):
    ewb_number: str  # 12 digits
    generated_date: datetime | None
    valid_until_date: datetime | None
    from_gstin: str
    to_gstin: str
    document_number: str
    vehicle_number: str | None
    transporter_id: str | None
    total_value: Decimal
    line_items: list[EWayBillLineItem]
```

#### C. Lorry Receipt (`schema_version = "lr.v1"`)
```python
class LRLineItem(BaseModel):
    package_count: int | None
    weight_kg: Decimal | None
    description: str

class LorryReceiptPayload(BaseModel):
    lr_number: str
    lr_date: date | None
    consignor: str
    consignee: str
    vehicle_number: str | None
    transporter_name: str
    origin: str | None
    destination: str | None
    freight_amount: Decimal | None
    line_items: list[LRLineItem]
```

#### D. Bill of Lading (`schema_version = "bl.v1"`)
```python
class BLLineItem(BaseModel):
    packages: int | None
    gross_weight_kg: Decimal | None
    description: str

class BillOfLadingPayload(BaseModel):
    bl_number: str
    vessel_or_voyage: str | None
    shipper: str
    consignee: str
    port_of_loading: str | None
    port_of_discharge: str | None
    container_numbers: list[str]
    line_items: list[BLLineItem]
```

### 3.2 Bounding-Box Provenance
Every extracted field emits normalized coordinates `[x1, y1, x2, y2]` (0..1 relative to page dimensions) and `page_number` inside `extractions.bounding_boxes_json`. This allows the Review UI to highlight and auto-pan directly to the source text on click—matching or exceeding SAP DOX UX.

---

## 4. Deterministic Normalization Rules

| Field | Normalization Rule | Example |
| :--- | :--- | :--- |
| **Dates** | Parse `DD/MM/YYYY`, `DD-MMM-YY`, `YYYY-MM-DD` -> ISO-8601 `YYYY-MM-DD` (India locale day-first) | `16/12/2026` -> `2026-12-16` |
| **Vehicle Number** | Uppercase, strip spaces/hyphens/dots, fix common OCR confusions (`O`->`0` in digit slots, `I`->`1`) | `mh-12 ab 1234` -> `MH12AB1234` |
| **GSTIN** | Uppercase, strip whitespace, length 15 check, Mod-36 checksum verification | `27aabcu9603r1zm` -> `27AABCU9603R1ZM` |
| **EWB Number** | Strip non-digits, assert 12 digits | `3410 0892 1123` -> `341008921123` |
| **UoM** | Map supplier aliases (`NOS`, `PCS`, `UNITS` -> `EA`; `KGS`, `KG` -> `KG`; `MTS` -> `TO`) | `NOS` -> `EA` |
| **Quantities** | Strip thousand separators, convert to `Decimal` | `1,250.00` -> `1250.00` |

---

## 5. Step 4: Confidence Scoring & Gating

Each field receives a composite confidence score combining:
- OCR character probability (`PaddleOCR` mean char score)
- Cross-tier agreement (QR == OCR or Tier 1 == Tier 2 boosts confidence to `>= 0.96`; disagreement drops to `<= 0.55`)
- Format/regex validity (e.g., valid Mod-36 GSTIN or valid Indian plate regex).

**Gating Decision**:
1. Load `confidence.critical_fields` and `confidence.non_critical_default` from `config_rules` for the run's `plant`.
2. If **any critical field** (`po_number` or `delivery_number`, `quantity`, `material_code`, `vehicle_number`, `ewb_number`) is below threshold, OR any handwritten LR flag is detected:
   - Transition run to `IN_REVIEW`.
   - Create an `exceptions` row (`reason_code = 'LOW_CONFIDENCE'`).
3. When a human corrects fields in the UI, save `corrected_payload_json`, `corrected_by`, `corrected_at`, and queue the sample for Golden Eval export.
