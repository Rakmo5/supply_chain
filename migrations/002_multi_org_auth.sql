-- Migration 002: Multi-Organization & 3-Party (Buyer / Seller / Transporter) Isolation

DO $$ BEGIN
    CREATE TYPE org_type AS ENUM ('BUYER', 'SELLER', 'TRANSPORTER', 'PLATFORM_ADMIN');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

CREATE TABLE IF NOT EXISTS organizations (
    id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    slug        VARCHAR(64) UNIQUE NOT NULL,
    name        TEXT NOT NULL,
    org_type    org_type NOT NULL,
    gstin       CHAR(15),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS users (
    id            UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    email         TEXT UNIQUE NOT NULL,
    full_name     TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    is_active     BOOLEAN NOT NULL DEFAULT TRUE,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS org_memberships (
    id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id     UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    org_id      UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    role        VARCHAR(24) NOT NULL DEFAULT 'OPERATOR',
    UNIQUE (user_id, org_id)
);

ALTER TABLE plants ADD COLUMN IF NOT EXISTS org_id UUID REFERENCES organizations(id);
ALTER TABLE vendors ADD COLUMN IF NOT EXISTS seller_org_id UUID REFERENCES organizations(id);

ALTER TABLE purchase_orders
    ADD COLUMN IF NOT EXISTS buyer_org_id UUID REFERENCES organizations(id),
    ADD COLUMN IF NOT EXISTS seller_org_id UUID REFERENCES organizations(id);

ALTER TABLE runs
    ADD COLUMN IF NOT EXISTS buyer_org_id UUID REFERENCES organizations(id),
    ADD COLUMN IF NOT EXISTS seller_org_id UUID REFERENCES organizations(id),
    ADD COLUMN IF NOT EXISTS transporter_org_id UUID REFERENCES organizations(id),
    ADD COLUMN IF NOT EXISTS created_by_org_id UUID REFERENCES organizations(id);

ALTER TABLE goods_receipts
    ADD COLUMN IF NOT EXISTS buyer_org_id UUID REFERENCES organizations(id),
    ADD COLUMN IF NOT EXISTS seller_org_id UUID REFERENCES organizations(id);

ALTER TABLE shipments
    ADD COLUMN IF NOT EXISTS buyer_org_id UUID REFERENCES organizations(id),
    ADD COLUMN IF NOT EXISTS seller_org_id UUID REFERENCES organizations(id),
    ADD COLUMN IF NOT EXISTS transporter_org_id UUID REFERENCES organizations(id);

ALTER TABLE notifications
    ADD COLUMN IF NOT EXISTS org_id UUID REFERENCES organizations(id);

CREATE INDEX IF NOT EXISTS idx_runs_orgs ON runs(buyer_org_id, seller_org_id, transporter_org_id);
CREATE INDEX IF NOT EXISTS idx_po_orgs ON purchase_orders(buyer_org_id, seller_org_id);
CREATE INDEX IF NOT EXISTS idx_shipments_orgs ON shipments(buyer_org_id, seller_org_id, transporter_org_id);
