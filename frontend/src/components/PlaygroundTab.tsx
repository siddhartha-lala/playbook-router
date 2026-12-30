import { useState } from "react";
import { Loader2, Play } from "lucide-react";
import { ApiError, fmtMs, fmtUsd, sendRoute } from "../api";
import type { RouteResponse, Tier } from "../types";

const SAMPLES = [
  {
    label: "Grammar (budget)",
    prompt: "Fix the grammar. Reply with only the corrected sentence: She don't likes apples.",
  },
  {
    label: "General (mid)",
    prompt: "Write a short overview of how HTTP caching headers work.",
  },
  {
    label: "Code debug (flagship)",
    prompt:
      "This Python function gives wrong results across calls. Explain why and fix it:\n```python\ndef add(item, bag=[]):\n    bag.append(item)\n    return bag\n```",
  },
];

export function PlaygroundTab({
  gatewayKey,
  onUnauthorized,
  onSuccess,
}: {
  gatewayKey: string;
  onUnauthorized: () => void;
  onSuccess: () => void;
}) {
  const [prompt, setPrompt] = useState(SAMPLES[0].prompt);
  const [forceTier, setForceTier] = useState<"" | Tier>("");
  const [bypassCache, setBypassCache] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<RouteResponse | null>(null);

  async function handleSend() {
    if (!prompt.trim()) return;
    setLoading(true);
    setError(null);
    try {
      const resp = await sendRoute(gatewayKey, {
        prompt,
        force_tier: forceTier || null,
        bypass_cache: bypassCache,
      });
      setResult(resp);
      onSuccess();
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setError(err instanceof Error ? err.message : "Request failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="playground-grid">
      <section className="panel" data-reveal>
        <div className="panel-head">
          <h2 className="panel-title">Send live request</h2>
          <span className="panel-sub mono">POST /v1/route</span>
        </div>

        <div className="chip-row" style={{ marginBottom: 12 }}>
          {SAMPLES.map((s) => (
            <button
              key={s.label}
              type="button"
              className="btn"
              style={{ fontSize: 12, padding: "5px 10px" }}
              onClick={() => setPrompt(s.prompt)}
            >
              {s.label}
            </button>
          ))}
        </div>

        <label className="field-label" htmlFor="pg-prompt">
          Prompt
        </label>
        <textarea
          id="pg-prompt"
          className="textarea"
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          placeholder="Enter a non-confidential prompt to route..."
        />

        <div className="controls-row">
          <div>
            <label className="field-label" htmlFor="pg-tier">
              Force tier (optional)
            </label>
            <select
              id="pg-tier"
              className="select"
              value={forceTier}
              onChange={(e) => setForceTier(e.target.value as "" | Tier)}
            >
              <option value="">Auto (rules)</option>
              <option value="budget">budget — gemini-3.1-flash-lite</option>
              <option value="mid">mid — qwen/qwen4-35b-a3b</option>
              <option value="flagship">flagship — nvidia/nemotron-3-ultra-550b-a55b</option>
            </select>
          </div>
          <label className="toggle">
            <input
              type="checkbox"
              checked={bypassCache}
              onChange={(e) => setBypassCache(e.target.checked)}
            />
            bypass_cache
          </label>
        </div>

        <button
          className="btn btn-primary btn-full"
          disabled={loading || !prompt.trim()}
          onClick={handleSend}
        >
          {loading ? <Loader2 size={13} className="spin" /> : <Play size={13} />}
          {loading ? "Routing..." : "Send request"}
        </button>

        {error && <div className="error-banner">{error}</div>}
        <p className="gate-note">
          Send the exact same request twice to verify <span className="mono">cache_hit = true</span> and{" "}
          <span className="mono">$0.000000</span> cost. Do not send personal or confidential data.
        </p>
      </section>

      <section className="panel" data-reveal>
        <div className="panel-head">
          <h2 className="panel-title">Routing decision</h2>
          {result?.cache_hit && <span className="badge badge-cache">cache hit</span>}
        </div>

        {!result ? (
          <div className="empty-box">Send a prompt to inspect the tier, rule ID, tokens, cost, and answer.</div>
        ) : (
          <>
            <div className="meta-grid">
              <div className="meta-cell">
                <div className="meta-key">Tier</div>
                <div className="meta-val">{result.tier}</div>
              </div>
              <div className="meta-cell">
                <div className="meta-key">Rule ID</div>
                <div className="meta-val">{result.rule_id}</div>
              </div>
              <div className="meta-cell">
                <div className="meta-key">Latency</div>
                <div className="meta-val">{fmtMs(result.latency_ms)}</div>
              </div>
              <div className="meta-cell">
                <div className="meta-key">Cost (est.)</div>
                <div className="meta-val">{fmtUsd(result.cost_usd, 6)}</div>
              </div>
              <div className="meta-cell">
                <div className="meta-key">Saved (routing)</div>
                <div className="meta-val accent-budget">{fmtUsd(result.saved_by_routing_usd, 6)}</div>
              </div>
              <div className="meta-cell">
                <div className="meta-key">Saved (cache)</div>
                <div className="meta-val accent-cache">{fmtUsd(result.saved_by_cache_usd, 6)}</div>
              </div>
            </div>
            <div className="kpi-sub" style={{ marginBottom: 10 }}>
              Model: <span className="mono">{result.model}</span> · Tokens:{" "}
              <span className="mono">
                {result.input_tokens ?? "—"} in / {result.output_tokens ?? "—"} out
              </span>
            </div>
            <div className="answer-box" data-lenis-prevent>
              {result.answer}
            </div>
          </>
        )}
      </section>
    </div>
  );
}
