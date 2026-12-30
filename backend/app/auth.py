"""Accept either GATEWAY_KEY (API/SDK callers) or a verified Supabase Google JWT (dashboard)."""
from __future__ import annotations

import hmac
import logging
import os

from fastapi import Header, HTTPException

log = logging.getLogger(__name__)


def allowed_emails() -> set[str]:
    raw = os.environ.get("ALLOWED_EMAILS", "")
    return {e.strip().lower() for e in raw.split(",") if e.strip()}


def google_auth_public_config() -> dict:
    supabase_url = (os.environ.get("SUPABASE_URL") or "").strip()
    anon_key = (os.environ.get("SUPABASE_ANON_KEY") or os.environ.get("SUPABASE_PUBLISHABLE_KEY") or "").strip()
    enabled = bool(supabase_url and anon_key and allowed_emails())
    return {
        "google_auth_enabled": enabled,
        "supabase_url": supabase_url if enabled else None,
        "supabase_anon_key": anon_key if enabled else None,
    }


def _verify_supabase_token(token: str) -> str | None:
    """Return verified email only if token is a valid Supabase Auth JWT from Google."""
    # Lazy import avoids initializing Supabase client during simple API-key tests.
    from .db import client

    resp = client().auth.get_user(token)
    user = getattr(resp, "user", None)
    if user is None:
        return None
    app_meta = getattr(user, "app_metadata", None) or {}
    provider = str(app_meta.get("provider") or "").strip().lower()
    if provider != "google":
        return None
    email = (getattr(user, "email", None) or "").strip().lower()
    return email or None


def require_key(authorization: str = Header(default="")) -> None:
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "Missing or wrong gateway key")

    # 1. Exact GATEWAY_KEY match (used by curl, scripts, OpenAI SDK, evals).
    expected = os.environ.get("GATEWAY_KEY", "")
    if expected and hmac.compare_digest(token.encode(), expected.encode()):
        return

    # 2. Supabase Auth JWT (Google OAuth), gated by ALLOWED_EMAILS allowlist.
    allowlist = allowed_emails()
    if allowlist and token.count(".") == 2:
        try:
            email = _verify_supabase_token(token)
        except Exception:
            log.warning("Supabase JWT verification failed")
            raise HTTPException(401, "Invalid or expired session") from None
        if not email:
            raise HTTPException(401, "Invalid or expired session")
        if email.strip().lower() not in allowlist:
            raise HTTPException(403, "This Google account is not authorized")
        return

    raise HTTPException(401, "Missing or wrong gateway key")
