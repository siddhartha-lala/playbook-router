import os
from datetime import datetime, timezone
from functools import lru_cache

from supabase import Client, create_client

PAGE_SIZE = 1000


@lru_cache
def client() -> Client:
    return create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SECRET_KEY"])


def _paginate(query_fn, *, page_size: int = PAGE_SIZE, max_rows: int | None = None) -> list[dict]:
    """Fetch all rows across PostgREST pages so the 1,000-row default limit cannot truncate results."""
    rows: list[dict] = []
    offset = 0
    while True:
        batch_size = page_size
        if max_rows is not None:
            remaining = max_rows - len(rows)
            if remaining <= 0:
                break
            batch_size = min(page_size, remaining)
        resp = query_fn(offset, offset + batch_size - 1).execute()
        data = resp.data or []
        rows.extend(data)
        if len(data) < batch_size:
            break
        offset += len(data)
    return rows


class Database:
    def log_request(self, row: dict) -> None:
        client().table("requests").insert(row).execute()

    def ping(self) -> None:
        client().table("requests").select("id").limit(1).execute()

    def today_live_spend_usd(self, now: datetime | None = None) -> float:
        ref = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        start_of_day = ref.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        resp = client().rpc("today_live_spend_usd", {"p_start_utc": start_of_day}).execute()
        val = resp.data
        if isinstance(val, list):
            val = val[0] if val else 0.0
        return round(float(val or 0.0), 8)

    def reserve_live_budget(self, request_id: str, attempt: int, amount: float, cap: float) -> bool:
        result = client().rpc("reserve_live_budget", {
            "p_request_id": request_id, "p_attempt": attempt, "p_amount": amount, "p_cap": cap,
        }).execute().data
        if type(result) is not bool:
            raise RuntimeError("Invalid reservation response")
        return result

    def finalize_live_budget(self, row: dict) -> None:
        if client().rpc("finalize_live_budget", {"p_row": row}).execute().data is not True:
            raise RuntimeError("Budget finalization failed")

    def release_live_budget(self, request_id: str, attempt: int) -> None:
        result = client().rpc("release_live_budget", {
            "p_request_id": request_id, "p_attempt": attempt,
        }).execute().data
        if result is not True:
            raise RuntimeError("Budget release failed")

    def create_eval_run(self, config_version: str, strategy: str, expected_tasks: int) -> int:
        resp = (
            client()
            .table("eval_runs")
            .insert({"config_version": config_version, "strategy": strategy,
                     "expected_tasks": expected_tasks, "status": "running"})
            .execute()
        )
        return int(resp.data[0]["id"])

    def finish_eval_run(self, run_id: int, status: str) -> None:
        client().table("eval_runs").update({"status": status}).eq("id", run_id).execute()

    def log_eval_result(self, row: dict) -> None:
        client().table("eval_results").insert(row).execute()

    def get_cache(self, key: str, now: datetime | None = None) -> dict | None:
        ref = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
        resp = (
            client()
            .table("cache")
            .select("key,response,model,input_tokens,output_tokens,expires_at,tier,finish_reason,config_version,created_at")
            .eq("key", key)
            .gt("expires_at", ref)
            .limit(1)
            .execute()
        )
        return resp.data[0] if resp.data else None

    def set_cache(self, entry: dict) -> None:
        client().table("cache").upsert(entry).execute()

    def fetch_live_requests(self, limit: int | None = None) -> list[dict]:
        columns = (
            "request_id,attempt_number,is_final,provider,total_latency_ms,"
            "id,time,source,tier,model,response_model,reason,"
            "input_tokens,output_tokens,cost_usd,saved_by_routing_usd,"
            "saved_by_cache_usd,latency_ms,cache_hit,status,error"
        )
        return _paginate(
            lambda start, end: (
                client()
                .table("requests")
                .select(columns)
                .eq("source", "live")
                .order("time", desc=True)
                .order("id", desc=True)
                .range(start, end)
            ),
            max_rows=limit,
        )

    def fetch_eval_runs(self, limit: int | None = None) -> list[dict]:
        return _paginate(
            lambda start, end: (
                client()
                .table("eval_runs")
                .select("id,time,config_version,strategy,status,expected_tasks")
                .order("id", desc=True)
                .range(start, end)
            ),
            max_rows=limit,
        )

    def fetch_eval_results(self, run_ids: list[int]) -> list[dict]:
        if not run_ids:
            return []
        columns = "run_id,task_id,model,passed,score,cost_usd,judge_cost_usd,latency_ms"
        return _paginate(
            lambda start, end: (
                client()
                .table("eval_results")
                .select(columns)
                .in_("run_id", run_ids)
                .order("run_id", desc=True)
                .order("task_id", desc=False)
                .range(start, end)
            ),
        )
