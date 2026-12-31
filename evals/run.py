"""Offline eval runner for Playbook Router.

Calls backend/app/service.py directly in-process with source="eval" and
bypass_cache=True so evals never hit the live UTC daily cap or pollute live stats.

Usage:
  python evals/run.py --set tune --dry-run
  python evals/run.py --set tune --delay 4
  python evals/run.py --set heldout --delay 4
"""
from __future__ import annotations

import argparse
import json
import math
import os
import pathlib
import sys
import time
from contextlib import ExitStack
from datetime import datetime, timezone
from decimal import Decimal

ROOT = pathlib.Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import router, service  # noqa: E402
from app.db import Database  # noqa: E402
from app.gateway import Gateway  # noqa: E402
from evals import graders  # noqa: E402

STRATEGIES: dict[str, str | None] = {
    "always-budget": "budget",
    "always-flagship": "flagship",
    "router": None,
}
DEFAULT_EVAL_CAP_USD = 5.0
TASKS_PATH = ROOT / "evals" / "tasks.jsonl"
RESULTS_DIR = ROOT / "evals" / "results"


def load_dotenv_if_present() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


def load_tasks(split: str) -> list[dict]:
    tasks = [json.loads(line) for line in TASKS_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    if split == "all":
        return tasks
    return [t for t in tasks if t["set"] == split]


def run_eval(
    *,
    split: str,
    strategy_names: list[str],
    eval_cap_usd: float,
    delay_sec: float,
    max_tokens: int,
    limit: int | None,
    dry_run: bool,
    save_db: bool,
    gateway=None,
    db=None,
) -> list[dict]:
    tasks = load_tasks(split)
    if limit is not None:
        tasks = tasks[:limit]

    if not tasks:
        raise ValueError(f"No tasks selected for split {split!r}")
    if not math.isfinite(eval_cap_usd) or eval_cap_usd < 0:
        raise ValueError("Eval cap must be finite and nonnegative")
    cap = Decimal(str(eval_cap_usd))

    cfg_version = str(router.load_routing_config().get("version", "2.0.0"))
    if dry_run:
        print(f"DRY RUN | set={split} | tasks={len(tasks)} | strategies={strategy_names} | config={cfg_version}")
        for name in strategy_names:
            counts: dict[str, int] = {}
            for t in tasks:
                r = router.choose([{"role": "user", "content": t["prompt"]}], force_tier=STRATEGIES[name])
                counts[r.tier] = counts.get(r.tier, 0) + 1
            print(f"  {name:16s} tiers={counts}")
        return []

    gw = gateway or Gateway()
    judge_gw = graders.build_judge_gateway(gw)
    external_judge = graders.has_external_judge()
    database = db or (Database() if save_db else _NullDB())
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_path = RESULTS_DIR / f"{ts}_{split}.jsonl"
    print(f"Judge model: {graders.judge_model_id()} ({'external' if external_judge else 'same-provider'})")

    total_spent = Decimal(0)
    summaries: list[dict] = []

    with out_path.open("w", encoding="utf-8") as fh, ExitStack() as pending:
        for strategy in strategy_names:
            if total_spent >= cap:
                print("STOPPING: eval budget cap reached")
                break
            force_tier = STRATEGIES[strategy]
            run_id = database.create_eval_run(cfg_version, strategy, len(tasks)) if save_db else None
            passed_count = 0
            strat_cost = 0.0
            strat_judge_cost = 0.0
            completed = 0

            print(f"\n=== Strategy: {strategy} (set={split}, tasks={len(tasks)}, cap=${eval_cap_usd:.2f}) ===")
            if run_id is not None:
                # Any exception before the final result marks this strategy failed.
                pending.callback(database.finish_eval_run, run_id, "failed")
            for idx, task in enumerate(tasks, start=1):
                if total_spent >= cap:
                    print(f"STOPPING: eval budget cap reached (${total_spent:.4f} >= ${eval_cap_usd:.4f})")
                    break

                messages = [{"role": "user", "content": task["prompt"]}]
                planned_route = router.choose(messages, force_tier=force_tier)
                call_start = time.perf_counter()
                try:
                    route, _, answer, row = service.run(
                        messages,
                        {"max_tokens": max_tokens},
                        gw,
                        database,
                        source="eval",
                        force_tier=force_tier,
                        bypass_cache=True,
                    )
                except Exception as exc:
                    elapsed_ms = round((time.perf_counter() - call_start) * 1000)
                    err_name = type(exc).__name__
                    print(f"  [{idx:02d}/{len(tasks)}] {task['id']} ({task['level']:6s}) {planned_route.tier:8s} FAIL  CALL FAILED: {err_name}  {elapsed_ms}ms")
                    completed += 1
                    record = {
                        "run_id": run_id,
                        "strategy": strategy,
                        "task_id": task["id"],
                        "level": task["level"],
                        "tier": planned_route.tier,
                        "rule_id": planned_route.rule_id,
                        "model": planned_route.model,
                        "passed": False,
                        "score": 0.0,
                        "cost_usd": 0.0,
                        "judge_cost_usd": 0.0,
                        "latency_ms": elapsed_ms,
                        "method": "call_error",
                        "reason": err_name,
                        "answer": "",
                    }
                    fh.write(json.dumps(record, ensure_ascii=False) + "\n")
                    fh.flush()
                    if save_db and run_id is not None:
                        database.log_eval_result({
                            "run_id": run_id,
                            "task_id": task["id"],
                            "model": record["model"],
                            "passed": False,
                            "score": 0.0,
                            "cost_usd": 0.0,
                            "judge_cost_usd": 0.0,
                            "latency_ms": elapsed_ms,
                        })
                    if delay_sec > 0 and idx < len(tasks):
                        time.sleep(delay_sec)
                    continue

                if row["cost_usd"] is None:
                    raise ValueError("Model usage missing, cannot enforce evaluation budget")
                cost_usd = float(row["cost_usd"])
                strat_cost += cost_usd
                total_spent += Decimal(str(cost_usd))
                if task["check"]["type"] == "rubric":
                    if total_spent >= cap:
                        print(f"STOPPING: eval budget cap reached before judge for {task['id']} (ungraded)")
                        break
                    if delay_sec > 0 and not external_judge:
                        time.sleep(delay_sec)

                # Abort on grading errors before recording a verdict for this task.
                grade = graders.grade_task(task, answer, judge_gw)
                judge_cost_usd = float(grade.judge_cost_usd)
                strat_judge_cost += judge_cost_usd
                total_spent += Decimal(str(judge_cost_usd))
                completed += 1
                if grade.passed:
                    passed_count += 1

                record = {
                    "run_id": run_id,
                    "strategy": strategy,
                    "task_id": task["id"],
                    "level": task["level"],
                    "tier": route.tier,
                    "rule_id": route.rule_id,
                    "model": row.get("response_model") or route.model,
                    "passed": grade.passed,
                    "score": grade.score,
                    "cost_usd": cost_usd,
                    "judge_cost_usd": judge_cost_usd,
                    "latency_ms": row.get("latency_ms"),
                    "method": grade.method,
                    "reason": grade.reason,
                    "answer": answer,
                }
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
                fh.flush()

                if save_db and run_id is not None:
                    database.log_eval_result({
                        "run_id": run_id,
                        "task_id": task["id"],
                        "model": record["model"],
                        "passed": grade.passed,
                        "score": grade.score,
                        "cost_usd": cost_usd,
                        "judge_cost_usd": judge_cost_usd,
                        "latency_ms": record["latency_ms"],
                    })

                mark = "PASS" if grade.passed else "FAIL"
                print(
                    f"  [{idx:02d}/{len(tasks)}] {task['id']} ({task['level']:6s}) "
                    f"{route.tier:8s} {mark}  cost=${cost_usd:.5f} judge=${judge_cost_usd:.5f}  {row.get('latency_ms')}ms"
                )
                if delay_sec > 0 and idx < len(tasks):
                    time.sleep(delay_sec)

            if run_id is not None:
                status = "completed" if completed == len(tasks) else "failed"
                database.finish_eval_run(run_id, status)
                pending.pop_all()

            pass_rate = (passed_count / completed * 100.0) if completed else 0.0
            summaries.append({
                "strategy": strategy,
                "completed": completed,
                "passed": passed_count,
                "pass_rate_pct": round(pass_rate, 1),
                "model_cost_usd": round(strat_cost, 8),
                "judge_cost_usd": round(strat_judge_cost, 8),
            })

    print("\n--- Summary ---")
    print(f"Saved detailed outputs to: {out_path}")
    print(f"{'Strategy':16s} {'Passed':>10s} {'Rate':>7s} {'Model $':>10s} {'Judge $':>10s}")
    for s in summaries:
        print(
            f"{s['strategy']:16s} {s['passed']:>4d}/{s['completed']:<5d} "
            f"{s['pass_rate_pct']:>6.1f}% ${s['model_cost_usd']:>9.5f} ${s['judge_cost_usd']:>9.5f}"
        )
    print(f"Total estimated spend (model + judge): ${total_spent:.5f} (cap ${eval_cap_usd:.2f})")
    return summaries


class _NullDB:
    def log_request(self, _row):
        pass

    def log_eval_result(self, _row):
        pass


def main() -> None:
    load_dotenv_if_present()
    parser = argparse.ArgumentParser(description="Run Playbook Router offline evals")
    parser.add_argument("--set", dest="split", choices=["tune", "heldout", "all"], default="tune")
    parser.add_argument("--strategies", nargs="+", choices=list(STRATEGIES.keys()), default=list(STRATEGIES.keys()))
    parser.add_argument("--cap", type=float, default=float(os.environ.get("EVAL_CAP_USD", DEFAULT_EVAL_CAP_USD)))
    parser.add_argument("--delay", type=float, default=4.0, help="Seconds between calls to respect free-tier RPM")
    parser.add_argument("--max-tokens", type=int, default=1536)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--no-db", action="store_true", help="Write local JSONL only, skip Supabase inserts")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    run_eval(
        split=args.split,
        strategy_names=args.strategies,
        eval_cap_usd=args.cap,
        delay_sec=args.delay,
        max_tokens=args.max_tokens,
        limit=args.limit,
        dry_run=args.dry_run,
        save_db=not args.no_db,
    )


if __name__ == "__main__":
    main()
