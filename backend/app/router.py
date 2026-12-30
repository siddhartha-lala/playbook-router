"""Deterministic rule-based router backed by config/routing.yaml and config/models.yaml."""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from . import costs

ROUTING_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "routing.yaml"
TIER_ORDER = ("budget", "mid", "flagship")


@dataclass(frozen=True)
class Route:
    tier: str
    model: str
    rule_id: str
    config_version: str = "2.0.0"


@lru_cache
def load_routing_config(path: str | None = None) -> dict:
    cfg_path = Path(path) if path else ROUTING_CONFIG_PATH
    return yaml.safe_load(cfg_path.read_text(encoding="utf-8"))


def _last_user_text(messages: list[dict]) -> str:
    for msg in reversed(messages):
        if msg.get("role") == "user":
            return str(msg.get("content") or "")
    return str(messages[-1].get("content") or "") if messages else ""


def _all_text(messages: list[dict]) -> str:
    return "\n".join(str(m.get("content") or "") for m in messages)


def _has_code_signal(text: str, patterns: list[str]) -> bool:
    return any(re.search(pat, text, flags=re.IGNORECASE) for pat in patterns)


def _has_keyword(text_lower: str, keywords: list[str]) -> bool:
    return any(kw.lower() in text_lower for kw in keywords)


def model_for_tier(tier: str, *, models_path: str | None = None) -> str:
    tiers = costs.load_models(models_path)
    if tier not in tiers:
        raise ValueError(f"Unknown tier: {tier}")
    return tiers[tier].model


def next_tier_up(tier: str) -> str | None:
    try:
        idx = TIER_ORDER.index(tier)
    except ValueError:
        return None
    if idx + 1 < len(TIER_ORDER):
        return TIER_ORDER[idx + 1]
    return None


def choose(
    messages: list[dict],
    *,
    force_tier: str | None = None,
    routing_path: str | None = None,
    models_path: str | None = None,
) -> Route:
    cfg = load_routing_config(routing_path)
    version = str(cfg.get("version", "2.0.0"))
    thresholds = cfg.get("thresholds", {})
    long_input_chars = int(thresholds.get("long_input_chars", 2500))
    budget_max_chars = int(thresholds.get("budget_max_chars", 320))

    # Rule 0: forced tier always wins.
    if force_tier is not None:
        return Route(force_tier, model_for_tier(force_tier, models_path=models_path), "rule_0_forced", version)

    full_text = _all_text(messages)
    user_text = _last_user_text(messages)
    user_lower = user_text.lower()
    full_lower = full_text.lower()

    # Rule 1: long input -> flagship.
    if len(full_text) >= long_input_chars:
        return Route("flagship", model_for_tier("flagship", models_path=models_path), "rule_1_long_input", version)

    code_patterns = cfg.get("code_signals", {}).get("patterns", [])
    has_code = _has_code_signal(full_text, code_patterns)

    # Rule 2a: code signal + debug/architecture keyword -> flagship.
    if has_code and _has_keyword(full_lower, cfg.get("debug_or_arch_keywords", [])):
        return Route("flagship", model_for_tier("flagship", models_path=models_path), "rule_2_code_debug", version)

    # Rule 2b: explicit multi-step reasoning / design / trade-off -> flagship.
    if _has_keyword(full_lower, cfg.get("multi_step_keywords", [])):
        return Route("flagship", model_for_tier("flagship", models_path=models_path), "rule_2_multi_step", version)

    # Rule 3: short simple input without code signals -> budget.
    if (
        len(user_text) <= budget_max_chars
        and not has_code
        and _has_keyword(user_lower, cfg.get("budget_keywords", []))
    ):
        return Route("budget", model_for_tier("budget", models_path=models_path), "rule_3_budget_short", version)

    # Rule 4: default -> mid.
    return Route("mid", model_for_tier("mid", models_path=models_path), "rule_4_default_mid", version)
