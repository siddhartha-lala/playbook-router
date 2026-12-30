import {
  Activity,
  DatabaseZap,
  Gauge,
  Info,
  PiggyBank,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { fmtMs, fmtTime, fmtUsd } from "../api";
import type { StatsResponse } from "../types";

const TIER_COLORS: Record<string, string> = {
  budget: "#22c55e",
  mid: "#f59e0b",
  flagship: "#8b5cf6",
};

const TOOLTIP_STYLE = {
  backgroundColor: "#111419",
  border: "1px solid #323b4e",
  borderRadius: "8px",
  fontSize: "12px",
  color: "#eef1f6",
};

function tierBadgeClass(tier: string): string {
  if (tier === "budget") return "badge badge-budget";
  if (tier === "mid") return "badge badge-mid";
  if (tier === "flagship") return "badge badge-flagship";
  return "badge badge-neutral";
}

export function OverviewTab({ stats }: { stats: StatsResponse }) {
  const capPct =
    stats.daily_cap_usd > 0
      ? Math.min(100, (stats.today_live_spend_usd / stats.daily_cap_usd) * 100)
      : 0;
  const activeTierMix = stats.tier_mix.filter((t) => t.count > 0);
  const modelsList = Object.entries(stats.models);

  return (
    <>
      <div className="notice">
        <Info size={14} style={{ flexShrink: 0 }} />
        <span>
          Showing <strong>live traffic only</strong> (<span className="mono">source = &apos;live&apos;</span>).
          Eval runs are isolated. Costs and counterfactual savings are estimated at paid-tier reference rates
          (free-tier billed spend is $0).
        </span>
      </div>

      <section className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-head">
            <span>Est. Live Spend</span>
            <Activity size={14} />
          </div>
          <div className="kpi-value">{fmtUsd(stats.total_cost_usd)}</div>
          <div className="kpi-sub">
            Today (UTC): <span className="mono">{fmtUsd(stats.today_live_spend_usd, 4)}</span> /{" "}
            <span className="mono">{fmtUsd(stats.daily_cap_usd, 2)}</span> cap
          </div>
          <div className="progress-track">
            <div className="progress-fill" style={{ width: `${capPct}%` }} />
          </div>
        </div>

        <div className="kpi-card">
          <div className="kpi-head">
            <span>Saved by Routing</span>
            <PiggyBank size={14} className="accent-budget" />
          </div>
          <div className="kpi-value accent-budget">{fmtUsd(stats.saved_by_routing_usd)}</div>
          <div className="kpi-sub">
            Non-cached live calls vs. always-flagship
          </div>
        </div>

        <div className="kpi-card">
          <div className="kpi-head">
            <span>Saved by Cache</span>
            <DatabaseZap size={14} className="accent-cache" />
          </div>
          <div className="kpi-value accent-cache">{fmtUsd(stats.saved_by_cache_usd)}</div>
          <div className="kpi-sub">
            {stats.cache_hits} cache hit{stats.cache_hits === 1 ? "" : "s"} ({stats.cache_hit_rate_pct}% hit rate)
          </div>
        </div>

        <div className="kpi-card">
          <div className="kpi-head">
            <span>Latency (p50 / p95)</span>
            <Gauge size={14} />
          </div>
          <div className="kpi-value">
            {fmtMs(stats.latency_ms.p50)}{" "}
            <span style={{ fontSize: 16, fontWeight: 500, color: "var(--text-dim)" }}>
              / {fmtMs(stats.latency_ms.p95)}
            </span>
          </div>
          <div className="kpi-sub">
            {stats.ok_requests} ok · {stats.error_requests} err · overall {stats.savings_pct}% saved
          </div>
        </div>
      </section>

      <section className="chart-row">
        <div className="panel">
          <div className="panel-head">
            <h2 className="panel-title">Daily Spend vs. Savings (UTC)</h2>
            <span className="panel-sub">Spend, routing savings, and cache savings stacked</span>
          </div>
          {stats.daily.length === 0 ? (
            <div className="empty-box">No live requests yet. Send a call in Playground to populate charts.</div>
          ) : (
            <div className="chart-box">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={stats.daily} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#232936" vertical={false} />
                  <XAxis dataKey="date" stroke="#667085" fontSize={11} tickLine={false} axisLine={false} />
                  <YAxis
                    stroke="#667085"
                    fontSize={11}
                    tickLine={false}
                    axisLine={false}
                    tickFormatter={(v) => `$${Number(v).toFixed(4)}`}
                  />
                  <Tooltip
                    contentStyle={TOOLTIP_STYLE}
                    formatter={(value: number, name: string) => [fmtUsd(value, 6), name]}
                  />
                  <Bar dataKey="cost_usd" stackId="a" name="Est. Spend" fill="#8b5cf6" radius={[0, 0, 0, 0]} />
                  <Bar
                    dataKey="saved_by_routing_usd"
                    stackId="a"
                    name="Saved by Routing"
                    fill="#22c55e"
                  />
                  <Bar
                    dataKey="saved_by_cache_usd"
                    stackId="a"
                    name="Saved by Cache"
                    fill="#38bdf8"
                    radius={[4, 4, 0, 0]}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>

        <div className="panel">
          <div className="panel-head">
            <h2 className="panel-title">Tier Mix</h2>
            <span className="panel-sub">{stats.ok_requests} successful live calls</span>
          </div>
          {activeTierMix.length === 0 ? (
            <div className="empty-box">No successful live calls yet.</div>
          ) : (
            <>
              <div style={{ height: 170 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie
                      data={activeTierMix}
                      dataKey="count"
                      nameKey="tier"
                      innerRadius={48}
                      outerRadius={72}
                      paddingAngle={3}
                      stroke="none"
                    >
                      {activeTierMix.map((entry) => (
                        <Cell key={entry.tier} fill={TIER_COLORS[entry.tier] ?? "#64748b"} />
                      ))}
                    </Pie>
                    <Tooltip contentStyle={TOOLTIP_STYLE} />
                  </PieChart>
                </ResponsiveContainer>
              </div>
              <div className="legend-list">
                {stats.tier_mix.map((t) => (
                  <div key={t.tier} className="legend-row">
                    <div className="legend-left">
                      <span className="dot" style={{ background: TIER_COLORS[t.tier] ?? "#64748b" }} />
                      <span className="mono">{t.tier}</span>
                    </div>
                    <span className="mono" style={{ color: "var(--text-muted)" }}>
                      {t.count} ({t.pct}%)
                    </span>
                  </div>
                ))}
              </div>
            </>
          )}
        </div>
      </section>

      <section className="chart-row-even">
        <div className="panel">
          <div className="panel-head">
            <h2 className="panel-title">Routing Rules Triggered</h2>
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
                  <CartesianGrid strokeDasharray="3 3" stroke="#232936" horizontal={false} />
                  <XAxis type="number" allowDecimals={false} stroke="#667085" fontSize={11} tickLine={false} />
                  <YAxis
                    type="category"
                    dataKey="rule_id"
                    width={145}
                    stroke="#98a2b3"
                    fontSize={11}
                    tickLine={false}
                    axisLine={false}
                  />
                  <Tooltip contentStyle={TOOLTIP_STYLE} />
                  <Bar dataKey="count" name="Requests" fill="#f59e0b" radius={[0, 4, 4, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>

        <div className="panel">
          <div className="panel-head">
            <h2 className="panel-title">Active Tier Models</h2>
            <span className="panel-sub">Paid-tier reference rates ($ / 1M tokens)</span>
          </div>
          <div className="table-wrap">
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
                    <td className="mono" style={{ color: "var(--text-muted)" }}>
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

      <section className="panel">
        <div className="panel-head">
          <h2 className="panel-title">Recent Live Requests</h2>
          <span className="panel-sub">Last {stats.recent_requests.length} rows · prompts are never stored</span>
        </div>
        {stats.recent_requests.length === 0 ? (
          <div className="empty-box">No live request logs found.</div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Tier</th>
                  <th>Model</th>
                  <th>Rule</th>
                  <th>Tokens (in/out)</th>
                  <th>Cost</th>
                  <th>Saved (routing / cache)</th>
                  <th>Latency</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {stats.recent_requests.map((r, idx) => (
                  <tr key={r.id ?? idx}>
                    <td style={{ color: "var(--text-muted)" }}>{fmtTime(r.time)}</td>
                    <td>
                      <span className={tierBadgeClass(r.tier)}>{r.tier}</span>
                    </td>
                    <td className="mono">{r.model}</td>
                    <td className="mono" style={{ color: "var(--text-muted)" }}>
                      {r.rule_id}
                    </td>
                    <td className="mono">
                      {r.input_tokens ?? "—"} / {r.output_tokens ?? "—"}
                    </td>
                    <td className="mono">{fmtUsd(r.cost_usd, 6)}</td>
                    <td className="mono">
                      <span className="accent-budget">{fmtUsd(r.saved_by_routing_usd, 6)}</span>
                      {" / "}
                      <span className="accent-cache">{fmtUsd(r.saved_by_cache_usd, 6)}</span>
                    </td>
                    <td className="mono">{fmtMs(r.latency_ms)}</td>
                    <td>
                      {r.cache_hit ? (
                        <span className="badge badge-cache">cache hit</span>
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
