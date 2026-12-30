"""Phase 1: always the mid tier. Rules arrive in Phase 2."""
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Route:
    tier: str
    model: str
    rule_id: str


def choose(messages: list[dict]) -> Route:
    model = os.environ.get("MID_MODEL")
    if not model:
        raise RuntimeError("MID_MODEL is not set")
    return Route("mid", model, "rule_4_default_mid")
