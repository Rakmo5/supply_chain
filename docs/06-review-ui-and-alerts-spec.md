# 06 — Review UI, Exception Routing & Alerting Specification

## 1. Experience Layer Strategy

To eliminate SAP BTP Work Zone / HTML5 App Repo lock-in while preserving enterprise SAP compatibility:
1. **Primary Open-Source UI**: Standalone **React 19 + TypeScript + Tailwind + `pdfjs-dist`** web app served via Nginx/Vite, authenticating via OIDC (Keycloak / Entra ID / BTP IAS).
2. **Optional SAP Fiori / UI5 Compatibility**: All UI operations consume versioned REST endpoints (`/api/v1/*`) documented in [core-api.yaml](openapi/core-api.yaml), with an optional thin CAP/OData V4 proxy for teams mounting the app inside SAP Fiori Launchpad.

---

## 2. Core Screens & UX Requirements

### 2.1 Screen 1 — Work Queue (`/queue`)
- **Filters**: `plant`, `doc_type`, `status` (`IN_REVIEW`, `EXCEPTION`, `VALIDATION_PENDING`, `POSTED_FOLLOWUP_PENDING`, `FAILED`), `reason_code`, `severity`, `assignee`, `age` (highlight SLA breaches > 30 min).
- **Columns**: Run ID, Arrival Bundle (`group_id`), Channel icon (Email/WhatsApp/Scan/Portal), Doc Type badge, Supplier Name, PO / Challan No, Reason Code, SLA Countdown, Assignee.
- **Bulk Actions**: Assign to me, Reassign team, Replay failed DLQ runs.

### 2.2 Screen 2 — Split-Pane Review & Correct (`/runs/:runId/review`)
Designed for **< 2 minute** operator resolution:
- **Left Pane — Interactive Document Viewer (`pdfjs-dist` + SVG Overlay)**:
  - Page thumbnails for multi-page bundles.
  - Zoom (`50%`–`300%`), Rotate (`90°` increments), Pan.
  - **Confidence-Colored Bounding Boxes**:
    - Green (`>= threshold`), Amber (`non-critical < 0.75`), Red (`critical < threshold`).
  - Clicking any form field on the right **scrolls & zooms** to its bounding box on the left.
- **Right Pane — Editable Extraction Form & PO Value Help**:
  - Header fields + editable Line Items table.
  - Low-confidence fields pinned to top / outlined in red with confidence badge (e.g., `0.62`).
  - **PO / Material Value Help Modal**: Search live/cached SAP PO items (`GET /api/v1/sap/purchase-orders/{poNumber}` or `pg_trgm` material search) and bind extracted lines to `POItem` numbers with one click.
  - **Keyboard Shortcuts**: `Tab` cycles low-confidence fields; `Ctrl+Enter` submits & revalidates.

### 2.3 Screen 3 — Exception Resolution (`/runs/:runId/exceptions`)
- Displays failed validation rules side-by-side with **SAP Comparison Data** (e.g., Extracted Qty `120 EA` vs. PO Open Qty `100 EA`, Over-Delivery Tolerance `5%`; or Extracted Vehicle `MH12AB1234` vs. GSP EWB Vehicle `MH12AB9999`).
- **Role-Gated Actions**:
  - **Correct & Revalidate** *(Reviewer / Supervisor)* -> updates `corrected_payload_json`, signals Temporal to jump back to Step 5 (`VALIDATING`).
  - **Approve / Override with Reason** *(Supervisor role only)* -> requires structured `override_reason` dropdown + free-text justification; signals Temporal to proceed to Step 7 (`VALIDATED`).
  - **Reject Document** *(Reviewer / Supervisor)* -> sets `REJECTED`, notifies sender if configured.
  - **Reassign** -> transfers to another plant team or user.

### 2.4 Screen 4 — Audit Timeline (`/runs/:runId/audit`)
- Chronological timeline of `audit_events` showing actor, timestamp, input SHA-256, rule diffs, hash-chain verification badge (`Chain Verified ✓`), and clickable links to SAP Material Document / Inbound Delivery and MinIO original PDF.

---

## 3. Step 6: Routing, SLA & Alerting

### 3.1 Plant & Team Routing Rules
- Exceptions map `(plant, reason_code)` -> `assigned_team`:
  - `PO_NOT_FOUND`, `QTY_OUT_OF_TOLERANCE` -> `plant_{plant}_receiving_leads`
  - `EWB_EXPIRED`, `GSTIN_MISMATCH`, `VEHICLE_MISMATCH` -> `plant_{plant}_gate_compliance`
  - `LOW_CONFIDENCE` -> `plant_{plant}_doc_reviewers`

### 3.2 SLA Escalation (Temporal Durable Timer)
- Every `EXCEPTION` starts a Temporal timer for `config_rules['sla.exception_minutes']` (default `30` minutes).
- If unresolved when timer fires:
  1. Update `exceptions.status = 'ESCALATED'`, `escalated_at = NOW()`.
  2. Emit escalation alert to plant supervisor channel.

### 3.3 Alert Channel Payloads

#### Microsoft Teams Adaptive Card (Webhook / Graph)
- Header: `[ALERT | HIGH] Exception on Plant 1000 — EWB_EXPIRED`
- Facts: `Run ID`, `Supplier`, `PO Number`, `Challan No`, `Vehicle No`, `SLA Due`.
- Action Button: `Open in Review UI` -> deep link `https://dockflow.example.com/runs/{run_id}/review`.

#### WhatsApp Business Template Message (Meta Cloud API)
- Uses pre-approved utility template `dockflow_exception_alert_v1` with variables:
  - `{{1}}`: Plant code (`1000`)
  - `{{2}}`: Reason code (`QTY_OUT_OF_TOLERANCE`)
  - `{{3}}`: PO / Challan reference (`PO 4500019283 / DC-8821`)
  - `{{4}}`: Deep-link URL suffix (`runs/{run_id}/review`)
- **Compliance**: Only sends business-initiated templates to opted-in internal staff or opted-in transporter numbers; respects 24-hour session windows.
