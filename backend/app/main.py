import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import auth, costs, router, service, stats
from .auth import require_key
from .db import Database
from .gateway import Gateway

log = logging.getLogger(__name__)
app = FastAPI(title="Playbook Router")

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"
TASKS_PATH = ROOT_DIR / "evals" / "tasks.jsonl"


def get_db() -> Database:
    return Database()


def get_gateway() -> Gateway:
    return Gateway()


@lru_cache
def _task_metadata() -> dict[str, dict[str, str]]:
    if not TASKS_PATH.exists():
        return {}
    meta: dict[str, dict[str, str]] = {}
    for line in TASKS_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        item = json.loads(line)
        meta[str(item["id"])] = {
            "set": str(item.get("set", "")),
            "level": str(item.get("level", "")),
        }
    return meta


class Message(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str = Field(max_length=50_000)


class ChatRequest(BaseModel):
    messages: list[Message] = Field(min_length=1, max_length=50)
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int = Field(default=1024, ge=1, le=8192)


class RouteRequest(ChatRequest):
    force_tier: Literal["budget", "mid", "flagship"] | None = None
    bypass_cache: bool = False


class OpenAIRequest(ChatRequest):
    stream: bool = False


def _run(body: ChatRequest, gateway, db, *, force_tier: str | None = None, bypass_cache: bool = False):
    settings = {"max_tokens": body.max_tokens} if "max_tokens" in body.model_fields_set else {}
    if body.temperature is not None:
        settings["temperature"] = body.temperature
    messages = [m.model_dump() for m in body.messages]
    try:
        # source is fixed here on purpose: callers cannot label traffic as eval.
        return service.run(
            messages,
            settings,
            gateway,
            db,
            source="live",
            force_tier=force_tier,
            bypass_cache=bypass_cache,
        )
    except service.BudgetUnavailable:
        raise HTTPException(503, "Live budget check unavailable") from None
    except service.SpendCapExceeded:
        raise HTTPException(429, "Daily live spend cap reached") from None
    except costs.UnknownModelPrice as exc:
        log.error("%s", exc)
        raise HTTPException(500, "Model pricing is not configured") from None
    except service.ModelCallFailed:
        raise HTTPException(502, "The model call failed") from None
    except RuntimeError as exc:
        log.error("%s", exc)
        raise HTTPException(500, "Server is not configured") from None


@app.post("/v1/route", dependencies=[Depends(require_key)])
def route_request(body: RouteRequest, gateway=Depends(get_gateway), db=Depends(get_db)):
    route, _, answer, row = _run(
        body,
        gateway,
        db,
        force_tier=body.force_tier,
        bypass_cache=body.bypass_cache,
    )
    return {
        "answer": answer,
        "tier": route.tier,
        "model": row["response_model"],
        "rule_id": route.rule_id,
        "input_tokens": row["input_tokens"],
        "output_tokens": row["output_tokens"],
        "cost_usd": row["cost_usd"],
        "saved_by_routing_usd": row["saved_by_routing_usd"],
        "saved_by_cache_usd": row["saved_by_cache_usd"],
        "latency_ms": row["latency_ms"],
        "cache_hit": bool(row["cache_hit"]),
    }


@app.post("/v1/chat/completions", dependencies=[Depends(require_key)])
def chat_completions(body: OpenAIRequest, response: Response, gateway=Depends(get_gateway), db=Depends(get_db)):
    if body.stream:
        raise HTTPException(400, "Streaming is not supported; send stream=false")
    route, completion, _, row = _run(body, gateway, db)
    response.headers.update({
        "X-Router-Tier": route.tier,
        "X-Router-Model": row["response_model"],
        "X-Router-Rule": route.rule_id,
        "X-Router-Cost-USD": "unknown" if row["cost_usd"] is None else str(row["cost_usd"]),
        "X-Router-Cache-Hit": "true" if row["cache_hit"] else "false",
    })
    return completion.model_dump()


@app.get("/v1/stats", dependencies=[Depends(require_key)])
def get_stats(db=Depends(get_db)):
    try:
        rows = db.fetch_live_requests()
    except Exception:
        log.exception("Failed to read live stats")
        raise HTTPException(503, "Database unavailable") from None
    summary = stats.summarize_live_requests(rows, daily_cap_usd=service.daily_cap_usd())
    cfg = router.load_routing_config()
    models = costs.load_models()
    summary["config_version"] = str(cfg.get("version", "2.1.0"))
    summary["models"] = {
        name: {
            "model": m.model,
            "provider": m.provider,
            "input_per_1m_usd": m.input_per_1m,
            "output_per_1m_usd": m.output_per_1m,
        }
        for name, m in models.items()
    }
    return summary


@app.get("/v1/evals", dependencies=[Depends(require_key)])
def get_evals(db=Depends(get_db)):
    try:
        runs = db.fetch_eval_runs()
        run_ids = [int(r["id"]) for r in runs]
        results = db.fetch_eval_results(run_ids)
    except Exception:
        log.exception("Failed to read eval runs")
        raise HTTPException(503, "Database unavailable") from None
    return stats.summarize_eval_runs(runs, results, task_meta=_task_metadata())


@app.get("/v1/auth/config")
def get_auth_config():
    """Public non-secret config telling the browser whether Google Sign-In is enabled."""
    return auth.google_auth_public_config()


@app.get("/health")
def health(db=Depends(get_db)):
    try:
        db.ping()
    except Exception:
        log.exception("Database check failed")
        raise HTTPException(503, "Database unavailable") from None
    return {"status": "ok"}


if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa(full_path: str):
        if full_path.startswith(("v1/", "health", "docs", "redoc", "openapi.json")):
            raise HTTPException(404, "Not found")
        candidate = (FRONTEND_DIST / full_path).resolve()
        try:
            candidate.relative_to(FRONTEND_DIST.resolve())
        except ValueError:
            raise HTTPException(404, "Not found") from None
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")
