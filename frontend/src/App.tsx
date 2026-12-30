import { useCallback, useEffect, useState } from "react";
import {
  BarChart3,
  FlaskConical,
  KeyRound,
  Lock,
  RefreshCw,
  Route,
  TerminalSquare,
} from "lucide-react";
import { ApiError, fetchEvals, fetchStats } from "./api";
import { EvalsTab } from "./components/EvalsTab";
import { OverviewTab } from "./components/OverviewTab";
import { PlaygroundTab } from "./components/PlaygroundTab";
import type { EvalsResponse, StatsResponse } from "./types";

const SESSION_STORAGE_KEY = "playbook_router_gateway_key";
type Tab = "overview" | "evals" | "playground";

export default function App() {
  const [gatewayKey, setGatewayKey] = useState<string>(() => {
    try {
      return sessionStorage.getItem(SESSION_STORAGE_KEY) || "";
    } catch {
      return "";
    }
  });
  const [draftKey, setDraftKey] = useState("");
  const [authError, setAuthError] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("overview");
  const [stats, setStats] = useState<StatsResponse | null>(null);
  const [evals, setEvals] = useState<EvalsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const lockConsole = useCallback((message?: string) => {
    setGatewayKey("");
    setStats(null);
    setEvals(null);
    setAuthError(message ?? null);
    try {
      sessionStorage.removeItem(SESSION_STORAGE_KEY);
    } catch {
      // ignore storage errors
    }
  }, []);

  const loadAll = useCallback(
    async (key: string) => {
      if (!key) return false;
      setLoading(true);
      setLoadError(null);
      try {
        const [s, e] = await Promise.all([fetchStats(key), fetchEvals(key)]);
        setStats(s);
        setEvals(e);
        setAuthError(null);
        return true;
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          lockConsole("Invalid gateway key. Please check your GATEWAY_KEY and try again.");
          return false;
        }
        setLoadError(err instanceof Error ? err.message : "Failed to load dashboard data");
        return false;
      } finally {
        setLoading(false);
      }
    },
    [lockConsole],
  );

  useEffect(() => {
    if (gatewayKey) {
      void loadAll(gatewayKey);
    }
  }, [gatewayKey, loadAll]);

  async function handleUnlock(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = draftKey.trim();
    if (!trimmed) return;
    setAuthError(null);
    const ok = await loadAll(trimmed);
    if (ok) {
      setGatewayKey(trimmed);
      setDraftKey("");
      try {
        sessionStorage.setItem(SESSION_STORAGE_KEY, trimmed);
      } catch {
        // ignore storage errors
      }
    }
  }

  if (!gatewayKey || (!stats && !loadError)) {
    return (
      <div className="gate-wrap">
        <form className="gate-card" onSubmit={handleUnlock}>
          <div className="gate-brand">
            <div className="brand-mark">
              <Route size={18} />
            </div>
            <div>
              <h1>Playbook Router</h1>
            </div>
          </div>
          <p className="gate-sub">
            Enter your <span className="mono">GATEWAY_KEY</span> at runtime to unlock live metrics, eval
            benchmarks, and the routing playground.
          </p>
          <label className="field-label" htmlFor="gw-key-input">
            Gateway Key
          </label>
          <input
            id="gw-key-input"
            type="password"
            className="input mono"
            value={draftKey}
            onChange={(e) => setDraftKey(e.target.value)}
            placeholder="Bearer token value"
            autoComplete="off"
          />
          <button className="btn btn-primary btn-full" type="submit" disabled={loading || !draftKey.trim()}>
            <KeyRound size={14} />
            {loading ? "Verifying..." : "Unlock dashboard"}
          </button>
          {authError && <div className="error-banner">{authError}</div>}
          <p className="gate-note">
            The key is never bundled into frontend code or sent to any third party. It is stored only in this
            browser tab&apos;s <span className="mono">sessionStorage</span>.
          </p>
        </form>
      </div>
    );
  }

  return (
    <div className="shell">
      <header className="topbar">
        <div className="topbar-left">
          <div className="brand-mark">
            <Route size={18} />
          </div>
          <h1 className="topbar-title">Playbook Router</h1>
          {stats?.config_version && <span className="version-pill">v{stats.config_version}</span>}
        </div>

        <nav className="tabs" aria-label="Dashboard sections">
          <button className={`tab ${tab === "overview" ? "active" : ""}`} onClick={() => setTab("overview")}>
            <BarChart3 size={14} />
            Overview
          </button>
          <button className={`tab ${tab === "evals" ? "active" : ""}`} onClick={() => setTab("evals")}>
            <FlaskConical size={14} />
            Evals
          </button>
          <button className={`tab ${tab === "playground" ? "active" : ""}`} onClick={() => setTab("playground")}>
            <TerminalSquare size={14} />
            Playground
          </button>
        </nav>

        <div className="topbar-actions">
          <button className="btn" disabled={loading} onClick={() => void loadAll(gatewayKey)}>
            <RefreshCw size={13} className={loading ? "spin" : ""} />
            Refresh
          </button>
          <button className="btn" onClick={() => lockConsole()}>
            <Lock size={13} />
            Clear key
          </button>
        </div>
      </header>

      {loadError && <div className="error-banner" style={{ marginBottom: 16 }}>{loadError}</div>}

      {tab === "overview" && stats && <OverviewTab stats={stats} />}
      {tab === "evals" && evals && <EvalsTab evals={evals} />}
      {tab === "playground" && (
        <PlaygroundTab
          gatewayKey={gatewayKey}
          onUnauthorized={() => lockConsole("Session rejected (401). Please re-enter GATEWAY_KEY.")}
          onSuccess={() => void loadAll(gatewayKey)}
        />
      )}
    </div>
  );
}
