export type OrgType = "BUYER" | "SELLER" | "TRANSPORTER" | "PLATFORM_ADMIN";
export type UserRole = "ADMIN" | "SUPERVISOR" | "OPERATOR" | "DRIVER" | "AUDITOR";

export interface Principal {
  user_id: string;
  email: string;
  full_name: string;
  org_id: string;
  org_name: string;
  org_type: OrgType;
  role: UserRole;
}

export interface DemoAccount {
  email: string;
  org_name: string;
  org_type: OrgType;
  role: UserRole;
}

export type RunStatus =
  | "RECEIVED"
  | "DUPLICATE_LINKED"
  | "CLASSIFIED"
  | "EXTRACTED"
  | "IN_REVIEW"
  | "VALIDATING"
  | "VALIDATION_PENDING"
  | "VALIDATED"
  | "EXCEPTION"
  | "POSTED"
  | "POSTED_FOLLOWUP_PENDING"
  | "DRY_RUN_PASSED"
  | "REJECTED"
  | "FAILED";

export interface RunSummary {
  run_id: string;
  group_id: string | null;
  plant: string | null;
  status: RunStatus;
  doc_type: string;
  filename: string | null;
  source_channel: string | null;
  ai_headline: string | null;
  risk_level: "LOW" | "MEDIUM" | "HIGH" | null;
  sap_reference: string | null;
  started_at: string | null;
}

export interface BoundingBox {
  page: number;
  x1: number;
  y1: number;
  x2: number;
  y2: number;
}

export interface RunDetail extends RunSummary {
  current_step: string;
  dry_run: boolean;
  mime_type: string | null;
  document_url: string;
  extraction: {
    id: string;
    extractor_tier: string;
    payload: Record<string, unknown>;
    original_payload: Record<string, unknown>;
    field_confidences: Record<string, number>;
    bounding_boxes: Record<string, BoundingBox>;
    corrected_by: string | null;
  } | null;
  ai_brief: {
    headline: string;
    summary_bullets: string[];
    risk_level: "LOW" | "MEDIUM" | "HIGH";
    suggested_action: string | null;
    model_used: string;
  } | null;
  validations: Array<{
    rule_code: string;
    result: "PASS" | "FAIL" | "WARNING" | "SKIPPED" | "PENDING";
    details: Record<string, unknown>;
  }>;
  exceptions: Array<{
    id: string;
    reason_code: string;
    severity: string;
    status: string;
    resolution: string | null;
    override_reason: string | null;
  }>;
  shipment: {
    shipment_id: string;
    vehicle_number: string | null;
    status: string;
    eta_minutes: number | null;
    distance_km: number | null;
  } | null;
}

export interface ShipmentMapState {
  shipment_id: string;
  po_number: string | null;
  vendor_name: string | null;
  plant_code: string | null;
  vehicle_number: string | null;
  status: string;
  origin_lat: number | null;
  origin_lng: number | null;
  current_lat: number | null;
  current_lng: number | null;
  eta_minutes: number | null;
  distance_km: number | null;
}

export interface KpiMetrics {
  total_runs: number;
  auto_post_rate: number;
  avg_dwell_minutes: number;
  open_exceptions: number;
  active_trucks: number;
}

export interface NotificationItem {
  id: string;
  event_type: string;
  title: string;
  body: string;
  deep_link: string;
  is_read: boolean;
  created_at: string;
}

export interface PurchaseOrderSummary {
  po_number: string;
  vendor_name: string;
  vendor_gstin: string | null;
  plant_code: string;
  status: string;
  items: Array<{
    item_no: number;
    material_code: string;
    ordered_qty: number;
    received_qty: number;
    uom: string;
  }>;
}

export interface GoodsReceiptSummary {
  gr_number: string;
  run_id: string;
  po_number: string;
  plant_code: string;
  challan_number: string | null;
  vehicle_number: string | null;
  posted_by: string;
  posted_at: string;
}
