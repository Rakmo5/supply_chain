# 01 — Open-Source Research & Gap Analysis

## 1. Executive Summary

No single turnkey open-source project today combines **multi-channel logistics intake + Indian GST E-Way Bill / Delivery Challan / LR / B/L extraction + SAP S/4HANA Goods Receipt (GR) posting + Human-in-the-Loop (HITL) bounding-box review + tamper-evident audit**. However, mature open-source building blocks exist across every layer of the stack.

This document evaluates existing open-source projects, maps them against the 16-page [Logistics Document Automation for SAP POC Document](../Logistics%20Document%20Automation%20for%20SAP%20POC%20Document.pdf), and identifies what we can build better for an open-source release.

---

## 2. Existing Open-Source Landscape

### 2.1 SAP & ERP Integration Samples
| Project | Scope | License | Relevance & Limitations |
| :--- | :--- | :--- | :--- |
| **`SAP-samples/btp-cap-dox-invoice-validation`** | SAP CAP + BTP Document Information Extraction (DOX) for invoice validation | Apache-2.0 / SAP Sample | Strong reference for OData V4/CAP schemas and DOX polling, but tightly coupled to **paid SAP BTP DOX** and invoices (not challans/EWB/LR). |
| **`SAP-samples/doc_inf_ext_exercises`** | DOX schema configuration and REST polling examples | SAP Sample | Useful reference for DOX API shapes if an enterprise adapter is needed later. |
| **`SujiAnalytics/GST-E-Invoice-Solution-for-SAP`** | Plug-and-play SAP ECC / S/4HANA connector to Indian GSP APIs | Open Source | Demonstrates SAP-to-GSP payload flow without SAP CPI/PI, though focused on outbound e-invoicing rather than inbound GR validation. |
| **Odoo Community / Apache OFBiz** | Full open-source ERPs with REST/JSON-RPC APIs | LGPL-3 / Apache-2.0 | Great non-SAP ERP targets if DockFlow exposes a pluggable `ERPConnector` interface. |

### 2.2 Open-Source IDP, OCR & Document Extraction
| Project | Scope | License | Strengths & Trade-offs |
| :--- | :--- | :--- | :--- |
| **`IBM/docling`** | Layout analysis (`DocLayNet`), table recognition (`TableFormer`), OCR orchestration | **MIT** | Runs well on CPU, emits structured JSON with bounding boxes + clean Markdown pipe tables; ideal Tier-1 backbone. |
| **`PaddlePaddle/PaddleOCR`** (+ `PaddleOCR-VL`) | Multilingual text detection, angle classification, table OCR | **Apache-2.0** | Best-in-class open OCR for skewed, stamped, noisy scans and dot-matrix/thermal LRs. |
| **`allenai/olmocr`** | Open-weight VLM PDF-to-Markdown toolkit | Apache-2.0 / Open Weights | High accuracy on messy scans, requires GPU; strong inspiration for Tier-2 VLM fallback. |
| **`Zipstack/unstract`** | No-code LLM extraction platform with HITL | **AGPL-3.0** | Good reference for prompt studio + HITL concepts, but AGPL-3.0 restricts commercial/embedded adoption and lacks SAP/GSP domain rules. |
| **`elDoc IDP OSS`** | End-to-end OSS IDP with OCR, LLM extraction, HITL UI | **AGPL-3.0** | General-purpose IDP; lacks multi-page logistics bundle splitting, GSTIN/EWB verification, and SAP OData/saga semantics. |
| **`KazKozDev/docket`** / **`WellApp-ai/Well`** | Lightweight Python receipt/invoice OCR + Pydantic LLM parsing | **MIT** | Proves the `OCR -> Pydantic structured LLM` pattern; lacks layout bboxes, confidence gating, and ERP posting. |

### 2.3 Workflow Orchestration & Licensing
| Engine | Paradigm | License | Fit for Logistics -> SAP Automation |
| :--- | :--- | :--- | :--- |
| **n8n** *(POC choice)* | Visual node graph | **Sustainable Use License (Source-Available)** | Fast prototyping, **not OSI open source** (flagged as a licensing risk in POC §10 & §15). Weak native saga/long-running state compared to Temporal. |
| **Temporal** | Code-first durable execution (Python/TS/Go) | **MIT** | **Best fit for mission-critical ERP posting**: native saga rollback/retry, idempotent activities, durable sleep for `VALIDATION_PENDING` GSP outages, SLA timers. |
| **Kestra** | Declarative YAML + UI DAGs | **Apache-2.0** (core) | Strong OSI alternative for teams preferring visual/YAML workflows over Python Temporal code. |
| **Activepieces** | Visual Zapier-style flows | **MIT** (core) | Good for lightweight SaaS triggers, less suited for complex ERP sagas and binary OCR pipelines. |

### 2.4 Indian GST & E-Way Bill Utilities
| Project | Scope | License | Fit |
| :--- | :--- | :--- | :--- |
| **`rahulgurujala/gst-validator`** | Offline GSTIN regex, state code, entity type, Mod-36 checksum | Open Source (MIT) | Eliminates invalid GSTINs before hitting paid GSP APIs or SAP vendor lookup. |
| **`pyzbar` / `opencv-python`** | QR code localization & decoding | MIT / Apache-2.0 | Essential for decoding **Indian E-Way Bill / e-Invoice QR codes** directly from PDFs/scans before running OCR. |

---

## 3. POC Gap Analysis: What Can We Implement Better for Open Source?

Reviewing all 16 pages of the POC document reveals **10 concrete gaps** that an open-source implementation should solve cleanly from day one:

1. **Non-OSI Orchestrator Lock-in (n8n SUL)**:
   - *POC*: Uses n8n, noting in §10 and §15 that commercial/scaling licensing must be reviewed.
   - *OSS Upgrade*: Standardize on **Temporal (MIT)** (with an optional Kestra/n8n webhook trigger bridge) so the entire core platform is **Apache-2.0 / MIT**.
2. **Paid SAP Document AI & Cold-Start Training Burden**:
   - *POC (§7 Step 3)*: Requires SAP BTP DOX entitlement and 50–100 labelled samples per document type per supplier before getting a baseline.
   - *OSS Upgrade*: **3-Tier Hybrid Extraction Cascade**:
     - Tier 0: QR/Barcode + native PDF text extraction (100% deterministic when digital or QR-bearing).
     - Tier 1: **IBM Docling + PaddleOCR** (CPU-friendly, extracts word/table bounding boxes for the UI).
     - Tier 2: **VLM/LLM Structured Output (Pydantic)** (`Qwen2.5-VL` via Ollama/vLLM or OpenAI-compatible API) for zero-shot extraction on unseen supplier layouts, returning per-field confidence + token/bbox provenance.
3. **Missing E-Way Bill QR Code Decoding**:
   - *POC*: Sends E-Way Bills straight through OCR and then to GSP.
   - *OSS Upgrade*: Decode the E-Way Bill / e-Invoice QR code locally first. An EWB QR directly yields `EwbNo`, `GenDate`, `SupplierGstin`, `DocNo`, etc., enabling **QR-vs-OCR self-consistency checks** and catching tampered or unreadable scans immediately.
4. **Cross-Document Bundle Reconciliation**:
   - *POC (§7 Step 2)*: Mentions linking multi-page uploads to a `run_group`, but validation (§8 Step 5) operates per single document.
   - *OSS Upgrade*: First-class `run_groups` table and **Bundle Cross-Validator**: checks that Delivery Challan, E-Way Bill, and Lorry Receipt within the same truck arrival bundle agree on **Vehicle Number, Supplier GSTIN, Document Number, and Total Quantity**.
5. **No Local SAP / GSP Sandbox for Open-Source Contributors**:
   - *POC (§16)*: Assumes an SAP S/4HANA sandbox client and paid GSP sandbox credentials exist.
   - *OSS Upgrade*: Ship a **Mock SAP S/4HANA OData Server** (implementing `API_PURCHASEORDER_PROCESS_SRV`, `API_INBOUND_DELIVERY_SRV`, `API_MATERIAL_DOCUMENT_SRV`, `API_CV_ATTACHMENT_SRV` with CSRF token enforcement!) and a **Mock GSP Server** inside `docker-compose.yml` so developers can run full E2E tests in 60 seconds with zero external accounts.
6. **SAPUI5 / BTP Work Zone Coupling**:
   - *POC (§9)*: Fiori Elements + CAP + XSUAA + HTML5 App Repo.
   - *OSS Upgrade*: Build a **standalone React + TypeScript + `pdfjs-dist` Split-Pane Review UI** (with bounding-box highlights, click-to-pan, keyboard shortcuts, and PO value help) backed by FastAPI REST + optional OData V4 compatibility layer so enterprises can still embed it into Fiori Launchpad if desired.
7. **S/4HANA-Only Integration**:
   - *POC (§6)*: S/4HANA OData V2/V4 only.
   - *OSS Upgrade*: Introduce a clean `ERPConnector` interface with adapters for **S/4HANA OData**, **SAP ECC (`PyRFC` / `BAPI_GOODSMVT_CREATE`)**, **Odoo**, and **Mock SAP**.
8. **Fuzzy Matching & UoM Gaps**:
   - *POC (§7 Step 5b)*: Mentions `fuse.js` or Postgres trigram for descriptions.
   - *OSS Upgrade*: Combine **Postgres `pg_trgm`** + normalized **Vendor Material Cross-Reference table** + deterministic **UoM Conversion Engine** (`NOS`/`PCS`/`EA` -> `EA`, `KGS`/`MT` with factor `1000`, `BOX`/`CTN` via material master alternate UoM).
9. **Missing Active-Learning & CI Eval Pipeline**:
   - *POC (§7 Step 4 & §12)*: Mentions exporting human corrections and measuring precision/recall, without specifying format or automation.
   - *OSS Upgrade*: Automated **Golden Dataset Exporter** (JSONL with image SHA, OCR blocks, predicted JSON, human-corrected JSON) + `dockflow-eval` CLI reporting field-level Precision, Recall, F1, and Auto-Post Safety Rate in CI.
10. **Tamper-Evident Audit Integrity**:
    - *POC (§10)*: Append-only Postgres audit table.
    - *OSS Upgrade*: Add cryptographic **SHA-256 hash chaining** (`prev_event_hash`, `event_hash`) on `audit_events` plus **MinIO/S3 Object Lock (WORM)** for uploaded originals.

---

## 4. Competitive Positioning of DockFlow OSS

| Capability | Unstract / elDoc (OSS) | SAP DOX + BTP (Proprietary) | **DockFlow OSS** |
| :--- | :---: | :---: | :---: |
| Permissive OSI License (Apache-2.0 / MIT) | No (AGPL-3.0) | No | **Yes** |
| Native Logistics Schemas (Challan, EWB, LR, B/L) | Partial / DIY | Partial (Custom Schema) | **Built-in** |
| Offline EWB QR + Mod-36 GSTIN Validation | No | No | **Built-in** |
| SAP S/4HANA OData + Saga + Idempotency | No | Yes (with BTP) | **Built-in** |
| Built-in Mock SAP + Mock GSP for Local Dev | No | No | **Built-in** |
| Bounding-Box HITL Review UI + Active Learning | Yes (General) | Yes (Fiori Custom) | **Built-in** |
