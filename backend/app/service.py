"""One routed call, with exact-match cache, spend cap, retries/fallback, cost math, and logging.

Both the HTTP API (source="live") and evals/run.py (source="eval") call run().
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import time
from datetime import datetime, timezone
from typing import Callable
from uuid import uuid4

from openai import APIStatusError, APITimeoutError, RateLimitError
from openai.types.chat import ChatCompletion

from . import cache, costs, router

log = logging.getLogger(__name__)

DEFAULT_DAILY_CAP_USD = 1.0
MAX_RATE_LIMIT_RETRIES = 2
MAX_RETRY_AFTER_SEC = 60.0
DEFAULT_RETRY_AFTER_SEC = 10.0
FLAGSHIP_DEFAULT_MAX_TOKENS = 2048


class ModelCallFailed(Exception):
    pass


class SpendCapExceeded(Exception):
    pass


class BudgetUnavailable(Exception):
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


def _cached_completion(model: str, answer: str, finish_reason: str, input_tokens: int | None, output_tokens: int | None) -> ChatCompletion:
    p_tok = input_tokens or 0
    c_tok = output_tokens or 0
    return ChatCompletion.model_validate({
        "id": "cache-hit",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [{
            "index": 0,
            "finish_reason": finish_reason,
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
    retry_sleep: Callable[[float], None] = time.sleep,
):
    started = time.perf_counter()
    request_id = str(uuid4())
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
        # Legacy entries lack trustworthy fallback and completion metadata.
        if (hit and hit.get("config_version") == route.config_version
                and hit.get("tier") in router.TIER_ORDER
                and cache.usable_response(hit["response"], hit.get("finish_reason"))):
            tier = hit["tier"]
            route = router.Route(tier, router.model_for_tier(tier), route.rule_id, route.config_version)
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
                "request_id": request_id, "attempt_number": 0, "is_final": True,
                "provider": None, "total_latency_ms": _ms(started),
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
            return route, _cached_completion(resp_model, answer, hit["finish_reason"], in_tok, out_tok), answer, row

    current_tier = route.tier
    current_model = route.model
    attempt = rl_retries = tier_retries = 0
    # Conservative input allowance: serialized UTF-8 bytes plus chat-template overhead.
    input_bound = len(json.dumps(messages, ensure_ascii=False).encode()) + 128 + 32 * len(messages)
    while True:
        attempt += 1
        base_row = {
            "source": source, "prompt_hash": prompt_hash, "request_id": request_id,
            "attempt_number": attempt, "is_final": True, "cache_hit": False,
            "tier": current_tier, "model": current_model, "reason": route.rule_id,
            "provider": costs.load_models()[current_tier].provider,
        }
        call_settings = dict(settings)
        call_settings.setdefault("max_tokens", FLAGSHIP_DEFAULT_MAX_TOKENS if current_tier == "flagship" else 1024)
        if source == "live":
            amount = costs.estimate_cost_usd(current_model, input_bound, call_settings["max_tokens"])
            try:
                cap = daily_cap_usd()
                reserved = db.reserve_live_budget(request_id, attempt, amount, cap) if math.isfinite(cap) else None
            except Exception:
                reserved = None
            if reserved is not True:
                error = SpendCapExceeded if reserved is False else BudgetUnavailable
                _save(db, base_row | {
                    "attempt_number": 0, "provider": None, "status": "error",
                    "error": error.__name__, "latency_ms": 0, "total_latency_ms": _ms(started),
                })
                raise error()

        start = time.perf_counter()
        try:
            completion = gateway.complete(current_model, messages, **call_settings)
            latency_ms = _ms(start)
            break
        except Exception as exc:
            retry_rate = _is_rate_limit(exc) and rl_retries < MAX_RATE_LIMIT_RETRIES
            transient = _is_retryable_5xx_or_timeout(exc)
            retry_tier = transient and tier_retries < 1
            higher = router.next_tier_up(current_tier) if transient and not retry_tier and source == "live" else None
            latency_ms = _ms(start)
            # Only explicit client rejections are known to have no billable generation.
            # Keep timeout/5xx holds until UTC rollover.
            failed_release = False
            if source == "live" and isinstance(exc, APIStatusError) and 400 <= exc.status_code < 500:
                try:
                    db.release_live_budget(request_id, attempt)
                except Exception:
                    failed_release = True
                    log.error("Budget release failed; stopping retries")
            final = failed_release or not (retry_rate or retry_tier or higher)
            _save(db, base_row | {
                "status": "error", "error": type(exc).__name__, "is_final": final,
                "latency_ms": latency_ms, "total_latency_ms": _ms(started),
            })
            if final:
                raise ModelCallFailed(type(exc).__name__) from exc
            if retry_rate:
                rl_retries += 1
                retry_sleep(_retry_after_seconds(exc))
            elif retry_tier:
                tier_retries += 1
            else:
                current_tier = higher
                current_model = router.model_for_tier(current_tier)
                rl_retries = tier_retries = 0

    choice = completion.choices[0] if completion.choices else None
    answer = (choice.message.content or "") if choice else ""
    finish_reason = getattr(choice, "finish_reason", None)
    usage = getattr(completion, "usage", None)
    input_tokens = getattr(usage, "prompt_tokens", None)
    output_tokens = costs.billable_output_tokens(usage)
    response_model = completion.model or current_model
    known = input_tokens is not None and output_tokens is not None
    money = costs.calculate_savings(
        response_model, input_tokens, output_tokens, fallback_model=current_model,
    ) if known else {"cost_usd": None, "saved_by_routing_usd": None, "saved_by_cache_usd": None}
    row = base_row | money | {
        "status": "ok", "latency_ms": latency_ms, "total_latency_ms": _ms(started),
        "response_model": response_model, "input_tokens": input_tokens, "output_tokens": output_tokens,
    }
    if not known:
        row["error"] = "MissingUsage"
    if source == "live" and known:
        context = {"request_id": request_id, "attempt_number": attempt, "model": current_model}
        actual = row["cost_usd"]
        if actual > amount:
            fields = context | {"reserved": amount, "actual": actual}
            log.warning("Budget reservation overrun %s", fields, extra=fields)
        try:
            db.finalize_live_budget(row)
        except Exception:
            # An ambiguous RPC result can mean the log committed. Never release or insert twice.
            fields = context | {"reserved_amount": amount, "actual_cost_usd": actual}
            log.error("Budget finalization unconfirmed %s", fields, extra=fields)
            raise ModelCallFailed("Budget finalization failed") from None
    else:
        _save(db, row)

    if known and cache.usable_response(answer, finish_reason) and not bypass_cache and hasattr(db, "set_cache"):
        try:
            db.set_cache({
                "key": cache_key, "tier": current_tier, "finish_reason": finish_reason,
                "config_version": route.config_version, "created_at": datetime.now(timezone.utc).isoformat(),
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
