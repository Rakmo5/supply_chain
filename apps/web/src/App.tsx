import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  Bell,
  Camera,
  CheckCircle2,
  ClipboardList,
  Clock,
  FileText,
  LogOut,
  MapPin,
  PackageCheck,
  Sparkles,
  Truck,
} from "lucide-react";
import { api, clearStoredSession, getStoredSession } from "./api";
import { AuthScreen } from "./components/AuthScreen";
import { LiveFleetMap } from "./components/LiveFleetMap";
import { SplitPaneReviewModal } from "./components/SplitPaneReviewModal";
import { UploadSheet } from "./components/UploadSheet";
import type {
  GoodsReceiptSummary,
  KpiMetrics,
  NotificationItem,
  Principal,
  PurchaseOrderSummary,
  RunSummary,
  ShipmentMapState,
} from "./types";

type Tab = "now" | "queue" | "map" | "crm";

export function App() {
  const [session, setSession] = useState<{ token: string; principal: Principal } | null>(() => getStoredSession());
  const [tab, setTab] = useState<Tab>("now");
  const [kpis, setKpis] = useState<KpiMetrics | null>(null);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [shipments, setShipments] = useState<ShipmentMapState[]>([]);
  const [pos, setPos] = useState<PurchaseOrderSummary[]>([]);
  const [grs, setGrs] = useState<GoodsReceiptSummary[]>([]);
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [toast, setToast] = useState<string | null>(null);
  const [aiQuery, setAiQuery] = useState("");
  const [aiReply, setAiReply] = useState<string | null>(null);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [showUpload, setShowUpload] = useState(false);
  const [simulating, setSimulating] = useState(false);

  const principal = session?.principal ?? null;

  const refreshAll = useCallback(async () => {
    if (!session) return;
    const isTransporter = session.principal.org_type === "TRANSPORTER";
    const [k, r, s, n, p, g] = await Promise.all([
      api.getKpis(),
      api.listRuns(),
      api.listShipments(),
      api.listNotifications(),
      isTransporter ? Promise.resolve([]) : api.listPurchaseOrders(),
      isTransporter ? Promise.resolve([]) : api.listGoodsReceipts(),
    ]);
    setKpis(k);
    setRuns(r.items);
    setShipments(s);
    setNotifications(n);
    setPos(p);
    setGrs(g);
  }, [session]);

  useEffect(() => {
    if (!session) return;
    refreshAll().catch(() => {
      clearStoredSession();
      setSession(null);
    });
    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${window.location.host}/ws/events?token=${encodeURIComponent(session.token)}`);
    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data) as { event_type?: string; payload?: { headline?: string; filename?: string } };
        if (msg.event_type === "bill.received") {
          setToast(`New bill arrived: ${msg.payload?.filename ?? "Document"}`);
        } else if (msg.event_type === "ai_brief.ready" && msg.payload?.headline) {
          setToast(msg.payload.headline);
        } else if (msg.event_type === "shipment.arriving_at_gate") {
          setToast("Truck entered plant gate geofence");
        }
        refreshAll();
      } catch {
        // ignore malformed frames
      }
    };
    return () => ws.close();
  }, [session, refreshAll]);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 5000);
    return () => clearTimeout(t);
  }, [toast]);

  if (!session || !principal) {
    return (
      <AuthScreen
        onAuthenticated={(token, p) => {
          setSession({ token, principal: p });
          setTab("now");
        }}
      />
    );
  }

  const handleLogout = () => {
    clearStoredSession();
    setSession(null);
  };

  const handleAskAi = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!aiQuery.trim()) return;
    const res = await api.askAi(aiQuery);
    setAiReply(res.answer);
  };

  const handleSimulateTick = async () => {
    setSimulating(true);
    try {
      await api.tickSimulator();
      await refreshAll();
    } finally {
      setSimulating(false);
    }
  };

  const attentionRuns = runs.filter((r) => ["IN_REVIEW", "EXCEPTION", "VALIDATION_PENDING"].includes(r.status));
  const navTabs: Array<[Tab, string]> =
    principal.org_type === "TRANSPORTER"
      ? [
          ["now", "My Trips"],
          ["map", "Live Map"],
          ["queue", `Uploads (${runs.length})`],
        ]
      : [
          ["now", "Overview"],
          ["queue", `Attention (${attentionRuns.length})`],
          ["map", "Fleet Map"],
          ["crm", principal.org_type === "SELLER" ? "My Orders" : "CRM Ledger"],
        ];

  return (
    <div className="min-h-screen pb-24 sm:pb-10">
      {toast && (
        <div className="fixed top-4 right-4 z-50 max-w-sm rounded-full bg-[#1D1D1F] text-white px-4 py-2.5 text-xs font-medium shadow-xl flex items-center gap-2">
          <Bell className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
          <span className="truncate">{toast}</span>
        </div>
      )}

      {/* Apple-Minimalist Sticky Top Bar */}
      <header className="sticky top-0 z-30 bg-[#F5F5F7]/80 backdrop-blur-xl border-b border-black/5">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <div className="h-9 w-9 rounded-2xl bg-[#1D1D1F] text-white flex items-center justify-center font-semibold text-sm shrink-0">
              DF
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h1 className="text-sm sm:text-base font-semibold tracking-tight truncate">{principal.org_name}</h1>
                <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-indigo-50 text-indigo-700 shrink-0">
                  {principal.org_type}
                </span>
              </div>
              <p className="text-[11px] text-[#6E6E73] truncate hidden sm:block">
                {principal.full_name} · {principal.role}
              </p>
            </div>
          </div>

          <nav className="hidden md:flex items-center gap-1 bg-black/5 p-1 rounded-full">
            {navTabs.map(([key, label]) => (
              <button
                key={key}
                onClick={() => setTab(key)}
                className={`px-4 py-1.5 rounded-full text-xs font-medium transition cursor-pointer ${
                  tab === key ? "bg-white text-[#1D1D1F] shadow-sm" : "text-[#6E6E73] hover:text-[#1D1D1F]"
                }`}
              >
                {label}
              </button>
            ))}
          </nav>

          <div className="flex items-center gap-2 shrink-0">
            <button
              onClick={() => setShowUpload(true)}
              className="inline-flex items-center gap-2 px-3.5 sm:px-4 py-2 rounded-full bg-[#1D1D1F] text-white text-xs font-medium hover:bg-black/85 transition cursor-pointer"
            >
              <Camera className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">
                {principal.org_type === "TRANSPORTER" ? "Upload LR" : "Scan / Upload"}
              </span>
            </button>
            <button
              onClick={handleLogout}
              title="Sign Out"
              className="h-9 w-9 rounded-full bg-black/5 hover:bg-black/10 flex items-center justify-center cursor-pointer"
            >
              <LogOut className="w-4 h-4 text-[#1D1D1F]" />
            </button>
          </div>
        </div>
      </header>

      <main className="max-w-7xl mx-auto px-4 sm:px-6 pt-6 space-y-6">
        {/* AI Operations Search Bar */}
        <form onSubmit={handleAskAi} className="glass-card rounded-full px-4 py-2.5 flex items-center gap-3">
          <Sparkles className="w-4 h-4 text-indigo-600 shrink-0" />
          <input
            value={aiQuery}
            onChange={(e) => setAiQuery(e.target.value)}
            placeholder="Ask DockFlow AI — e.g. 'Which trucks are arriving?' or 'Any exceptions today?'"
            className="flex-1 bg-transparent text-sm outline-none placeholder:text-[#86868B]"
          />
          <button type="submit" className="text-xs font-semibold text-indigo-600 px-3 py-1 rounded-full hover:bg-indigo-50 cursor-pointer">
            Ask
          </button>
        </form>

        {aiReply && (
          <div className="glass-card rounded-3xl p-4 flex items-start justify-between gap-3">
            <div className="text-sm text-[#1D1D1F] whitespace-pre-line">{aiReply}</div>
            <button onClick={() => setAiReply(null)} className="text-xs text-[#6E6E73] cursor-pointer">
              Dismiss
            </button>
          </div>
        )}

        {tab === "now" && (
          <>
            <section className="grid grid-cols-2 lg:grid-cols-4 gap-3 sm:gap-4">
              <KpiCard
                icon={<PackageCheck className="w-4 h-4 text-emerald-600" />}
                label="Auto-Post Rate"
                value={kpis ? `${Math.round(kpis.auto_post_rate * 100)}%` : "—"}
              />
              <KpiCard
                icon={<Clock className="w-4 h-4 text-indigo-600" />}
                label="Avg Dwell Time"
                value={kpis ? `${kpis.avg_dwell_minutes} min` : "—"}
              />
              <KpiCard
                icon={<Truck className="w-4 h-4 text-sky-600" />}
                label="Assigned Trucks"
                value={kpis ? String(kpis.active_trucks) : "—"}
              />
              <KpiCard
                icon={<AlertCircle className="w-4 h-4 text-amber-600" />}
                label="Needs Attention"
                value={kpis ? String(attentionRuns.length) : "—"}
              />
            </section>

            <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
              <div className="lg:col-span-7">
                <LiveFleetMap shipments={shipments} onSimulateTick={handleSimulateTick} simulating={simulating} />
              </div>

              <div className="lg:col-span-5 glass-card rounded-3xl p-5 flex flex-col">
                <div className="flex items-center justify-between mb-4">
                  <div>
                    <h2 className="text-sm font-semibold text-[#1D1D1F]">
                      {principal.org_type === "TRANSPORTER" ? "My LR & Dispatch Docs" : "Recent Consignments"}
                    </h2>
                    <p className="text-xs text-[#6E6E73]">Scoped strictly to {principal.org_name}</p>
                  </div>
                  <span className="text-xs text-[#6E6E73] tabular-nums">{runs.length} total</span>
                </div>

                <div className="space-y-2.5 flex-1 overflow-y-auto max-h-[420px]">
                  {runs.length === 0 ? (
                    <div className="rounded-2xl bg-[#F5F5F7] p-6 text-center text-xs text-[#6E6E73]">
                      No documents yet for {principal.org_name}. Tap <strong>Scan / Upload</strong> to submit one.
                    </div>
                  ) : (
                    runs.map((r) => <RunCard key={r.run_id} run={r} onSelect={() => setSelectedRunId(r.run_id)} />)
                  )}
                </div>

                {notifications.length > 0 && (
                  <div className="mt-4 pt-3 border-t border-black/5">
                    <div className="text-[11px] font-semibold uppercase tracking-wider text-[#6E6E73] mb-2">
                      Live Feed
                    </div>
                    <div className="space-y-1.5 max-h-28 overflow-y-auto">
                      {notifications.slice(0, 4).map((n) => (
                        <div key={n.id} className="text-xs text-[#1D1D1F] flex items-center justify-between gap-2">
                          <span className="truncate">• {n.title}</span>
                          <span className="text-[10px] text-[#86868B] shrink-0">
                            {new Date(n.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </div>
          </>
        )}

        {tab === "queue" && (
          <section className="glass-card rounded-3xl p-5 space-y-3">
            <h2 className="text-base font-semibold">Consignments & Review Queue</h2>
            {runs.length === 0 ? (
              <p className="text-sm text-[#6E6E73]">All clear—no items in queue.</p>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {runs.map((r) => (
                  <RunCard key={r.run_id} run={r} onSelect={() => setSelectedRunId(r.run_id)} />
                ))}
              </div>
            )}
          </section>
        )}

        {tab === "map" && (
          <LiveFleetMap shipments={shipments} onSimulateTick={handleSimulateTick} simulating={simulating} />
        )}

        {tab === "crm" && principal.org_type !== "TRANSPORTER" && (
          <section className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <div className="glass-card rounded-3xl p-5 space-y-3">
              <h2 className="text-sm font-semibold">
                {principal.org_type === "SELLER" ? "Purchase Orders Assigned to Us" : "Purchase Orders (CRM Ledger)"}
              </h2>
              {pos.map((po) => (
                <div key={po.po_number} className="rounded-2xl bg-white p-4 border border-black/5 space-y-1.5">
                  <div className="flex items-center justify-between">
                    <span className="text-sm font-semibold">PO {po.po_number}</span>
                    <span className="text-[11px] px-2.5 py-0.5 rounded-full bg-indigo-50 text-indigo-700 font-medium">
                      {po.status}
                    </span>
                  </div>
                  <div className="text-xs text-[#6E6E73]">
                    {po.vendor_name} · Plant {po.plant_code}
                  </div>
                  {po.items.map((it) => (
                    <div key={it.item_no} className="text-xs text-[#1D1D1F] flex justify-between tabular-nums">
                      <span>{it.material_code}</span>
                      <span>
                        {it.received_qty} / {it.ordered_qty} {it.uom}
                      </span>
                    </div>
                  ))}
                </div>
              ))}
            </div>

            <div className="glass-card rounded-3xl p-5 space-y-3">
              <h2 className="text-sm font-semibold">Posted Goods Receipts</h2>
              {grs.length === 0 ? (
                <p className="text-xs text-[#6E6E73]">No Goods Receipts posted yet.</p>
              ) : (
                grs.map((gr) => (
                  <div key={gr.gr_number} className="rounded-2xl bg-white p-4 border border-black/5 flex items-center justify-between">
                    <div>
                      <div className="text-sm font-semibold">{gr.gr_number}</div>
                      <div className="text-xs text-[#6E6E73]">
                        PO {gr.po_number} · Challan {gr.challan_number || "—"}
                      </div>
                    </div>
                    <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                  </div>
                ))
              )}
            </div>
          </section>
        )}
      </main>

      {/* Mobile Bottom Navigation Bar */}
      <nav className="md:hidden fixed bottom-0 inset-x-0 z-30 bg-white/90 backdrop-blur-xl border-t border-black/10 px-4 py-2 flex items-center justify-around">
        {(
          [
            ["now", "Now", Sparkles],
            ["queue", "Queue", ClipboardList],
            ["map", "Map", MapPin],
            ...(principal.org_type === "TRANSPORTER" ? [] : ([["crm", "CRM", FileText]] as const)),
          ] as const
        ).map(([key, label, Icon]) => (
          <button
            key={key}
            onClick={() => setTab(key)}
            className={`flex flex-col items-center gap-0.5 text-[11px] font-medium px-3 py-1 rounded-xl ${
              tab === key ? "text-indigo-600" : "text-[#6E6E73]"
            }`}
          >
            <Icon className="w-4 h-4" />
            <span>{label}</span>
          </button>
        ))}
      </nav>

      {selectedRunId && (
        <SplitPaneReviewModal
          runId={selectedRunId}
          principal={principal}
          purchaseOrders={pos}
          onClose={() => setSelectedRunId(null)}
          onUpdated={refreshAll}
        />
      )}

      {showUpload && <UploadSheet onClose={() => setShowUpload(false)} onUploaded={refreshAll} />}
    </div>
  );
}

function KpiCard({ icon, label, value }: { icon: React.ReactNode; label: string; value: string }) {
  return (
    <div className="glass-card rounded-3xl p-4 sm:p-5 flex flex-col gap-2">
      <div className="flex items-center justify-between">
        <span className="text-xs font-medium text-[#6E6E73]">{label}</span>
        {icon}
      </div>
      <div className="text-2xl font-semibold tracking-tight tabular-nums text-[#1D1D1F]">{value}</div>
    </div>
  );
}

function RunCard({ run, onSelect }: { run: RunSummary; onSelect: () => void }) {
  const pillColor =
    run.status === "POSTED" || run.status === "DRY_RUN_PASSED"
      ? "bg-emerald-50 text-emerald-700"
      : run.status === "EXCEPTION"
      ? "bg-rose-50 text-rose-700"
      : run.status === "IN_REVIEW" || run.status === "VALIDATION_PENDING"
      ? "bg-amber-50 text-amber-700"
      : "bg-black/5 text-[#1D1D1F]";

  return (
    <button
      onClick={onSelect}
      className="w-full text-left rounded-2xl bg-white hover:bg-white/95 border border-black/5 p-3.5 transition shadow-xs cursor-pointer"
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-semibold text-[#1D1D1F] truncate">
          {run.filename || run.doc_type}
        </span>
        <span className={`px-2.5 py-0.5 rounded-full text-[10px] font-semibold shrink-0 ${pillColor}`}>
          {run.status}
        </span>
      </div>
      <p className="text-xs text-[#6E6E73] mt-1 line-clamp-2">
        {run.ai_headline || `Channel: ${run.source_channel ?? "PORTAL"}`}
      </p>
      {run.sap_reference && (
        <div className="text-[11px] font-medium text-emerald-700 mt-1">GR: {run.sap_reference}</div>
      )}
    </button>
  );
}
