import logging
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Response
from pydantic import BaseModel, Field

from . import service
from .auth import require_key
from .db import Database
from .gateway import Gateway

log = logging.getLogger(__name__)
app = FastAPI(title="Playbook Router")


def get_db() -> Database:
    return Database()


def get_gateway() -> Gateway:
    return Gateway()


class Message(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str = Field(max_length=50_000)


class ChatRequest(BaseModel):
    messages: list[Message] = Field(min_length=1, max_length=50)
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int = Field(default=1024, ge=1, le=4096)


class RouteRequest(ChatRequest):
    force_tier: Literal["budget", "mid", "flagship"] | None = None
    bypass_cache: bool = False  # no effect until the cache exists (Phase 3)


class OpenAIRequest(ChatRequest):
    stream: bool = False


def _run(body: ChatRequest, gateway, db):
    settings = {"max_tokens": body.max_tokens}
    if body.temperature is not None:
        settings["temperature"] = body.temperature
    messages = [m.model_dump() for m in body.messages]
    try:
        # source is fixed here on purpose: callers cannot label traffic as eval.
        return service.run(messages, settings, gateway, db, source="live")
    except service.ModelCallFailed:
        raise HTTPException(502, "The model call failed") from None
    except RuntimeError as exc:
        log.error("%s", exc)
        raise HTTPException(500, "Server is not configured") from None


@app.post("/v1/route", dependencies=[Depends(require_key)])
def route_request(body: RouteRequest, gateway=Depends(get_gateway), db=Depends(get_db)):
    if body.force_tier:
        raise HTTPException(400, "force_tier is not available until Phase 2")
    route, _, answer, row = _run(body, gateway, db)
    return {
        "answer": answer,
        "tier": route.tier,
        "model": row["response_model"],
        "rule_id": route.rule_id,
        "input_tokens": row["input_tokens"],
        "output_tokens": row["output_tokens"],
        "cost_usd": row["cost_usd"],
        "latency_ms": row["latency_ms"],
        "cache_hit": False,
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
        "X-Router-Cache-Hit": "false",
    })
    return completion.model_dump()


@app.get("/health")
def health(db=Depends(get_db)):
    try:
        db.ping()
    except Exception:
        log.exception("Database check failed")
        raise HTTPException(503, "Database unavailable") from None
    return {"status": "ok"}
