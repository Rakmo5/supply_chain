# 07 — Security, Testing, Observability & 8-Week Delivery Roadmap

## 1. Security & Compliance Architecture

1. **Connectivity & Network Isolation**:
   - Production S/4HANA on-premise traffic traverses **SAP Cloud Connector + BTP Destination** or mutual-TLS VPN/API Management. Only required OData services are exposed in the allow-list.
2. **Least-Privilege Authentication**:
   - **UI / API**: OIDC/OAuth 2.0 (Keycloak / Entra ID / BTP IAS) with RBAC roles:
     - `dockflow.uploader` (upload portal only)
     - `dockflow.reviewer` (view queue, edit extractions, revalidate, reject)
     - `dockflow.supervisor` (override validation failures, configure thresholds, manage DLQ)
     - `dockflow.auditor` (read-only access to `audit_events` & originals)
   - **SAP Technical Users**: Separate read-only user (`Z_DOCKFLOW_READ`) for Step 5 lookups and write-scoped user (`Z_DOCKFLOW_GR_POST`) for Step 7 posting—never `SAP_ALL`.
3. **Secrets & Credential Handling**:
   - Zero secrets in git, Dockerfiles, or workflow code. Use HashiCorp Vault / K8s External Secrets / BTP Credential Store.
   - Verify HMAC signatures on WhatsApp (`X-Hub-Signature-256`) and Portal webhooks.
4. **PII & GST Data Retention**:
   - Driver names, phone numbers, and vehicle records are encrypted at rest (Postgres TDE/disk encryption + MinIO SSE-S3/KMS).
   - Configurable retention policy aligned with Indian GST statutory retention (typically 6–8 years for tax/audit records; raw WhatsApp chat phone metadata anonymized after configurable TTL if policy dictates).
5. **Audit Integrity**:
   - Database trigger forbids `UPDATE`/`DELETE` on `audit_events`.
   - Each event stores `event_hash = SHA256(prev_event_hash || run_id || event_type || actor || payload_json || created_at)` and exposes a `/api/v1/audit/verify` integrity check endpoint.

---

## 2. Automated Testing & Extraction Evaluation Strategy

### 2.1 Extraction Benchmark CLI (`evals/run_benchmark.py`)
- Evaluates Tier 1 (`Docling + PaddleOCR`) and Tier 2 (`VLM/LLM`) against a **held-out Golden Dataset** (`>= 100` documents per type across suppliers & transporters).
- **Metrics Reported in CI**:
  - Per-field **Exact Match / Normalized Match** (`po_number`, `ewb_number`, `vehicle_number`, `supplier_gstin`, `challan_number`).
  - Line-item **Precision, Recall, F1** (quantity & material code).
  - **Auto-Post Safety Rate**: % of runs passing confidence gate that have **zero critical-field errors** (target: `> 99%`, matching `< 1%` error rate KPI).

### 2.2 Test Pyramid

| Layer | Scope | Tooling |
| :--- | :--- | :--- |
| **Unit Tests** | GSTIN Mod-36 checksum, vehicle regex, date/UoM normalization, tolerance math, hash-chain verification | `pytest` |
| **Contract & Mock E2E** | Full pipeline against **Mock SAP S/4HANA** + **Mock GSP**: PO found, direct PO 101 vs inbound delivery PGR, qty out of tolerance, duplicate challan, expired EWB, GSP outage `VALIDATION_PENDING` recovery, Saga 7a ok + 7c fail (`POSTED_FOLLOWUP_PENDING`) | `pytest` + `docker compose` |
| **Negative & Chaos Tests** | Rotated/blurred scans, multi-document bundled PDFs, handwritten LRs, missing pages, duplicate SHA-256 uploads, SAP HTTP 429/503 retries, CSRF token expiry | `pytest` + fault injection |
| **UI E2E Tests** | Work queue filtering, bounding-box click-to-zoom, PO value help, supervisor override with reason | `Playwright` |
| **Performance / Load** | Expected daily volume + peak gate burst (e.g., 500 docs/hour), Temporal worker concurrency, queue depth & p95 latency | `Locust` / `k6` |

---

## 3. KPI Computation & Observability

- **OpenTelemetry**: Trace every run across `FastAPI -> Temporal -> Extractor -> GSP -> SAP OData` using `trace_id = run_id`.
- **Grafana Operational Metrics**:
  - `dockflow_runs_total{status, plant, doc_type}`
  - `dockflow_stage_duration_seconds{stage}` (intake, extract, validate, sap_post)
  - `dockflow_gsp_requests_total{outcome}` (cache_hit, live_ok, error)
  - `dockflow_exceptions_open{reason_code, plant}`
- **Metabase Business KPIs** (backed by `kpi_daily` and custom SQL views):
  - Straight-Through Auto-Post Rate (`>= 60%` target)
  - Median & p90 Dwell Time (Intake -> GR Posted, target `-70%`)
  - Exception Turnaround Median (target `< 30 min`)
  - Per-Supplier & Per-Transporter Extraction Accuracy & Exception Pareto.

---

## 4. 8-Week Delivery Roadmap & Sprint Backlog

| Phase | Weeks | Key Engineering Deliverables | Exit Criteria |
| :--- | :---: | :--- | :--- |
| **Phase 1: Discovery & Golden Dataset** | **1** | Collect 100+ sample docs/type; measure manual GR baseline cycle time & error rate; confirm S/4HANA APIs (IM vs WM/EWM, inbound delivery vs direct PO, custom fields); select pilot plant & 5–10 suppliers | Baseline KPI report, signed discovery checklist, sanitized sample dataset |
| **Phase 2: Foundation & Local Sandbox** | **2** | Provision `docker-compose.yml` (Postgres, Redis, MinIO, Temporal); implement `001_init_schema.sql`; build **Mock SAP S/4HANA** & **Mock GSP** servers; wire OIDC + secrets | `docker compose up` healthy; Mock SAP & GSP E2E smoke test green |
| **Phase 3: Intake & 3-Tier AI Pipeline** | **3–4** | Email/WhatsApp/Portal/Scanner adapters; SHA-256 dedup; OpenCV preprocess; QR decoder + Bundle Splitter; Docling+PaddleOCR + VLM fallback; field normalizer & confidence gate | Extraction benchmark report hitting target F1 on held-out set |
| **Phase 4: Validation & SAP Saga** | **4–6** | Offline GSTIN/QR checks; GSP adapter + Redis cache + `VALIDATION_PENDING`; `pg_trgm` material matching & UoM engine; S/4HANA OData V2/V4 connector (`CSRF`, idempotency, 7a->7b->7c saga, dry-run mode) | Full E2E flow passing in **Dry-Run**, then **Live SAP Sandbox** |
| **Phase 5: Review UI, Alerts & BI** | **5–7** | React Split-Pane Review UI with PDF.js bounding boxes & PO value help; Exception Resolution + Supervisor Override; Teams/WhatsApp alerts + 30-min SLA escalation; Metabase/Grafana dashboards | Warehouse users complete usability walkthrough without engineering help |
| **Phase 6: Shadow UAT & Go/No-Go** | **7–8** | 2-week parallel shadow run at pilot plant alongside manual MIGO/GR; collect Golden Eval corrections; tune thresholds & supplier templates; security review | POC targets met (`>=60%` STP, `<1%` error, `<30m` exception turnaround) -> Production Go/No-Go sign-off |

---

## 5. Open Discovery Decisions to Lock in Week 1

1. Target S/4HANA topology: On-Premise (Cloud Connector) vs. Private/Public Cloud (Communication Arrangements) vs. ECC (`PyRFC`).
2. Posting path: Inbound Delivery PGR vs. Direct PO Goods Receipt (`101`) vs. hybrid.
3. Warehouse management scope: IM-only vs. WM vs. EWM.
4. Plant & material-group over/under-delivery tolerance matrix.
5. Supervisor override authorization matrix & audit retention period (6–8 years).
6. Peak daily and hourly gate arrival volumes (determines extractor CPU/GPU sizing).
