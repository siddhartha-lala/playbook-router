from datetime import datetime, timezone
from types import SimpleNamespace

from app import db


class FakeQuery:
    def __init__(self, all_rows):
        self._all_rows = all_rows
        self._start = 0
        self._end = len(all_rows) - 1

    def select(self, *_args, **_kwargs):
        return self

    def eq(self, *_args, **_kwargs):
        return self

    def in_(self, *_args, **_kwargs):
        return self

    def order(self, *_args, **_kwargs):
        return self

    def range(self, start, end):
        self._start = start
        self._end = end
        return self

    def execute(self):
        return SimpleNamespace(data=self._all_rows[self._start : self._end + 1])


def test_today_live_spend_uses_sql_rpc(monkeypatch):
    captured = {}

    class FakeClient:
        def rpc(self, name, params):
            captured["name"] = name
            captured["params"] = params
            return SimpleNamespace(execute=lambda: SimpleNamespace(data=0.423456789))

    monkeypatch.setattr(db, "client", lambda: FakeClient())
    now = datetime(2026, 12, 30, 15, 30, 0, tzinfo=timezone.utc)
    spent = db.Database().today_live_spend_usd(now=now)
    assert spent == 0.42345679
    assert captured["name"] == "today_live_spend_usd"
    assert captured["params"] == {"p_start_utc": "2026-12-30T00:00:00+00:00"}


def test_fetch_live_requests_paginates_past_1000_rows(monkeypatch):
    rows = [{"id": i, "source": "live"} for i in range(1250)]

    class FakeClient:
        def table(self, name):
            assert name == "requests"
            return FakeQuery(rows)

    monkeypatch.setattr(db, "client", lambda: FakeClient())
    got = db.Database().fetch_live_requests()
    assert len(got) == 1250
    assert got[0]["id"] == 0
    assert got[-1]["id"] == 1249


def test_fetch_eval_results_paginates_past_1000_rows(monkeypatch):
    rows = [{"run_id": 1, "task_id": f"t{i:04d}"} for i in range(1105)]

    class FakeClient:
        def table(self, name):
            assert name == "eval_results"
            return FakeQuery(rows)

    monkeypatch.setattr(db, "client", lambda: FakeClient())
    got = db.Database().fetch_eval_results([1])
    assert len(got) == 1105
