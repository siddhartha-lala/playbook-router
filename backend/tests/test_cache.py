from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Event
from unittest.mock import Mock

import pytest
from openai.types.chat import ChatCompletion

from fake_budget import FakeBudget
from app import cache, service, stats


class CacheDB(FakeBudget):
    def __init__(self):
        self.rows = []
        self.store = {}

    def log_request(self, row):
        self.rows.append(row)

    def today_live_spend_usd(self):
        return 0.0

    def get_cache(self, key):
        entry = self.store.get(key)
        if not entry:
            return None
        if datetime.fromisoformat(entry["expires_at"]) <= datetime.now(timezone.utc):
            return None
        return entry

    def set_cache(self, entry):
        self.store[entry["key"]] = entry


class CountingGateway:
    def __init__(self):
        self.calls = 0

    def complete(self, model, messages, **settings):
        self.calls += 1
        return ChatCompletion.model_validate({
            "id": "x", "object": "chat.completion", "created": 0, "model": model,
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "Hello!"}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
        })


def test_cache_key_changes_with_inputs():
    msgs = [{"role": "user", "content": "Hi"}]
    base = cache.make_key(msgs, force_tier=None, settings={"max_tokens": 100}, config_version="2.0.0")
    assert base == cache.make_key(msgs, force_tier=None, settings={"max_tokens": 100}, config_version="2.0.0")
    assert base != cache.make_key(msgs, force_tier="budget", settings={"max_tokens": 100}, config_version="2.0.0")
    assert base != cache.make_key(msgs, force_tier=None, settings={"max_tokens": 200}, config_version="2.0.0")
    assert base != cache.make_key(msgs, force_tier=None, settings={"max_tokens": 100}, config_version="2.1.0")


def test_second_identical_live_request_hits_cache_with_zero_cost():
    db, gw = CacheDB(), CountingGateway()
    msgs = [{"role": "user", "content": "Fix the grammar: She go home."}]
    _, _, ans1, row1 = service.run(msgs, {"max_tokens": 100}, gw, db, source="live")
    _, _, ans2, row2 = service.run(msgs, {"max_tokens": 100}, gw, db, source="live")

    assert gw.calls == 1
    assert ans1 == ans2 == "Hello!"
    assert row1["cache_hit"] is False
    assert row1["cost_usd"] > 0
    assert row2["cache_hit"] is True
    assert row2["cost_usd"] == 0.0
    assert row2["saved_by_routing_usd"] == 0.0
    assert row2["saved_by_cache_usd"] > 0


def test_bypass_cache_skips_lookup_and_write():
    db, gw = CacheDB(), CountingGateway()
    msgs = [{"role": "user", "content": "Fix the grammar: She go home."}]
    service.run(msgs, {"max_tokens": 100}, gw, db, source="eval", bypass_cache=True)
    service.run(msgs, {"max_tokens": 100}, gw, db, source="eval", bypass_cache=True)
    assert gw.calls == 2
    assert len(db.store) == 0


def test_expired_cache_entry_is_ignored():
    db, gw = CacheDB(), CountingGateway()
    msgs = [{"role": "user", "content": "Fix the grammar: She go home."}]
    service.run(msgs, {"max_tokens": 100}, gw, db, source="live")
    for entry in db.store.values():
        entry["expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    _, _, _, row2 = service.run(msgs, {"max_tokens": 100}, gw, db, source="live")
    assert gw.calls == 2
    assert row2["cache_hit"] is False


MESSAGES = [{"role": "user", "content": "Hello"}]


def test_cached_fallback_and_attempt_metrics():
    db, gw = CacheDB(), Mock()
    reply = CountingGateway().complete("nvidia/nemotron-3-ultra-550b-a55b", MESSAGES)
    gw.complete.side_effect = [TimeoutError(), TimeoutError(), reply]
    service.run(MESSAGES, {}, gw, db, source="live")
    route, completion, _, hit = service.run(MESSAGES, {}, gw, db, source="live")
    assert route.tier == hit["tier"] == "flagship"
    assert hit["cache_hit"] and completion.choices[0].finish_reason == "stop"
    assert [r["attempt_number"] for r in db.rows] == [1, 2, 3, 0]
    assert [r["is_final"] for r in db.rows] == [False, False, True, True]
    assert len({r["request_id"] for r in db.rows[:3]}) == 1
    assert db.rows[2]["request_id"] != hit["request_id"]
    assert db.rows[2]["provider"] == "nvidia"
    assert db.rows[2]["total_latency_ms"] >= db.rows[2]["latency_ms"]
    summary = stats.summarize_live_requests(db.rows)
    assert summary["total_requests"] == 2
    assert summary["provider_attempts"] == 3
    assert summary["error_requests"] == 0
    assert len(db.holds) == 2  # Timeout billing is uncertain.


def test_cache_preserves_nonstandard_finish_reason():
    db, gw = CacheDB(), Mock()
    reply = CountingGateway().complete("qwen/qwen4-35b-a3b", MESSAGES)
    reply.choices[0].finish_reason = "content_filter"
    gw.complete.return_value = reply
    service.run(MESSAGES, {}, gw, db, source="live")
    _, cached, _, row = service.run(MESSAGES, {}, gw, db, source="live")
    assert row["cache_hit"] and cached.choices[0].finish_reason == "content_filter"


@pytest.mark.parametrize("text,finish", [("partial", "length"), ("", "stop"), ("  ", "stop")])
def test_no_incomplete_cache_entries(text, finish):
    db, gw = CacheDB(), Mock()
    reply = CountingGateway().complete("qwen/qwen4-35b-a3b", MESSAGES)
    reply.choices[0].message.content = text
    reply.choices[0].finish_reason = finish
    gw.complete.return_value = reply
    service.run(MESSAGES, {}, gw, db, source="live")
    assert not db.store


def test_missing_usage_retains_hold_and_unknown_cost():
    db, gw = CacheDB(), Mock()
    reply = CountingGateway().complete("qwen/qwen4-35b-a3b", MESSAGES)
    reply.usage = None
    gw.complete.return_value = reply
    service.run(MESSAGES, {}, gw, db, source="live")
    assert db.rows[0]["cost_usd"] is None
    assert db.rows[0]["error"] == "MissingUsage"
    assert stats.summarize_live_requests(db.rows)["unknown_cost_requests"] == 1
    assert len(db.holds) == 1 and not db.store


def test_concurrent_requests_cannot_spend_the_same_budget(monkeypatch):
    monkeypatch.setenv("DAILY_CAP_USD", "0.003")
    db, gw = CacheDB(), CountingGateway()
    started, resume = Event(), Event()
    complete = gw.complete

    def blocked(*args, **kwargs):
        started.set()
        assert resume.wait(5)
        return complete(*args, **kwargs)

    gw.complete = blocked
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(service.run, MESSAGES, {}, gw, db, source="live")
        try:
            assert started.wait(5)
            with pytest.raises(service.SpendCapExceeded):
                service.run(MESSAGES, {}, gw, db, source="live")
        finally:
            resume.set()
        first.result()
    assert gw.calls == 1 and not db.holds
    assert stats.summarize_live_requests(db.rows)["provider_attempts"] == 1


def test_reservation_outage_blocks_provider():
    db, gw = CacheDB(), CountingGateway()
    db.reserve_live_budget = Mock(side_effect=ConnectionError)
    with pytest.raises(service.BudgetUnavailable):
        service.run(MESSAGES, {}, gw, db, source="live")
    assert not gw.calls and db.rows[0]["is_final"]
