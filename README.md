# DockFlow OSS — Modular Supply Chain CRM, Document AI & Live Fleet Platform

**DockFlow OSS** is a modular, open-source **Supply Chain CRM & Logistics Document Automation** platform inspired by the [Logistics Document Automation for SAP POC Document](Logistics%20Document%20Automation%20for%20SAP%20POC%20Document.pdf), solidified for real-world adoption with **zero proprietary lock-in**.

> **License**: Apache-2.0 — permissive open source.

---

## Solidified Architecture Decisions

| Decision Area | Locked Choice | Why |
| :--- | :--- | :--- |
| **1. System of Record** | **Standalone Supply Chain CRM First + Optional SAP/ERP Adapters** | Zero SAP license required to run/demo; manages Vendors, POs, Shipments, Gate Receipts & Stock in Postgres, with pluggable sync to **SAP S/4HANA OData / ECC / Odoo** |
| **2. Shared OCR Core** | **`doclens-ocr` Dual-Mode (Python Package + FastAPI Microservice)** | Built once, reused identically by **DockFlow** (`LogisticsPack`) and **NyaAi** (`LegalPack` — Hindi/English court orders, FIRs, contracts) |
| **3. Orchestration** | **FastAPI + Redis Streams / Dramatiq + Postgres Saga State** | Lightweight, pure-Python MVP stack with idempotent step tracking and retries; easy to operate and scale |
| **4. AI & Extraction** | **Hybrid CPU OCR (`Docling` + `PaddleOCR`) + Swappable LLM/VLM** | Fast/free on CPU for digital & standard scans; swaps cleanly between local **Ollama** (private) and **Gemini / Groq / OpenAI** |
| **5. Live Map & GPS** | **MapLibre GL + Simulated/Webhook GPS + OSRM Basic ETA** | Live shipment pin & arrival ETA out of the box; clean `TelemetryProvider` ready for GPS hardware & future OR-Tools route optimization |
| **6. Experience Layer** | **Apple-Inspired Minimalist, Universal-Responsive PWA UI** | Clean, low-clutter cards with progressive disclosure for non-technical staff; works seamlessly across Mobile, Tablet, and Desktop |

---

## End-to-End Platform Layers

```text
[Channels: Mobile Camera | Portal | WhatsApp | Email | Scanner]
                                │
                                ▼
             [FastAPI Intake Gateway + MinIO (WORM)]
               (SHA-256 Dedup, OpenCV Preprocess)
                                │
                                ▼
        [Redis Streams / Dramatiq Workers + Postgres State]
     ┌──────────────────────────┼──────────────────────────┐
     ▼                          ▼                          ▼
[doclens-ocr (Shared)]  [Compliance & CRM Core]   [AI & Fleet Layer]
• QR / Barcode decode   • Offline GSTIN Mod-36    • AI Ops Briefs &
• Docling + PaddleOCR   • GSP E-Way Bill + Cache    Anomaly Summaries
• VLM/LLM Fallback      • PO / Qty Tolerance      • Live Truck GPS Map
• Also powers NyaAi     • CRM Ledger (+ SAP Opt.) • OSRM ETA + Geofence
     │                          │                          │
     └──────────────────────────┼──────────────────────────┘
                                ▼
     [Experience Layer: Apple-Minimal Universal UI + Live Alerts]
     • WebSocket instant "New Bill Arrived" notifications
     • Mobile 1-tap Gate Triage & Desktop Split-Pane Review
     • WhatsApp / Teams Alerts & Metabase KPIs
```

---

## Solidified Documentation Index

| Document | Contents |
| :--- | :--- |
| [01 — Open-Source Research & Gap Analysis](docs/01-open-source-research-and-gap-analysis.md) | OSS ecosystem comparison, paid alternatives & USP, and POC gap analysis |
| [02 — System Architecture](docs/02-system-architecture.md) | Modular 7-layer architecture, FastAPI+Dramatiq orchestration, AI & Map layer, deployment topologies |
| [03 — Data Model & Migrations](docs/03-data-model-and-migrations.md) | PostgreSQL DDL for **Supply Chain CRM** (`vendors`, `purchase_orders`, `goods_receipts`, `shipments`, `vehicle_telemetry`), Document AI, `ai_briefs`, hash-chained `audit_events`, and `kpi_daily` |
| [04 — Document Intake & AI Pipeline](docs/04-document-intake-and-ai-pipeline.md) | Multi-channel intake, OpenCV preprocessing, bundle splitting, `doclens-ocr` 3-tier cascade, canonical logistics schemas, normalization & confidence gating |
| [05 — Validation, Compliance & ERP Adapters](docs/05-validation-compliance-and-sap-integration.md) | Offline GSTIN/QR checks, GSP circuit breaker, PO tolerance rules, **Standalone CRM Ledger** (default) + optional **SAP S/4HANA / ECC / Mock SAP** saga |
| [06 — Experience Layer, Responsive UI & Alerts](docs/06-review-ui-and-alerts-spec.md) | Apple-inspired minimalist design system, Mobile/Tablet/Desktop layouts, Split-Pane BBox Review, Live Map, WebSocket notifications, Teams/WhatsApp alerts |
| [07 — Security, Testing & Solidified Roadmap](docs/07-security-testing-and-delivery-roadmap.md) | RBAC, WORM/GST retention, Golden Eval F1 harness, and solidified 6-phase implementation roadmap |
| [08 — Shared `doclens-ocr` & AI Ops / Fleet Spec](docs/08-shared-doclens-ocr-and-ai-ops-spec.md) | Exact reusable module spec for **DockFlow + NyaAi**, Domain Packs, AI Operations Synthesizer, `TelemetryProvider`, OSRM ETA & future route optimization |
| [Core OpenAPI 3.1 Specification](docs/openapi/core-api.yaml) | REST + SSE/WebSocket contracts for CRM, Intake, Runs, Review, Telemetry/Map, AI Briefs & SAP Sync |
