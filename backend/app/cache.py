"""Exact-match cache key generation and TTL helper (24h default)."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone

DEFAULT_TTL_HOURS = 24


def make_key(
    messages: list[dict],
    *,
    force_tier: str | None,
    settings: dict,
    config_version: str,
) -> str:
    payload = {
        "messages": messages,
        "force_tier": force_tier,
        "settings": settings,
        "config_version": config_version,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def usable_response(answer: str, finish_reason: str | None) -> bool:
    return bool(answer.strip()) and finish_reason in {"stop", "content_filter"}


def expires_at_iso(ttl_hours: int = DEFAULT_TTL_HOURS, now: datetime | None = None) -> str:
    ref = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return (ref + timedelta(hours=ttl_hours)).isoformat()
