"""One routed call, with logging. The HTTP API and (later) evals/run.py both use this."""
import hashlib
import json
import logging
import time

from . import router

log = logging.getLogger(__name__)


class ModelCallFailed(Exception):
    pass


def run(messages: list[dict], settings: dict, gateway, db, *, source: str):
    route = router.choose(messages)
    row = {
        "source": source,
        "prompt_hash": hashlib.sha256(json.dumps(messages, sort_keys=True).encode()).hexdigest(),
        "tier": route.tier,
        "model": route.model,
        "reason": route.rule_id,
        "cache_hit": False,
    }
    start = time.perf_counter()
    try:
        completion = gateway.complete(route.model, messages, **settings)
        answer = completion.choices[0].message.content or ""
    except Exception as exc:
        # Store the error type only: provider messages can echo the prompt.
        _save(db, row | {"status": "error", "error": type(exc).__name__, "latency_ms": _ms(start)})
        raise ModelCallFailed(type(exc).__name__) from exc

    usage = completion.usage
    row |= {
        "status": "ok",
        "latency_ms": _ms(start),
        "response_model": completion.model,
        "input_tokens": usage.prompt_tokens if usage else None,
        "output_tokens": usage.completion_tokens if usage else None,
        "cost_usd": None,  # Phase 2, once prices are known
    }
    _save(db, row)
    return route, completion, answer, row


def _ms(start: float) -> int:
    return round((time.perf_counter() - start) * 1000)


def _save(db, row: dict) -> None:
    try:
        db.log_request(row)
    except Exception:
        # A logging outage should not throw away an answer that was already paid for.
        log.exception("Could not log request")
