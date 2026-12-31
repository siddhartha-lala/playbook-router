import type { ChatMessage, EvalsResponse, RouteResponse, StatsResponse, Tier } from "./types";

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, key: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: {
      Authorization: `Bearer ${key}`,
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });
  if (!res.ok) {
    let detail = res.statusText || `HTTP ${res.status}`;
    try {
      const data = await res.json();
      if (data?.detail) detail = String(data.detail);
    } catch {
      // keep default status text
    }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

export interface AuthPublicConfig {
  google_auth_enabled: boolean;
  supabase_url: string | null;
  supabase_anon_key: string | null;
}

export async function fetchAuthConfig(): Promise<AuthPublicConfig> {
  try {
    const res = await fetch("/v1/auth/config");
    if (!res.ok) return { google_auth_enabled: false, supabase_url: null, supabase_anon_key: null };
    return (await res.json()) as AuthPublicConfig;
  } catch {
    return { google_auth_enabled: false, supabase_url: null, supabase_anon_key: null };
  }
}

export function fetchStats(key: string): Promise<StatsResponse> {
  return request<StatsResponse>("/v1/stats", key);
}

export function fetchEvals(key: string): Promise<EvalsResponse> {
  return request<EvalsResponse>("/v1/evals", key);
}

export function sendRoute(
  key: string,
  payload: {
    messages: ChatMessage[];
    force_tier: Tier | null;
    bypass_cache: boolean;
  },
  signal?: AbortSignal,
): Promise<RouteResponse> {
  const body: Record<string, unknown> = {
    messages: payload.messages,
    bypass_cache: payload.bypass_cache,
    max_tokens: 1024,
  };
  if (payload.force_tier) body.force_tier = payload.force_tier;
  return request<RouteResponse>("/v1/route", key, {
    method: "POST",
    signal,
    body: JSON.stringify(body),
  });
}

export function fmtUsd(value: number | null | undefined, digits = 5): string {
  if (value === null || value === undefined) return "—";
  return `$${value.toFixed(digits)}`;
}

export function fmtMs(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  if (value >= 1000) return `${(value / 1000).toFixed(2)}s`;
  return `${Math.round(value)}ms`;
}

export function fmtTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}
