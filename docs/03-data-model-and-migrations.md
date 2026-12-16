# 03 — Data Model & PostgreSQL Migrations

## 1. Design Goals

- Maintain 100% schema parity with Section 8 of the POC PDF (`documents`, `runs`, `extractions`, `validations`, `exceptions`, `audit_events`, `config_rules`, `kpi_daily`).
- Add **`run_groups`** to support multi-page/multi-document truck arrival bundles (e.g., Delivery Challan + E-Way Bill + LR scanned together).
- Add **`audit_events` SHA-256 hash chaining** (`prev_event_hash`, `event_hash`) so audit logs are cryptographically tamper-evident.
- Add **`pg_trgm`** GIN indexes for fast fuzzy matching against cached SAP material descriptions and vendor names.
- Add **`feedback_exports`** tracking for active-learning / golden-eval dataset generation.

---

## 2. Entity-Relationship Diagram

```mermaid
erDiagram
    run_groups ||--o{ runs : groups
    runs ||--o{ documents : contains
    documents ||--o{ extractions : produces
    runs ||--o{ validations : checked_by
    runs ||--o{ exceptions : raises
    runs ||--o{ audit_events : logs
    extractions ||--o{ feedback_exports : exports
```

---

## 3. Initial SQL Migration (`001_init_schema.sql`)

```sql
-- Enable extensions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";

-- Enumerated types
CREATE TYPE run_status AS ENUM (
    'RECEIVED',
    'DUPLICATE_LINKED',
    'CLASSIFIED',
    'EXTRACTED',
    'IN_REVIEW',
    'VALIDATING',
    'VALIDATION_PENDING',
    'VALIDATED',
    'EXCEPTION',
    'POSTED',
    'POSTED_FOLLOWUP_PENDING',
    'DRY_RUN_PASSED',
    'REJECTED',
    'FAILED'
);

CREATE TYPE doc_type AS ENUM (
    'DELIVERY_CHALLAN',
    'EWAY_BILL',
    'LORRY_RECEIPT',
    'BILL_OF_LADING',
    'UNKNOWN'
);

CREATE TYPE source_channel AS ENUM (
    'EMAIL',
    'WHATSAPP',
    'PORTAL',
    'SCANNER',
    'API'
);

CREATE TYPE rule_result AS ENUM ('PASS', 'FAIL', 'WARNING', 'SKIPPED', 'PENDING');
CREATE TYPE exception_severity AS ENUM ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL');
CREATE TYPE exception_status AS ENUM ('OPEN', 'ASSIGNED', 'ESCALATED', 'RESOLVED', 'OVERRIDDEN', 'REJECTED');

-- 1. Run Groups (bundles multiple documents from one arrival / upload)
CREATE TABLE run_groups (
    group_id        UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    source_channel  source_channel NOT NULL,
    sender          TEXT NOT NULL,
    plant           VARCHAR(10),
    correlation_key TEXT, -- e.g., email Message-ID or WhatsApp media group
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Runs (state of each logical document processing run)
CREATE TABLE runs (
    run_id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    group_id        UUID REFERENCES run_groups(group_id),
    parent_run_id   UUID REFERENCES runs(run_id), -- set if DUPLICATE_LINKED
    plant           VARCHAR(10),
    status          run_status NOT NULL DEFAULT 'RECEIVED',
    current_step    VARCHAR(64) NOT NULL DEFAULT 'INTAKE',
    dry_run         BOOLEAN NOT NULL DEFAULT FALSE,
    idempotency_key VARCHAR(128) UNIQUE NOT NULL,
    sap_reference   VARCHAR(64), -- Material Doc No + Year or Inbound Delivery
    sap_posting_mode VARCHAR(32), -- INBOUND_DELIVERY_PGR | PO_GR_101
    error_code      VARCHAR(64),
    error_message   TEXT,
    retry_count     INT NOT NULL DEFAULT 0,
    started_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at    TIMESTAMPTZ,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_runs_status_plant ON runs(status, plant);
CREATE INDEX idx_runs_started_at ON runs(started_at DESC);

-- 3. Documents (one row per received file or split logical sub-document)
CREATE TABLE documents (
    id                        UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    run_id                    UUID NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
    parent_document_id        UUID REFERENCES documents(id), -- original multi-page PDF
    source_channel            source_channel NOT NULL,
    sender                    TEXT NOT NULL,
    original_filename         TEXT NOT NULL,
    mime_type                 VARCHAR(128) NOT NULL,
    blob_uri                  TEXT NOT NULL,
    sha256                    CHAR(64) NOT NULL,
    page_range                VARCHAR(32), -- e.g. "1-2"
    doc_type                  doc_type NOT NULL DEFAULT 'UNKNOWN',
    classification_confidence NUMERIC(5,4),
    classification_method     VARCHAR(32), -- QR | HEURISTIC | DOCLING | VLM
    metadata_json             JSONB NOT NULL DEFAULT '{}'::jsonb,
    received_at               TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_documents_sha256 ON documents(sha256);
CREATE INDEX idx_documents_run_id ON documents(run_id);

-- 4. Extractions (structured payloads, per-field confidences, bboxes, human corrections)
CREATE TABLE extractions (
    id                      UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    document_id             UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    schema_version          VARCHAR(32) NOT NULL,
    extractor_tier          VARCHAR(32) NOT NULL, -- QR | DOCLING_PADDLE | VLM_LLM
    payload_json            JSONB NOT NULL,
    field_confidences_json  JSONB NOT NULL,
    bounding_boxes_json     JSONB NOT NULL DEFAULT '{}'::jsonb,
    qr_raw_payload          JSONB,
    corrected_payload_json  JSONB,
    corrected_by            TEXT,
    corrected_at            TIMESTAMPTZ,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_extractions_doc_id ON extractions(document_id);

-- 5. Validations (rule-by-rule audit of SAP, GST, EWB, and tolerance checks)
CREATE TABLE validations (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    run_id          UUID NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
    rule_code       VARCHAR(64) NOT NULL,
    rule_version    VARCHAR(16) NOT NULL DEFAULT 'v1',
    result          rule_result NOT NULL,
    details_json    JSONB NOT NULL DEFAULT '{}'::jsonb,
    checked_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_validations_run_id ON validations(run_id);

-- 6. Exceptions (Human Review & Exception Resolution work queue)
CREATE TABLE exceptions (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    run_id          UUID NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
    reason_code     VARCHAR(64) NOT NULL, -- LOW_CONFIDENCE, PO_NOT_FOUND, QTY_OUT_OF_TOLERANCE, EWB_EXPIRED, VEHICLE_MISMATCH, DUPLICATE_CHALLAN
    severity        exception_severity NOT NULL DEFAULT 'MEDIUM',
    assignee        TEXT,
    assigned_team   VARCHAR(64),
    status          exception_status NOT NULL DEFAULT 'OPEN',
    sla_due_at      TIMESTAMPTZ,
    escalated_at    TIMESTAMPTZ,
    resolution      TEXT,
    override_reason TEXT,
    resolved_by     TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    resolved_at     TIMESTAMPTZ
);

CREATE INDEX idx_exceptions_queue ON exceptions(status, assigned_team, severity, sla_due_at);

-- 7. Audit Events (Append-only, cryptographically hash-chained)
CREATE TABLE audit_events (
    seq_id          BIGSERIAL PRIMARY KEY,
    id              UUID UNIQUE NOT NULL DEFAULT uuid_generate_v4(),
    run_id          UUID NOT NULL REFERENCES runs(run_id),
    event_type      VARCHAR(64) NOT NULL,
    actor           TEXT NOT NULL, -- system:temporal | user:email | sap:odata
    input_sha256    CHAR(64),
    payload_json    JSONB NOT NULL DEFAULT '{}'::jsonb,
    prev_event_hash CHAR(64) NOT NULL,
    event_hash      CHAR(64) NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_audit_run_seq ON audit_events(run_id, seq_id);

-- Prevent UPDATE/DELETE on audit_events
CREATE OR REPLACE FUNCTION forbid_audit_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'audit_events is append-only and immutable';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_audit_immutable
BEFORE UPDATE OR DELETE ON audit_events
FOR EACH ROW EXECUTE FUNCTION forbid_audit_mutation();

-- 8. Config Rules (Thresholds, tolerances, SLA windows per plant/doc_type)
CREATE TABLE config_rules (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    key             VARCHAR(128) NOT NULL,
    plant           VARCHAR(10) NOT NULL DEFAULT '*',
    doc_type        doc_type,
    value           JSONB NOT NULL,
    valid_from      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    valid_to        TIMESTAMPTZ,
    updated_by      TEXT NOT NULL DEFAULT 'system'
);

CREATE UNIQUE INDEX idx_config_rules_active
    ON config_rules(key, plant, COALESCE(doc_type, 'UNKNOWN'))
    WHERE valid_to IS NULL;

-- 9. Material & Vendor Fuzzy Lookup Cache (synced from SAP or Mock SAP)
CREATE TABLE sap_material_cache (
    material_number     VARCHAR(40) PRIMARY KEY,
    description         TEXT NOT NULL,
    base_uom            VARCHAR(10) NOT NULL,
    hsn_code            VARCHAR(16),
    synced_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_material_desc_trgm
    ON sap_material_cache USING GIN (description gin_trgm_ops);

CREATE TABLE sap_vendor_gstin_map (
    gstin               CHAR(15) PRIMARY KEY,
    vendor_number       VARCHAR(20) NOT NULL,
    vendor_name         TEXT NOT NULL,
    synced_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 10. GSP E-Way Bill Cache (reduces paid GSP calls & handles transient downtime)
CREATE TABLE gsp_ewb_cache (
    ewb_number          VARCHAR(16) PRIMARY KEY,
    payload_json        JSONB NOT NULL,
    fetched_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at          TIMESTAMPTZ NOT NULL
);

-- 11. Feedback Exports (Active Learning / Golden Eval tracking)
CREATE TABLE feedback_exports (
    id                  UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    extraction_id       UUID NOT NULL REFERENCES extractions(id),
    export_batch_id     VARCHAR(64) NOT NULL,
    dataset_uri         TEXT NOT NULL,
    exported_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 12. KPI Daily View
CREATE OR REPLACE VIEW kpi_daily AS
SELECT
    DATE_TRUNC('day', r.started_at)::date AS date,
    COALESCE(r.plant, 'UNASSIGNED') AS plant,
    COUNT(*) FILTER (WHERE r.status <> 'DUPLICATE_LINKED') AS total_runs,
    ROUND(
        COUNT(*) FILTER (
            WHERE r.status = 'POSTED'
              AND NOT EXISTS (
                  SELECT 1 FROM exceptions e WHERE e.run_id = r.run_id
              )
        )::numeric / NULLIF(COUNT(*) FILTER (WHERE r.status IN ('POSTED', 'POSTED_FOLLOWUP_PENDING', 'REJECTED', 'FAILED')), 0),
        4
    ) AS auto_post_rate,
    ROUND(
        AVG(EXTRACT(EPOCH FROM (r.completed_at - r.started_at)) / 60.0)
        FILTER (WHERE r.completed_at IS NOT NULL AND r.status = 'POSTED')::numeric,
        2
    ) AS avg_dwell_minutes,
    ROUND(
        COUNT(DISTINCT e.run_id)::numeric /
        NULLIF(COUNT(*) FILTER (WHERE r.status <> 'DUPLICATE_LINKED'), 0),
        4
    ) AS exception_rate
FROM runs r
LEFT JOIN exceptions e ON e.run_id = r.run_id
GROUP BY 1, 2;
```

---

## 4. Seed Default `config_rules`

| `key` | `plant` | Example `value` | Purpose |
| :--- | :--- | :--- | :--- |
| `confidence.critical_fields` | `*` | `{"po_number": 0.90, "delivery_number": 0.90, "quantity": 0.90, "material_code": 0.88, "vehicle_number": 0.90, "ewb_number": 0.92}` | Triggers `IN_REVIEW` if below threshold |
| `confidence.non_critical_default` | `*` | `0.75` | Highlights field in UI without hard blocking |
| `tolerance.over_delivery_pct` | `*` | `5.0` | Additional tolerance if PO item lacks explicit limit |
| `ewb.mandatory_threshold_inr` | `*` | `50000` | Enforces EWB validation when consignment value >= ₹50,000 |
| `posting.allow_direct_po_gr` | `*` | `true` | If no open inbound delivery exists, post direct PO GR (101) |
| `sla.exception_minutes` | `*` | `30` | Escalates unresolved exception after 30 minutes |
