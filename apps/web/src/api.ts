import type {
  DemoAccount,
  GoodsReceiptSummary,
  KpiMetrics,
  NotificationItem,
  Principal,
  PurchaseOrderSummary,
  RunDetail,
  RunSummary,
  ShipmentMapState,
} from "./types";

const BASE = "/api/v1";
const TOKEN_KEY = "dockflow_token";
const PRINCIPAL_KEY = "dockflow_principal";

export function getStoredSession(): { token: string; principal: Principal } | null {
  const token = localStorage.getItem(TOKEN_KEY);
  const raw = localStorage.getItem(PRINCIPAL_KEY);
  if (!token || !raw) return null;
  try {
    return { token, principal: JSON.parse(raw) as Principal };
  } catch {
    return null;
  }
}

export function setStoredSession(token: string, principal: Principal): void {
  localStorage.setItem(TOKEN_KEY, token);
  localStorage.setItem(PRINCIPAL_KEY, JSON.stringify(principal));
}

export function clearStoredSession(): void {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(PRINCIPAL_KEY);
}

async function jsonFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const session = getStoredSession();
  const headers = new Headers(init?.headers);
  if (session?.token) {
    headers.set("Authorization", `Bearer ${session.token}`);
  }
  const res = await fetch(url, { ...init, headers });
  if (res.status === 401) {
    clearStoredSession();
  }
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || `Request failed (${res.status})`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  listDemoAccounts: () => jsonFetch<DemoAccount[]>(`${BASE}/auth/demo-accounts`),
  login: async (email: string, password: string) => {
    const data = await jsonFetch<{ access_token: string; principal: Principal }>(`${BASE}/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    });
    setStoredSession(data.access_token, data.principal);
    return data;
  },
  register: async (payload: {
    email: string;
    password: string;
    full_name: string;
    org_name: string;
    org_type: string;
  }) => {
    const data = await jsonFetch<{ access_token: string; principal: Principal }>(`${BASE}/auth/register`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    setStoredSession(data.access_token, data.principal);
    return data;
  },
  getKpis: () => jsonFetch<KpiMetrics>(`${BASE}/kpis`),
  listRuns: (status?: string) =>
    jsonFetch<{ items: RunSummary[]; total: number }>(
      `${BASE}/runs${status ? `?status=${encodeURIComponent(status)}` : ""}`
    ),
  getRunDetail: (runId: string) => jsonFetch<RunDetail>(`${BASE}/runs/${runId}`),
  fetchPreviewObjectUrl: async (runId: string): Promise<string> => {
    const session = getStoredSession();
    const res = await fetch(`${BASE}/runs/${runId}/preview`, {
      headers: session?.token ? { Authorization: `Bearer ${session.token}` } : undefined,
    });
    if (!res.ok) throw new Error("Unable to load preview");
    const blob = await res.blob();
    return URL.createObjectURL(blob);
  },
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
};
