# 02 — System Architecture (Solidified)

## 1. Architectural Principles

1. **Highly Modular Boundaries**: Every capability (`doclens-ocr`, `intake`, `compliance`, `crm-ledger`, `ai-synthesizer`, `fleet-map`, `erp-adapters`) is an isolated module with strict Pydantic v2 contracts.
2. **Build OCR Once, Reuse Everywhere**: `doclens-ocr` ships as both a `pip`-installable Python package and a standalone FastAPI microservice so **DockFlow** and **NyaAi** share the exact same extraction backbone via swappable Domain Packs.
3. **Standalone Supply Chain CRM First, SAP-Ready**: Postgres acts as the default System of Record for Vendors, Purchase Orders, Shipments, and Goods Receipts; an outbox-backed `ERPConnector` optionally syncs to SAP S/4HANA, SAP ECC, or Odoo.
4. **Lightweight Pure-Python Orchestration**: Uses **FastAPI + Redis Streams / Dramatiq + Postgres state** for the MVP—fast to run, easy to debug, and upgradeable without JVM or heavy orchestrator overhead.
5. **Human-Centered Experience Layer**: An **AI Operations Synthesizer** and **Live Fleet Map** sit right before the UI to turn raw documents and GPS pings into calm, Apple-minimalist cards and instant notifications across mobile, tablet, and desktop.

---

## 2. Modular Component Architecture

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│ 1. INTAKE LAYER                                                              │
│    Mobile Camera PWA │ Web Portal │ WhatsApp Cloud API │ Email │ Scan Folder │
└──────────────────────────────────────┬───────────────────────────────────────┘
                                       ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│ 2. ORCHESTRATION & EVENT BUS (FastAPI + Dramatiq + Redis Streams)            │
│    • Durable Postgres state machine + Redis job queues & retries             │
│    • Real-time Pub/Sub event bus for WebSocket / SSE UI notifications        │
└──────────┬───────────────────────────┬───────────────────────────┬───────────┘
           ▼                           ▼                           ▼
┌─────────────────────┐   ┌─────────────────────────┐   ┌──────────────────────┐
│ 3. SHARED OCR CORE  │   │ 4. COMPLIANCE & CRM     │   │ 5. AI OPS & FLEET    │
│   (doclens-ocr)     │   │    CORE                 │   │    TELEMETRY LAYER   │
│ • OpenCV Preprocess │   │ • Offline GSTIN Mod-36  │   │ • AI Summarizer      │
│ • QR (pyzbar)       │   │ • QR vs OCR Cross-Check │   │   (Ollama/Gemini/    │
│ • Docling+PaddleOCR │   │ • GSP E-Way Bill+Cache  │   │    Groq/OpenAI)      │
│ • Hybrid LLM/VLM    │   │ • Standalone CRM Ledger │   │ • Anomaly Explainer  │
│ • Also used by      │   │ • Optional SAP OData /  │   │ • GPS Webhook/Sim    │
│   NyaAi (LegalPack) │   │   ECC / Odoo Adapters   │   │ • OSRM ETA & Geofence│
└──────────┬──────────┘   └────────────┬────────────┘   └──────────┬───────────┘
           └───────────────────────────┼───────────────────────────┘
                                       ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│ 6. PERSISTENCE LAYER                                                         │
│    PostgreSQL 16 (CRM + Runs + pg_trgm + Hash-Chained Audit)                 │
│    MinIO / S3 (WORM Originals) │ Redis 7 (Streams, Cache, Pub/Sub)           │
└──────────────────────────────────────┬───────────────────────────────────────┘
                                       ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│ 7. EXPERIENCE LAYER (Apple-Minimalist Universal Responsive PWA)              │
│    React + Vite + Tailwind + MapLibre GL + pdfjs-dist + WebSockets           │
│    Mobile (Gate Snap & 1-Tap) │ Tablet (Dock Ops) │ Desktop (Split-Pane UI)  │
│    Outbound Alerts: WhatsApp Templates │ Microsoft Teams Adaptive Cards      │
└──────────────────────────────────────────────────────────────────────────────┘
```

---

## 3. End-to-End Flow with AI Synthesis, Live Map & Instant Notifications

```mermaid
sequenceDiagram
    autonumber
    participant Ch as Channel (Mobile/WA/Email/Portal)
    participant API as FastAPI Gateway
    participant Bus as Redis Streams / PubSub
    participant UI as Universal Experience UI
    participant OCR as doclens-ocr (Shared Core)
    participant VAL as Compliance + CRM Engine
    participant AI as AI Ops & Fleet Map Layer
    participant ERP as CRM Ledger (or SAP Adapter)

    Ch->>API: Upload Document / Bundle
    API->>API: SHA-256 Dedup + Store in MinIO (WORM)
    API->>Bus: Publish "document.received"
    Bus-->>UI: WebSocket Push: "New bill arrived at Gate"
    Bus->>OCR: Enqueue Extraction Job (LogisticsPack)
    OCR-->>VAL: Structured JSON + Confidences + BBoxes

    alt Critical Field < Threshold
        VAL->>AI: Generate Reviewer Brief
        AI-->>UI: Push IN_REVIEW Card + Highlighted BBoxes
        UI-->>VAL: User Submits 1-Tap/Split-Pane Correction
    end

    VAL->>VAL: Offline GSTIN/QR + GSP EWB + PO Match + Bundle Check
    VAL->>AI: Combine Validation + Live Truck GPS/OSRM ETA
    AI-->>UI: Push Organized Shipment Card + Live Map Pin

    alt Validation Passed
        VAL->>ERP: Post GR to CRM Ledger (+ Outbox to SAP if enabled)
        ERP-->>UI: Push POSTED Confirmation + Audit Hash
    else Validation Failed
        VAL->>UI: Route to Exception Queue + Teams/WA Alert
    end
```

---

## 4. Run State Machine (Postgres + Dramatiq)

```mermaid
stateDiagram-v2
    [*] --> RECEIVED
    RECEIVED --> DUPLICATE_LINKED: SHA-256 match
    RECEIVED --> CLASSIFIED: Bundle split complete
    CLASSIFIED --> EXTRACTED: doclens-ocr complete
    EXTRACTED --> IN_REVIEW: Critical field < threshold
    EXTRACTED --> VALIDATING: Confidence OK
    IN_REVIEW --> VALIDATING: Operator confirms/edits
    IN_REVIEW --> REJECTED: Operator rejects
    VALIDATING --> VALIDATION_PENDING: GSP API outage (delayed retry)
    VALIDATION_PENDING --> VALIDATING: Backoff timer retry
    VALIDATING --> VALIDATED: Rules & PO match pass
    VALIDATING --> EXCEPTION: Rule failure
    EXCEPTION --> VALIDATING: Edited & revalidated
    EXCEPTION --> VALIDATED: Supervisor override (reason logged)
    EXCEPTION --> REJECTED: Rejected
    VALIDATED --> POSTED: CRM Ledger posted (+ SAP outbox synced/skipped)
    VALIDATED --> POSTED_FOLLOWUP_PENDING: GR posted; ERP sync or attachment retry queued
    POSTED_FOLLOWUP_PENDING --> POSTED: Follow-up succeeded
    RECEIVED --> FAILED: Dead-letter queue
    EXTRACTED --> FAILED: Dead-letter queue
    VALIDATING --> FAILED: Dead-letter queue
```

---

## 5. Technology Stack & Licensing Matrix

| Layer | Solidified Choice | License | Notes |
| :--- | :--- | :--- | :--- |
| **API & Orchestration** | Python 3.12 + FastAPI + Dramatiq + Redis 7 | MIT / LGPL-3 | Pure-Python durable queues & scheduled retries |
| **Shared OCR (`doclens-ocr`)** | IBM Docling + PaddleOCR + OpenCV + `pyzbar` + Ollama/Gemini/Groq | MIT / Apache-2.0 | Reused by **DockFlow** and **NyaAi** |
| **AI Ops Synthesizer** | PydanticAI / LiteLLM / Direct Provider Adapters (Ollama/Groq/Gemini) | MIT / Apache-2.0 | Summarizes bills, explains anomalies, structures viz cards |
| **Fleet Map & Routing** | MapLibre GL JS + OpenStreetMap + OSRM (self-hosted/API) | BSD-3 / BSD-2 | Ready for OR-Tools / VROOM route optimization in v2 |
| **Database & Search** | PostgreSQL 16 (`pg_trgm`, `uuid-ossp`) | PostgreSQL | Hosts CRM Ledger, Doc AI state, Telemetry, Audit |
| **Blob Storage** | MinIO (S3-compatible WORM Object Lock) | AGPL-3.0 (infra) / S3 | Drop-in compatible with AWS S3 / BTP Object Store |
| **Experience UI** | React 19 + TypeScript + Vite + Tailwind + `pdfjs-dist` (PWA) | MIT | Apple-minimal responsive UI (Mobile/Tablet/Desktop) |
| **ERP Adapters (Opt.)** | Local CRM Ledger (default), SAP S/4HANA OData, SAP ECC `PyRFC`, Odoo | Apache-2.0 | Controlled via outbox + `ERP_CONNECTOR` setting |

---

## 6. Deployment Topologies

1. **Local All-in-One (`docker compose up`)**: FastAPI API, Dramatiq Worker, `doclens-ocr`, React PWA, Postgres 16, Redis 7, MinIO, OSRM (optional), and Mock SAP/GSP for testing adapters.
2. **Production Self-Hosted (Docker / K8s)**: Horizontal workers; `doclens-ocr` optionally pinned to a GPU node (`PARROT_GPU` style) shared simultaneously by `supply_chain_CRM` and `NyaAi`.
3. **Enterprise Hybrid**: Enable `ERP_CONNECTOR=s4_odata` + SAP Cloud Connector to mirror CRM Goods Receipts directly into S/4HANA `MIGO` / Inbound Delivery.
