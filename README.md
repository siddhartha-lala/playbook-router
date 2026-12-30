# Playbook Router

An LLM gateway that routes each request to a **budget**, **mid-tier**, or **flagship** model using deterministic YAML rules, logs cost/latency/cache metrics in Supabase, and benchmarks whether cheaper routing preserves quality.

> **Held-out headline result (`routing.yaml v2.1.0`, 30 unseen tasks):**  
> **25.2% cheaper than always using the flagship**, at **28/30 (93.3%)** vs. **29/30 (96.7%)** quality *(within 1 task of flagship; costs estimated at paid-tier reference rates)*.

## Architecture

```mermaid
flowchart LR
    Client["Client / React Dashboard"] -->|Bearer GATEWAY_KEY| API["FastAPI Gateway"]
    API --> Cache{"Exact-match cache\n(24h TTL, SHA-256)"}
    Cache -- hit --> LogHit["Log request\n(cost=0, saved_by_cache)"]
    LogHit --> Client
    Cache -- miss --> Cap{"UTC daily live cap\n(live traffic only)"}
    Cap --> Router["Deterministic Router\n(config/routing.yaml)"]
    Router -->|budget| Gemini["Gemini API\ngemini-3.1-flash-lite"]
    Router -->|mid| Qwen["NVIDIA NIM\nqwen/qwen4-35b-a3b"]
    Router -->|flagship| Nemotron["NVIDIA NIM\nnemotron-3-ultra-550b-a55b"]
    Gemini & Qwen & Nemotron --> Cost["Cost & savings math\n(incl. thinking tokens)"]
    Cost --> DB[("Supabase Postgres\nRLS enabled")]
    Cost --> Client
    Eval["evals/run.py\n(source=eval, bypass_cache=true)"] --> Router
```

All HTTP endpoints record `source = 'live'`. Only `evals/run.py`, calling `service.run()` in-process, records `source = 'eval'`, so benchmark runs never trip the live daily cap or skew live dashboard metrics.

## Active Tiers (Side-by-Side Gemini + NVIDIA NIM)

| Tier | Provider | Model | Ref. Price (per 1M in / out) | Why |
|---|---|---|---|---|
| **Budget** | Gemini (`GEMINI_API_KEY`) | `gemini-3.1-flash-lite` | \$0.25 / \$1.50 | 500 RPD free tier, fast (~0.5–1.5s), strong on structured & simple tasks |
| **Mid** | NVIDIA NIM (`NVIDIA_API_KEY`) | `qwen/qwen4-35b-a3b` | \$0.50 / \$2.00 | Avoids Gemini's 20 RPD cap on Flash; distinct model family |
| **Flagship** | NVIDIA NIM (`NVIDIA_API_KEY`) | `nvidia/nemotron-3-ultra-550b-a55b` | \$1.50 / \$6.00 | Avoids Gemini's 20 RPD cap on Hydrogen; fast 550B MoE |

Hidden thinking/reasoning tokens are counted as billable output tokens (`total_tokens - prompt_tokens`). Actual billed spend on Gemini's free tier and NVIDIA NIM developer credits is **\$0**, so savings are *estimated* at paid-tier reference rates.

## Benchmark Results

Evaluated offline with `bypass_cache=true`, `source="eval"`, and `nvidia/nemotron-3-ultra-550b-a55b` as the rubric judge (exact checks used wherever answers are deterministic).

### Held-out set (`--set heldout`, 30 unseen tasks, `v2.1.0`)

| Strategy | Passed | Rate | Model \$ (est.) | Judge \$ (est.) | vs. Flagship |
|---|---|---|---|---|---|
| `always-budget` | 29/30 | 96.7% | \$0.01273 | \$0.03709 | 85.2% cheaper |
| **`router` (v2.1.0)** | **28/30** | **93.3%** | **\$0.06416** | **\$0.04144** | **25.2% cheaper** |
| `always-flagship` | 29/30 | 96.7% | \$0.08575 | \$0.04732 | baseline |

### Tune set baseline (`--set tune`, 30 tasks, untuned `v2.0.0`)

| Strategy | Passed | Rate | Model \$ (est.) | Judge \$ (est.) | vs. Flagship |
|---|---|---|---|---|---|
| `always-budget` | 28/30 | 93.3% | \$0.01313 | \$0.03754 | 83.9% cheaper |
| `router` (v2.0.0) | 24/30 | 80.0% | \$0.06840 | \$0.04324 | 16.2% cheaper |
| `always-flagship` | 30/30 | 100.0% | \$0.08161 | \$0.04091 | baseline |

**What tuning fixed:** On the tune set, `mid` (`qwen/qwen4-35b-a3b`) caused 5 of the 6 router misses, and `t18` (a SQL race-condition prompt) missed escalation. `routing.yaml v2.1.0` added concurrency/SQL-fix terms and broadened short low-risk `budget` signals (without ever inspecting held-out tasks).

## Endpoints

All endpoints except `/health` require `Authorization: Bearer <GATEWAY_KEY>`.

- `POST /v1/route` — accepts `messages`, optional `force_tier`, and `bypass_cache`; returns `answer`, `tier`, `model`, `rule_id`, tokens, `cost_usd`, `saved_by_routing_usd`, `saved_by_cache_usd`, `latency_ms`, and `cache_hit`.
- `POST /v1/chat/completions` — OpenAI-compatible alias (ignores `model`, rejects `stream: true` with `400`), returning routing metadata in `X-Router-*` headers.
- `GET /v1/stats` — live traffic only (`source = 'live'`), reporting `saved_by_routing_usd` and `saved_by_cache_usd` separately.
- `GET /v1/evals` — grouped eval runs and per-difficulty breakdowns.
- `GET /health` — lightweight Supabase read check (pinged every 3 days by `.github/workflows/keepalive.yml`).
- `/` — built React 19 + Recharts dashboard. `GATEWAY_KEY` is entered at runtime (stored only in `sessionStorage`), never bundled into frontend code.

## Run Locally

```bash
# Backend
python3.13 -m venv .venv && . .venv/bin/activate
pip install -r backend/requirements-dev.txt
cd backend && python -m pytest -v

# Frontend dev server (proxies /v1 and /health to :8000)
npm --prefix frontend ci
npm --prefix frontend run dev

# Build single-service bundle served by FastAPI
npm --prefix frontend run build
uvicorn app.main:app --app-dir backend
```

## Deploy (Render Blueprint)

1. Run `supabase/migrations/0001_init.sql` in the Supabase SQL Editor (RLS enabled, no public policies).
2. Copy `.env.example` to `.env` for local runs, or set these env vars in Render:
   - `GEMINI_API_KEY`, `NVIDIA_API_KEY`, `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, `GATEWAY_KEY`, `MID_MODEL`
3. Deploy via `render.yaml` (`pip install -r backend/requirements.txt && npm --prefix frontend ci && npm --prefix frontend run build`).
4. Set GitHub Actions variable `APP_URL` to your Render URL so `.github/workflows/keepalive.yml` keeps Supabase awake.

## Known Limits

- **Small eval sample:** 30 held-out tasks (~3.3 points per task). Counts are reported alongside percentages.
- **Budget vs. router:** On this benchmark, `always-budget` (`gemini-3.1-flash-lite`) tied `always-flagship` at 29/30 for 85.2% less estimated cost. Harder, longer-context prompts would better separate the tiers.
- **Judge bias:** `nvidia/nemotron-3-ultra-550b-a55b` graded all 3 strategies including its own `always-flagship` outputs; see `evals/graders.py` and the 20-item hand-check process.
- **Estimated savings:** Counterfactual cost uses the actual response's token counts at flagship reference rates; a flagship reply could be shorter or longer.
- **Privacy & free-tier hosting:** Free-tier Gemini prompts may be used by Google to improve its products, and the `cache` table stores responses for 24h — send no personal or confidential data. Render free tier sleeps after 15 idle minutes; Supabase free tier pauses after 7 idle days.
- **Not included:** Streaming, tool calling, multimodal inputs, semantic caching, ML-based routing, or multi-user auth.
