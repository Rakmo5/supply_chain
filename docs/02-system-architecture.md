# 02 — System Architecture

## 1. Architectural Principles

1. **Permissive Open Source First**: Core services use **Apache-2.0** or **MIT** dependencies (`FastAPI`, `Temporal`, `IBM Docling`, `PaddleOCR`, `PostgreSQL`, `Redis`, `MinIO`, `React`).
2. **Zero-Trust ERP Posting**: Never post a Goods Receipt (GR) blindly. Every run passes deterministic **Confidence Gating**, **Cross-Document Consistency**, **Compliance Checks**, and **Idempotency Verification**.
3. **Pluggable Adapters**: Extraction engines, GSP providers, notification channels, and ERP backends sit behind clean Python protocols so enterprises can swap `Mock SAP` -> `S/4HANA OData` or `Ollama` -> `SAP AI Core` via environment config.
4. **Local-First Developer Experience**: Complete stack boots locally with `docker compose up` including Mock SAP S/4HANA and Mock GSP servers.

---

## 2. Seven-Layer Logical Architecture

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│ 1. INTAKE LAYER                                                              │
│    IMAP/MS Graph Poller │ WhatsApp Cloud Webhook │ Web Upload │ Scan Watcher │
└──────────────────────────────────────┬───────────────────────────────────────┘
                                       ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│ 2. ORCHESTRATION LAYER (Temporal Server + Python Activity Workers)           │
│    IngestWorkflow -> ExtractAndSplitWorkflow -> ValidateWorkflow ->          │
│    [HumanReviewSignal] -> PostGoodsReceiptSagaWorkflow                       │
└──────────┬───────────────────────────┬───────────────────────────┬───────────┘
           ▼                           ▼                           ▼
┌─────────────────────┐   ┌─────────────────────────┐   ┌──────────────────────┐
│ 3. INTELLIGENCE     │   │ 4. VALIDATION &         │   │ 5. SYSTEM OF RECORD  │
│    LAYER            │   │    COMPLIANCE LAYER     │   │    (ERP ADAPTERS)    │
│ • OpenCV Preprocess │   │ • GSTIN Mod-36 Offline  │   │ • S/4HANA OData V2/V4│
│ • QR (pyzbar)       │   │ • QR vs OCR Cross-Check │   │ • SAP ECC PyRFC (opt)│
│ • Bundle Splitter   │   │ • GSP E-Way Bill + Cache│   │ • Odoo / REST (opt)  │
│ • Docling+PaddleOCR │   │ • SAP PO/Deliv Match    │   │ • Mock SAP S/4HANA   │
│ • VLM/LLM (Pydantic)│   │ • Tolerance & pg_trgm   │   │   (Local Sandbox)    │
└──────────┬──────────┘   └────────────┬────────────┘   └──────────┬───────────┘
           └───────────────────────────┼───────────────────────────┘
                                       ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│ 6. PERSISTENCE & OBSERVABILITY LAYER                                         │
│    PostgreSQL 16 (pg_trgm, hash-chained audit_events) │ MinIO/S3 (WORM) │    │
│    Redis (GSP cache, rate-limits) │ OpenTelemetry -> Grafana & Metabase      │
└──────────────────────────────────────┬───────────────────────────────────────┘
                                       ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│ 7. EXPERIENCE LAYER                                                          │
│    React + pdfjs-dist Split-Pane Review UI │ Optional Fiori/OData V4 Bridge  │
│    Teams Adaptive Cards │ WhatsApp Template Alerts │ Metabase KPI Dashboards │
└──────────────────────────────────────────────────────────────────────────────┘
```

---

## 3. End-to-End Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    participant Ch as Intake Channel (Email/WA/Portal)
    participant API as FastAPI Gateway
    participant S3 as MinIO / S3 (WORM)
    participant WF as Temporal Workflow
    participant AI as Extractor (QR/Docling/VLM)
    participant VAL as Validation & GSP
    participant UI as Review & Correct UI
    participant SAP as SAP S/4HANA (or Mock)

    Ch->>API: Upload Document(s)
    API->>API: Compute SHA-256 & Dedup Check
    API->>S3: PutObject (Immutable Original)
    API->>WF: Start InboundDocWorkflow (run_group_id)
    WF->>AI: Preprocess + Split Bundle + Classify + Extract
    AI-->>WF: Structured JSON + Field Confidences + BBoxes

    alt Any Critical Field < Threshold
        WF->>UI: Route to IN_REVIEW + Send Alert
        UI-->>WF: Signal: HumanCorrectedPayload
    end

    WF->>VAL: Run Offline GSTIN/QR + Bundle Cross-Check + GSP + SAP PO Lookup
    alt GSP Service Unavailable
        WF->>WF: Set VALIDATION_PENDING & Durable Sleep/Retry
    else Validation Failed
        WF->>UI: Create Exception + SLA Timer + Alert
        UI-->>WF: Signal: Revalidate or Supervisor Override
    end

    WF->>SAP: Saga 7a: Check Idempotency & Post GR (101 / Deliv PGR)
    SAP-->>WF: Material Document / Delivery Confirmation
    WF->>SAP: Saga 7b & 7c: Update LR/Vehicle + Attach Original PDF
    alt 7b or 7c Fails
        WF->>WF: Mark POSTED_FOLLOWUP_PENDING (Retry Follow-ups, Never Auto-Reverse GR)
    else All Succeeded
        WF->>WF: Mark POSTED + Append Hash-Chained Audit Event
    end
```

---

## 4. Run State Machine

```mermaid
stateDiagram-v2
    [*] --> RECEIVED
    RECEIVED --> DUPLICATE_LINKED: SHA-256 exists
    RECEIVED --> CLASSIFIED: Bundle split & page types assigned
    CLASSIFIED --> EXTRACTED: 3-tier extraction complete
    EXTRACTED --> IN_REVIEW: Critical field < confidence threshold
    EXTRACTED --> VALIDATING: All critical fields >= threshold
    IN_REVIEW --> VALIDATING: Reviewer submits corrections
    IN_REVIEW --> REJECTED: Reviewer rejects unreadable/invalid doc
    VALIDATING --> VALIDATION_PENDING: GSP API outage / timeout
    VALIDATION_PENDING --> VALIDATING: Backoff retry / GSP recovered
    VALIDATING --> VALIDATED: All compliance & SAP rules pass
    VALIDATING --> EXCEPTION: Rule failure (PO/Qty/EWB/Vehicle)
    EXCEPTION --> VALIDATING: Operator edits & revalidates
    EXCEPTION --> VALIDATED: Supervisor override (with reason)
    EXCEPTION --> REJECTED: Operator rejects document
    VALIDATED --> POSTED: Saga 7a+7b+7c succeeded (or DRY_RUN_PASSED)
    VALIDATED --> POSTED_FOLLOWUP_PENDING: 7a OK, 7b/7c failed
    POSTED_FOLLOWUP_PENDING --> POSTED: Follow-up retry succeeded
    RECEIVED --> FAILED: Unrecoverable system error (DLQ)
    EXTRACTED --> FAILED: Exhausted retries (DLQ)
    VALIDATING --> FAILED: Exhausted retries (DLQ)
```

---

## 5. Technology Stack & Licensing Matrix

| Layer | Primary OSS Choice | License | Enterprise / Optional Swaps |
| :--- | :--- | :--- | :--- |
| **API & Rules Service** | Python 3.12 + FastAPI + Pydantic v2 | MIT | Node/CAP OData V4 facade |
| **Orchestration** | Temporal Server + Python SDK | MIT | Kestra (Apache-2.0) or n8n (SUL) |
| **Preprocessing & QR** | OpenCV + `pyzbar` + `pypdfium2` | Apache-2.0 / MIT | `zxing-cpp` |
| **Layout & Table OCR** | IBM Docling + PaddleOCR | MIT / Apache-2.0 | SAP Document AI (BTP) |
| **VLM / LLM Fallback** | `Qwen2.5-VL` / `Llama-3.2-Vision` via Ollama/vLLM | Apache-2.0 / Open Weights | OpenAI / Azure OpenAI / SAP GenAI Hub |
| **Database & Search** | PostgreSQL 16 (`pg_trgm`, `uuid-ossp`) | PostgreSQL License | SAP BTP PostgreSQL / AWS RDS |
| **Cache & Rate Limit** | Redis 7 (or Valkey) | BSD-3-Clause | Valkey (BSD-3-Clause) |
| **Blob Storage** | MinIO (S3-compatible, Object Lock) | AGPL-3.0 (infra) / AWS S3 | AWS S3 / Azure Blob / SAP Object Store |
| **Review UI** | React 19 + TypeScript + Vite + `pdfjs-dist` | MIT / Apache-2.0 | SAPUI5 / Fiori Elements (BTP) |
| **Analytics & BI** | Metabase OSS + Grafana + OpenTelemetry | AGPL/Apache-2.0 | SAP Analytics Cloud / Power BI |
| **AuthN / AuthZ** | Keycloak (OIDC/OAuth2) / JWT RBAC | Apache-2.0 | SAP BTP XSUAA / IAS / Entra ID |

---

## 6. Deployment Topologies

### 6.1 Local Development & Demo (`docker-compose.yml`)
- Single host, 8–16 GB RAM (CPU-only works via Docling + PaddleOCR; optional GPU for local Ollama VLM).
- Includes: `api`, `worker`, `extractor`, `review-ui`, `temporal`, `postgres`, `redis`, `minio`, `mock-sap`, `mock-gsp`, `metabase`.

### 6.2 Production Self-Hosted (Kubernetes / Helm)
- Stateless horizontal scaling on `api`, `extractor` (GPU node pool optional for VLM), and `temporal-worker` pods.
- Managed PostgreSQL, S3/Azure Blob with WORM retention, external Keycloak/Entra ID OIDC, and Vault/External Secrets Operator.

### 6.3 Hybrid SAP BTP Enterprise Deployment
- Keep **Extraction + Validation + Temporal** on cloud/on-prem K8s or BTP Kyma; connect to on-premise S/4HANA through **SAP Cloud Connector + BTP Destination** or **API Management**; optionally surface the Review UI via SAP Work Zone using the OData V4 facade.
