"""Load model providers & pricing from config/models.yaml and compute estimated costs & savings."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

log = logging.getLogger(__name__)
CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "models.yaml"


class UnknownModelPrice(ValueError):
    """Raised when a model ID has no pricing entry in config/models.yaml."""


@dataclass(frozen=True)
class ModelConfig:
    tier: str
    model: str
    input_per_1m: float
    output_per_1m: float
    provider: str = "gemini"


@lru_cache
def load_models(path: str | None = None) -> dict[str, ModelConfig]:
    cfg_path = Path(path) if path else CONFIG_PATH
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    tiers: dict[str, ModelConfig] = {}
    for tier_name, entry in raw["tiers"].items():
        tiers[tier_name] = ModelConfig(
            tier=tier_name,
            model=entry["model"],
            input_per_1m=float(entry["input_per_1m_usd"]),
            output_per_1m=float(entry["output_per_1m_usd"]),
            provider=str(entry.get("provider", "gemini")),
        )
    return tiers


def price_map(path: str | None = None) -> dict[str, tuple[float, float]]:
    cfg_path = Path(path) if path else CONFIG_PATH
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    prices: dict[str, tuple[float, float]] = {}
    for entry in raw["tiers"].values():
        prices[entry["model"]] = (float(entry["input_per_1m_usd"]), float(entry["output_per_1m_usd"]))
    for model_id, entry in (raw.get("extra_prices") or {}).items():
        prices[model_id] = (float(entry["input_per_1m_usd"]), float(entry["output_per_1m_usd"]))
    return prices


def provider_for_model(model: str, *, path: str | None = None) -> str:
    cfg_path = Path(path) if path else CONFIG_PATH
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    for entry in raw["tiers"].values():
        if entry["model"] == model:
            return str(entry.get("provider", "gemini"))
    extra = (raw.get("extra_prices") or {}).get(model)
    if extra:
        return str(extra.get("provider", "gemini"))
    if model.startswith(("nvidia/", "qwen/", "meta/", "deepseek-ai/", "moonshotai/", "minimaxai/", "z-ai/")):
        return "nvidia"
    return "gemini"


def billable_output_tokens(usage) -> int | None:
    """Return output tokens including hidden thinking/reasoning tokens (billed at output rate)."""
    if usage is None:
        return None
    prompt = getattr(usage, "prompt_tokens", None)
    completion = getattr(usage, "completion_tokens", None)
    total = getattr(usage, "total_tokens", None)
    if prompt is not None and total is not None and total >= prompt:
        derived = total - prompt
        if completion is None or derived > completion:
            return int(derived)
    return int(completion) if completion is not None else None


def estimate_cost_usd(
    model: str,
    input_tokens: int | None,
    output_tokens: int | None,
    *,
    fallback_model: str | None = None,
    path: str | None = None,
) -> float:
    if input_tokens is None or output_tokens is None:
        return 0.0
    prices = price_map(path)
    pricing_model = model
    if pricing_model not in prices:
        if fallback_model and fallback_model in prices:
            log.warning(
                "No price configured for response model %r; falling back to requested model %r",
                model,
                fallback_model,
            )
            pricing_model = fallback_model
        else:
            raise UnknownModelPrice(f"No price configured for model: {model}")
    in_rate, out_rate = prices[pricing_model]
    return round((input_tokens * in_rate + output_tokens * out_rate) / 1_000_000, 8)


def calculate_savings(
    response_model: str,
    input_tokens: int | None,
    output_tokens: int | None,
    *,
    fallback_model: str | None = None,
    cache_hit: bool = False,
    path: str | None = None,
) -> dict[str, float]:
    """Compute estimated cost and counterfactual savings vs always-flagship.

    Reports `saved_by_routing_usd` (live calls) and `saved_by_cache_usd` (cache hits) separately.
    """
    tiers = load_models(path)
    flagship_model = tiers["flagship"].model
    flagship_cost = estimate_cost_usd(flagship_model, input_tokens, output_tokens, path=path)
    if cache_hit:
        return {
            "cost_usd": 0.0,
            "saved_by_routing_usd": 0.0,
            "saved_by_cache_usd": round(flagship_cost, 8),
        }
    actual_cost = estimate_cost_usd(
        response_model,
        input_tokens,
        output_tokens,
        fallback_model=fallback_model,
        path=path,
    )
    return {
        "cost_usd": actual_cost,
        "saved_by_routing_usd": round(max(0.0, flagship_cost - actual_cost), 8),
        "saved_by_cache_usd": 0.0,
    }
