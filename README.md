# DockFlow OSS — Open-Source Logistics Document Automation for SAP

**DockFlow OSS** is an open-source, ERP-ready Intelligent Document Processing (IDP) and Goods Receipt (GR) automation platform built around the requirements of the [Logistics Document Automation for SAP POC Document](Logistics%20Document%20Automation%20for%20SAP%20POC%20Document.pdf), re-architected to eliminate proprietary lock-in, add offline Indian GST/E-Way Bill intelligence, and run end-to-end locally via `docker compose`.

> **License**: Apache-2.0 — enterprise-friendly, permissive open source (replacing fair-code/AGPL/paid BTP dependencies where possible).

---

## Why This Open-Source Architecture Improves on the Original POC

The reference POC targets inbound Goods Receipt automation for **Delivery Challans**, **E-Way Bills (EWB)**, **Lorry Receipts (LR)**, and **Bills of Lading (B/L)** against **SAP S/4HANA**. While functionally sound, the original POC relies on **SAP Document AI (paid BTP service)**, **n8n (Sustainable Use License — non-OSI)**, **SAPUI5/CAP on BTP**, and live S/4HANA + GSP sandboxes just to run end-to-end.

DockFlow OSS delivers **8 concrete improvements**:

| Area | Original POC (`PDF`) | DockFlow OSS Improvement |
| :--- | :--- | :--- |
| **Orchestration** | n8n (Sustainable Use License, custom JS retries) | **Temporal (MIT)** or **Kestra (Apache-2.0)** + FastAPI workers for durable sagas, automatic backoff, and long-lived `VALIDATION_PENDING` timers |
| **Extraction & OCR** | SAP Document AI (paid BTP, needs 50–100 docs/type/supplier) | **3-Tier Open Cascade**: QR/Barcode pre-decoder (`pyzbar`) -> **IBM Docling (MIT) + PaddleOCR (Apache-2.0)** -> **VLM/LLM (`Qwen2.5-VL` / Ollama / OpenAI-compat + Pydantic)** for zero-shot supplier layouts |
| **Indian GST / EWB** | Direct GSP API call in n8n | **Offline Pre-GSP Compliance Engine**: QR payload decode, Mod-36 GSTIN checksum, vehicle regex normalization, and cross-document bundle checks *before* calling GSP (with Redis cache + circuit breaker) |
| **Multi-Page Bundles** | Mentioned as "support page-level classification" | Dedicated **Bundle Splitter & `run_group` Cross-Validator** reconciling Challan <-> EWB <-> LR quantities and vehicle numbers |
| **ERP Connectivity** | S/4HANA OData V2/V4 only | **Pluggable `ERPConnector`**: SAP S/4HANA OData V2/V4, optional ECC `PyRFC`/`BAPI_GOODSMVT_CREATE`, Odoo/REST, plus a **Built-in Mock SAP S/4HANA Server** for zero-license local E2E testing |
| **Review & Correct UI** | SAPUI5 / Fiori Elements on BTP Work Zone | Standalone **React + TypeScript + `pdfjs-dist` Split-Pane Bounding-Box UI (MIT)** with click-to-zoom fields, keyboard triage, and optional OData V4/Fiori shell compatibility |
| **Active Learning & CI** | "Export corrections for retraining" | Automated **Golden Eval Dataset (JSONL)** exporter + CI extraction benchmark CLI (field-level Precision, Recall, F1, Hallucination Rate) |
| **Audit & Observability** | Append-only `audit_events` + BI views | **SHA-256 hash-chained `audit_events`** + MinIO/S3 Object Lock (WORM) + OpenTelemetry + pre-configured Metabase/Grafana dashboards |

---

## POC Target Metrics

| Metric | Target |
| :--- | :--- |
| Auto-post rate (straight-through processing) | **>= 60%** on in-scope document types |
| Document-to-GR cycle time | **70% reduction** on auto-posted documents |
| Data-entry error rate | **< 1%** on auto-posted documents |
| Exception turnaround | **Median < 30 minutes** |
| Audit coverage | **100%** (original file, extracted JSON, decision, SAP reference) |

---

## High-Level Architecture

```text
[Channels: IMAP/Graph Email | WhatsApp Cloud API | Upload Portal | Scanner Watch]
                                      │
                                      ▼
                     [FastAPI Ingestion Gateway + MinIO (WORM)]
                       (SHA-256 Dedup, OpenCV Preprocess, Split)
                                      │
                                      ▼
                     [Temporal Durable Workflow Engine (MIT)]
        ┌─────────────────────────────┼─────────────────────────────┐
        ▼                             ▼                             ▼
[3-Tier Extraction]       [Validation & Compliance]        [SAP Saga Poster]
• QR (pyzbar)             • Offline GSTIN Mod-36           • 7a: GR / Inbound Deliv
• Docling + PaddleOCR     • QR vs OCR cross-check          • 7b: LR/Vehicle Ext
• VLM/LLM (Pydantic)      • GSP E-Way Bill + Cache         • 7c: Attachment Link
• Confidence Gate         • SAP PO/Deliv + pg_trgm         • Idempotency + CSRF
        │                             │                             │
        └──────────────┬──────────────┴──────────────┬──────────────┘
                       ▼                             ▼
         [HITL Review & Correct UI]        [Hash-Chained Postgres Audit]
         • Split-pane bbox viewer          • run_groups, runs, extractions
         • PO value help & overrides       • validations, exceptions, kpi_daily
         • Teams / WhatsApp Alerts         • Metabase / Grafana + Golden Eval
```

---

## Implementation Documentation Index

| Document | Contents |
| :--- | :--- |
| [01 — Open-Source Research & Gap Analysis](docs/01-open-source-research-and-gap-analysis.md) | Comparison of existing OSS repos (`SAP-samples`, `Unstract`, `Docling`, `PaddleOCR`, `Temporal`, `Kestra`, `gst-validator`, `Odoo`) and POC gap analysis |
| [02 — System Architecture](docs/02-system-architecture.md) | 7-layer architecture, Mermaid diagrams, tech stack & license matrix, deployment topologies (Local Docker, K8s, Hybrid SAP BTP) |
| [03 — Data Model & Migrations](docs/03-data-model-and-migrations.md) | Full PostgreSQL DDL (`pg_trgm`, `run_groups`, `documents`, `runs`, `extractions`, `validations`, `exceptions`, hash-chained `audit_events`, `config_rules`, `kpi_daily`) |
| [04 — Document Intake & AI Pipeline](docs/04-document-intake-and-ai-pipeline.md) | Channel adapters, OpenCV preprocessing, bundle splitting, 3-tier extraction cascade, Pydantic schemas for Challan/EWB/LR/B/L, normalization, confidence gating |
| [05 — Validation, Compliance & SAP Integration](docs/05-validation-compliance-and-sap-integration.md) | Offline GSTIN/QR checks, GSP circuit breaker, PO/tolerance rules, S/4HANA OData V2/V4 & CSRF handling, 7a–7c Saga, ECC `PyRFC`, Mock SAP Server |
| [06 — Review UI, Exception Routing & Alerts](docs/06-review-ui-and-alerts-spec.md) | Split-pane React UI + Fiori parity spec, bounding-box overlays, SLA escalation rules, Teams Adaptive Cards & WhatsApp Business templates |
| [07 — Security, Testing & 8-Week Delivery Roadmap](docs/07-security-testing-and-delivery-roadmap.md) | Least-privilege SAP auth, PII/WORM retention, extraction F1 eval harness, chaos/integration test plan, KPI SQL, and 8-week sprint backlog |
| [Core OpenAPI 3.1 Specification](docs/openapi/core-api.yaml) | Machine-readable REST contract for Ingestion, Runs, Review & Correct, Validation, and Mock SAP Sandbox APIs |

---

## Planned Repository Structure

```text
supply_chain_CRM/
├── README.md
├── LICENSE
├── .gitignore
├── Logistics Document Automation for SAP POC Document.pdf
└── docs/
    ├── 01-open-source-research-and-gap-analysis.md
    ├── 02-system-architecture.md
    ├── 03-data-model-and-migrations.md
    ├── 04-document-intake-and-ai-pipeline.md
    ├── 05-validation-compliance-and-sap-integration.md
    ├── 06-review-ui-and-alerts-spec.md
    ├── 07-security-testing-and-delivery-roadmap.md
    └── openapi/
        └── core-api.yaml
```

*(Future implementation directories: `services/api`, `services/extractor`, `services/workflows`, `services/sap-mock`, `apps/review-ui`, `evals/`, `infra/docker-compose.yml`.)*
