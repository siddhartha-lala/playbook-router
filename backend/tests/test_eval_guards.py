import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app import costs


@pytest.fixture
def runner(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from evals import run

    monkeypatch.setattr(run, "RESULTS_DIR", tmp_path)
    monkeypatch.setattr(run.graders, "has_external_judge", lambda: False)
    monkeypatch.setattr(run.graders, "build_judge_gateway", lambda gw: gw)
    monkeypatch.setattr(run.graders, "judge_model_id", lambda: "gemini-3.1-flash-lite")
    return run


@pytest.mark.parametrize("passed,score", [
    ("false", 0), ("true", 1), (True, 0), (False, 1), (True, True),
    (False, "0"), (True, 0.5), (None, 0),
])
def test_invalid_verdict(runner, passed, score):
    with pytest.raises(ValueError):
        runner.graders.parse_judge_json(json.dumps(dict(passed=passed, score=score, reason="test")))


def evaluate(runner, gateway, db, cap=1):
    return runner.run_eval(
        split="tune", strategy_names=["always-budget"], eval_cap_usd=cap,
        delay_sec=0, max_tokens=5, limit=None, dry_run=False,
        save_db=True, gateway=gateway, db=db,
    )


def test_empty_selection_stops_before_run(runner, monkeypatch):
    monkeypatch.setattr(runner, "load_tasks", lambda split: [])
    gateway, db = Mock(), Mock()
    with pytest.raises(ValueError, match="No tasks"):
        evaluate(runner, gateway, db)
    db.create_eval_run.assert_not_called()
    gateway.complete.assert_not_called()


def test_unknown_model_usage_aborts_eval(runner, rubric):
    gateway, db, _ = rubric
    answer = next(gateway.complete.side_effect)
    answer.usage = None
    gateway.complete.side_effect = [answer]
    with pytest.raises(ValueError, match="Model usage missing"):
        evaluate(runner, gateway, db)
    db.finish_eval_run.assert_called_once_with(1, "failed")
    db.log_eval_result.assert_not_called()


@pytest.fixture
def rubric(runner, monkeypatch):
    task = dict(level="easy", prompt="Say ok", check=dict(type="rubric", expected="ok"))
    monkeypatch.setattr(runner, "load_tasks", lambda split: [dict(task, id=str(i)) for i in range(2)])
    gateway, db = Mock(), Mock()
    db.create_eval_run.return_value = 1

    def reply(text):
        return SimpleNamespace(
            model="gemini-3.1-flash-lite",
            usage=SimpleNamespace(prompt_tokens=4, completion_tokens=2),
            choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
        )

    answer = reply("ok")
    verdict = reply('{"passed":false,"score":0,"reason":"incorrect"}')
    gateway.complete.side_effect = [answer, verdict]
    return gateway, db, verdict


@pytest.mark.parametrize("cap,calls,graded", [(0, 0, 0), (0.000004, 1, 0), (0.000008, 2, 1)])
def test_cap_before_model_and_judge(runner, rubric, cap, calls, graded):
    gateway, db, _ = rubric
    summaries = evaluate(runner, gateway, db, cap)
    assert gateway.complete.call_count == calls
    assert db.log_eval_result.call_count == graded
    if calls:
        db.finish_eval_run.assert_called_once_with(1, "failed")
        assert summaries[0]["model_cost_usd"] == 0.000004
        assert summaries[0]["completed"] == graded
        assert summaries[0]["passed"] == 0


@pytest.mark.parametrize("problem,exception", [
    ("unknown", costs.UnknownModelPrice), ("usage", ValueError),
    ("invalid", ValueError), ("timeout", TimeoutError),
])
def test_judge_errors_do_not_record_model_failure(runner, rubric, problem, exception):
    gateway, db, verdict = rubric
    if problem == "unknown":
        verdict.model = "unpriced-judge"
    elif problem == "usage":
        verdict.usage = None
    elif problem == "invalid":
        verdict.choices[0].message.content = "bad json"
    else:
        gateway.complete.side_effect = [next(gateway.complete.side_effect), TimeoutError()]
    with pytest.raises(exception):
        evaluate(runner, gateway, db)
    assert gateway.complete.call_count == 2
    db.log_eval_result.assert_not_called()
    db.finish_eval_run.assert_called_once_with(1, "failed")
