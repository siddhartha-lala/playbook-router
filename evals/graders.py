"""Exact and rubric-based graders for evals/run.py.

When NVIDIA_API_KEY (or JUDGE_API_KEY) is set, rubric grading uses a cross-family
judge via an OpenAI-compatible endpoint (default: NVIDIA NIM Nemotron 3 Ultra 550B)
so Gemini answers are not only graded by Gemini and Gemini RPD quota is preserved.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any

from openai import OpenAI

from app import costs

DEFAULT_NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"
DEFAULT_NVIDIA_JUDGE_MODEL = "nvidia/nemotron-3-ultra-550b-a55b"
DEFAULT_FALLBACK_JUDGE_MODEL = "gemini-3.1-flash-lite"

RUBRIC_SYSTEM_PROMPT = """You are a strict, consistent technical evaluator.
Grade the candidate answer against the task prompt and grading rubric.
Rules:
- Award passed=true (score=1.0) ONLY if the answer satisfies every essential requirement in the rubric.
- Ignore minor wording differences if the substance and constraints are fully met.
- Enforce explicit format/length constraints (e.g. "under 80 words", "exactly two sentences", "code only") when stated in the rubric.
- Penalize factual errors, missing edge cases required by the rubric, or wrong fixes.
- Return ONLY a JSON object with keys: {"passed": boolean, "score": 0 or 1, "reason": "short one-sentence reason"}."""


@dataclass(frozen=True)
class GradeResult:
    passed: bool
    score: float
    judge_cost_usd: float
    method: str
    reason: str = ""


class OpenAICompatJudgeGateway:
    """Minimal OpenAI-compatible client wrapper matching Gateway.complete()."""

    def __init__(self, base_url: str, api_key: str, timeout: float = 60.0):
        self._client = OpenAI(base_url=base_url, api_key=api_key, timeout=timeout, max_retries=0)

    def complete(self, model: str, messages: list[dict], **settings):
        return self._client.chat.completions.create(model=model, messages=messages, **settings)


def has_external_judge() -> bool:
    return bool(os.environ.get("JUDGE_API_KEY") or os.environ.get("NVIDIA_API_KEY"))


def build_judge_gateway(fallback_gateway):
    api_key = os.environ.get("JUDGE_API_KEY") or os.environ.get("NVIDIA_API_KEY")
    if not api_key:
        return fallback_gateway
    base_url = os.environ.get("JUDGE_BASE_URL", DEFAULT_NVIDIA_BASE_URL)
    return OpenAICompatJudgeGateway(base_url=base_url, api_key=api_key)


def judge_model_id() -> str:
    if os.environ.get("JUDGE_MODEL"):
        return os.environ["JUDGE_MODEL"]
    if has_external_judge():
        return DEFAULT_NVIDIA_JUDGE_MODEL
    return DEFAULT_FALLBACK_JUDGE_MODEL


def _strip_code_fence(text: str) -> str:
    stripped = text.strip()
    match = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", stripped, flags=re.DOTALL | re.IGNORECASE)
    return match.group(1).strip() if match else stripped


def grade_exact(answer: str, check: dict[str, Any]) -> GradeResult:
    kind = check["type"]
    expected = check["expected"]
    cleaned = answer.strip()
    if kind == "exact":
        ok = cleaned == str(expected).strip()
        return GradeResult(ok, 1.0 if ok else 0.0, 0.0, "exact", "" if ok else f"got {cleaned!r}")
    if kind == "exact_ci":
        ok = cleaned.lower().strip(" .!") == str(expected).strip().lower()
        return GradeResult(ok, 1.0 if ok else 0.0, 0.0, "exact_ci", "" if ok else f"got {cleaned!r}")
    if kind == "json":
        try:
            parsed = json.loads(_strip_code_fence(cleaned))
        except json.JSONDecodeError as exc:
            return GradeResult(False, 0.0, 0.0, "json", f"invalid JSON: {exc}")
        ok = parsed == expected
        return GradeResult(ok, 1.0 if ok else 0.0, 0.0, "json", "" if ok else f"got {parsed!r}")
    raise ValueError(f"Unsupported exact check type: {kind}")


def parse_judge_json(text: str) -> tuple[bool, float, str]:
    raw = _strip_code_fence(text)
    data = json.loads(raw)
    if not isinstance(data, dict) or type(data.get("passed")) is not bool:
        raise ValueError("Judge must return a boolean passed field")
    passed, score = data["passed"], data.get("score")
    if type(score) not in (int, float) or score != int(passed):
        raise ValueError("Judge score must be 0 or 1 and agree with passed")
    if not isinstance(data.get("reason"), str):
        raise ValueError("Judge must return a reason string")
    return passed, float(score), data["reason"][:300]


def grade_rubric(task: dict[str, Any], answer: str, judge_gateway) -> GradeResult:
    model = judge_model_id()
    user_prompt = (
        f"TASK PROMPT:\n{task['prompt']}\n\n"
        f"GRADING RUBRIC:\n{task['check']['expected']}\n\n"
        f"CANDIDATE ANSWER:\n{answer}\n\n"
        "Respond with JSON only."
    )
    completion = judge_gateway.complete(
        model,
        [
            {"role": "system", "content": RUBRIC_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0,
        max_tokens=1024,
    )
    usage = completion.usage
    in_tok = usage.prompt_tokens if usage else None
    out_tok = costs.billable_output_tokens(usage)
    resp_model = completion.model or model
    if in_tok is None or out_tok is None:
        raise ValueError("Judge usage missing, cannot calculate cost")
    j_cost = costs.estimate_cost_usd(resp_model, in_tok, out_tok)

    content = (completion.choices[0].message.content or "") if completion.choices else ""
    passed, score, reason = parse_judge_json(content)
    return GradeResult(passed, score, j_cost, "rubric", reason)


def grade_task(task: dict[str, Any], answer: str, judge_gateway) -> GradeResult:
    if task["check"]["type"] in ("exact", "exact_ci", "json"):
        return grade_exact(answer, task["check"])
    if task["check"]["type"] == "rubric":
        return grade_rubric(task, answer, judge_gateway)
    raise ValueError(f"Unknown check type: {task['check']['type']}")
