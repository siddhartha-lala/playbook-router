"""Aggregation helpers for /v1/stats (live traffic only) and /v1/evals."""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any


def _percentile(sorted_vals: list[float], pct: float) -> int:
    if not sorted_vals:
        return 0
    if len(sorted_vals) == 1:
        return int(round(sorted_vals[0]))
    idx = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return int(round(sorted_vals[lo]))
    return int(round(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (idx - lo)))


def _parse_iso(ts: Any) -> datetime | None:
    if not ts:
        return None
    if isinstance(ts, datetime):
        return ts.astimezone(timezone.utc)
    s = str(ts).replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(s)
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def summarize_live_requests(
    rows: list[dict[str, Any]],
    *,
    daily_cap_usd: float = 1.0,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Summarize strictly live requests (`source == 'live'`).

    Separates `saved_by_routing_usd` (non-cached calls) from `saved_by_cache_usd` (cache hits).
    """
    ref = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    start_of_day = ref.replace(hour=0, minute=0, second=0, microsecond=0)

    # Belt-and-suspenders filter so eval rows can never leak into live stats.
    live = [r for r in rows if r.get("source") == "live"]
    attempts = sum(
        not r.get("cache_hit") and r.get("attempt_number") != 0 and r.get("error") != "SpendCapExceeded"
        for r in live
    )
    live = [r for r in live if r.get("is_final", True)]
    ok_rows = [r for r in live if r.get("status") == "ok"]
    err_rows = [r for r in live if r.get("status") != "ok"]
    cache_hits = [r for r in ok_rows if r.get("cache_hit")]

    total_cost = round(sum(float(r.get("cost_usd") or 0.0) for r in live), 8)
    saved_routing = round(sum(float(r.get("saved_by_routing_usd") or 0.0) for r in live), 8)
    saved_cache = round(sum(float(r.get("saved_by_cache_usd") or 0.0) for r in live), 8)
    total_saved = round(saved_routing + saved_cache, 8)
    counterfactual_flagship = round(total_cost + total_saved, 8)
    savings_pct = round((total_saved / counterfactual_flagship) * 100.0, 1) if counterfactual_flagship > 0 else 0.0

    today_spend = 0.0
    daily_buckets: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"date": "", "requests": 0, "cost_usd": 0.0, "saved_by_routing_usd": 0.0, "saved_by_cache_usd": 0.0, "cache_hits": 0}
    )
    for r in live:
        dt = _parse_iso(r.get("time"))
        cost = float(r.get("cost_usd") or 0.0)
        if dt is not None:
            if dt >= start_of_day:
                today_spend += cost
            day = dt.strftime("%Y-%m-%d")
        else:
            day = "unknown"
        bucket = daily_buckets[day]
        bucket["date"] = day
        bucket["requests"] += 1
        bucket["cost_usd"] += cost
        bucket["saved_by_routing_usd"] += float(r.get("saved_by_routing_usd") or 0.0)
        bucket["saved_by_cache_usd"] += float(r.get("saved_by_cache_usd") or 0.0)
        if r.get("cache_hit"):
            bucket["cache_hits"] += 1

    daily_series = []
    for day in sorted(d for d in daily_buckets if d != "unknown"):
        b = daily_buckets[day]
        daily_series.append({
            "date": day,
            "requests": b["requests"],
            "cost_usd": round(b["cost_usd"], 8),
            "saved_by_routing_usd": round(b["saved_by_routing_usd"], 8),
            "saved_by_cache_usd": round(b["saved_by_cache_usd"], 8),
            "cache_hits": b["cache_hits"],
        })

    durations = (r.get("total_latency_ms") if r.get("total_latency_ms") is not None
                 else r.get("latency_ms") for r in ok_rows)
    latencies = sorted(float(ms) for ms in durations if ms is not None)
    avg_latency_ms = int(round(sum(latencies) / len(latencies))) if latencies else 0

    tier_counts = Counter(str(r.get("tier") or "unknown") for r in ok_rows)
    tier_mix = [
        {
            "tier": tier,
            "count": tier_counts.get(tier, 0),
            "pct": round((tier_counts.get(tier, 0) / len(ok_rows)) * 100.0, 1) if ok_rows else 0.0,
        }
        for tier in ("budget", "mid", "flagship")
    ]
    for tier, count in sorted(tier_counts.items()):
        if tier not in ("budget", "mid", "flagship"):
            tier_mix.append({
                "tier": tier,
                "count": count,
                "pct": round((count / len(ok_rows)) * 100.0, 1) if ok_rows else 0.0,
            })

    rule_counts = Counter(str(r.get("reason") or "unknown") for r in ok_rows)
    rule_breakdown = [
        {"rule_id": rule_id, "count": count}
        for rule_id, count in rule_counts.most_common()
    ]

    model_counts = Counter(str(r.get("response_model") or r.get("model") or "unknown") for r in ok_rows)
    model_breakdown = [
        {"model": model, "count": count}
        for model, count in model_counts.most_common()
    ]

    input_tokens = sum(int(r.get("input_tokens") or 0) for r in ok_rows)
    output_tokens = sum(int(r.get("output_tokens") or 0) for r in ok_rows)

    recent_sorted = sorted(
        live,
        key=lambda r: str(r.get("time") or ""),
        reverse=True,
    )[:25]
    recent_requests = [
        {
            "id": r.get("id"),
            "request_id": r.get("request_id"),
            "attempt_number": r.get("attempt_number"),
            "provider": r.get("provider"),
            "total_latency_ms": r.get("total_latency_ms"),
            "time": r.get("time"),
            "tier": r.get("tier"),
            "model": r.get("response_model") or r.get("model"),
            "rule_id": r.get("reason"),
            "input_tokens": r.get("input_tokens"),
            "output_tokens": r.get("output_tokens"),
            "cost_usd": round(float(r.get("cost_usd") or 0.0), 8) if r.get("cost_usd") is not None else None,
            "saved_by_routing_usd": round(float(r.get("saved_by_routing_usd") or 0.0), 8) if r.get("saved_by_routing_usd") is not None else None,
            "saved_by_cache_usd": round(float(r.get("saved_by_cache_usd") or 0.0), 8) if r.get("saved_by_cache_usd") is not None else None,
            "latency_ms": r.get("latency_ms"),
            "cache_hit": bool(r.get("cache_hit")),
            "status": r.get("status"),
            "error": r.get("error"),
        }
        for r in recent_sorted
    ]

    cache_hit_rate_pct = round((len(cache_hits) / len(ok_rows)) * 100.0, 1) if ok_rows else 0.0

    return {
        "source": "live",
        "total_requests": len(live),
        "provider_attempts": attempts,
        "unknown_cost_requests": sum(r.get("cost_usd") is None for r in ok_rows),
        "ok_requests": len(ok_rows),
        "error_requests": len(err_rows),
        "cache_hits": len(cache_hits),
        "cache_hit_rate_pct": cache_hit_rate_pct,
        "total_cost_usd": total_cost,
        "saved_by_routing_usd": saved_routing,
        "saved_by_cache_usd": saved_cache,
        "total_saved_usd": total_saved,
        "counterfactual_flagship_usd": counterfactual_flagship,
        "savings_pct": savings_pct,
        "today_live_spend_usd": round(today_spend, 8),
        "daily_cap_usd": round(float(daily_cap_usd), 8),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "latency_ms": {
            "avg": avg_latency_ms,
            "p50": _percentile(latencies, 50),
            "p95": _percentile(latencies, 95),
        },
        "tier_mix": tier_mix,
        "rule_breakdown": rule_breakdown,
        "model_breakdown": model_breakdown,
        "daily": daily_series,
        "recent_requests": recent_requests,
    }


def summarize_eval_runs(
    runs: list[dict[str, Any]],
    results: list[dict[str, Any]],
    task_meta: dict[str, dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Group eval_results by run_id and attach split/level metadata when available."""
    meta = task_meta or {}
    grouped: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in results:
        grouped[int(row["run_id"])].append(row)

    out_runs: list[dict[str, Any]] = []
    for run in sorted(runs, key=lambda r: int(r["id"]), reverse=True):
        run_id = int(run["id"])
        items = grouped.get(run_id, [])
        passed = sum(1 for r in items if r.get("passed"))
        total = len(items)
        model_cost = round(sum(float(r.get("cost_usd") or 0.0) for r in items), 8)
        judge_cost = round(sum(float(r.get("judge_cost_usd") or 0.0) for r in items), 8)
        lats = sorted(float(r["latency_ms"]) for r in items if r.get("latency_ms") is not None)

        splits = Counter()
        by_level: dict[str, list[bool]] = defaultdict(list)
        models = Counter()
        for r in items:
            tid = str(r.get("task_id") or "")
            tinfo = meta.get(tid, {})
            if tinfo.get("set"):
                splits[tinfo["set"]] += 1
            lvl = tinfo.get("level") or "unknown"
            by_level[lvl].append(bool(r.get("passed")))
            models[str(r.get("model") or "unknown")] += 1

        split_label = "mixed"
        if len(splits) == 1:
            split_label = next(iter(splits.keys()))
        elif len(splits) == 0:
            split_label = "unknown"

        level_order = {"easy": 0, "medium": 1, "hard": 2}
        level_breakdown = {
            lvl: {
                "passed": sum(1 for x in vals if x),
                "total": len(vals),
                "pass_rate_pct": round((sum(1 for x in vals if x) / len(vals)) * 100.0, 1) if vals else 0.0,
            }
            for lvl, vals in sorted(by_level.items(), key=lambda kv: (level_order.get(kv[0], 99), kv[0]))
        }

        tasks = sorted(
            [
                {
                    "task_id": str(r.get("task_id") or ""),
                    "level": (meta.get(str(r.get("task_id") or ""), {}).get("level") or "unknown"),
                    "model": str(r.get("model") or "unknown"),
                    "passed": bool(r.get("passed")),
                    "cost_usd": round(float(r.get("cost_usd") or 0.0), 8),
                    "judge_cost_usd": round(float(r.get("judge_cost_usd") or 0.0), 8),
                    "latency_ms": r.get("latency_ms"),
                }
                for r in items
            ],
            key=lambda x: (level_order.get(x["level"], 99), x["task_id"]),
        )

        out_runs.append({
            "id": run_id,
            "status": run.get("status"),
            "expected_tasks": run.get("expected_tasks"),
            "time": run.get("time"),
            "config_version": run.get("config_version"),
            "strategy": run.get("strategy"),
            "split": split_label,
            "total": total,
            "passed": passed,
            "pass_rate_pct": round((passed / total) * 100.0, 1) if total else 0.0,
            "model_cost_usd": model_cost,
            "judge_cost_usd": judge_cost,
            "total_cost_usd": round(model_cost + judge_cost, 8),
            "avg_latency_ms": int(round(sum(lats) / len(lats))) if lats else 0,
            "p95_latency_ms": _percentile(lats, 95),
            "level_breakdown": level_breakdown,
            "models": [{"model": m, "count": c} for m, c in models.most_common()],
            "tasks": tasks,
        })

    return {"runs": out_runs}
