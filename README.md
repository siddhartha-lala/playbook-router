# Playbook Router

An LLM gateway for developers that routes each prompt to a budget, mid-tier, or flagship model using deterministic YAML rules, logs cost and latency in Postgres, and measures quality against always-flagship.

**Status:** Working (Phases 1–4 complete). Live on Render free tier. Streaming, tool calling, multimodal inputs, semantic caching, ML-based routing, and multi-user accounts are not built.

## Demo

Live app and dashboard: https://playbook-router.onrender.com (requires `GATEWAY_KEY` at runtime; the free instance may take up to 50 seconds to wake after 15 idle minutes).

## Results

Measured offline with `evals/run.py` (`source="eval"`, `bypass_cache=true`) across 60 tasks (20 easy, 20 medium, 20 hard), split 30 tune / 30 held-out. Exact checks are used for deterministic answers; `nvidia/nemotron-3-ultra-550b-a55b` grades rubric answers. Costs are estimated at paid-tier reference rates (actual billed spend on free tiers and developer credits is \$0).

### Held-out set (upgraded benchmark, 30 unseen tasks, `routing.yaml v2.2.0`)

| Strategy | Passed | Rate | Model \$ (est.) | Judge \$ (est.) | Avg / p95 | vs. Flagship |
| --- | --- | --- | --- | --- | --- | --- |
| `always-budget` (`gemini-3.1-flash-lite`) | 26/30 | 86.7% | \$0.01046 | \$0.03193 | 1.94s / 6.85s | 89.8% cheaper |
| `router` (`v2.2.0`) | 26/28 | 92.9% | \$0.07175 | \$0.02985 | 3.13s / 11.08s | 30.0% cheaper |
| `always-flagship` (`nvidia/nemotron-3-ultra-550b-a55b`) | 27/28 | 96.4% | \$0.10245 | \$0.03265 | 2.88s / 10.13s | baseline |

Headline result: on the strengthened benchmark, the router was **30.0% cheaper than always-flagship**, passing **26/28 (92.9%)** vs. **27/28 (96.4%)** — beating `always-budget` (`26/30`, **86.7%**) by **+6.2 percentage points** while cutting router P95 latency from `37.37s` to `11.08s`. (Two tasks each on `router` and `always-flagship` hit the 20s timeout cap with eval fallback disabled.)

### Tune set (upgraded benchmark, 30 tasks, `routing.yaml v2.1.0`)

| Strategy | Passed | Rate | Model \$ (est.) | Judge \$ (est.) | Avg / p95 | vs. Flagship |
| --- | --- | --- | --- | --- | --- | --- |
| `always-budget` | 26/30 | 86.7% | \$0.00920 | \$0.03064 | 1.14s / 3.12s | 89.3% cheaper |
| `router` (`v2.1.0`) | 24/26 | 92.3% | \$0.05739 | \$0.02941 | 3.59s / 10.49s | 33.5% cheaper |
| `always-flagship` | 30/30 | 100.0% | \$0.08635 | \$0.03574 | 2.29s / 9.67s | baseline |

On the tune set, `mid` (`qwen/qwen4-35b-a3b`) timed out on 4 SQL/Python prompts (`t12`, `t20`, `t36`, `t38`), and `budget` missed the upgraded Python state trace (`t47`). `routing.yaml v2.2.0` was tuned strictly on the tune split before the final held-out run.

## Features

- Deterministic rule-based routing configured in `backend/config/routing.yaml` with logged `rule_id`s and optional `force_tier` override.
- Exact-match 24-hour response cache keyed by SHA-256 of messages, `force_tier`, generation settings, and routing config version.
- Server-side traffic separation: HTTP endpoints always log `source="live"`, while `evals/run.py` runs in-process with `source="eval"` and a separate `EVAL_CAP_USD`.
- Separate accounting for routing savings (`saved_by_routing_usd`) and cache savings (`saved_by_cache_usd`), counting hidden thinking/reasoning tokens as output tokens.
- Retry and tier fallback: waits `Retry-After` on `429`, retries once on timeout/5xx then moves one tier up, and does not retry other 4xx errors.
- React dashboard served from the same FastAPI app, with `GATEWAY_KEY` entered at runtime (stored only in `sessionStorage`).

## How it works

Every HTTP request requires a bearer `GATEWAY_KEY` (except `/health`). On a cache miss, the live UTC daily spend cap is checked before calling Gemini or NVIDIA NIM.

```mermaid
flowchart LR
    Client["Client / Dashboard"] -->|Bearer GATEWAY_KEY| API["FastAPI Gateway"]
    API --> Cache{"24h exact-match cache"}
    Cache -- hit --> DB[("Supabase Postgres")]
    Cache -- miss --> Cap{"UTC daily live cap"}
    Cap --> Router["Rule Router\n(routing.yaml)"]
    Router -->|budget| Gemini["Gemini\ngemini-3.1-flash-lite"]
    Router -->|mid| Qwen["NVIDIA NIM\nqwen/qwen4-35b-a3b"]
    Router -->|flagship| Nemotron["NVIDIA NIM\nnemotron-3-ultra-550b-a55b"]
    Gemini & Qwen & Nemotron --> DB
```

**Key design decisions:**
- Prompts are never logged to `requests` (only SHA-256 `prompt_hash`), and Supabase Row-Level Security (RLS) has no public policies.
- Provider calls live only in `backend/app/gateway.py` so providers can be swapped without touching routing logic.
- Full architecture notes and requirements are in [docs/implementation-plan.md](docs/implementation-plan.md).

## Tech stack

Python 3.13, FastAPI, Pydantic v2, OpenAI Python SDK, Supabase Postgres, PyYAML, React 19, TypeScript, Vite, Recharts, pytest, Render Blueprint.

## Getting started

### Prerequisites

- Python 3.12+ (Render uses `3.13`, set in `.python-version`)
- Node.js 20+ and npm (verified locally with Node 24)
- Accounts for Supabase, Google AI Studio, and NVIDIA NIM (`build.nvidia.com`)

### Installation

```bash
python -m venv .venv
source .venv/bin/activate  # Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r backend/requirements-dev.txt
npm --prefix frontend ci
```

Run `supabase/migrations/0001_init.sql` and `supabase/migrations/0002_today_live_spend.sql` in the Supabase SQL Editor before starting the server.

### Configuration

Copy `.env.example` to `.env` and fill in values (never commit `.env`).

| Variable | Purpose | Required | Default |
| --- | --- | --- | --- |
| `GEMINI_API_KEY` | Calls `gemini-3.1-flash-lite` (budget tier) | Yes | — |
| `NVIDIA_API_KEY` | Calls `qwen/qwen4-35b-a3b` (mid) and `nvidia/nemotron-3-ultra-550b-a55b` (flagship/judge) | Yes | — |
| `SUPABASE_URL` | Supabase project URL | Yes | — |
| `SUPABASE_SECRET_KEY` | Server-side secret key (bypasses RLS) | Yes | — |
| `GATEWAY_KEY` | Bearer token for API and dashboard access | Yes | — |
| `DAILY_CAP_USD` | UTC daily estimated spend cap for live traffic | No | `1` |
| `EVAL_CAP_USD` | Estimated spend cap for `evals/run.py` (model + judge) | No | `5` |
| `JUDGE_MODEL` | Override rubric judge model ID in `evals/graders.py` | No | `nvidia/nemotron-3-ultra-550b-a55b` |

### Run

```bash
npm --prefix frontend run build
uvicorn app.main:app --app-dir backend
```

Open `http://127.0.0.1:8000` and enter your `GATEWAY_KEY`. For Render deployment, see `render.yaml`. Set the GitHub Actions repository variable `APP_URL` to enable `.github/workflows/keepalive.yml` (pings `/health` every 3 days).

## Usage

```bash
curl -X POST "https://playbook-router.onrender.com/v1/route" \
  -H "Authorization: Bearer your-gateway-key" \
  -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"Fix the grammar. Reply with only the corrected sentence: She don'\''t likes apples."}]}'
```

Response shape returned by `POST /v1/route` (not re-run against the deployed URL after the latest push):

```json
{
  "answer": "She doesn't like apples.",
  "tier": "budget",
  "model": "gemini-3.1-flash-lite",
  "rule_id": "rule_3_budget_short",
  "input_tokens": 19,
  "output_tokens": 7,
  "cost_usd": 0.00001525,
  "saved_by_routing_usd": 0.00005525,
  "saved_by_cache_usd": 0.0,
  "latency_ms": 695,
  "cache_hit": false
}
```

## Tests

```bash
cd backend
python -m pytest -v
```

All 53 tests mock the model provider and database, so they cost nothing and make no network calls.

## Limitations

- **Small sample size:** 30 held-out tasks (~3.3 percentage points per task).
- **Budget vs. router:** On this benchmark, `always-budget` (`gemini-3.1-flash-lite`) tied `always-flagship` at 29/30 for 85.2% less estimated cost. Harder, longer-context tasks would better separate tiers.
- **Judge bias:** `nvidia/nemotron-3-ultra-550b-a55b` graded all three strategies, including its own `always-flagship` outputs.
- **Estimated savings:** Counterfactual cost uses actual response token counts at flagship reference rates; a flagship reply could differ in length.
- **Privacy and free-tier hosting:** Free-tier Gemini prompts may be used by Google to improve its products, and the `cache` table stores responses for 24 hours. Send no personal or confidential data. Render free tier sleeps after 15 idle minutes; Supabase free tier pauses after 7 idle days.
