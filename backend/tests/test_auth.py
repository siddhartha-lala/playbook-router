from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import auth
from app.main import app, get_db


class DummyDB:
    def fetch_live_requests(self):
        return []

    def ping(self):
        pass


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("GATEWAY_KEY", "gw-secret")
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "public-anon-key")
    monkeypatch.setenv("ALLOWED_EMAILS", "owner@example.com, other@example.com")
    app.dependency_overrides = {get_db: lambda: DummyDB()}
    yield TestClient(app)
    app.dependency_overrides = {}


def test_auth_config_hides_secrets(client):
    res = client.get("/v1/auth/config")
    assert res.status_code == 200
    body = res.json()
    assert body["google_auth_enabled"] is True
    assert body["supabase_url"] == "https://example.supabase.co"
    assert body["supabase_anon_key"] == "public-anon-key"
    assert "gw-secret" not in res.text


def test_auth_config_disabled_without_allowlist(client, monkeypatch):
    monkeypatch.delenv("ALLOWED_EMAILS")
    body = client.get("/v1/auth/config").json()
    assert body["google_auth_enabled"] is False
    assert body["supabase_anon_key"] is None


def test_gateway_key_still_accepted(client):
    res = client.get("/v1/stats", headers={"Authorization": "Bearer gw-secret"})
    assert res.status_code == 200


def test_supabase_jwt_allowed_email_passes(client, monkeypatch):
    monkeypatch.setattr(auth, "_verify_supabase_token", lambda _t: "OWNER@example.com")
    res = client.get("/v1/stats", headers={"Authorization": "Bearer aaa.bbb.ccc"})
    assert res.status_code == 200


def test_supabase_jwt_disallowed_email_returns_403(client, monkeypatch):
    monkeypatch.setattr(auth, "_verify_supabase_token", lambda _t: "stranger@gmail.com")
    res = client.get("/v1/stats", headers={"Authorization": "Bearer aaa.bbb.ccc"})
    assert res.status_code == 403


def test_supabase_jwt_fails_closed_when_allowlist_unset(client, monkeypatch):
    monkeypatch.delenv("ALLOWED_EMAILS")
    monkeypatch.setattr(auth, "_verify_supabase_token", lambda _t: "owner@example.com")
    res = client.get("/v1/stats", headers={"Authorization": "Bearer aaa.bbb.ccc"})
    assert res.status_code == 401


def test_supabase_jwt_invalid_returns_401(client, monkeypatch):
    def boom(_t):
        raise ValueError("bad token")

    monkeypatch.setattr(auth, "_verify_supabase_token", boom)
    res = client.get("/v1/stats", headers={"Authorization": "Bearer aaa.bbb.ccc"})
    assert res.status_code == 401


def test_verify_supabase_token_shape(monkeypatch):
    fake_client = SimpleNamespace(
        auth=SimpleNamespace(
            get_user=lambda _t: SimpleNamespace(
                user=SimpleNamespace(email="Owner@Example.com", app_metadata={"provider": "google"})
            )
        )
    )
    import app.db as db_mod
    monkeypatch.setattr(db_mod, "client", lambda: fake_client)
    assert auth._verify_supabase_token("tok") == "owner@example.com"


def test_verify_supabase_token_rejects_non_google_provider(monkeypatch):
    fake_client = SimpleNamespace(
        auth=SimpleNamespace(
            get_user=lambda _t: SimpleNamespace(
                user=SimpleNamespace(email="owner@example.com", app_metadata={"provider": "email"})
            )
        )
    )
    import app.db as db_mod
    monkeypatch.setattr(db_mod, "client", lambda: fake_client)
    assert auth._verify_supabase_token("tok") is None
