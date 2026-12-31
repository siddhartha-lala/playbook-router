import pytest
from fastapi.testclient import TestClient
from openai.types.chat import ChatCompletion

from fake_budget import FakeBudget
from app.main import app, get_db, get_gateway

AUTH = {"Authorization": "Bearer test-key"}
BODY = {"messages": [{"role": "user", "content": "Hello"}]}


class FakeDB(FakeBudget):
    def __init__(self):
        self.rows, self.broken, self.today_spend = [], False, 0.0

    def log_request(self, row):
        if self.broken:
            raise ConnectionError
        self.rows.append(row)

    def ping(self):
        if self.broken:
            raise ConnectionError

    def today_live_spend_usd(self):
        if self.broken:
            raise ConnectionError
        return self.today_spend

    def get_cache(self, _key):
        return None

    def set_cache(self, _entry):
        pass


class FakeGateway:
    def __init__(self):
        self.calls, self.fail = 0, False

    def complete(self, model, messages, **settings):
        self.calls += 1
        self.settings = settings
        if self.fail:
            raise TimeoutError("secret prompt text")
        return ChatCompletion.model_validate({
            "id": "x", "object": "chat.completion", "created": 0, "model": "gemini-3-flash-preview",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "Hi"}}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4},
        })


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setenv("GATEWAY_KEY", "test-key")
    monkeypatch.setenv("DAILY_CAP_USD", "1.0")
    db, gateway = FakeDB(), FakeGateway()
    app.dependency_overrides = {get_db: lambda: db, get_gateway: lambda: gateway}
    yield TestClient(app), db, gateway
    app.dependency_overrides = {}


@pytest.mark.parametrize("path", ["/v1/route", "/v1/chat/completions"])
def test_needs_key(setup, path):
    client, _, gateway = setup
    for headers in ({}, {"Authorization": "Bearer nope"}):
        assert client.post(path, json=BODY, headers=headers).status_code == 401
    assert gateway.calls == 0


def test_unset_key_rejects_everyone(setup, monkeypatch):
    monkeypatch.delenv("GATEWAY_KEY")
    assert setup[0].post("/v1/route", json=BODY, headers=AUTH).status_code == 401


def test_route_answers_and_logs(setup):
    client, db, _ = setup
    result = client.post("/v1/route", json=BODY, headers=AUTH).json()
    assert result["answer"] == "Hi"
    assert result["model"] == "gemini-3-flash-preview"
    assert (result["input_tokens"], result["output_tokens"]) == (3, 1)
    assert result["cost_usd"] > 0
    assert result["saved_by_routing_usd"] > 0
    assert result["saved_by_cache_usd"] == 0.0
    assert db.rows[0]["source"] == "live"


@pytest.mark.parametrize("path", ["/v1/route", "/v1/chat/completions"])
def test_flagship_default_and_explicit_limit(setup, path):
    client, _, gateway = setup
    body = {"messages": [{"role": "user", "content": "Debug a Python bug"}]}
    for overrides, expected in [({}, 2048), ({"max_tokens": 5}, 5)]:
        assert client.post(path, json=body | overrides, headers=AUTH).status_code == 200
        assert gateway.settings["max_tokens"] == expected


def test_force_tier_supported(setup):
    client, db, _ = setup
    result = client.post("/v1/route", json=BODY | {"force_tier": "budget"}, headers=AUTH).json()
    assert result["tier"] == "budget"
    assert result["rule_id"] == "rule_0_forced"
    assert db.rows[0]["tier"] == "budget"


def test_caller_cannot_set_source(setup):
    client, db, _ = setup
    client.post("/v1/route", json=BODY | {"source": "eval"}, headers=AUTH)
    assert db.rows[0]["source"] == "live"


def test_openai_alias(setup):
    client, db, _ = setup
    reply = client.post("/v1/chat/completions", json=BODY | {"model": "ignored"}, headers=AUTH)
    assert reply.json()["choices"][0]["message"]["content"] == "Hi"
    assert reply.headers["X-Router-Model"] == "gemini-3-flash-preview"
    assert reply.headers["X-Router-Tier"] == "mid"
    assert reply.headers["X-Router-Rule"] == "rule_4_default_mid"
    assert db.rows[0]["model"] == "qwen/qwen4-35b-a3b"


def test_streaming_rejected(setup):
    client, _, gateway = setup
    assert client.post("/v1/chat/completions", json=BODY | {"stream": True}, headers=AUTH).status_code == 400
    assert gateway.calls == 0


def test_model_failure_is_logged_without_prompt(setup):
    client, db, gateway = setup
    gateway.fail = True
    assert client.post("/v1/route", json=BODY, headers=AUTH).status_code == 502
    assert db.rows[0]["status"] == "error"
    assert db.rows[0]["error"] == "TimeoutError"


def test_failed_finalization_fails_closed(setup, caplog):
    client, db, _ = setup
    captured = {}

    def broken_finalize(row):
        captured.update(row)
        raise ConnectionError("private database details")

    db.finalize_live_budget = broken_finalize
    assert client.post("/v1/route", json=BODY, headers=AUTH).status_code == 502
    assert len(db.holds) == 1 and not db.rows
    record, = [r for r in caplog.records if "finalization unconfirmed" in r.message]
    assert record.reserved_amount == db.holds[record.request_id, record.attempt_number]
    assert record.model == captured["model"]
    assert record.actual_cost_usd == captured["cost_usd"]
    assert "Hello" not in caplog.text and "private database details" not in caplog.text


@pytest.mark.parametrize("path", ["/v1/route", "/v1/chat/completions"])
def test_reservation_outage_returns_503(setup, path):
    client, db, gateway = setup

    def unavailable(*args):
        raise ConnectionError

    db.reserve_live_budget = unavailable
    assert client.post(path, json=BODY, headers=AUTH).status_code == 503
    assert gateway.calls == 0
    assert db.rows[0]["error"] == "BudgetUnavailable"


@pytest.mark.parametrize("path", ["/v1/route", "/v1/chat/completions"])
def test_daily_cap_blocks_live_request(setup, path):
    client, db, gateway = setup
    db.today_spend = 1.0
    resp = client.post(path, json=BODY, headers=AUTH)
    assert resp.status_code == 429
    assert gateway.calls == 0
    assert db.rows[0]["error"] == "SpendCapExceeded"


def test_health(setup):
    client, db, _ = setup
    assert client.get("/health").status_code == 200
    db.broken = True
    assert client.get("/health").status_code == 503
