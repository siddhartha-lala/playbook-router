import { Fragment, useMemo, useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { Theme } from "../App";
import { fmtMs, fmtTime, fmtUsd } from "../api";
import type { EvalRun, EvalsResponse } from "../types";

const LEVEL_ORDER: Record<string, number> = { easy: 0, medium: 1, hard: 2 };
const FULL_RUN_MIN_TASKS = 25;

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

export function EvalsTab({ evals, theme }: { evals: EvalsResponse; theme: Theme }) {
  const c =
    theme === "dark"
      ? {
          budget: "#4ade80",
          router: "#94a3b8",
          flagship: "#ea6a38",
          judge: "#38bdf8",
          modelBar: "#ecebe6",
          grid: "#2e2e29",
          axis: "#ecebe6",
          tick: "#9a978d",
          cursorFill: "rgba(236, 235, 230, 0.06)",
          tooltipBg: "#181816",
          tooltipBorder: "#ecebe6",
          tooltipText: "#ecebe6",
        }
      : {
          budget: "#166534",
          router: "#334155",
          flagship: "#c2410c",
          judge: "#0369a1",
          modelBar: "#141413",
          grid: "#d5d2c9",
          axis: "#141413",
          tick: "#737067",
          cursorFill: "rgba(20, 20, 19, 0.05)",
          tooltipBg: "#ffffff",
          tooltipBorder: "#141413",
          tooltipText: "#141413",
        };

  const stratColors: Record<string, string> = {
    "always-budget": c.budget,
    router: c.router,
    "always-flagship": c.flagship,
  };
  const tooltipStyle = {
    backgroundColor: c.tooltipBg,
    border: `1px solid ${c.tooltipBorder}`,
    borderRadius: "2px",
    fontSize: "12px",
    color: c.tooltipText,
  };

  const hasHeldout = evals.runs.some((r) => r.split === "heldout");
  const [split, setSplit] = useState<"heldout" | "tune" | "all">(hasHeldout ? "heldout" : "all");
  const [showPartial, setShowPartial] = useState(false);
  const [expandedRunId, setExpandedRunId] = useState<number | null>(null);

  const filtered = useMemo(() => {
    return evals.runs.filter((r) => {
      if (split !== "all" && r.split !== split) return false;
      if (!showPartial && r.total < FULL_RUN_MIN_TASKS) return false;
      return true;
    });
  }, [evals.runs, split, showPartial]);

  const partialCount = useMemo(
    () => evals.runs.filter((r) => (split === "all" || r.split === split) && r.total < FULL_RUN_MIN_TASKS).length,
    [evals.runs, split],
  );

  const latest = useMemo(() => latestByStrategy(filtered), [filtered]);
  const budgetRun = latest.find((r) => r.strategy === "always-budget");
  const routerRun = latest.find((r) => r.strategy === "router");
  const flagshipRun = latest.find((r) => r.strategy === "always-flagship");

  // Compare all strategies on the same task set, counting missing/timed-out tasks as failures.
  const comparableByStrategy = useMemo(() => {
    const trio = [budgetRun, routerRun, flagshipRun].filter((r): r is EvalRun => Boolean(r));
    const haveTasks = trio.length > 0 && trio.every((r) => r.tasks && r.tasks.length > 0);
    const unionIds = new Set<string>();
    if (haveTasks) {
      for (const r of trio) {
        for (const t of r.tasks ?? []) unionIds.add(t.task_id);
      }
    }
    const maxTotal = Math.max(0, ...trio.map((r) => r.total));
    const denominator = haveTasks ? unionIds.size : maxTotal;
    const map = new Map<string, { passed: number; total: number; rate: number }>();
    for (const r of trio) {
      const total = denominator > 0 ? denominator : r.total;
      const passed = haveTasks
        ? (r.tasks ?? []).filter((t) => unionIds.has(t.task_id) && t.passed).length
        : r.passed;
      map.set(r.strategy, {
        passed,
        total,
        rate: total > 0 ? Math.round((passed / total) * 1000) / 10 : 0,
      });
    }
    return { map, total: denominator };
  }, [budgetRun, routerRun, flagshipRun]);

  const chartData = useMemo(
    () =>
      latest.map((r) => {
        const comp = comparableByStrategy.map.get(r.strategy);
        return comp ? { ...r, passed: comp.passed, total: comp.total, pass_rate_pct: comp.rate } : r;
      }),
    [latest, comparableByStrategy],
  );
  const chartKey = `${theme}-${split}-${showPartial}-${chartData.map((r) => `${r.id}-${r.total}`).join("-")}`;

  return (
    <>
      <div className="filter-row" data-reveal>
        <div className="chip-row">
          {(["heldout", "tune", "all"] as const).map((s) => (
            <button
              key={s}
              type="button"
              className={`btn ${split === s ? "btn-primary" : ""}`}
              onClick={() => setSplit(s)}
            >
              {s === "heldout" ? "Held-out" : s === "tune" ? "Tune" : "All runs"}
            </button>
          ))}
        </div>
        <div className="chip-row" style={{ alignItems: "center" }}>
          <label className="toggle-compact" htmlFor="evals-show-partial">
            <input
              id="evals-show-partial"
              name="show_partial"
              type="checkbox"
              checked={showPartial}
              onChange={(e) => setShowPartial(e.target.checked)}
            />
            Show partial runs{partialCount > 0 ? ` (${partialCount})` : ""}
          </label>
          <span className="panel-sub mono">
            {filtered.length} run{filtered.length === 1 ? "" : "s"}
          </span>
        </div>
      </div>

      {budgetRun && routerRun && flagshipRun && (
        <div className="headline-card" data-reveal>
          <div style={{ width: "100%" }}>
            <div className="headline-label">
              {split === "heldout" ? "Held-out comparison" : "Tune split comparison"} · v
              {routerRun.config_version} · {comparableByStrategy.total} tasks (timeouts counted as failures)
            </div>
            <p className="headline-text">
              Strategy comparison across the same {comparableByStrategy.total} tasks — awaiting new held-out run
            </p>
            <div className="headline-strategies">
              {[budgetRun, routerRun, flagshipRun].map((r) => {
                const comp = comparableByStrategy.map.get(r.strategy);
                const passed = comp ? comp.passed : r.passed;
                const total = comp ? comp.total : r.total;
                const rate = comp ? comp.rate : r.pass_rate_pct;
                return (
                  <div key={r.strategy} className="strat-mini">
                    <div className="strat-mini-head">
                      <span>{r.strategy}</span>
                      <span>v{r.config_version}</span>
                    </div>
                    <div className="strat-mini-val">
                      {passed}/{total} ({rate}%) · {fmtUsd(r.model_cost_usd, 4)}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      )}

      {latest.length === 0 ? (
        <div className="panel" data-reveal>
          <div className="empty-box">No eval runs recorded for the &ldquo;{split}&rdquo; split yet.</div>
        </div>
      ) : (
        <>
          <section className="chart-row-even" data-reveal>
            <div className="panel">
              <div className="panel-head">
                <h2 className="panel-title">Pass rate by strategy</h2>
                <span className="panel-sub">Latest run per strategy</span>
              </div>
              <div className="chart-box">
                <ResponsiveContainer key={`pass-${chartKey}`} width="100%" height="100%">
                  <BarChart data={chartData} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="2 2" stroke={c.grid} vertical={false} />
                    <XAxis dataKey="strategy" stroke={c.tick} fontSize={11} tickLine={false} axisLine={{ stroke: c.axis }} />
                    <YAxis domain={[0, 100]} stroke={c.tick} fontSize={11} tickFormatter={(v) => `${v}%`} tickLine={false} />
                    <Tooltip
                      separator=": "
                      cursor={{ fill: c.cursorFill }}
                      contentStyle={tooltipStyle}
                      itemStyle={{ color: c.tooltipText }}
                      labelStyle={{ color: c.tooltipText }}
                      formatter={(v: number) => [`${v}%`, "Pass rate"]}
                    />
                    <Bar dataKey="pass_rate_pct" maxBarSize={60} isAnimationActive={false}>
                      {chartData.map((entry) => (
                        <Cell key={entry.strategy} fill={stratColors[entry.strategy] ?? c.tick} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="panel">
              <div className="panel-head">
                <h2 className="panel-title">Estimated eval cost</h2>
                <span className="panel-sub">Model + judge cost stacked</span>
              </div>
              <div className="chart-box">
                <ResponsiveContainer key={`cost-${chartKey}`} width="100%" height="100%">
                  <BarChart data={latest} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="2 2" stroke={c.grid} vertical={false} />
                    <XAxis dataKey="strategy" stroke={c.tick} fontSize={11} tickLine={false} axisLine={{ stroke: c.axis }} />
                    <YAxis
                      stroke={c.tick}
                      fontSize={11}
                      tickLine={false}
                      tickFormatter={(v) => `$${Number(v).toFixed(3)}`}
                    />
                    <Tooltip
                      separator=": "
                      cursor={{ fill: c.cursorFill }}
                      contentStyle={tooltipStyle}
                      itemStyle={{ color: c.tooltipText }}
                      labelStyle={{ color: c.tooltipText }}
                      formatter={(v: number, name: string) => [fmtUsd(v, 5), name]}
                    />
                    <Legend wrapperStyle={{ fontSize: 11, fontFamily: "var(--mono)" }} iconType="square" iconSize={8} />
                    <Bar dataKey="model_cost_usd" stackId="c" name="Model $" fill={c.modelBar} maxBarSize={60} isAnimationActive={false} />
                    <Bar dataKey="judge_cost_usd" stackId="c" name="Judge $" fill={c.judge} maxBarSize={60} isAnimationActive={false} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          </section>

          <section className="panel" data-reveal>
            <div className="panel-head">
              <h2 className="panel-title">Eval runs</h2>
              <span className="panel-sub">Click a row to inspect per-task results · source = &apos;eval&apos;</span>
            </div>
            <div className="table-wrap" data-lenis-prevent>
              <table>
                <thead>
                  <tr>
                    <th style={{ width: 28 }} />
                    <th>Run</th>
                    <th>Time</th>
                    <th>Split</th>
                    <th>Config</th>
                    <th>Strategy</th>
                    <th>Passed</th>
                    <th>Model $</th>
                    <th>Judge $</th>
                    <th>Avg / p95</th>
                    <th>By level</th>
                  </tr>
                </thead>
                <tbody>
                  {filtered.map((r) => {
                    const isOpen = expandedRunId === r.id;
                    const sortedLevels = Object.entries(r.level_breakdown).sort(
                      ([a], [b]) => (LEVEL_ORDER[a] ?? 99) - (LEVEL_ORDER[b] ?? 99),
                    );
                    const hasTasks = Boolean(r.tasks && r.tasks.length > 0);
                    return (
                      <Fragment key={r.id}>
                        <tr
                          className={hasTasks ? "eval-row-btn" : undefined}
                          onClick={() => hasTasks && setExpandedRunId(isOpen ? null : r.id)}
                        >
                          <td style={{ color: "var(--ink-muted)" }}>
                            {hasTasks ? isOpen ? <ChevronDown size={13} /> : <ChevronRight size={13} /> : null}
                          </td>
                          <td className="mono">#{r.id}</td>
                          <td style={{ color: "var(--ink-secondary)" }}>{fmtTime(r.time)}</td>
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
                              {sortedLevels.map(([lvl, s]) => (
                                <span key={lvl} className="badge badge-neutral">
                                  {lvl}: {s.passed}/{s.total}
                                </span>
                              ))}
                            </div>
                          </td>
                        </tr>
                        {isOpen && r.tasks && (
                          <tr className="eval-expand-row">
                            <td colSpan={11}>
                              <div className="eval-task-grid">
                                {r.tasks.map((t) => (
                                  <div key={t.task_id} className="eval-task-chip">
                                    <span>
                                      {t.task_id} <span style={{ color: "var(--ink-muted)" }}>({t.level})</span>
                                    </span>
                                    <span className={t.passed ? "badge badge-budget" : "badge badge-error"}>
                                      {t.passed ? "pass" : "fail"}
                                    </span>
                                  </div>
                                ))}
                              </div>
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </>
  );
}
