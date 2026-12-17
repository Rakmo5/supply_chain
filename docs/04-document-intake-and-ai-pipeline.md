# 04 — Document Intake & Shared AI Extraction Pipeline

## 1. Step 1: Multi-Channel Intake & Instant Event Trigger

### 1.1 Intake Channels
| Channel | Adapter | Highlights |
| :--- | :--- | :--- |
| **Mobile Camera PWA** | Direct camera capture -> `POST /api/v1/intake/upload` | Built into responsive UI for gate clerks & drivers; auto-compresses & uploads |
| **Web Upload Portal** | Drag-and-drop -> `POST /api/v1/intake/upload` | Supports multi-file PDF/image bundles + `dry_run` flag |
| **WhatsApp Cloud API** | Webhook (`/api/v1/intake/whatsapp/webhook`) | Downloads media via `media_id`, maps sender phone to known transporter |
| **Email** | IMAP / MS Graph poller (`grn@company.com`) | Splits attachments as documents, stores sender & email subject metadata |
| **Warehouse Scanner** | Watchdog daemon on shared folder | Posts scans automatically tagged with `scanner_id` & `plant` |

### 1.2 Deduplication, WORM Storage & Real-Time UI Push
1. Stream bytes and compute **SHA-256** digest. If duplicate exists (non-rejected/failed), link via `parent_run_id` with `status = 'DUPLICATE_LINKED'`.
2. Persist immutable original to MinIO/S3 (`Object Lock` enabled).
3. Insert `runs` + `notifications` row and publish `bill.received` on **Redis Pub/Sub** so connected mobile/desktop UIs display a notification **immediately** while OCR runs in the background.
4. Enqueue Dramatiq job `process_inbound_document(run_id)` on Redis Streams.

---

## 2. Step 2 & 3: Powered by Shared `doclens-ocr` Core

All image preprocessing, QR decoding, page-level bundle splitting, OCR, and structured schema mapping run inside **`doclens-ocr`** using `pack_name="logistics"` (see [08 — Shared `doclens-ocr` Spec](08-shared-doclens-ocr-and-ai-ops-spec.md)).

### 2.1 Preprocessing & Bundle Splitting
1. **PDF Rasterization**: `pypdf` extracts native text if digital; `pypdfium2` renders `300 DPI` page images for visual OCR & UI viewer.
2. **OpenCV Cleanup**: Orientation correction (`0°/90°/180°/270°`), fine deskew (`±15°`), and CLAHE + bilateral denoise for faded thermal/dot-matrix Lorry Receipts.
3. **Page-Level Classification & Split**:
   - Tier 0: QR probe (`pyzbar`) -> detects E-Way Bill / e-Invoice QR immediately.
   - Tier 1: Heuristic keyword/regex matcher (`E-Way Bill No`, `Delivery Challan`, `Lorry Receipt`, `Bill of Lading`).
   - Tier 2: Zero-shot LLM page classifier when ambiguous.
   - Consecutive pages of the same doc are grouped (`page_range`), and distinct docs in one PDF share `group_id` in `run_groups` + a linked `shipments` card.

### 2.2 3-Tier Hybrid Extraction Cascade (Decision 4A)
```text
Page Image / PDF
   ├──► Tier 0: QR / Barcode + Digital PDF Text (deterministic)
   ├──► Tier 1: IBM Docling (Layout + TableFormer) + PaddleOCR (CPU, bounding boxes)
   └──► Tier 2: Swappable VLM / LLM Fallback (Ollama local OR Gemini / Groq / OpenAI)
                  └── Enforces strict Pydantic v2 JSON schemas below
```

---

## 3. Canonical Logistics Schemas (`LogisticsPack`)

- **Delivery Challan (`challan.v1`)**: `challan_number`, `challan_date`, `supplier_name`, `supplier_gstin`, `po_number`, `delivery_number`, `vehicle_number`, `transporter_name`, `line_items[]` (`material_code`, `description`, `hsn_code`, `quantity`, `uom`, `batch_number`).
- **E-Way Bill (`ewb.v1`)**: `ewb_number` (12 digits), `generated_date`, `valid_until_date`, `from_gstin`, `to_gstin`, `document_number`, `vehicle_number`, `transporter_id`, `total_value`, `line_items[]` (`hsn_code`, `quantity`, `taxable_value`).
- **Lorry Receipt (`lr.v1`)**: `lr_number`, `lr_date`, `consignor`, `consignee`, `vehicle_number`, `transporter_name`, `origin`, `destination`, `freight_amount`, `line_items[]` (`package_count`, `weight_kg`, `description`).
- **Bill of Lading (`bl.v1`)**: `bl_number`, `vessel_or_voyage`, `shipper`, `consignee`, `port_of_loading`, `port_of_discharge`, `container_numbers[]`, `line_items[]` (`packages`, `gross_weight_kg`, `description`).

---

## 4. Normalization & Confidence Gating

| Field | Normalization Rule | Example |
| :--- | :--- | :--- |
| **Dates** | Day-first India locale -> ISO-8601 `YYYY-MM-DD` | `17/12/2026` -> `2026-12-17` |
| **Vehicle Number** | Uppercase, strip spaces/hyphens, fix `O`/`0` and `I`/`1` slot errors | `mh-12 ab 1234` -> `MH12AB1234` |
| **GSTIN** | Uppercase, 15 chars, Mod-36 checksum check | `27aabcu9603r1zm` -> `27AABCU9603R1ZM` |
| **UoM** | Map aliases (`NOS`, `PCS`, `UNITS` -> `EA`; `KGS` -> `KG`; `MTS` -> `TO`) | `NOS` -> `EA` |

**Confidence Gate (Step 4)**:
- Critical fields (`po_number`/`delivery_number`, `quantity`, `material_code`, `vehicle_number`, `ewb_number`) require `>= 0.90` (configurable per plant).
- Non-critical fields warn below `0.75`.
- Any critical field below threshold routes the run to `IN_REVIEW` and triggers the **AI Ops Synthesizer** to write a plain-English review prompt for the operator.
