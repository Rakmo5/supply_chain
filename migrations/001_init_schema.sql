-- PostgreSQL 16 Schema for DockFlow OSS (Supply Chain CRM + Document AI + Live Fleet)
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";

DO $$ BEGIN
    CREATE TYPE run_status AS ENUM (
        'RECEIVED', 'DUPLICATE_LINKED', 'CLASSIFIED', 'EXTRACTED',
        'IN_REVIEW', 'VALIDATING', 'VALIDATION_PENDING', 'VALIDATED',
        'EXCEPTION', 'POSTED', 'POSTED_FOLLOWUP_PENDING',
        'DRY_RUN_PASSED', 'REJECTED', 'FAILED'
    );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE doc_type AS ENUM (
        'DELIVERY_CHALLAN', 'EWAY_BILL', 'LORRY_RECEIPT', 'BILL_OF_LADING', 'UNKNOWN'
    );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE source_channel AS ENUM ('EMAIL', 'WHATSAPP', 'PORTAL', 'SCANNER', 'MOBILE_PWA', 'API');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE rule_result AS ENUM ('PASS', 'FAIL', 'WARNING', 'SKIPPED', 'PENDING');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE exception_severity AS ENUM ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE exception_status AS ENUM ('OPEN', 'ASSIGNED', 'ESCALATED', 'RESOLVED', 'OVERRIDDEN', 'REJECTED');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE shipment_status AS ENUM ('DISPATCHED', 'IN_TRANSIT', 'ARRIVING_AT_GATE', 'AT_DOCK', 'RECEIVED', 'DELAYED');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

CREATE TABLE IF NOT EXISTS plants (
    plant_code      VARCHAR(10) PRIMARY KEY,
    name            TEXT NOT NULL,
    gstin           CHAR(15),
    lat             DOUBLE PRECISION NOT NULL,
    lng             DOUBLE PRECISION NOT NULL,
    geofence_m      INT NOT NULL DEFAULT 500
);

CREATE TABLE IF NOT EXISTS vendors (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    vendor_code     VARCHAR(32) UNIQUE NOT NULL,
    name            TEXT NOT NULL,
    gstin           CHAR(15) UNIQUE,
    phone           VARCHAR(24),
    email           TEXT,
    city            TEXT,
    lat             DOUBLE PRECISION,
    lng             DOUBLE PRECISION,
    external_sap_id VARCHAR(20),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS materials (
    material_code   VARCHAR(40) PRIMARY KEY,
    description     TEXT NOT NULL,
    base_uom        VARCHAR(10) NOT NULL DEFAULT 'EA',
    hsn_code        VARCHAR(16),
    stock_on_hand   NUMERIC(14,3) NOT NULL DEFAULT 0,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_materials_desc_trgm ON materials USING GIN (description gin_trgm_ops);

CREATE TABLE IF NOT EXISTS purchase_orders (
    po_number       VARCHAR(20) PRIMARY KEY,
    vendor_id       UUID NOT NULL REFERENCES vendors(id),
    plant_code      VARCHAR(10) NOT NULL REFERENCES plants(plant_code),
    status          VARCHAR(24) NOT NULL DEFAULT 'RELEASED',
    currency        CHAR(3) NOT NULL DEFAULT 'INR',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS po_items (
    id                    UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    po_number             VARCHAR(20) NOT NULL REFERENCES purchase_orders(po_number) ON DELETE CASCADE,
    item_no               INT NOT NULL,
    material_code         VARCHAR(40) NOT NULL REFERENCES materials(material_code),
    supplier_material_no  VARCHAR(40),
    ordered_qty           NUMERIC(14,3) NOT NULL,
    received_qty          NUMERIC(14,3) NOT NULL DEFAULT 0,
    uom                   VARCHAR(10) NOT NULL,
    over_delivery_tol_pct NUMERIC(5,2) NOT NULL DEFAULT 5.00,
    UNIQUE (po_number, item_no)
);

CREATE TABLE IF NOT EXISTS run_groups (
    group_id        UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    source_channel  source_channel NOT NULL,
    sender          TEXT NOT NULL,
    plant           VARCHAR(10),
    correlation_key TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS runs (
    run_id           UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    group_id         UUID REFERENCES run_groups(group_id),
    parent_run_id    UUID REFERENCES runs(run_id),
    plant            VARCHAR(10),
    status           run_status NOT NULL DEFAULT 'RECEIVED',
    current_step     VARCHAR(64) NOT NULL DEFAULT 'INTAKE',
    dry_run          BOOLEAN NOT NULL DEFAULT FALSE,
    idempotency_key  VARCHAR(128) UNIQUE NOT NULL,
    sap_reference    VARCHAR(64),
    error_code       VARCHAR(64),
    error_message    TEXT,
    retry_count      INT NOT NULL DEFAULT 0,
    started_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at     TIMESTAMPTZ,
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_runs_status_plant ON runs(status, plant);

CREATE TABLE IF NOT EXISTS documents (
    id                        UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    run_id                    UUID NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
    parent_document_id        UUID REFERENCES documents(id),
    source_channel            source_channel NOT NULL,
    sender                    TEXT NOT NULL,
    original_filename         TEXT NOT NULL,
    mime_type                 VARCHAR(128) NOT NULL,
    blob_uri                  TEXT NOT NULL,
    sha256                    CHAR(64) NOT NULL,
    page_range                VARCHAR(32),
    doc_type                  doc_type NOT NULL DEFAULT 'UNKNOWN',
    classification_confidence NUMERIC(5,4),
    metadata_json             JSONB NOT NULL DEFAULT '{}'::jsonb,
    received_at               TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_documents_sha256 ON documents(sha256);

CREATE TABLE IF NOT EXISTS extractions (
    id                      UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    document_id             UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    schema_version          VARCHAR(32) NOT NULL,
    extractor_tier          VARCHAR(32) NOT NULL,
    payload_json            JSONB NOT NULL,
    field_confidences_json  JSONB NOT NULL,
    bounding_boxes_json     JSONB NOT NULL DEFAULT '{}'::jsonb,
    qr_raw_payload          JSONB,
    corrected_payload_json  JSONB,
    corrected_by            TEXT,
    corrected_at            TIMESTAMPTZ,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS validations (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    run_id          UUID NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
    rule_code       VARCHAR(64) NOT NULL,
    result          rule_result NOT NULL,
    details_json    JSONB NOT NULL DEFAULT '{}'::jsonb,
    checked_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS exceptions (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    run_id          UUID NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
    reason_code     VARCHAR(64) NOT NULL,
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

CREATE TABLE IF NOT EXISTS goods_receipts (
    gr_number         VARCHAR(32) PRIMARY KEY,
    run_id            UUID UNIQUE NOT NULL REFERENCES runs(run_id),
    po_number         VARCHAR(20) NOT NULL REFERENCES purchase_orders(po_number),
    plant_code        VARCHAR(10) NOT NULL REFERENCES plants(plant_code),
    challan_number    VARCHAR(64),
    ewb_number        VARCHAR(16),
    lr_number         VARCHAR(64),
    vehicle_number    VARCHAR(20),
    transporter_name  TEXT,
    posted_by         TEXT NOT NULL,
    posted_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS gr_items (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    gr_number       VARCHAR(32) NOT NULL REFERENCES goods_receipts(gr_number) ON DELETE CASCADE,
    po_item_id      UUID NOT NULL REFERENCES po_items(id),
    material_code   VARCHAR(40) NOT NULL REFERENCES materials(material_code),
    received_qty    NUMERIC(14,3) NOT NULL,
    uom             VARCHAR(10) NOT NULL
);

CREATE TABLE IF NOT EXISTS erp_sync_outbox (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    gr_number       VARCHAR(32) NOT NULL REFERENCES goods_receipts(gr_number),
    target_erp      VARCHAR(32) NOT NULL,
    status          VARCHAR(24) NOT NULL DEFAULT 'PENDING',
    external_ref    VARCHAR(64),
    last_error      TEXT,
    attempts        INT NOT NULL DEFAULT 0,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS shipments (
    shipment_id       UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    group_id          UUID REFERENCES run_groups(group_id),
    po_number         VARCHAR(20) REFERENCES purchase_orders(po_number),
    vendor_id         UUID REFERENCES vendors(id),
    plant_code        VARCHAR(10) REFERENCES plants(plant_code),
    vehicle_number    VARCHAR(20),
    status            shipment_status NOT NULL DEFAULT 'IN_TRANSIT',
    origin_lat        DOUBLE PRECISION,
    origin_lng        DOUBLE PRECISION,
    current_lat       DOUBLE PRECISION,
    current_lng       DOUBLE PRECISION,
    eta_minutes       INT,
    distance_km       NUMERIC(8,2),
    route_geojson     JSONB,
    last_ping_at      TIMESTAMPTZ,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS vehicle_telemetry (
    id              BIGSERIAL PRIMARY KEY,
    shipment_id     UUID REFERENCES shipments(shipment_id) ON DELETE CASCADE,
    vehicle_number  VARCHAR(20) NOT NULL,
    lat             DOUBLE PRECISION NOT NULL,
    lng             DOUBLE PRECISION NOT NULL,
    speed_kmph      NUMERIC(6,2),
    heading_deg     NUMERIC(5,2),
    source          VARCHAR(24) NOT NULL,
    recorded_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS ai_briefs (
    id               UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    run_id           UUID REFERENCES runs(run_id) ON DELETE CASCADE,
    shipment_id      UUID REFERENCES shipments(shipment_id) ON DELETE CASCADE,
    headline         TEXT NOT NULL,
    summary_bullets  JSONB NOT NULL,
    risk_level       VARCHAR(16) NOT NULL,
    suggested_action TEXT,
    viz_payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    model_used       VARCHAR(64) NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS notifications (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    plant_code      VARCHAR(10),
    event_type      VARCHAR(64) NOT NULL,
    title           TEXT NOT NULL,
    body            TEXT NOT NULL,
    deep_link       TEXT NOT NULL,
    is_read         BOOLEAN NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS audit_events (
    seq_id          BIGSERIAL PRIMARY KEY,
    id              UUID UNIQUE NOT NULL DEFAULT uuid_generate_v4(),
    run_id          UUID NOT NULL REFERENCES runs(run_id),
    event_type      VARCHAR(64) NOT NULL,
    actor           TEXT NOT NULL,
    input_sha256    CHAR(64),
    payload_json    JSONB NOT NULL DEFAULT '{}'::jsonb,
    prev_event_hash CHAR(64) NOT NULL,
    event_hash      CHAR(64) NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE OR REPLACE FUNCTION forbid_audit_mutation() RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'audit_events is append-only and immutable';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_audit_immutable ON audit_events;
CREATE TRIGGER trg_audit_immutable
BEFORE UPDATE OR DELETE ON audit_events
FOR EACH ROW EXECUTE FUNCTION forbid_audit_mutation();

CREATE TABLE IF NOT EXISTS config_rules (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    key             VARCHAR(128) NOT NULL,
    plant           VARCHAR(10) NOT NULL DEFAULT '*',
    doc_type        doc_type,
    value           JSONB NOT NULL,
    valid_from      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    valid_to        TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS gsp_ewb_cache (
    ewb_number      VARCHAR(16) PRIMARY KEY,
    payload_json    JSONB NOT NULL,
    fetched_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at      TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS feedback_exports (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    extraction_id   UUID NOT NULL REFERENCES extractions(id),
    export_batch_id VARCHAR(64) NOT NULL,
    dataset_uri     TEXT NOT NULL,
    exported_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE OR REPLACE VIEW kpi_daily AS
SELECT
    DATE_TRUNC('day', r.started_at)::date AS date,
    COALESCE(r.plant, 'UNASSIGNED') AS plant,
    COUNT(*) FILTER (WHERE r.status <> 'DUPLICATE_LINKED') AS total_runs,
    ROUND(
        COUNT(*) FILTER (
            WHERE r.status = 'POSTED'
              AND NOT EXISTS (SELECT 1 FROM exceptions e WHERE e.run_id = r.run_id)
        )::numeric / NULLIF(COUNT(*) FILTER (WHERE r.status IN ('POSTED', 'POSTED_FOLLOWUP_PENDING', 'REJECTED', 'FAILED')), 0),
        4
    ) AS auto_post_rate,
    ROUND(
        AVG(EXTRACT(EPOCH FROM (r.completed_at - r.started_at)) / 60.0)
        FILTER (WHERE r.completed_at IS NOT NULL AND r.status = 'POSTED')::numeric,
        2
    ) AS avg_dwell_minutes,
    ROUND(
        COUNT(DISTINCT e.run_id)::numeric / NULLIF(COUNT(*) FILTER (WHERE r.status <> 'DUPLICATE_LINKED'), 0),
        4
    ) AS exception_rate
FROM runs r
LEFT JOIN exceptions e ON e.run_id = r.run_id
GROUP BY 1, 2;
