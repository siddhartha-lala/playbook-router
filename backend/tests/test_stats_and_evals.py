from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app import stats
from app.main import app, get_db

AUTH = {"Authorization": "Bearer test-key"}


class StatsFakeDB:
    def __init__(self, reqs=None, runs=None, results=None):
        self.reqs = reqs or []
        self.runs = runs or []
        self.results = results or []

    def fetch_live_requests(self):
        return self.reqs

    def fetch_eval_runs(self):
        return self.runs

    def fetch_eval_results(self, run_ids):
        return [r for r in self.results if int(r["run_id"]) in run_ids]

    def ping(self):
        pass


@pytest.fixture
def client_and_db(monkeypatch):
    monkeypatch.setenv("GATEWAY_KEY", "test-key")
    monkeypatch.setenv("DAILY_CAP_USD", "1.0")
    db = StatsFakeDB()
    app.dependency_overrides = {get_db: lambda: db}
    yield TestClient(app), db
    app.dependency_overrides = {}


def test_stats_and_evals_require_key(client_and_db):
    client, _ = client_and_db
    for path in ("/v1/stats", "/v1/evals"):
        assert client.get(path).status_code == 401
        assert client.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_summarize_live_requests_excludes_eval_and_splits_savings():
    now = datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc)
    rows = [
        # Live budget call today
        {
            "id": 1, "time": "2026-12-30T10:00:00+00:00", "source": "live",
            "tier": "budget", "model": "gemini-3.1-flash-lite", "response_model": "gemini-3.1-flash-lite",
            "reason": "rule_3_budget_short", "input_tokens": 100, "output_tokens": 50,
            "cost_usd": 0.0001, "saved_by_routing_usd": 0.00035, "saved_by_cache_usd": 0.0,
            "latency_ms": 500, "cache_hit": False, "status": "ok", "error": None,
        },
        # Live cache hit today
        {
            "id": 2, "time": "2026-12-30T11:00:00+00:00", "source": "live",
            "tier": "budget", "model": "gemini-3.1-flash-lite", "response_model": "gemini-3.1-flash-lite",
            "reason": "rule_3_budget_short", "input_tokens": 100, "output_tokens": 50,
            "cost_usd": 0.0, "saved_by_routing_usd": 0.0, "saved_by_cache_usd": 0.00045,
            "latency_ms": 40, "cache_hit": True, "status": "ok", "error": None,
        },
        # Eval row that MUST be ignored even if passed in
        {
            "id": 3, "time": "2026-12-30T11:30:00+00:00", "source": "eval",
            "tier": "flagship", "model": "nvidia/nemotron-3-ultra-550b-a55b",
            "response_model": "nvidia/nemotron-3-ultra-550b-a55b",
            "reason": "rule_0_forced", "input_tokens": 500, "output_tokens": 500,
            "cost_usd": 0.99, "saved_by_routing_usd": 0.0, "saved_by_cache_usd": 0.0,
            "latency_ms": 5000, "cache_hit": False, "status": "ok", "error": None,
        },
        # Live error yesterday
        {
            "id": 4, "time": "2026-12-29T23:00:00+00:00", "source": "live",
            "tier": "mid", "model": "qwen/qwen4-35b-a3b", "response_model": None,
            "reason": "rule_4_default_mid", "input_tokens": None, "output_tokens": None,
            "cost_usd": None, "saved_by_routing_usd": None, "saved_by_cache_usd": None,
            "latency_ms": 2000, "cache_hit": False, "status": "error", "error": "TimeoutError",
        },
    ]
    out = stats.summarize_live_requests(rows, daily_cap_usd=1.0, now=now)
    assert out["total_requests"] == 3
    assert out["ok_requests"] == 2
    assert out["error_requests"] == 1
    assert out["cache_hits"] == 1
    assert out["cache_hit_rate_pct"] == 50.0
    assert out["total_cost_usd"] == pytest.approx(0.0001)
    assert out["saved_by_routing_usd"] == pytest.approx(0.00035)
    assert out["saved_by_cache_usd"] == pytest.approx(0.00045)
    assert out["total_saved_usd"] == pytest.approx(0.0008)
    assert out["today_live_spend_usd"] == pytest.approx(0.0001)
    assert out["savings_pct"] == pytest.approx(88.9)
    assert out["latency_ms"] == {"avg": 270, "p50": 270, "p95": 477}
    assert len(out["daily"]) == 2


def test_stats_endpoint_returns_model_catalog_and_version(client_and_db):
    client, db = client_and_db
    db.reqs = [
        {
            "id": 1, "time": "2026-12-30T10:00:00+00:00", "source": "live",
            "tier": "mid", "model": "qwen/qwen4-35b-a3b", "response_model": "qwen/qwen4-35b-a3b",
            "reason": "rule_4_default_mid", "input_tokens": 20, "output_tokens": 10,
            "cost_usd": 0.00003, "saved_by_routing_usd": 0.00006, "saved_by_cache_usd": 0.0,
            "latency_ms": 800, "cache_hit": False, "status": "ok", "error": None,
        },
    ]
    res = client.get("/v1/stats", headers=AUTH)
    assert res.status_code == 200
    body = res.json()
    assert body["config_version"] == "2.3.1"
    assert "budget" in body["models"]
    assert body["total_requests"] == 1
    assert body["saved_by_routing_usd"] == pytest.approx(0.00006)
    assert body["saved_by_cache_usd"] == 0.0


def test_eval_status_and_legacy_metadata():
    runs = [{"id": 2, "status": "failed", "expected_tasks": 30}, {"id": 1}]
    current, legacy = stats.summarize_eval_runs(runs, [])["runs"]
    assert (current["status"], current["expected_tasks"]) == ("failed", 30)
    assert legacy["status"] is None and legacy["expected_tasks"] is None


def test_evals_endpoint_groups_runs_and_levels(client_and_db):
    client, db = client_and_db
    db.runs = [
        {"id": 10, "time": "2026-12-30T09:15:00+00:00", "config_version": "2.1.0", "strategy": "router"},
    ]
    db.results = [
        {"run_id": 10, "task_id": "t02", "model": "gemini-3.1-flash-lite", "passed": True, "score": 1.0, "cost_usd": 0.00001, "judge_cost_usd": 0.0, "latency_ms": 600},
        {"run_id": 10, "task_id": "t57", "model": "qwen/qwen4-35b-a3b", "passed": False, "score": 0.0, "cost_usd": 0.0031, "judge_cost_usd": 0.001, "latency_ms": 2000},
    ]
    res = client.get("/v1/evals", headers=AUTH)
    assert res.status_code == 200
    runs = res.json()["runs"]
    assert len(runs) == 1
    r = runs[0]
    assert r["strategy"] == "router"
    assert r["split"] == "tune"
    assert (r["passed"], r["total"], r["pass_rate_pct"]) == (1, 2, 50.0)
    assert r["model_cost_usd"] == pytest.approx(0.00311)
    assert r["judge_cost_usd"] == pytest.approx(0.001)
    assert r["level_breakdown"]["easy"]["passed"] == 1
    assert r["level_breakdown"]["hard"]["passed"] == 0
    assert list(r["level_breakdown"].keys()) == ["easy", "hard"]
    assert [t["task_id"] for t in r["tasks"]] == ["t02", "t57"]
