import { useEffect, useState } from "react";
import { Building2, Lock, Sparkles, Truck, UserPlus } from "lucide-react";
import { api } from "../api";
import type { DemoAccount, OrgType, Principal } from "../types";

interface Props {
  onAuthenticated: (token: string, principal: Principal) => void;
}

export function AuthScreen({ onAuthenticated }: Props) {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [orgName, setOrgName] = useState("");
  const [orgType, setOrgType] = useState<OrgType>("BUYER");
  const [demos, setDemos] = useState<DemoAccount[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .listDemoAccounts()
      .then(setDemos)
      .catch(() => setDemos([]));
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (mode === "login") {
        const res = await api.login(email, password);
        onAuthenticated(res.access_token, res.principal);
      } else {
        const res = await api.register({ email, password, full_name: fullName, org_name: orgName, org_type: orgType });
        onAuthenticated(res.access_token, res.principal);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setBusy(false);
    }
  };

  const quickLogin = async (accountEmail: string) => {
    setBusy(true);
    setError(null);
    try {
      const res = await api.login(accountEmail, "dockflow123");
      onAuthenticated(res.access_token, res.principal);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Demo login failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center p-4 sm:p-6">
      <div className="w-full max-w-md space-y-5">
        <div className="text-center space-y-2">
          <div className="mx-auto h-12 w-12 rounded-2xl bg-[#1D1D1F] text-white flex items-center justify-center font-semibold text-base shadow-lg">
            DF
          </div>
          <h1 className="text-2xl font-semibold tracking-tight text-[#1D1D1F]">DockFlow</h1>
          <p className="text-xs text-[#6E6E73]">
            Multi-Organization Supply Chain CRM · Buyer · Seller · Transporter
          </p>
        </div>

        <form onSubmit={handleSubmit} className="glass-card rounded-3xl p-6 space-y-4">
          <div className="flex bg-black/5 p-1 rounded-full">
            <button
              type="button"
              onClick={() => setMode("login")}
              className={`flex-1 py-1.5 rounded-full text-xs font-medium cursor-pointer ${
                mode === "login" ? "bg-white text-[#1D1D1F] shadow-sm" : "text-[#6E6E73]"
              }`}
            >
              Sign In
            </button>
            <button
              type="button"
              onClick={() => setMode("register")}
              className={`flex-1 py-1.5 rounded-full text-xs font-medium cursor-pointer ${
                mode === "register" ? "bg-white text-[#1D1D1F] shadow-sm" : "text-[#6E6E73]"
              }`}
            >
              New Organization
            </button>
          </div>

          {mode === "register" && (
            <>
              <input
                required
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Your Full Name"
                className="w-full rounded-2xl bg-[#F5F5F7] px-4 py-2.5 text-sm outline-none focus:ring-2 focus:ring-indigo-500"
              />
              <input
                required
                value={orgName}
                onChange={(e) => setOrgName(e.target.value)}
                placeholder="Organization Name (e.g. Bharat Steel)"
                className="w-full rounded-2xl bg-[#F5F5F7] px-4 py-2.5 text-sm outline-none focus:ring-2 focus:ring-indigo-500"
              />
              <div className="grid grid-cols-3 gap-2">
                {(["BUYER", "SELLER", "TRANSPORTER"] as const).map((t) => (
                  <button
                    key={t}
                    type="button"
                    onClick={() => setOrgType(t)}
                    className={`py-2 rounded-xl text-[11px] font-semibold border cursor-pointer ${
                      orgType === t
                        ? "bg-[#1D1D1F] text-white border-[#1D1D1F]"
                        : "bg-white text-[#6E6E73] border-black/10"
                    }`}
                  >
                    {t}
                  </button>
                ))}
              </div>
            </>
          )}

          <input
            required
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="Work Email"
            className="w-full rounded-2xl bg-[#F5F5F7] px-4 py-2.5 text-sm outline-none focus:ring-2 focus:ring-indigo-500"
          />
          <input
            required
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="Password"
            className="w-full rounded-2xl bg-[#F5F5F7] px-4 py-2.5 text-sm outline-none focus:ring-2 focus:ring-indigo-500"
          />

          {error && <div className="text-xs text-rose-600 bg-rose-50 rounded-xl px-3 py-2">{error}</div>}

          <button
            type="submit"
            disabled={busy}
            className="w-full py-2.5 rounded-2xl bg-[#1D1D1F] text-white text-sm font-medium hover:bg-black/85 transition flex items-center justify-center gap-2 cursor-pointer disabled:opacity-50"
          >
            {mode === "login" ? <Lock className="w-4 h-4" /> : <UserPlus className="w-4 h-4" />}
            <span>{busy ? "Signing in..." : mode === "login" ? "Continue" : "Create Organization"}</span>
          </button>
        </form>

        {demos.length > 0 && (
          <div className="glass-card rounded-3xl p-4 space-y-2.5">
            <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-[#6E6E73]">
              <Sparkles className="w-3.5 h-3.5 text-indigo-600" />
              <span>Quick Demo Personas (Password: dockflow123)</span>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              {demos.map((d) => (
                <button
                  key={d.email}
                  onClick={() => quickLogin(d.email)}
                  disabled={busy}
                  className="text-left rounded-2xl bg-white hover:bg-indigo-50/60 border border-black/5 p-3 transition cursor-pointer"
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className="text-xs font-semibold text-[#1D1D1F] truncate">{d.org_name}</span>
                    {d.org_type === "TRANSPORTER" ? (
                      <Truck className="w-3.5 h-3.5 text-indigo-600 shrink-0" />
                    ) : (
                      <Building2 className="w-3.5 h-3.5 text-indigo-600 shrink-0" />
                    )}
                  </div>
                  <div className="text-[11px] text-[#6E6E73] mt-0.5">
                    {d.org_type} · {d.role}
                  </div>
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
