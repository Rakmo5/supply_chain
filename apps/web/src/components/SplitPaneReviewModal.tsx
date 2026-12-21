import { useEffect, useState } from "react";
import { CheckCircle2, RotateCw, ShieldCheck, Sparkles, X, ZoomIn, ZoomOut } from "lucide-react";
import { api } from "../api";
import type { Principal, PurchaseOrderSummary, RunDetail } from "../types";

interface Props {
  runId: string;
  principal: Principal;
  purchaseOrders: PurchaseOrderSummary[];
  onClose: () => void;
  onUpdated: () => void;
}

export function SplitPaneReviewModal({ runId, principal, purchaseOrders, onClose, onUpdated }: Props) {
  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [previewSrc, setPreviewSrc] = useState<string | null>(null);
  const [formState, setFormState] = useState<Record<string, string>>({});
  const [activeField, setActiveField] = useState<string | null>(null);
  const [overrideReason, setOverrideReason] = useState("");
  const [auditInfo, setAuditInfo] = useState<{ valid: boolean; count: number } | null>(null);
  const [zoom, setZoom] = useState(1);
  const [rotate, setRotate] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    let objUrl: string | null = null;
    api.getRunDetail(runId).then((d) => {
      if (!alive) return;
      setDetail(d);
      const p = d.extraction?.payload ?? {};
      const next: Record<string, string> = {};
      for (const k of ["challan_number", "po_number", "supplier_name", "supplier_gstin", "vehicle_number", "ewb_number"]) {
        if (p[k] != null) next[k] = String(p[k]);
      }
      setFormState(next);
    });
    api.fetchPreviewObjectUrl(runId).then((url) => {
      objUrl = url;
      if (alive) setPreviewSrc(url);
    });
    api.verifyAudit(runId).then((res) => {
      if (alive) setAuditInfo({ valid: res.valid, count: res.event_count });
    });
    return () => {
      alive = false;
      if (objUrl) URL.revokeObjectURL(objUrl);
    };
  }, [runId]);

  if (!detail) {
    return (
      <div className="fixed inset-0 z-50 bg-black/30 backdrop-blur-sm flex items-center justify-center p-4">
        <div className="glass-card rounded-3xl p-8 text-sm text-[#6E6E73]">Loading consignment...</div>
      </div>
    );
  }

  const confidences = detail.extraction?.field_confidences ?? {};
  const bboxes = detail.extraction?.bounding_boxes ?? {};
  const activeBox = activeField ? bboxes[activeField] : undefined;

  const handleSaveAndRevalidate = async () => {
    setBusy(true);
    setError(null);
    try {
      const merged = { ...(detail.extraction?.payload ?? {}), ...formState };
      await api.submitReview(runId, merged, "Updated via Review UI");
      onUpdated();
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to submit correction");
    } finally {
      setBusy(false);
    }
  };

  const handleOverride = async () => {
    if (overrideReason.trim().length < 5) {
      setError("Please enter a brief supervisor reason (min 5 chars).");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api.overrideException(runId, overrideReason);
      onUpdated();
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Override failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/35 backdrop-blur-md flex items-end sm:items-center justify-center sm:p-6">
      <div className="bg-[#F5F5F7] w-full sm:max-w-5xl h-[92vh] sm:h-[86vh] rounded-t-3xl sm:rounded-3xl shadow-2xl overflow-hidden flex flex-col border border-black/10">
        {/* Top bar */}
        <div className="bg-white/85 backdrop-blur px-5 py-4 border-b border-black/5 flex items-center justify-between gap-3">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span className="text-base font-semibold text-[#1D1D1F] truncate">
                {detail.filename || detail.doc_type}
              </span>
              <span className="px-2.5 py-0.5 rounded-full text-[11px] font-medium bg-black/5 text-[#1D1D1F]">
                {detail.status}
              </span>
            </div>
            {auditInfo && (
              <div className="flex items-center gap-1.5 text-xs text-emerald-700 mt-0.5">
                <ShieldCheck className="w-3.5 h-3.5" />
                <span>
                  Audit Chain {auditInfo.valid ? "Verified" : "Warning"} ({auditInfo.count} events)
                </span>
              </div>
            )}
          </div>
          <button
            onClick={onClose}
            className="h-9 w-9 rounded-full bg-black/5 hover:bg-black/10 flex items-center justify-center cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Split Pane Content (stacks vertically on mobile, side-by-side on desktop) */}
        <div className="flex-1 overflow-y-auto grid grid-cols-1 lg:grid-cols-2">
          {/* Left: Document Preview + BBox Highlights */}
          <div className="bg-[#E5E5EA] p-4 flex flex-col min-h-[280px] lg:min-h-0 border-b lg:border-b-0 lg:border-r border-black/5">
            <div className="flex items-center justify-between mb-3">
              <span className="text-xs font-medium text-[#6E6E73]">Original Scan & Region Highlights</span>
              <div className="flex items-center gap-1.5">
                <button
                  onClick={() => setZoom((z) => Math.max(0.7, z - 0.15))}
                  className="p-1.5 rounded-full bg-white/80 hover:bg-white shadow-sm cursor-pointer"
                >
                  <ZoomOut className="w-3.5 h-3.5" />
                </button>
                <button
                  onClick={() => setZoom((z) => Math.min(2.2, z + 0.15))}
                  className="p-1.5 rounded-full bg-white/80 hover:bg-white shadow-sm cursor-pointer"
                >
                  <ZoomIn className="w-3.5 h-3.5" />
                </button>
                <button
                  onClick={() => setRotate((r) => (r + 90) % 360)}
                  className="p-1.5 rounded-full bg-white/80 hover:bg-white shadow-sm cursor-pointer"
                >
                  <RotateCw className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>
            <div className="flex-1 overflow-auto rounded-2xl bg-white shadow-inner flex items-start justify-center p-3">
              <div
                className="relative inline-block transition-transform duration-200"
                style={{ transform: `scale(${zoom}) rotate(${rotate}deg)`, transformOrigin: "top center" }}
              >
                {previewSrc ? (
                  <img
                    src={previewSrc}
                    alt="Document preview"
                    className="max-w-full rounded-lg block"
                  />
                ) : (
                  <div className="p-8 text-xs text-[#6E6E73]">Loading preview...</div>
                )}
                {activeBox && (
                  <div
                    className="absolute border-2 border-indigo-600 bg-indigo-500/15 rounded pointer-events-none transition-all"
                    style={{
                      left: `${activeBox.x1 * 100}%`,
                      top: `${activeBox.y1 * 100}%`,
                      width: `${(activeBox.x2 - activeBox.x1) * 100}%`,
                      height: `${(activeBox.y2 - activeBox.y1) * 100}%`,
                    }}
                  />
                )}
              </div>
            </div>
          </div>

          {/* Right: AI Summary + Editable Form + Exception Actions */}
          <div className="p-5 space-y-4 overflow-y-auto">
            {detail.ai_brief && (
              <div className="rounded-2xl bg-white p-4 border border-black/5 shadow-sm">
                <div className="flex items-center gap-2 text-xs font-semibold text-indigo-600 mb-1">
                  <Sparkles className="w-3.5 h-3.5" />
                  <span>AI Operations Brief</span>
                </div>
                <p className="text-sm font-medium text-[#1D1D1F]">{detail.ai_brief.headline}</p>
                <ul className="mt-2 space-y-1">
                  {detail.ai_brief.summary_bullets.map((b, i) => (
                    <li key={i} className="text-xs text-[#6E6E73]">
                      • {b}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {/* Editable Fields */}
            <div className="rounded-2xl bg-white p-4 border border-black/5 space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-[#6E6E73]">
                  Extracted Fields
                </h3>
                <select
                  onChange={(e) => {
                    if (e.target.value) setFormState((s) => ({ ...s, po_number: e.target.value }));
                  }}
                  className="text-xs rounded-full border border-black/10 px-2.5 py-1 bg-[#F5F5F7]"
                  defaultValue=""
                >
                  <option value="">PO Value Help...</option>
                  {purchaseOrders.map((po) => (
                    <option key={po.po_number} value={po.po_number}>
                      {po.po_number} · {po.vendor_name}
                    </option>
                  ))}
                </select>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {[
                  ["po_number", "Purchase Order"],
                  ["challan_number", "Challan No"],
                  ["vehicle_number", "Vehicle No"],
                  ["supplier_gstin", "Supplier GSTIN"],
                  ["supplier_name", "Supplier Name"],
                  ["ewb_number", "E-Way Bill No"],
                ].map(([key, label]) => {
                  const score = confidences[key];
                  const low = score !== undefined && score < 0.9;
                  return (
                    <label key={key} className="block" onFocus={() => setActiveField(key)}>
                      <div className="flex items-center justify-between text-xs mb-1">
                        <span className="font-medium text-[#1D1D1F]">{label}</span>
                        {score !== undefined && (
                          <span className={low ? "text-amber-600 font-semibold" : "text-emerald-600"}>
                            {Math.round(score * 100)}%
                          </span>
                        )}
                      </div>
                      <input
                        value={formState[key] ?? ""}
                        onChange={(e) => setFormState((s) => ({ ...s, [key]: e.target.value }))}
                        placeholder="—"
                        className={`w-full rounded-xl px-3 py-2 text-sm bg-[#F5F5F7] border outline-none focus:ring-2 focus:ring-indigo-500 ${
                          low ? "border-amber-400" : "border-transparent"
                        }`}
                      />
                    </label>
                  );
                })}
              </div>
            </div>

            {/* Validation Results */}
            {detail.validations.length > 0 && (
              <div className="rounded-2xl bg-white p-4 border border-black/5 space-y-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-[#6E6E73]">
                  Compliance & PO Checks
                </h3>
                {detail.validations.map((v, idx) => (
                  <div key={idx} className="flex items-center justify-between text-xs py-1 border-b last:border-0 border-black/5">
                    <span className="text-[#1D1D1F]">{String(v.details.message ?? v.rule_code)}</span>
                    <span
                      className={`px-2 py-0.5 rounded-full font-medium ${
                        v.result === "PASS"
                          ? "bg-emerald-50 text-emerald-700"
                          : v.result === "FAIL"
                          ? "bg-rose-50 text-rose-700"
                          : "bg-amber-50 text-amber-700"
                      }`}
                    >
                      {v.result}
                    </span>
                  </div>
                ))}
              </div>
            )}

            {error && <div className="text-xs text-rose-600 bg-rose-50 rounded-xl px-3 py-2">{error}</div>}

            {/* Primary Actions */}
            <div className="flex flex-col gap-2.5 pt-1">
              {principal.org_type !== "TRANSPORTER" && (
                <button
                  onClick={handleSaveAndRevalidate}
                  disabled={busy}
                  className="w-full py-2.5 rounded-2xl bg-[#1D1D1F] text-white text-sm font-medium hover:bg-black/85 transition flex items-center justify-center gap-2 cursor-pointer"
                >
                  <CheckCircle2 className="w-4 h-4" />
                  {busy ? "Processing..." : "Confirm & Revalidate / Post"}
                </button>
              )}

              {detail.status === "EXCEPTION" &&
                principal.org_type === "BUYER" &&
                (principal.role === "SUPERVISOR" || principal.role === "ADMIN") && (
                <div className="rounded-2xl bg-white p-3 border border-black/5 flex flex-col sm:flex-row gap-2">
                  <input
                    value={overrideReason}
                    onChange={(e) => setOverrideReason(e.target.value)}
                    placeholder="Supervisor override reason..."
                    className="flex-1 rounded-xl px-3 py-2 text-xs bg-[#F5F5F7] outline-none"
                  />
                  <button
                    onClick={handleOverride}
                    disabled={busy}
                    className="px-4 py-2 rounded-xl bg-amber-600 text-white text-xs font-medium hover:bg-amber-700 cursor-pointer shrink-0"
                  >
                    Supervisor Override
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
