import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { Theme } from "../App";
import { fmtMs, fmtTime, fmtUsd } from "../api";
import type { StatsResponse } from "../types";

function palette(theme: Theme) {
  return theme === "dark"
    ? {
        budget: "#4ade80",
        mid: "#94a3b8",
        flagship: "#ea6a38",
        cache: "#38bdf8",
        grid: "#2e2e29",
        axis: "#ecebe6",
        tick: "#9a978d",
        ruleBar: "#ecebe6",
        pieStroke: "#181816",
        cursorFill: "rgba(236, 235, 230, 0.06)",
        tooltipBg: "#181816",
        tooltipBorder: "#ecebe6",
        tooltipText: "#ecebe6",
      }
    : {
        budget: "#166534",
        mid: "#334155",
        flagship: "#c2410c",
        cache: "#0369a1",
        grid: "#d5d2c9",
        axis: "#141413",
        tick: "#737067",
        ruleBar: "#141413",
        pieStroke: "#ffffff",
        cursorFill: "rgba(20, 20, 19, 0.05)",
        tooltipBg: "#ffffff",
        tooltipBorder: "#141413",
        tooltipText: "#141413",
      };
}

function tierBadgeClass(tier: string): string {
  if (tier === "budget") return "badge badge-budget";
  if (tier === "mid") return "badge badge-mid";
  if (tier === "flagship") return "badge badge-flagship";
  return "badge badge-neutral";
}

export function OverviewTab({ stats, theme, demo = false }: { stats: StatsResponse; theme: Theme; demo?: boolean }) {
  const c = palette(theme);
  const tierColor: Record<string, string> = {
    budget: c.budget,
    mid: c.mid,
    flagship: c.flagship,
  };
  const tooltipStyle = {
    backgroundColor: c.tooltipBg,
    border: `1px solid ${c.tooltipBorder}`,
    borderRadius: "2px",
    fontSize: "12px",
    color: c.tooltipText,
  };

  const capPct =
    stats.daily_cap_usd > 0
      ? Math.min(100, (stats.today_live_spend_usd / stats.daily_cap_usd) * 100)
      : 0;
  const activeTierMix = stats.tier_mix.filter((t) => t.count > 0);
  const modelsList = Object.entries(stats.models);

  return (
    <>
      <div className="notice" data-reveal>
        <span>
          {demo ? (
            <>
              <strong>Read-only demo snapshot.</strong> Showing captured live metrics (
              <span className="mono">source = &apos;live&apos;</span>) with no secrets exposed. Costs are estimated at
              paid-tier reference rates (free-tier billed spend is $0).
            </>
          ) : (
            <>
              Live traffic only (<span className="mono">source = &apos;live&apos;</span>). Eval runs are excluded.
              Costs and counterfactual savings are estimated at paid-tier reference rates (free-tier billed spend is
              $0). Stored persistently in Supabase Postgres.
            </>
          )}
        </span>
      </div>

      <section className="kpi-grid" data-reveal>
        <div className="kpi-card">
          <div className="kpi-head">
            <span>Est. live spend</span>
            <span>UTC</span>
          </div>
          <div className="kpi-value">{fmtUsd(stats.total_cost_usd, 5)}</div>
          <div className="kpi-sub">
            Today: <span className="mono">{fmtUsd(stats.today_live_spend_usd, 5)}</span> /{" "}
            <span className="mono">{fmtUsd(stats.daily_cap_usd, 2)}</span> cap
          </div>
          <div className="progress-track">
            <div className="progress-fill" style={{ width: `${capPct}%` }} />
          </div>
        </div>

        <div className="kpi-card">
          <div className="kpi-head">
            <span>Saved by routing</span>
            <span>Live</span>
          </div>
          <div className="kpi-value accent-budget">{fmtUsd(stats.saved_by_routing_usd, 5)}</div>
          <div className="kpi-sub">Non-cached calls vs. always-flagship</div>
        </div>

        <div className="kpi-card">
          <div className="kpi-head">
            <span>Saved by cache</span>
            <span>24h TTL</span>
          </div>
          <div className="kpi-value accent-cache">{fmtUsd(stats.saved_by_cache_usd, 5)}</div>
          <div className="kpi-sub">
            {stats.cache_hits} hit{stats.cache_hits === 1 ? "" : "s"} ({stats.cache_hit_rate_pct}% rate)
          </div>
        </div>

        <div className="kpi-card">
          <div className="kpi-head">
            <span>Latency p50 / p95</span>
            <span>{stats.ok_requests} ok</span>
          </div>
          <div className="kpi-value">
            {fmtMs(stats.latency_ms.p50)}{" "}
            <span style={{ fontSize: 15, fontWeight: 500, color: "var(--ink-muted)" }}>
              / {fmtMs(stats.latency_ms.p95)}
            </span>
          </div>
          <div className="kpi-sub">
            {stats.error_requests} err · {stats.savings_pct}% total saved
          </div>
        </div>
      </section>

      <section className="chart-row" data-reveal>
        <div className="panel">
          <div className="panel-head">
            <h2 className="panel-title">Daily spend vs. savings (UTC)</h2>
            <span className="panel-sub">Spend, routing savings, and cache savings</span>
          </div>
          {stats.daily.length === 0 ? (
            <div className="empty-box">No live requests yet. Send a message in Playground to populate charts.</div>
          ) : (
            <div className="chart-box">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={stats.daily} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="2 2" stroke={c.grid} vertical={false} />
                  <XAxis dataKey="date" stroke={c.tick} fontSize={11} tickLine={false} axisLine={{ stroke: c.axis }} />
                  <YAxis
                    stroke={c.tick}
                    fontSize={11}
                    tickLine={false}
                    axisLine={false}
                    tickFormatter={(v) => `$${Number(v).toFixed(4)}`}
                  />
                  <Tooltip
                    separator=": "
                    cursor={{ fill: c.cursorFill }}
                    contentStyle={tooltipStyle}
                    itemStyle={{ color: c.tooltipText }}
                    labelStyle={{ color: c.tooltipText }}
                    formatter={(value: number, name: string) => [fmtUsd(value, 6), name]}
                  />
                  <Legend wrapperStyle={{ fontSize: 11, fontFamily: "var(--mono)" }} iconType="square" iconSize={8} />
                  <Bar dataKey="cost_usd" stackId="a" name="Est. Spend" fill={c.flagship} maxBarSize={56} isAnimationActive={false} />
                  <Bar dataKey="saved_by_routing_usd" stackId="a" name="Saved by Routing" fill={c.budget} maxBarSize={56} isAnimationActive={false} />
                  <Bar dataKey="saved_by_cache_usd" stackId="a" name="Saved by Cache" fill={c.cache} maxBarSize={56} isAnimationActive={false} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>

        <div className="panel">
          <div className="panel-head">
            <h2 className="panel-title">Tier mix</h2>
            <span className="panel-sub">{stats.ok_requests} ok calls</span>
          </div>
          {activeTierMix.length === 0 ? (
            <div className="empty-box">No successful live calls yet.</div>
          ) : (
            <>
              <div style={{ height: 158 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie
                      data={activeTierMix}
                      dataKey="count"
                      nameKey="tier"
                      innerRadius={44}
                      outerRadius={68}
                      paddingAngle={2}
                      stroke={c.pieStroke}
                      strokeWidth={1.5}
                      isAnimationActive={false}
                    >
                      {activeTierMix.map((entry) => (
                        <Cell key={entry.tier} fill={tierColor[entry.tier] ?? c.tick} />
                      ))}
                    </Pie>
                    <Tooltip
                      separator=": "
                      contentStyle={tooltipStyle}
                      itemStyle={{ color: c.tooltipText }}
                      labelStyle={{ color: c.tooltipText }}
                    />
                  </PieChart>
                </ResponsiveContainer>
              </div>
              <div className="legend-list">
                {stats.tier_mix.map((t) => (
                  <div key={t.tier} className="legend-row">
                    <div className="legend-left">
                      <span className="dot" style={{ background: tierColor[t.tier] ?? c.tick }} />
                      <span className="mono">{t.tier}</span>
                    </div>
                    <span className="mono" style={{ color: "var(--ink-secondary)" }}>
                      {t.count} ({t.pct}%)
                    </span>
                  </div>
                ))}
              </div>
            </>
          )}
        </div>
      </section>

      <section className="chart-row-even" data-reveal>
        <div className="panel">
          <div className="panel-head">
            <h2 className="panel-title">Routing rules triggered</h2>
            <span className="panel-sub">Config v{stats.config_version}</span>
          </div>
          {stats.rule_breakdown.length === 0 ? (
            <div className="empty-box">No rule matches recorded yet.</div>
          ) : (
            <div className="chart-box">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  data={stats.rule_breakdown}
                  layout="vertical"
                  margin={{ top: 4, right: 16, left: 10, bottom: 0 }}
                >
                  <CartesianGrid strokeDasharray="2 2" stroke={c.grid} horizontal={false} />
                  <XAxis type="number" allowDecimals={false} stroke={c.tick} fontSize={11} tickLine={false} />
                  <YAxis
                    type="category"
                    dataKey="rule_id"
                    width={145}
                    stroke={c.tick}
                    fontSize={11}
                    tickLine={false}
                    axisLine={{ stroke: c.axis }}
                  />
                  <Tooltip
                    separator=": "
                    cursor={{ fill: c.cursorFill }}
                    contentStyle={tooltipStyle}
                    itemStyle={{ color: c.tooltipText }}
                    labelStyle={{ color: c.tooltipText }}
                  />
                  <Bar dataKey="count" name="Requests" fill={c.ruleBar} maxBarSize={24} isAnimationActive={false} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>

        <div className="panel">
          <div className="panel-head">
            <h2 className="panel-title">Active tier models</h2>
            <span className="panel-sub">Ref. $ / 1M tokens</span>
          </div>
          <div className="table-wrap" data-lenis-prevent>
            <table>
              <thead>
                <tr>
                  <th>Tier</th>
                  <th>Provider</th>
                  <th>Model</th>
                  <th>In / Out</th>
                </tr>
              </thead>
              <tbody>
                {modelsList.map(([tier, m]) => (
                  <tr key={tier}>
                    <td>
                      <span className={tierBadgeClass(tier)}>{tier}</span>
                    </td>
                    <td className="mono" style={{ color: "var(--ink-secondary)" }}>
                      {m.provider}
                    </td>
                    <td className="mono">{m.model}</td>
                    <td className="mono">
                      ${m.input_per_1m_usd.toFixed(2)} / ${m.output_per_1m_usd.toFixed(2)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="kpi-sub" style={{ marginTop: 14 }}>
            Cumulative tokens: <span className="mono">{stats.input_tokens.toLocaleString()}</span> in ·{" "}
            <span className="mono">{stats.output_tokens.toLocaleString()}</span> out (incl. thinking tokens).
          </div>
        </div>
      </section>

      <section className="panel" data-reveal>
        <div className="panel-head">
          <h2 className="panel-title">Recent live requests</h2>
          <span className="panel-sub">Last {stats.recent_requests.length} rows · prompts never stored</span>
        </div>
        {stats.recent_requests.length === 0 ? (
          <div className="empty-box">No live request logs found.</div>
        ) : (
          <div className="table-wrap" data-lenis-prevent>
            <table>
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Tier</th>
                  <th>Model</th>
                  <th>Rule</th>
                  <th>Tokens</th>
                  <th>Cost</th>
                  <th>Saved (route / cache)</th>
                  <th>Latency</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {stats.recent_requests.map((r, idx) => (
                  <tr key={r.id ?? idx}>
                    <td style={{ color: "var(--ink-secondary)" }}>{fmtTime(r.time)}</td>
                    <td>
                      <span className={tierBadgeClass(r.tier)}>{r.tier}</span>
                    </td>
                    <td className="mono">{r.model}</td>
                    <td className="mono" style={{ color: "var(--ink-secondary)" }}>
                      {r.rule_id}
                    </td>
                    <td className="mono">
                      {r.input_tokens ?? "—"} / {r.output_tokens ?? "—"}
                    </td>
                    <td className="mono">
                      {r.cost_usd === null ? (
                        <span title="Legacy Phase 1 row recorded before pricing was added">—</span>
                      ) : (
                        fmtUsd(r.cost_usd, 6)
                      )}
                    </td>
                    <td className="mono">
                      <span className="accent-budget">
                        {r.saved_by_routing_usd === null ? "—" : fmtUsd(r.saved_by_routing_usd, 6)}
                      </span>
                      {" / "}
                      <span className="accent-cache">
                        {r.saved_by_cache_usd === null ? "—" : fmtUsd(r.saved_by_cache_usd, 6)}
                      </span>
                    </td>
                    <td className="mono">{fmtMs(r.latency_ms)}</td>
                    <td>
                      {r.cache_hit ? (
                        <span className="badge badge-cache">cache</span>
                      ) : r.status === "ok" ? (
                        <span className="badge badge-budget">ok</span>
                      ) : (
                        <span className="badge badge-error">{r.error || "error"}</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
