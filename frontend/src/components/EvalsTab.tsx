import { useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { fmtMs, fmtTime, fmtUsd } from "../api";
import type { EvalRun, EvalsResponse } from "../types";

const STRAT_COLORS: Record<string, string> = {
  "always-budget": "#22c55e",
  router: "#f59e0b",
  "always-flagship": "#8b5cf6",
};

const TOOLTIP_STYLE = {
  backgroundColor: "#111419",
  border: "1px solid #323b4e",
  borderRadius: "8px",
  fontSize: "12px",
  color: "#eef1f6",
};

function latestByStrategy(runs: EvalRun[]): EvalRun[] {
  const seen = new Set<string>();
  const picks: EvalRun[] = [];
  for (const r of runs) {
    if (!seen.has(r.strategy)) {
      seen.add(r.strategy);
      picks.push(r);
    }
  }
  const order = ["always-budget", "router", "always-flagship"];
  return picks.sort((a, b) => order.indexOf(a.strategy) - order.indexOf(b.strategy));
}

export function EvalsTab({ evals }: { evals: EvalsResponse }) {
  const hasHeldout = evals.runs.some((r) => r.split === "heldout");
  const [split, setSplit] = useState<"heldout" | "tune" | "all">(hasHeldout ? "heldout" : "all");

  const filtered = useMemo(() => {
    if (split === "all") return evals.runs;
    return evals.runs.filter((r) => r.split === split);
  }, [evals.runs, split]);

  const latest = useMemo(() => latestByStrategy(filtered), [filtered]);
  const routerRun = latest.find((r) => r.strategy === "router");
  const flagshipRun = latest.find((r) => r.strategy === "always-flagship");

  const savingsPct =
    routerRun && flagshipRun && flagshipRun.model_cost_usd > 0
      ? ((flagshipRun.model_cost_usd - routerRun.model_cost_usd) / flagshipRun.model_cost_usd) * 100
      : null;

  return (
    <>
      <div className="filter-row">
        <div className="chip-row">
          {(["heldout", "tune", "all"] as const).map((s) => (
            <button
              key={s}
              className={`btn ${split === s ? "btn-primary" : ""}`}
              onClick={() => setSplit(s)}
            >
              {s === "heldout" ? "Held-out" : s === "tune" ? "Tune" : "All runs"}
            </button>
          ))}
        </div>
        <span className="panel-sub">{filtered.length} run{filtered.length === 1 ? "" : "s"} shown</span>
      </div>

      {routerRun && flagshipRun && savingsPct !== null && (
        <div className="headline-card">
          <div>
            <div className="headline-label">
              {split === "heldout" ? "Held-out Benchmark Result" : "Latest Strategy Comparison"} · v
              {routerRun.config_version}
            </div>
            <p className="headline-text">
              {savingsPct.toFixed(1)}% cheaper than always-flagship, at {routerRun.passed}/{routerRun.total} (
              {routerRun.pass_rate_pct}%) vs. {flagshipRun.passed}/{flagshipRun.total} ({flagshipRun.pass_rate_pct}%)
              quality
            </p>
          </div>
          <div className="chip-row">
            <span className="badge badge-budget">
              Router {fmtUsd(routerRun.model_cost_usd, 4)}
            </span>
            <span className="badge badge-flagship">
              Flagship {fmtUsd(flagshipRun.model_cost_usd, 4)}
            </span>
          </div>
        </div>
      )}

      {latest.length === 0 ? (
        <div className="panel">
          <div className="empty-box">No eval runs recorded for the &ldquo;{split}&rdquo; split yet.</div>
        </div>
      ) : (
        <>
          <section className="chart-row-even">
            <div className="panel">
              <div className="panel-head">
                <h2 className="panel-title">Pass Rate by Strategy</h2>
                <span className="panel-sub">Latest run per strategy</span>
              </div>
              <div className="chart-box">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={latest} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#232936" vertical={false} />
                    <XAxis dataKey="strategy" stroke="#98a2b3" fontSize={11} tickLine={false} />
                    <YAxis domain={[0, 100]} stroke="#667085" fontSize={11} tickFormatter={(v) => `${v}%`} />
                    <Tooltip
                      contentStyle={TOOLTIP_STYLE}
                      formatter={(v: number) => [`${v}%`, "Pass rate"]}
                    />
                    <Bar dataKey="pass_rate_pct" radius={[4, 4, 0, 0]}>
                      {latest.map((entry) => (
                        <Cell key={entry.strategy} fill={STRAT_COLORS[entry.strategy] ?? "#64748b"} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="panel">
              <div className="panel-head">
                <h2 className="panel-title">Estimated Eval Cost by Strategy</h2>
                <span className="panel-sub">Model cost + cross-family judge cost</span>
              </div>
              <div className="chart-box">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={latest} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#232936" vertical={false} />
                    <XAxis dataKey="strategy" stroke="#98a2b3" fontSize={11} tickLine={false} />
                    <YAxis
                      stroke="#667085"
                      fontSize={11}
                      tickFormatter={(v) => `$${Number(v).toFixed(3)}`}
                    />
                    <Tooltip
                      contentStyle={TOOLTIP_STYLE}
                      formatter={(v: number, name: string) => [fmtUsd(v, 5), name]}
                    />
                    <Bar dataKey="model_cost_usd" stackId="c" name="Model $" fill="#22c55e" />
                    <Bar
                      dataKey="judge_cost_usd"
                      stackId="c"
                      name="Judge $"
                      fill="#38bdf8"
                      radius={[4, 4, 0, 0]}
                    />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          </section>

          <section className="panel">
            <div className="panel-head">
              <h2 className="panel-title">Eval Runs</h2>
              <span className="panel-sub">Bypassed cache · logged with source = &apos;eval&apos;</span>
            </div>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Run</th>
                    <th>Time</th>
                    <th>Split</th>
                    <th>Config</th>
                    <th>Strategy</th>
                    <th>Passed</th>
                    <th>Model $</th>
                    <th>Judge $</th>
                    <th>Avg / p95</th>
                    <th>By Level</th>
                  </tr>
                </thead>
                <tbody>
                  {filtered.map((r) => (
                    <tr key={r.id}>
                      <td className="mono">#{r.id}</td>
                      <td style={{ color: "var(--text-muted)" }}>{fmtTime(r.time)}</td>
                      <td>
                        <span className={r.split === "heldout" ? "badge badge-flagship" : "badge badge-neutral"}>
                          {r.split}
                        </span>
                      </td>
                      <td className="mono">v{r.config_version}</td>
                      <td className="mono">{r.strategy}</td>
                      <td className="mono">
                        {r.passed}/{r.total} ({r.pass_rate_pct}%)
                      </td>
                      <td className="mono">{fmtUsd(r.model_cost_usd, 5)}</td>
                      <td className="mono">{fmtUsd(r.judge_cost_usd, 5)}</td>
                      <td className="mono">
                        {fmtMs(r.avg_latency_ms)} / {fmtMs(r.p95_latency_ms)}
                      </td>
                      <td>
                        <div className="chip-row">
                          {Object.entries(r.level_breakdown).map(([lvl, s]) => (
                            <span key={lvl} className="badge badge-neutral">
                              {lvl}: {s.passed}/{s.total}
                            </span>
                          ))}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </>
  );
}
