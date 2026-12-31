from types import SimpleNamespace

import httpx
import pytest
from openai import APIStatusError, InternalServerError, RateLimitError
from openai.types.chat import ChatCompletion

from fake_budget import FakeBudget
from app import costs, router, service


def _msg(text: str) -> list[dict]:
    return [{"role": "user", "content": text}]


def _completion(model: str = "gemini-3-flash-preview", prompt_tokens: int = 100, completion_tokens: int = 50, total_tokens: int | None = None):
    total = total_tokens if total_tokens is not None else prompt_tokens + completion_tokens
    return ChatCompletion.model_validate({
        "id": "x", "object": "chat.completion", "created": 0, "model": model,
        "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "ok"}}],
        "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens, "total_tokens": total},
    })


def _http_response(status: int, headers: dict | None = None) -> httpx.Response:
    req = httpx.Request("POST", "https://example.test/v1/chat/completions")
    return httpx.Response(status, headers=headers or {}, request=req)


class MemDB(FakeBudget):
    def __init__(self, spend: float = 0.0):
        self.rows = []
        self.spend = spend

    def log_request(self, row):
        self.rows.append(row)

    def today_live_spend_usd(self):
        return self.spend


# --- Routing rules ---

def test_rule_0_forced():
    r = router.choose(_msg("Fix the grammar: She don't like apples."), force_tier="flagship")
    assert r.tier == "flagship"
    assert r.rule_id == "rule_0_forced"


def test_rule_1_long_input():
    r = router.choose(_msg("a" * 2600))
    assert r.tier == "flagship"
    assert r.rule_id == "rule_1_long_input"


def test_rule_2_code_debug_edge_case():
    r = router.choose(_msg("Fix this Python bug where list keeps mutating across calls"))
    assert r.tier == "flagship"
    assert r.rule_id == "rule_2_code_debug"


def test_rule_2_code_fence_and_error():
    r = router.choose(_msg("Why does this throw an exception?\n```python\nprint(1/0)\n```"))
    assert r.tier == "flagship"
    assert r.rule_id == "rule_2_code_debug"


def test_rule_2_multi_step():
    r = router.choose(_msg("Compare exact match caching with semantic caching and recommend one with trade-offs."))
    assert r.tier == "flagship"
    assert r.rule_id == "rule_2_multi_step"


def test_rule_3_fix_grammar_goes_budget():
    r = router.choose(_msg("Fix the grammar. Reply with only the corrected sentence: She don't likes apples."))
    assert r.tier == "budget"
    assert r.rule_id == "rule_3_budget_short"


def test_rule_3_code_signal_blocks_budget():
    # Short input with a budget word ("extract") BUT containing a code signal should NOT go to budget.
    r = router.choose(_msg("Extract the keys from this `python` dict."))
    assert r.tier != "budget"


def test_rule_4_default_mid():
    r = router.choose(_msg("Write a short overview of how HTTP caching headers work."))
    assert r.tier == "mid"
    assert r.rule_id == "rule_4_default_mid"


def test_routing_is_deterministic():
    prompt = _msg("Summarise this short paragraph about the library closing.")
    assert router.choose(prompt) == router.choose(prompt)


# --- Cost & thinking-token maths ---

def test_billable_output_tokens_includes_thinking():
    usage = SimpleNamespace(prompt_tokens=4, completion_tokens=9, total_tokens=25)
    assert costs.billable_output_tokens(usage) == 21


def test_billable_output_tokens_normal():
    usage = SimpleNamespace(prompt_tokens=10, completion_tokens=20, total_tokens=30)
    assert costs.billable_output_tokens(usage) == 20


def test_savings_live_call_and_cache_hit():
    live = costs.calculate_savings("gemini-3.1-flash-lite", 1_000_000, 1_000_000, cache_hit=False)
    # budget: 0.25 + 1.50 = 1.75; flagship: 1.50 + 6.00 = 7.50; saved = 5.75
    assert live["cost_usd"] == pytest.approx(1.75)
    assert live["saved_by_routing_usd"] == pytest.approx(5.75)
    assert live["saved_by_cache_usd"] == 0.0

    cached = costs.calculate_savings("gemini-3.1-flash-lite", 1_000_000, 1_000_000, cache_hit=True)
    assert cached["cost_usd"] == 0.0
    assert cached["saved_by_routing_usd"] == 0.0
    assert cached["saved_by_cache_usd"] == pytest.approx(7.5)


def test_unknown_model_price_raises():
    with pytest.raises(costs.UnknownModelPrice):
        costs.estimate_cost_usd("mystery-model-99", 100, 100)


def test_unknown_response_model_falls_back_to_requested_price_with_warning(caplog):
    with caplog.at_level("WARNING", logger="app.costs"):
        out = costs.calculate_savings(
            "gemini-3.1-flash-lite-001",
            1_000_000,
            1_000_000,
            fallback_model="gemini-3.1-flash-lite",
        )
    assert out["cost_usd"] == pytest.approx(1.75)
    assert out["saved_by_routing_usd"] == pytest.approx(5.75)
    assert any("gemini-3.1-flash-lite-001" in rec.message for rec in caplog.records)


# --- Retries, fallback, and spend cap ---

def test_reservation_overrun_warns_and_finalizes(caplog):
    db = MemDB()
    gateway = SimpleNamespace(complete=lambda model, messages, **kw: _completion(model, prompt_tokens=5000))
    _, _, answer, row = service.run(_msg("private prompt"), {"max_tokens": 5}, gateway, db, source="live")
    assert answer == "ok" and db.rows == [row] and not db.holds
    warning, = [r for r in caplog.records if r.levelname == "WARNING"]
    assert warning.request_id == row["request_id"]
    assert warning.attempt_number == 1 and warning.model == row["model"]
    assert 0 < warning.reserved < warning.actual == row["cost_usd"]
    assert "private prompt" not in caplog.text


def test_429_retries_same_tier_with_retry_after():
    db = MemDB()
    sleeps = []
    calls = []

    class RLGateway:
        def complete(self, model, messages, **settings):
            calls.append(model)
            if len(calls) == 1:
                raise RateLimitError("rate limited", response=_http_response(429, {"Retry-After": "3"}), body=None)
            return _completion(model=model)

    route, _, _, row = service.run(
        _msg("Fix the grammar: He go home."),
        {},
        RLGateway(),
        db,
        source="live",
        retry_sleep=sleeps.append,
    )
    assert route.tier == "budget"
    assert sleeps == [3.0]
    assert not db.holds
    assert len(calls) == 2
    assert len(db.rows) == 2
    assert db.rows[0]["status"] == "error"
    assert db.rows[1]["status"] == "ok"


def test_5xx_retries_once_then_falls_back_up():
    db = MemDB()
    calls = []

    class FallbackGateway:
        def complete(self, model, messages, **settings):
            calls.append(model)
            if model == "gemini-3.1-flash-lite":
                raise InternalServerError("boom", response=_http_response(503), body=None)
            return _completion(model=model)

    route, _, _, _ = service.run(
        _msg("Fix the grammar: He go home."),
        {},
        FallbackGateway(),
        db,
        source="live",
        retry_sleep=lambda _: None,
    )
    assert calls == ["gemini-3.1-flash-lite", "gemini-3.1-flash-lite", "qwen/qwen4-35b-a3b"]
    assert route.tier == "mid"
    assert [r["status"] for r in db.rows] == ["error", "error", "ok"]


def test_non_429_4xx_does_not_retry():
    db = MemDB()
    calls = []

    class BadReqGateway:
        def complete(self, model, messages, **settings):
            calls.append(model)
            raise APIStatusError("bad request", response=_http_response(400), body=None)

    with pytest.raises(service.ModelCallFailed):
        service.run(_msg("Fix the grammar: He go home."), {}, BadReqGateway(), db, source="live")
    assert len(calls) == 1
    assert len(db.rows) == 1


def test_eval_source_skips_live_daily_cap():
    db = MemDB(spend=999.0)

    class OkGateway:
        def complete(self, model, messages, **settings):
            return _completion(model=model)

    _, _, _, row = service.run(_msg("Hello"), {}, OkGateway(), db, source="eval")
    assert row["source"] == "eval"
    assert row["status"] == "ok"


def test_eval_source_disables_tier_fallback_on_5xx():
    db = MemDB()
    calls = []

    class Always503Gateway:
        def complete(self, model, messages, **settings):
            calls.append(model)
            raise InternalServerError("boom", response=_http_response(503), body=None)

    with pytest.raises(service.ModelCallFailed):
        service.run(
            _msg("Fix the grammar: He go home."),
            {},
            Always503Gateway(),
            db,
            source="eval",
            retry_sleep=lambda _: None,
        )
    # Retries once on budget tier, then fails instead of falling back to mid.
    assert calls == ["gemini-3.1-flash-lite", "gemini-3.1-flash-lite"]


def test_cpp_debug_routes_to_flagship():
    route = router.choose(_msg("Debug a C++ bug"))
    assert (route.tier, route.rule_id) == ("flagship", "rule_2_code_debug")


@pytest.mark.parametrize("settings,expected", [({}, 2048), ({"max_tokens": 5}, 5)])
def test_flagship_token_allowance(settings, expected):
    db = MemDB()
    seen_settings = []

    class CaptureGateway:
        def complete(self, model, messages, **settings):
            seen_settings.append((model, settings))
            return _completion(model=model)

    service.run(_msg("Hello"), settings, CaptureGateway(), db, source="live", force_tier="flagship")
    assert seen_settings[0][0] == "nvidia/nemotron-3-ultra-550b-a55b"
    assert seen_settings[0][1]["max_tokens"] == expected


def test_gateway_default_timeout_is_tightened(monkeypatch):
    from app import gateway
    monkeypatch.delenv("MODEL_TIMEOUT_SEC", raising=False)
    assert gateway.request_timeout_sec() == 20.0
    monkeypatch.setenv("MODEL_TIMEOUT_SEC", "15")
    assert gateway.request_timeout_sec() == 15.0


def test_eval_runner_counts_timeouts_as_failures_on_same_tasks(monkeypatch, tmp_path):
    import importlib.util
    import pathlib

    run_path = pathlib.Path(__file__).resolve().parents[2] / "evals" / "run.py"
    spec = importlib.util.spec_from_file_location("eval_run_mod", run_path)
    eval_run = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(eval_run)

    tasks_file = tmp_path / "tasks.jsonl"
    tasks_file.write_text(
        '{"id": "a1", "level": "easy", "set": "tune", "prompt": "Say ok", "check": {"type": "exact", "expected": "ok"}}\n'
        '{"id": "a2", "level": "hard", "set": "tune", "prompt": "Timeout task", "check": {"type": "exact", "expected": "ok"}}\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(eval_run, "TASKS_PATH", tasks_file)
    monkeypatch.setattr(eval_run, "RESULTS_DIR", tmp_path / "results")

    class FlakyEvalGateway:
        def complete(self, model, messages, **settings):
            if "Timeout" in messages[-1]["content"]:
                raise TimeoutError("boom")
            return ChatCompletion.model_validate({
                "id": "x", "object": "chat.completion", "created": 0, "model": model,
                "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "ok"}}],
                "usage": {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3},
            })

    logged = []

    class CaptureDB:
        def log_request(self, _row):
            pass

        def create_eval_run(self, _cfg, _strat, expected_tasks):
            assert expected_tasks == 2
            return 1

        def finish_eval_run(self, run_id, status):
            assert status == "completed"

        def log_eval_result(self, row):
            logged.append(row)

    summaries = eval_run.run_eval(
        split="tune",
        strategy_names=["always-budget", "router", "always-flagship"],
        eval_cap_usd=5.0,
        delay_sec=0.0,
        max_tokens=100,
        limit=None,
        dry_run=False,
        save_db=True,
        gateway=FlakyEvalGateway(),
        db=CaptureDB(),
    )
    # Every strategy must be scored over all 2 tasks, with timeout counted as a failure.
    assert [(s["passed"], s["completed"], s["pass_rate_pct"]) for s in summaries] == [
        (1, 2, 50.0),
        (1, 2, 50.0),
        (1, 2, 50.0),
    ]
    assert len(logged) == 6
    assert sum(1 for r in logged if not r["passed"]) == 3
