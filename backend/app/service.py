"""One routed call, with exact-match cache, spend cap, retries/fallback, cost math, and logging.

Both the HTTP API (source="live") and evals/run.py (source="eval") call run().
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from typing import Callable

from openai import APIStatusError, APITimeoutError, RateLimitError
from openai.types.chat import ChatCompletion

from . import cache, costs, router

log = logging.getLogger(__name__)

DEFAULT_DAILY_CAP_USD = 1.0
MAX_RATE_LIMIT_RETRIES = 2
MAX_RETRY_AFTER_SEC = 60.0
DEFAULT_RETRY_AFTER_SEC = 10.0
FLAGSHIP_MIN_MAX_TOKENS = 2048


class ModelCallFailed(Exception):
    pass


class SpendCapExceeded(Exception):
    pass


def daily_cap_usd() -> float:
    raw = os.environ.get("DAILY_CAP_USD")
    return float(raw) if raw else DEFAULT_DAILY_CAP_USD


def _retry_after_seconds(exc: Exception) -> float:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None) or {}
    raw = headers.get("retry-after") or headers.get("Retry-After")
    if raw:
        try:
            return min(MAX_RETRY_AFTER_SEC, max(0.0, float(raw)))
        except ValueError:
            pass
    return DEFAULT_RETRY_AFTER_SEC


def _is_retryable_5xx_or_timeout(exc: Exception) -> bool:
    if isinstance(exc, (TimeoutError, APITimeoutError)):
        return True
    if isinstance(exc, APIStatusError):
        return exc.status_code >= 500
    return False


def _is_rate_limit(exc: Exception) -> bool:
    return isinstance(exc, RateLimitError) or (isinstance(exc, APIStatusError) and exc.status_code == 429)


def _cached_completion(model: str, answer: str, input_tokens: int | None, output_tokens: int | None) -> ChatCompletion:
    p_tok = input_tokens or 0
    c_tok = output_tokens or 0
    return ChatCompletion.model_validate({
        "id": "cache-hit",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [{
            "index": 0,
            "finish_reason": "stop",
            "message": {"role": "assistant", "content": answer},
        }],
        "usage": {
            "prompt_tokens": p_tok,
            "completion_tokens": c_tok,
            "total_tokens": p_tok + c_tok,
        },
    })


def run(
    messages: list[dict],
    settings: dict,
    gateway,
    db,
    *,
    source: str,
    force_tier: str | None = None,
    bypass_cache: bool = False,
    check_daily_cap: bool = True,
    retry_sleep: Callable[[float], None] = time.sleep,
):
    route = router.choose(messages, force_tier=force_tier)
    prompt_hash = hashlib.sha256(json.dumps(messages, sort_keys=True).encode()).hexdigest()
    cache_key = cache.make_key(
        messages,
        force_tier=force_tier,
        settings=settings,
        config_version=route.config_version,
    )

    # Exact-match cache lookup (skipped if bypass_cache=True).
    if not bypass_cache and hasattr(db, "get_cache"):
        start_cache = time.perf_counter()
        try:
            hit = db.get_cache(cache_key)
        except Exception:
            log.exception("Cache lookup failed; proceeding as miss")
            hit = None
        if hit is not None:
            answer = hit["response"]
            resp_model = hit["model"]
            in_tok = hit.get("input_tokens")
            out_tok = hit.get("output_tokens")
            money = costs.calculate_savings(
                resp_model,
                in_tok,
                out_tok,
                fallback_model=route.model,
                cache_hit=True,
            )
            row = {
                "source": source,
                "prompt_hash": prompt_hash,
                "tier": route.tier,
                "model": route.model,
                "reason": route.rule_id,
                "cache_hit": True,
                "status": "ok",
                "latency_ms": _ms(start_cache),
                "response_model": resp_model,
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "cost_usd": money["cost_usd"],
                "saved_by_routing_usd": money["saved_by_routing_usd"],
                "saved_by_cache_usd": money["saved_by_cache_usd"],
            }
            _save(db, row)
            return route, _cached_completion(resp_model, answer, in_tok, out_tok), answer, row

    if source == "live" and check_daily_cap:
        cap = daily_cap_usd()
        try:
            spent = db.today_live_spend_usd()
        except Exception:
            log.exception("Could not check daily live spend cap; failing closed")
            raise SpendCapExceeded("Spend cap check failed") from None
        if spent >= cap:
            _save(db, {
                "source": source,
                "prompt_hash": prompt_hash,
                "tier": route.tier,
                "model": route.model,
                "reason": route.rule_id,
                "cache_hit": False,
                "status": "error",
                "error": "SpendCapExceeded",
                "latency_ms": 0,
            })
            raise SpendCapExceeded(f"Daily live cap reached (${spent:.4f} >= ${cap:.4f})")

    current_tier = route.tier
    current_model = route.model
    completion = None
    answer = ""
    last_exc: Exception | None = None

    while current_tier is not None:
        rl_retries = 0
        tier_retries = 0
        while True:
            base_row = {
                "source": source,
                "prompt_hash": prompt_hash,
                "tier": current_tier,
                "model": current_model,
                "reason": route.rule_id,
                "cache_hit": False,
            }
            start = time.perf_counter()
            call_settings = dict(settings)
            if current_tier == "flagship":
                # Flagship thinking tokens count toward output, so guarantee headroom to avoid truncation.
                call_settings["max_tokens"] = max(int(call_settings.get("max_tokens") or 0), FLAGSHIP_MIN_MAX_TOKENS)
            try:
                completion = gateway.complete(current_model, messages, **call_settings)
                answer = (completion.choices[0].message.content or "") if completion.choices else ""
                latency_ms = _ms(start)
                break
            except Exception as exc:
                last_exc = exc
                # Store the error type only: provider messages can echo the prompt.
                _save(db, base_row | {
                    "status": "error",
                    "error": type(exc).__name__,
                    "latency_ms": _ms(start),
                })
                if _is_rate_limit(exc) and rl_retries < MAX_RATE_LIMIT_RETRIES:
                    rl_retries += 1
                    retry_sleep(_retry_after_seconds(exc))
                    continue
                if _is_retryable_5xx_or_timeout(exc):
                    if tier_retries < 1:
                        tier_retries += 1
                        continue
                    # Move up one tier after retrying once.
                    break
                # Non-429 4xx or unexpected error: do not retry.
                raise ModelCallFailed(type(exc).__name__) from exc

        if completion is not None:
            break

        # Never fall back to another tier during evals so tier measurements stay pure.
        if source == "eval":
            raise ModelCallFailed(type(last_exc).__name__ if last_exc else "ModelCallFailed") from last_exc

        next_tier = router.next_tier_up(current_tier)
        if next_tier is None:
            raise ModelCallFailed(type(last_exc).__name__ if last_exc else "ModelCallFailed") from last_exc
        current_tier = next_tier
        current_model = router.model_for_tier(current_tier)

    assert completion is not None
    usage = completion.usage
    input_tokens = usage.prompt_tokens if usage else None
    output_tokens = costs.billable_output_tokens(usage)
    response_model = completion.model or current_model

    money = costs.calculate_savings(
        response_model,
        input_tokens,
        output_tokens,
        fallback_model=current_model,
        cache_hit=False,
    )
    row = {
        "source": source,
        "prompt_hash": prompt_hash,
        "tier": current_tier,
        "model": current_model,
        "reason": route.rule_id,
        "cache_hit": False,
        "status": "ok",
        "latency_ms": latency_ms,
        "response_model": response_model,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost_usd": money["cost_usd"],
        "saved_by_routing_usd": money["saved_by_routing_usd"],
        "saved_by_cache_usd": money["saved_by_cache_usd"],
    }
    _save(db, row)

    if not bypass_cache and hasattr(db, "set_cache"):
        try:
            db.set_cache({
                "key": cache_key,
                "response": answer,
                "model": response_model,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "expires_at": cache.expires_at_iso(),
            })
        except Exception:
            log.exception("Could not write cache entry")

    effective_route = router.Route(current_tier, current_model, route.rule_id, route.config_version)
    return effective_route, completion, answer, row


def _ms(start: float) -> int:
    return round((time.perf_counter() - start) * 1000)


def _save(db, row: dict) -> None:
    try:
        db.log_request(row)
    except Exception:
        # A logging outage should not throw away an answer that was already paid for.
        log.exception("Could not log request")
