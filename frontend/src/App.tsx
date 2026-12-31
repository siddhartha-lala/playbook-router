import { useCallback, useEffect, useRef, useState } from "react";
import { createClient, type SupabaseClient } from "@supabase/supabase-js";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { useGSAP } from "@gsap/react";
import { ReactLenis, useLenis } from "lenis/react";
import { Eye, Github, KeyRound, Lock, LogOut, Moon, RefreshCw, Route, Sun } from "lucide-react";
import { ApiError, fetchAuthConfig, fetchEvals, fetchStats, type AuthPublicConfig } from "./api";
import { EvalsTab } from "./components/EvalsTab";
import { OverviewTab } from "./components/OverviewTab";
import { PlaygroundTab } from "./components/PlaygroundTab";
import { DEMO_EVALS, DEMO_STATS } from "./demoSnapshot";
import type { EvalsResponse, StatsResponse } from "./types";

gsap.registerPlugin(useGSAP, ScrollTrigger);

const SESSION_STORAGE_KEY = "playbook_router_gateway_key";
const THEME_STORAGE_KEY = "playbook_router_theme";
const GITHUB_REPO_URL = "https://github.com/siddhartha-lala/playbook-router";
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
  const supabaseRef = useRef<SupabaseClient | null>(null);
  const dashboardRequest = useRef(0);
  const verifiedKey = useRef(false);
  const signedOut = useRef(false);
  const [theme, setTheme] = useState<Theme>(initialTheme);
  const [authConfig, setAuthConfig] = useState<AuthPublicConfig | null>(null);
  const [authToken, setAuthToken] = useState<string>(() => {
    try {
      return sessionStorage.getItem(SESSION_STORAGE_KEY) || "";
    } catch {
      return "";
    }
  });
  const [demoMode, setDemoMode] = useState<boolean>(() => {
    try {
      return !sessionStorage.getItem(SESSION_STORAGE_KEY);
    } catch {
      return true;
    }
  });
  const [showLogin, setShowLogin] = useState(false);
  const [authMode, setAuthMode] = useState<"key" | "google">("key");
  const [userEmail, setUserEmail] = useState<string | null>(null);
  const [draftKey, setDraftKey] = useState("");
  const [authError, setAuthError] = useState<string | null>(null);
  const [googleLoading, setGoogleLoading] = useState(false);
  const [tab, setTab] = useState<Tab>("overview");
  const [stats, setStats] = useState<StatsResponse | null>(() => (demoMode ? DEMO_STATS : null));
  const [evals, setEvals] = useState<EvalsResponse | null>(() => (demoMode ? DEMO_EVALS : null));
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

  const lockConsole = useCallback(async (message?: string, openLogin = false) => {
    dashboardRequest.current++;
    signedOut.current = true;
    verifiedKey.current = false;
    setLoading(false);
    setLoadError(null);
    setAuthToken("");
    setUserEmail(null);
    setAuthMode("key");
    setDemoMode(true);
    setStats(DEMO_STATS);
    setEvals(DEMO_EVALS);
    setShowLogin(openLogin || Boolean(message));
    setAuthError(message ?? null);
    try {
      sessionStorage.removeItem(SESSION_STORAGE_KEY);
    } catch {
      // ignore storage errors
    }
    if (supabaseRef.current) {
      try {
        await supabaseRef.current.auth.signOut();
      } catch {
        // Local state is already cleared.
      }
    }
  }, []);

  function enterDemoMode() {
    dashboardRequest.current++;
    setLoading(false);
    setShowLogin(false);
    setDemoMode(true);
    setAuthError(null);
    setLoadError(null);
    setStats(DEMO_STATS);
    setEvals(DEMO_EVALS);
    setTab("overview");
  }

  useEffect(() => {
    let active = true;
    let unsubscribe: (() => void) | undefined;

    void fetchAuthConfig().then((cfg) => {
      if (!active) return;
      setAuthConfig(cfg);
      if (!cfg.google_auth_enabled || !cfg.supabase_url || !cfg.supabase_anon_key) return;

      const sb = createClient(cfg.supabase_url, cfg.supabase_anon_key);
      supabaseRef.current = sb;

      const sub = sb.auth.onAuthStateChange((_event, session) => {
        if (!active || signedOut.current) return;
        if (session?.access_token) {
          setShowLogin(false);
          setDemoMode(false);
          setAuthMode("google");
          setUserEmail(session.user.email ?? null);
          setAuthToken(session.access_token);
        }
      });
      unsubscribe = () => sub.data.subscription.unsubscribe();
    });

    return () => {
      active = false;
      unsubscribe?.();
    };
  }, []);

  const loadAll = useCallback(
    async (token: string) => {
      if (!token) return false;
      const request = ++dashboardRequest.current;
      setLoading(true);
      setLoadError(null);
      try {
        const [s, e] = await Promise.all([fetchStats(token), fetchEvals(token)]);
        if (request !== dashboardRequest.current) return false;
        setStats(s);
        setEvals(e);
        setAuthError(null);
        return true;
      } catch (err) {
        if (request !== dashboardRequest.current) return false;
        if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
          const msg =
            err.status === 403
              ? "This Google account is not in ALLOWED_EMAILS."
              : "Invalid gateway key or expired session. Please sign in again.";
          void lockConsole(msg, true);
          return false;
        }
        setLoadError(err instanceof Error ? err.message : "Failed to load dashboard data");
        return false;
      } finally {
        if (request === dashboardRequest.current) setLoading(false);
      }
    },
    [lockConsole],
  );

  useEffect(() => {
    if (authToken && !demoMode) {
      if (verifiedKey.current) {
        verifiedKey.current = false;
        return;
      }
      void loadAll(authToken);
    }
  }, [authToken, demoMode, loadAll]);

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
    { scope: rootRef, dependencies: [tab, demoMode, showLogin, Boolean(stats), Boolean(authToken)], revertOnUpdate: true },
  );

  function switchTab(next: Tab) {
    setTab(next);
    lenis?.scrollTo(0, { immediate: true });
  }

  async function handleGoogleSignIn() {
    if (!supabaseRef.current) return;
    setGoogleLoading(true);
    setAuthError(null);
    const { error } = await supabaseRef.current.auth.signInWithOAuth({
      provider: "google",
      options: { redirectTo: window.location.origin },
    });
    if (error) {
      setAuthError(error.message);
      setGoogleLoading(false);
    }
  }

  async function handleUnlock(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = draftKey.trim();
    if (!trimmed) return;
    setAuthError(null);
    const ok = await loadAll(trimmed);
    if (ok) {
      verifiedKey.current = true;
      setShowLogin(false);
      setDemoMode(false);
      setAuthMode("key");
      setUserEmail(null);
      setAuthToken(trimmed);
      setDraftKey("");
      try {
        sessionStorage.setItem(SESSION_STORAGE_KEY, trimmed);
      } catch {
        // ignore storage errors
      }
    }
  }

  const showingLoginScreen = showLogin || (!demoMode && !authToken);

  return (
    <ReactLenis root options={{ autoRaf: true, respectReducedMotion: true, lerp: 0.1, allowNestedScroll: true }}>
      <ScrollSync />
      <div ref={rootRef}>
        {showingLoginScreen ? (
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
            <div className="gate-card" data-reveal>
              <div className="gate-eyebrow">LLM Gateway Console · Access</div>
              <div className="gate-brand">
                <div className="brand-mark">
                  <Route size={15} />
                </div>
                <h1>Playbook Router</h1>
              </div>
              <p className="gate-sub">
                {authConfig?.google_auth_enabled
                  ? "Sign in with an authorized Google account, use GATEWAY_KEY, or explore the read-only demo snapshot."
                  : "Enter GATEWAY_KEY for live access, or explore the read-only demo snapshot."}
              </p>

              {authConfig?.google_auth_enabled && (
                <>
                  <button
                    type="button"
                    className="btn btn-primary btn-full"
                    style={{ marginTop: 0 }}
                    disabled={googleLoading || loading}
                    onClick={() => void handleGoogleSignIn()}
                  >
                    {googleLoading ? "Redirecting to Google..." : "Continue with Google"}
                  </button>
                  <div className="gate-divider">or use gateway key</div>
                </>
              )}

              <form onSubmit={handleUnlock}>
                <label className="field-label" htmlFor="gw-key-input">
                  Gateway Key
                </label>
                <input
                  id="gw-key-input"
                  name="gateway_key"
                  type="password"
                  className="input mono"
                  value={draftKey}
                  onChange={(e) => setDraftKey(e.target.value)}
                  placeholder="Bearer token value"
                  autoComplete="off"
                />
                <button
                  className={`btn ${authConfig?.google_auth_enabled ? "" : "btn-primary"} btn-full`}
                  type="submit"
                  disabled={loading || !draftKey.trim()}
                >
                  <KeyRound size={13} />
                  {loading ? "Verifying..." : "Unlock with key"}
                </button>
              </form>

              <button
                type="button"
                className="btn btn-full"
                style={{ marginTop: 8 }}
                onClick={enterDemoMode}
              >
                <Eye size={13} />
                View Read-Only Demo
              </button>

              {authError && <div className="error-banner">{authError}</div>}
              <p className="gate-note">
                Keys stay only in this tab&apos;s <span className="mono">sessionStorage</span>. Google OAuth
                access is restricted to <span className="mono">ALLOWED_EMAILS</span> on the backend.
              </p>
              <a
                className="gate-footer-link"
                href={GITHUB_REPO_URL}
                target="_blank"
                rel="noreferrer"
              >
                <Github size={13} />
                siddhartha-lala/playbook-router
              </a>
            </div>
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
                {demoMode && <span className="demo-badge">Demo mode</span>}
              </div>

              <nav className="tabs" aria-label="Console sections">
                <button
                  type="button"
                  className={`tab ${tab === "overview" ? "active" : ""}`}
                  onClick={() => switchTab("overview")}
                >
                  01 Overview
                </button>
                <button
                  type="button"
                  className={`tab ${tab === "evals" ? "active" : ""}`}
                  onClick={() => switchTab("evals")}
                >
                  02 Evals
                </button>
                <button
                  type="button"
                  className={`tab ${tab === "playground" ? "active" : ""}`}
                  onClick={() => switchTab("playground")}
                >
                  03 Playground
                </button>
              </nav>

              <div className="topbar-actions">
                {!demoMode && userEmail && (
                  <span className="user-pill" title={userEmail}>
                    {userEmail}
                  </span>
                )}
                <button
                  type="button"
                  className="btn btn-icon"
                  onClick={toggleTheme}
                  aria-label="Toggle color mode"
                  title={theme === "light" ? "Switch to dark mode" : "Switch to light mode"}
                >
                  {theme === "light" ? <Moon size={13} /> : <Sun size={13} />}
                </button>
                {!demoMode && (
                  <button type="button" className="btn" disabled={loading} onClick={() => void loadAll(authToken)}>
                    <RefreshCw size={12} className={loading ? "spin" : ""} />
                    Refresh
                  </button>
                )}
                <button type="button" className="btn btn-primary" onClick={() => (demoMode ? setShowLogin(true) : void lockConsole())}>
                  {demoMode ? (
                    <>
                      <KeyRound size={12} />
                      Login
                    </>
                  ) : authMode === "google" ? (
                    <>
                      <LogOut size={12} />
                      Sign out
                    </>
                  ) : (
                    <>
                      <Lock size={12} />
                      Lock
                    </>
                  )}
                </button>
              </div>
            </header>

            {loadError && <div className="error-banner" style={{ marginBottom: 16 }}>{loadError}</div>}

            {tab === "overview" && stats && <OverviewTab stats={stats} theme={theme} demo={demoMode} />}
            {tab === "evals" && evals && <EvalsTab evals={evals} theme={theme} />}
            {tab === "playground" && (
              <PlaygroundTab
                key={demoMode ? "demo" : "live"}
                gatewayKey={authToken}
                demo={demoMode}
                onUnauthorized={() => void lockConsole("Session rejected (401/403). Please sign in again.", true)}
                onSuccess={() => void loadAll(authToken)}
              />
            )}
          </div>
        )}
      </div>
    </ReactLenis>
  );
}
