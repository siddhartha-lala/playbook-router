from datetime import datetime, timedelta, timezone

import pytest
from openai.types.chat import ChatCompletion

from app import cache, service


class CacheDB:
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
