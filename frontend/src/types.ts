export type Tier = "budget" | "mid" | "flagship";

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

export interface ChatTurnMeta {
  tier: Tier;
  model: string;
  rule_id: string;
  input_tokens: number | null;
  output_tokens: number | null;
  cost_usd: number | null;
  saved_by_routing_usd: number | null;
  saved_by_cache_usd: number | null;
  latency_ms: number;
  cache_hit: boolean;
}

export interface StoredChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  timestamp: string;
  meta?: ChatTurnMeta;
  error?: string;
}

export interface ChatThread {
  id: string;
  title: string;
  updatedAt: string;
  messages: StoredChatMessage[];
}

export interface ModelMeta {
  model: string;
  provider: string;
  input_per_1m_usd: number;
  output_per_1m_usd: number;
}

export interface RecentRequest {
  id: number | null;
  time: string | null;
  tier: string;
  model: string;
  rule_id: string;
  input_tokens: number | null;
  output_tokens: number | null;
  cost_usd: number | null;
  saved_by_routing_usd: number | null;
  saved_by_cache_usd: number | null;
  latency_ms: number | null;
  cache_hit: boolean;
  status: string;
  error: string | null;
}

export interface StatsResponse {
  source: "live";
  config_version: string;
  total_requests: number;
  ok_requests: number;
  error_requests: number;
  cache_hits: number;
  cache_hit_rate_pct: number;
  total_cost_usd: number;
  saved_by_routing_usd: number;
  saved_by_cache_usd: number;
  total_saved_usd: number;
  counterfactual_flagship_usd: number;
  savings_pct: number;
  today_live_spend_usd: number;
  daily_cap_usd: number;
  input_tokens: number;
  output_tokens: number;
  latency_ms: { avg: number; p50: number; p95: number };
  tier_mix: { tier: string; count: number; pct: number }[];
  rule_breakdown: { rule_id: string; count: number }[];
  model_breakdown: { model: string; count: number }[];
  daily: {
    date: string;
    requests: number;
    cost_usd: number;
    saved_by_routing_usd: number;
    saved_by_cache_usd: number;
    cache_hits: number;
  }[];
  recent_requests: RecentRequest[];
  models: Record<string, ModelMeta>;
}

export interface EvalLevelStats {
  passed: number;
  total: number;
  pass_rate_pct: number;
}

export interface EvalTaskResult {
  task_id: string;
  level: string;
  model: string;
  passed: boolean;
  cost_usd: number;
  judge_cost_usd: number;
  latency_ms: number | null;
}

export interface EvalRun {
  id: number;
  time: string | null;
  config_version: string;
  strategy: string;
  split: string;
  total: number;
  passed: number;
  pass_rate_pct: number;
  model_cost_usd: number;
  judge_cost_usd: number;
  total_cost_usd: number;
  avg_latency_ms: number;
  p95_latency_ms: number;
  level_breakdown: Record<string, EvalLevelStats>;
  models: { model: string; count: number }[];
  tasks?: EvalTaskResult[];
}

export interface EvalsResponse {
  runs: EvalRun[];
}

export interface RouteResponse extends ChatTurnMeta {
  answer: string;
}
