# 07 — Security, Testing & Solidified Implementation Plan

## 1. Security & Compliance

1. **Authentication & RBAC**: OIDC / JWT with 4 clean roles (`uploader`, `reviewer`, `supervisor`, `auditor`). Mobile gate users use scoped upload/view tokens; supervisor overrides require `supervisor` role + mandatory reason.
2. **Webhook & Secret Safety**: Verify `X-Hub-Signature-256` on WhatsApp webhooks; zero secrets in git or frontend bundles; manage credentials via `.env` (dev) and Vault/External Secrets (prod).
3. **Data Protection & WORM Audit**:
   - Encrypt Postgres & MinIO volumes at rest; enable S3/MinIO Object Lock for raw documents.
   - `audit_events` enforces append-only immutability via Postgres trigger + SHA-256 hash chaining (`prev_event_hash` -> `event_hash`), verifiable via `/api/v1/audit/{runId}/verify`.
4. **Optional SAP Security**: When SAP sync is enabled, use separate read (`Z_DOCKFLOW_READ`) and write (`Z_DOCKFLOW_GR_POST`) technical users behind Cloud Connector / API Management.

---

## 2. Automated Testing & Extraction Benchmark

| Test Suite | Coverage | Tools |
| :--- | :--- | :--- |
| **`doclens-ocr` Unit & Eval CLI** | Preprocessing, QR decode, Mod-36 GSTIN, vehicle/date/UoM normalizers, held-out Golden Dataset F1 & Auto-Post Safety Rate (`>99%`) | `pytest` |
| **CRM & Compliance Integration** | Intake dedup, bundle splitting, PO tolerance, duplicate challan, GSP outage `VALIDATION_PENDING` retry, CRM GR ledger posting, hash-chain audit verify | `pytest` + `docker compose` |
| **Optional SAP / Mock SAP Saga** | CSRF fetch, direct PO `101` vs inbound delivery PGR, `POSTED_FOLLOWUP_PENDING` retry | `pytest` + `mock-sap` |
| **Universal Responsive UI E2E** | Mobile (`390x844`), Tablet (`768x1024`), Desktop (`1440x900`) viewports: camera upload, live WebSocket toast, map pin render, split-pane review | `Playwright` |

---

## 3. Solidified 6-Phase Implementation Plan

### Planned Monorepo / Workspace Layout
```text
doclens-ocr/                     # Shared Python package + FastAPI service (also used by NyaAi)
supply_chain_CRM/
├── services/
│   ├── api/                     # FastAPI gateway, CRM CRUD, WebSockets, AI Ops Synthesizer, Fleet Telemetry
│   ├── worker/                  # Dramatiq workers (extraction, compliance, GSP retry, CRM/SAP outbox, SLA timers)
│   └── mocks/                   # Mock SAP S/4HANA OData + Mock GSP + GPS Route Simulator
├── apps/
│   └── web/                     # Apple-minimal React + Vite + Tailwind + MapLibre + pdfjs-dist PWA
├── migrations/                  # 001_init_schema.sql + seed demo vendors/POs/plants
├── evals/                       # Golden dataset + F1 benchmark CLI
└── infra/
    └── docker-compose.yml       # 1-command local boot
```

### Execution Phases

| Phase | Deliverables | Exit Criteria |
| :--- | :--- | :--- |
| **Phase 1: `doclens-ocr` Shared Core** | Build `doclens-ocr` package + FastAPI server: OpenCV preprocess, `pyzbar` QR, IBM Docling + PaddleOCR, swappable LLM/VLM mapper (Ollama/Gemini/Groq), `LogisticsPack` + `NyayaLegalPack` | Both `supply_chain_CRM` sample docs and `NyaAi` sample PDFs extract with bounding boxes & Pydantic JSON |
| **Phase 2: Foundation, CRM Ledger & Intake** | `docker-compose.yml` (Postgres 16 + `pg_trgm`, Redis 7, MinIO), `001_init_schema.sql`, seed CRM Vendors/Materials/POs, FastAPI Intake (Upload/WhatsApp/Email) + Dramatiq worker + WebSocket hub | Uploading a challan triggers instant WebSocket toast, WORM storage, and Postgres run state |
| **Phase 3: Compliance Engine & ERP Adapters** | Offline GSTIN Mod-36 & QR cross-checks, GSP adapter + Redis cache + `VALIDATION_PENDING` backoff, PO/tolerance rules, `LocalCrmLedgerConnector` (default) + optional `S4HanaODataConnector` + `MockSapODataServer` | E2E automated GR posting to CRM Ledger (and optional Mock SAP) with hash-chained audit trail |
| **Phase 4: AI Ops Synthesizer & Live Fleet Map** | AI plain-English summarizer & anomaly cards, `TelemetryProvider` + GPS Webhook + Road Route Simulator, OSRM ETA + 500m geofence arrival trigger | Live shipment cards with AI summaries, animated truck pins, and arrival notifications |
| **Phase 5: Apple-Minimal Universal PWA UI** | Responsive React PWA across Mobile/Tablet/Desktop: Mobile Gate Camera Snap, Live Map Command Center, Split-Pane BBox Review, PO Value Help, Exception 1-tap triage, Teams/WhatsApp alerts | Non-technical user completes scan -> review -> approve on phone and desktop in < 2 minutes |
| **Phase 6: Evals, Hardening & `NyaAi` Integration** | Playwright responsive tests (mobile/tablet/desktop), extraction F1 benchmark CLI, and wire `doclens-ocr` into `NyaAi/backend` | All CI tests green; both projects running on the shared `doclens-ocr` engine |

---

## 4. Target KPIs

- **Auto-post rate (STP)**: `>= 60%` on supported document types
- **Document-to-GR cycle time**: `70%` reduction on auto-posted consignments
- **Auto-post error rate**: `< 1%`
- **Exception turnaround**: Median `< 30 minutes`
- **Audit coverage**: `100%` hash-chained + WORM original linkage
