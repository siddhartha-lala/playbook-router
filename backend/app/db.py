import os
from datetime import datetime, timezone
from functools import lru_cache

from supabase import Client, create_client


@lru_cache
def client() -> Client:
    return create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SECRET_KEY"])


class Database:
    def log_request(self, row: dict) -> None:
        client().table("requests").insert(row).execute()

    def ping(self) -> None:
        client().table("requests").select("id").limit(1).execute()

    def today_live_spend_usd(self, now: datetime | None = None) -> float:
        ref = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        start_of_day = ref.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        resp = (
            client()
            .table("requests")
            .select("cost_usd")
            .eq("source", "live")
            .gte("time", start_of_day)
            .execute()
        )
        return round(sum(float(r["cost_usd"]) for r in (resp.data or []) if r.get("cost_usd") is not None), 8)

    def create_eval_run(self, config_version: str, strategy: str) -> int:
        resp = (
            client()
            .table("eval_runs")
            .insert({"config_version": config_version, "strategy": strategy})
            .execute()
        )
        return int(resp.data[0]["id"])

    def log_eval_result(self, row: dict) -> None:
        client().table("eval_results").insert(row).execute()

    def get_cache(self, key: str, now: datetime | None = None) -> dict | None:
        ref = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
        resp = (
            client()
            .table("cache")
            .select("key,response,model,input_tokens,output_tokens,expires_at")
            .eq("key", key)
            .gt("expires_at", ref)
            .limit(1)
            .execute()
        )
        return resp.data[0] if resp.data else None

    def set_cache(self, entry: dict) -> None:
        client().table("cache").upsert(entry).execute()

    def fetch_live_requests(self, limit: int = 2000) -> list[dict]:
        resp = (
            client()
            .table("requests")
            .select(
                "id,time,source,tier,model,response_model,reason,"
                "input_tokens,output_tokens,cost_usd,saved_by_routing_usd,"
                "saved_by_cache_usd,latency_ms,cache_hit,status,error"
            )
            .eq("source", "live")
            .order("time", desc=True)
            .limit(limit)
            .execute()
        )
        return resp.data or []

    def fetch_eval_runs(self, limit: int = 50) -> list[dict]:
        resp = (
            client()
            .table("eval_runs")
            .select("id,time,config_version,strategy")
            .order("id", desc=True)
            .limit(limit)
            .execute()
        )
        return resp.data or []

    def fetch_eval_results(self, run_ids: list[int]) -> list[dict]:
        if not run_ids:
            return []
        resp = (
            client()
            .table("eval_results")
            .select("run_id,task_id,model,passed,score,cost_usd,judge_cost_usd,latency_ms")
            .in_("run_id", run_ids)
            .execute()
        )
        return resp.data or []
