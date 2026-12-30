import pytest
from fastapi.testclient import TestClient
from openai.types.chat import ChatCompletion

from app.main import app, get_db, get_gateway

AUTH = {"Authorization": "Bearer test-key"}
BODY = {"messages": [{"role": "user", "content": "Hello"}]}


class FakeDB:
    def __init__(self):
        self.rows, self.broken = [], False

    def log_request(self, row):
        if self.broken:
            raise ConnectionError
        self.rows.append(row)

    def ping(self):
        if self.broken:
            raise ConnectionError


class FakeGateway:
    def __init__(self):
        self.calls, self.fail = 0, False

    def complete(self, model, messages, **settings):
        self.calls += 1
        if self.fail:
            raise TimeoutError("secret prompt text")
        return ChatCompletion.model_validate({
            "id": "x", "object": "chat.completion", "created": 0, "model": "served-model",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "Hi"}}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4},
        })


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setenv("GATEWAY_KEY", "test-key")
    monkeypatch.setenv("MID_MODEL", "mid-model")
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
    assert result["model"] == "served-model"
    assert (result["input_tokens"], result["output_tokens"]) == (3, 1)
    assert db.rows[0]["source"] == "live"


def test_caller_cannot_set_source(setup):
    client, db, _ = setup
    client.post("/v1/route", json=BODY | {"source": "eval"}, headers=AUTH)
    assert db.rows[0]["source"] == "live"


def test_openai_alias(setup):
    client, db, _ = setup
    reply = client.post("/v1/chat/completions", json=BODY | {"model": "ignored"}, headers=AUTH)
    assert reply.json()["choices"][0]["message"]["content"] == "Hi"
    assert reply.headers["X-Router-Model"] == "served-model"
    assert db.rows[0]["model"] == "mid-model"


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


def test_logging_outage_still_answers(setup):
    client, db, _ = setup
    db.broken = True
    assert client.post("/v1/route", json=BODY, headers=AUTH).status_code == 200


def test_health(setup):
    client, db, _ = setup
    assert client.get("/health").status_code == 200
    db.broken = True
    assert client.get("/health").status_code == 503
