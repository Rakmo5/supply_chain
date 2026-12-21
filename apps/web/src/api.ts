import type {
  GoodsReceiptSummary,
  KpiMetrics,
  NotificationItem,
  PurchaseOrderSummary,
  RunDetail,
  RunSummary,
  ShipmentMapState,
} from "./types";

const BASE = "/api/v1";

async function jsonFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || `Request failed (${res.status})`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getKpis: () => jsonFetch<KpiMetrics>(`${BASE}/kpis`),
  listRuns: (status?: string) =>
    jsonFetch<{ items: RunSummary[]; total: number }>(
      `${BASE}/runs${status ? `?status=${encodeURIComponent(status)}` : ""}`
    ),
  getRunDetail: (runId: string) => jsonFetch<RunDetail>(`${BASE}/runs/${runId}`),
  submitReview: (runId: string, corrected_payload: Record<string, unknown>, comment?: string) =>
    jsonFetch<{ run_id: string; status: string; sap_reference: string | null }>(
      `${BASE}/runs/${runId}/review/submit`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ corrected_payload, comment }),
      }
    ),
  overrideException: (runId: string, override_reason: string) =>
    jsonFetch<{ run_id: string; status: string; sap_reference: string | null }>(
      `${BASE}/runs/${runId}/exceptions/override`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ override_reason }),
      }
    ),
  rejectRun: (runId: string, reason: string) =>
    jsonFetch<{ run_id: string; status: string }>(`${BASE}/runs/${runId}/exceptions/reject`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reason }),
    }),
  uploadDocument: async (file: File, plant: string, dryRun: boolean, channel = "PORTAL") => {
    const fd = new FormData();
    fd.append("files", file);
    fd.append("plant", plant);
    fd.append("dry_run", String(dryRun));
    fd.append("source_channel", channel);
    fd.append("sync_process", "true");
    return jsonFetch<{ group_id: string; runs: Array<{ run_id: string; status: string }> }>(
      `${BASE}/intake/upload`,
      { method: "POST", body: fd }
    );
  },
  listShipments: () => jsonFetch<ShipmentMapState[]>(`${BASE}/fleet/shipments`),
  tickSimulator: () => jsonFetch<{ updated: ShipmentMapState[] }>(`${BASE}/fleet/simulator/tick`, { method: "POST" }),
  listPurchaseOrders: () => jsonFetch<PurchaseOrderSummary[]>(`${BASE}/crm/purchase-orders`),
  listGoodsReceipts: () => jsonFetch<GoodsReceiptSummary[]>(`${BASE}/crm/goods-receipts`),
  listNotifications: () => jsonFetch<NotificationItem[]>(`${BASE}/notifications`),
  askAi: (question: string) =>
    jsonFetch<{ answer: string; highlighted_run_ids: string[] }>(`${BASE}/ai/ask`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
    }),
  verifyAudit: (runId: string) =>
    jsonFetch<{ run_id: string; valid: boolean; event_count: number }>(`${BASE}/audit/${runId}/verify`),
  getAuditTimeline: (runId: string) =>
    jsonFetch<
      Array<{
        seq_id: number;
        event_type: string;
        actor: string;
        event_hash: string;
        created_at: string;
      }>
    >(`${BASE}/audit/${runId}`),
};
