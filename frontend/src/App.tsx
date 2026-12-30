import { useCallback, useEffect, useRef, useState } from "react";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { useGSAP } from "@gsap/react";
import { ReactLenis, useLenis } from "lenis/react";
import { KeyRound, Lock, Moon, RefreshCw, Route, Sun } from "lucide-react";
import { ApiError, fetchEvals, fetchStats } from "./api";
import { EvalsTab } from "./components/EvalsTab";
import { OverviewTab } from "./components/OverviewTab";
import { PlaygroundTab } from "./components/PlaygroundTab";
import type { EvalsResponse, StatsResponse } from "./types";

gsap.registerPlugin(useGSAP, ScrollTrigger);

const SESSION_STORAGE_KEY = "playbook_router_gateway_key";
const THEME_STORAGE_KEY = "playbook_router_theme";
type Tab = "overview" | "evals" | "playground";
export type Theme = "light" | "dark";

function initialTheme(): Theme {
  try {
    const saved = localStorage.getItem(THEME_STORAGE_KEY);
    if (saved === "light" || saved === "dark") return saved;
  } catch {
    // ignore storage errors
  }
  if (typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches) {
    return "dark";
  }
  return "light";
}

function ScrollSync() {
  useLenis(ScrollTrigger.update);
  return null;
}

export default function App() {
  const rootRef = useRef<HTMLDivElement>(null);
  const [theme, setTheme] = useState<Theme>(initialTheme);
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

  const lenis = useLenis();

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    try {
      localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // ignore storage errors
    }
  }, [theme]);

  const toggleTheme = () => setTheme((prev) => (prev === "light" ? "dark" : "light"));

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
          lockConsole("Invalid gateway key. Check GATEWAY_KEY and try again.");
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

  useGSAP(
    () => {
      const mm = gsap.matchMedia();
      mm.add(
        {
          reduceMotion: "(prefers-reduced-motion: reduce)",
          standard: "(prefers-reduced-motion: no-preference)",
        },
        (context) => {
          const reduce = Boolean(context.conditions?.reduceMotion);
          const targets = rootRef.current?.querySelectorAll("[data-reveal]");
          if (!targets || targets.length === 0) return;
          gsap.fromTo(
            targets,
            { autoAlpha: 0, y: reduce ? 0 : 12 },
            {
              autoAlpha: 1,
              y: 0,
              duration: reduce ? 0 : 0.34,
              stagger: reduce ? 0 : 0.04,
              ease: "power3.out",
              clearProps: "visibility,transform",
            },
          );
        },
      );
      return () => mm.revert();
    },
    { scope: rootRef, dependencies: [tab, Boolean(stats), Boolean(gatewayKey)], revertOnUpdate: true },
  );

  function switchTab(next: Tab) {
    setTab(next);
    lenis?.scrollTo(0, { immediate: true });
  }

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

  return (
    <ReactLenis root options={{ autoRaf: true, respectReducedMotion: true, lerp: 0.1, allowNestedScroll: true }}>
      <ScrollSync />
      <div ref={rootRef}>
        {!gatewayKey || (!stats && !loadError) ? (
          <div className="gate-wrap">
            <button
              type="button"
              className="btn gate-theme-toggle"
              onClick={toggleTheme}
              aria-label="Toggle color mode"
            >
              {theme === "light" ? <Moon size={13} /> : <Sun size={13} />}
              {theme === "light" ? "Dark" : "Light"}
            </button>
            <form className="gate-card" data-reveal onSubmit={handleUnlock}>
              <div className="gate-eyebrow">LLM Gateway Console · Access</div>
              <div className="gate-brand">
                <div className="brand-mark">
                  <Route size={15} />
                </div>
                <h1>Playbook Router</h1>
              </div>
              <p className="gate-sub">
                Enter <span className="mono">GATEWAY_KEY</span> at runtime to read live routing metrics,
                benchmark runs, and the chat playground.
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
                <KeyRound size={13} />
                {loading ? "Verifying..." : "Unlock console"}
              </button>
              {authError && <div className="error-banner">{authError}</div>}
              <p className="gate-note">
                Stored only in this tab&apos;s <span className="mono">sessionStorage</span>. Never bundled
                into frontend code.
              </p>
            </form>
          </div>
        ) : (
          <div className={`shell ${tab === "playground" ? "shell-chat" : ""}`}>
            <header className="topbar">
              <div className="topbar-left">
                <div className="brand-mark">
                  <Route size={14} />
                </div>
                <h1 className="topbar-title">Playbook Router</h1>
                {stats?.config_version && <span className="version-pill">v{stats.config_version}</span>}
              </div>

              <nav className="tabs" aria-label="Console sections">
                <button
                  className={`tab ${tab === "overview" ? "active" : ""}`}
                  onClick={() => switchTab("overview")}
                >
                  01 Overview
                </button>
                <button
                  className={`tab ${tab === "evals" ? "active" : ""}`}
                  onClick={() => switchTab("evals")}
                >
                  02 Evals
                </button>
                <button
                  className={`tab ${tab === "playground" ? "active" : ""}`}
                  onClick={() => switchTab("playground")}
                >
                  03 Playground
                </button>
              </nav>

              <div className="topbar-actions">
                <button
                  type="button"
                  className="btn btn-icon"
                  onClick={toggleTheme}
                  aria-label="Toggle color mode"
                  title={theme === "light" ? "Switch to dark mode" : "Switch to light mode"}
                >
                  {theme === "light" ? <Moon size={13} /> : <Sun size={13} />}
                </button>
                <button className="btn" disabled={loading} onClick={() => void loadAll(gatewayKey)}>
                  <RefreshCw size={12} className={loading ? "spin" : ""} />
                  Refresh
                </button>
                <button className="btn" onClick={() => lockConsole()}>
                  <Lock size={12} />
                  Lock
                </button>
              </div>
            </header>

            {loadError && <div className="error-banner" style={{ marginBottom: 16 }}>{loadError}</div>}

            {tab === "overview" && stats && <OverviewTab stats={stats} theme={theme} />}
            {tab === "evals" && evals && <EvalsTab evals={evals} theme={theme} />}
            {tab === "playground" && (
              <PlaygroundTab
                gatewayKey={gatewayKey}
                onUnauthorized={() => lockConsole("Session rejected (401). Re-enter GATEWAY_KEY.")}
                onSuccess={() => void loadAll(gatewayKey)}
              />
            )}
          </div>
        )}
      </div>
    </ReactLenis>
  );
}
