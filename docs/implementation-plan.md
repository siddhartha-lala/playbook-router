# Playbook Router: implementation and build plan

Status: Approved (ready for Phase 1)

## Goal

A deployed LLM gateway that sends each task to a budget, mid-tier or flagship model, records cost and latency, and measures whether the cheaper choice kept quality. It is a portfolio project that should produce one defensible number: "X% cheaper than always using the flagship, at Y quality."

## Scope

In: one chat endpoint (`/v1/route`) plus a thin OpenAI-compatible alias (`/v1/chat/completions`), rule-based routing with logged rule IDs, exact-match cache, request logging (separating live and eval traffic), daily live spend cap + separate eval budget cap, offline eval runner, dashboard, deployment, and a keep-alive cron for Supabase.

Out (for now): streaming, tool calling, images and audio, semantic (similar-question) cache, ML-based router, user accounts, several providers at once.

## Requirements

- R1: `POST /v1/route` accepts messages (plus optional `force_tier` and `bypass_cache`) and returns the answer, tier, model, `rule_id`/routing reason, tokens, cost and latency. A thin `POST /v1/chat/completions` alias accepts standard OpenAI chat payloads and returns routing metadata in response headers. It ignores the `model` field and rejects `stream: true` with a 400. Headers: `X-Router-Tier`, `X-Router-Model`, `X-Router-Rule`, `X-Router-Cost-USD`, `X-Router-Cache-Hit`.
- R2: Rules choose the tier deterministically and log the exact `rule_id`. The caller can force a tier. The same input always picks the same tier.
- R3: Every request is logged, including failures, tagged with `source` (`live` or `eval`), which only server-side code sets, so eval runs never skew live dashboard metrics.
- R4: A repeated identical live request is served from cache with no model call (`cost_usd = 0`). Cache entries expire after 24 hours (`expires_at > now()`). Eval runs pass `bypass_cache = true` by default.
- R5: Every endpoint except `/health` requires a gateway key. The provider key never reaches the browser.
- R6: New live model calls stop once the current UTC day's live spend reaches `DAILY_CAP_USD` (default $1). Eval runs enforce their own separate budget cap (`EVAL_CAP_USD`, default $5) in `evals/run.py`, which calls the router code directly and counts judge calls towards the cap.
- R7: An eval run compares three strategies on the same tasks: always-budget, always-flagship, and this router (the Arena `arena-auto` baseline is dropped after switching to Gemini's free tier).
- R8: A dashboard shows live spend, counterfactual savings, latency, tier mix, cache hit rate and eval results.
- R9: The app is reachable at a public URL, with `/health` running a lightweight DB check (reading one row) pinged periodically so Supabase does not auto-pause.

## Tech stack

Use latest stable releases on repo initialization and lock them with `uv.lock` / `requirements.txt` and `package-lock.json`.

| Layer | Choice | Why | Alternative rejected |
|---|---|---|---|
| Backend | Python 3.13, FastAPI, Pydantic v2 | Typed, automatic API docs | Node: less practice in the Python AI stack |
| Model access | `openai` Python SDK pointed at Gemini free tier (`https://generativelanguage.googleapis.com/v1beta/openai/`) + NVIDIA NIM (`https://integrate.api.nvidia.com/v1`) | `budget`: `gemini-3.1-flash-lite` (500 RPD free); `mid`: `qwen/qwen4-35b-a3b`; `flagship`: `nvidia/nemotron-3-ultra-550b-a55b` (avoids Gemini's 20 RPD cap on Flash/Hydrogen) | Gemini-only: 20 RPD cap on Flash & Hydrogen blocked evals; Arena API: requires paid balance |
| Database | Supabase Postgres via `supabase` Python client | Already familiar | SQLite: lost on free-host restarts |
| Frontend | React 19, TypeScript, Vite, Recharts | Small and standard | Next.js: server rendering not needed |
| Tests | pytest, httpx | Standard for FastAPI | |
| Hosting | One Render free web service serving the API and the built frontend | One URL, no CORS setup | Two services: more to configure |

## Design

```
client -> auth -> cache lookup (skipped if bypass_cache) --hit--> log (cost=0) -> response
                      | miss
                      v
             spend cap (live: UTC daily cap / eval: runner cap) -> router -> Arena API -> cost calc -> log + cache -> response
```

The HTTP API always records `source = live`. Only `evals/run.py`, calling the router in-process, records `eval`.

**Routing rules** (kept in `config/routing.yaml`, so tuning needs no code change; every match logs its `rule_id` in `requests.reason`):

1. `rule_0_forced`: A forced tier wins.
2. `rule_1_long_input` / `rule_2_code_debug` / `rule_2_multi_step`: Flagship when input exceeds the configured length threshold, when a code signal (code fences/backticks, language names, or stack-trace tokens) appears alongside debugging or architecture/design words, or when explicit multi-step reasoning keywords appear.
3. `rule_3_budget_short`: Budget for short inputs without code signals asking to classify, extract, reformat or fix grammar.
4. `rule_4_default_mid`: Everything else goes to mid.

On a 429, wait as `Retry-After` says and retry the same tier (all keys share one limit). On a timeout or 5xx, retry once, then try the next tier up. Do not retry other 4xx errors. If the flagship still fails, return a 502. Log every attempt.

**Cost:** token counts from the response multiplied by **paid-tier reference prices** in `config/models.yaml` (`gemini-3.1-flash-lite`: \$0.25/\$1.50, `gemini-3-flash-preview`: \$0.50/\$3.00, `gemini-4-hydrogen`: \$1.50/\$7.50 per 1M input/output tokens). Actual billed spend on the free tier is \$0, so cost and counterfactual savings are *estimated* at paid-tier rates. Counterfactual savings are the same token counts priced at the flagship rate, minus estimated cost (for `cache_hit = true`, `cost_usd = 0` and counterfactual savings use the cached token counts). The eval run gives the measured quality comparison.

Record the model that actually answered. For `arena-auto`, price that model; if it has no price in `config/models.yaml`, stop with an error. Report "saved by routing" (live calls) and "saved by cache" (cache hits) separately.

**Cache key:** SHA-256 hash of the messages, forced tier, generation settings and routing config version.

**Data model**

- `requests`: id, time, source (`live` | `eval`), prompt_hash, tier, model, reason (`rule_id`), input_tokens, output_tokens, response_model, cost_usd, saved_by_routing_usd, saved_by_cache_usd, latency_ms, cache_hit, status, error — indexed on `(source, time)` for fast UTC daily cap and `/v1/stats` queries.
- `cache`: key (primary key), response, model, input_tokens, output_tokens, expires_at
- `eval_runs`: id, time, config_version, strategy
- `eval_results`: run_id, task_id, model, passed, score, cost_usd, judge_cost_usd, latency_ms

Row-level security is on with no public policies. Only the backend reads and writes using the secret key. Full prompts are not logged. The cache does hold responses, so use no personal or confidential data.

**Endpoints:** `/v1/route`, `/v1/chat/completions`, `/v1/stats` (filters `source = 'live'`), `/v1/evals`, `/health` (reads one row from Supabase).

**Layout**

```
backend/app/          main.py, service.py, router.py, gateway.py, cache.py, costs.py, db.py, auth.py
backend/config/       routing.yaml, models.yaml
backend/tests/
evals/                tasks.jsonl, run.py, graders.py
frontend/src/
supabase/migrations/
.github/workflows/    keepalive.yml
```

**Secrets (environment variables):** `GEMINI_API_KEY`, `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, `GATEWAY_KEY`, `DAILY_CAP_USD`, `EVAL_CAP_USD`.

> **Free-tier trade-offs (Gemini API):**
> - Google may use free-tier content to improve its products, so send no personal or confidential data.
> - Savings figures are estimated at paid-tier rates (actual spend is \$0).
> - `arena-auto` comparison is removed.
> - Gemini models grading Gemini answers can have self-preference bias; hand-check more judge scores (or use Groq's free tier as an optional cross-family judge in Phase 2).
> - Free-tier rate limits may slow eval runs.

## Build schedule (about 37 hours, 4 weeks)

### Phase 1, week 1 (11 h): one request goes end to end, deployed
Covers: R1, R3, R5, R9
- [x] Experiment first: call `/v1/models` and one chat completion on Gemini API free tier (`scripts/check_models.py`). Confirmed token counts on `gemini-3.1-flash-lite` (`4 in / 9 out / 13 total`) and `gemini-3-flash-preview` (`4 in / 9 out / 25 total` — includes 12 thinking tokens, so Phase 2 cost math should verify how thinking tokens are counted). `gemini-4-hydrogen` is listed on the key but timed out (>25s / >60s); re-test before Phase 2 or use `gemini-3.8-flash` as top tier.
- [x] Project skeleton, `.env.example`, `.gitignore`, locked dependencies
- [x] Supabase SQL migration for `requests`, `cache`, `eval_runs`, `eval_results` (with RLS enabled and `(source, time)` index)
- [x] `/v1/route` + thin `/v1/chat/completions` alias with a fixed mid-tier model, auth, logging, and `/health` (reads one row)
- [x] Draft 20 eval tasks
- [x] Deploy to Render (`https://playbook-router.onrender.com`) and set up `.github/workflows/keepalive.yml` to ping `/health` every 3 days *(reminder: set `APP_URL` repo variable on GitHub)*

Verify: a `curl` to `/v1/route` and `/v1/chat/completions` on the public URL returns an answer and adds a row in `requests`; without the key it returns 401.

### Phase 2, week 2 (10 h): routing and a baseline
Covers: R2, R6, R7
- [x] Router (`config/routing.yaml` with explicit `rule_id`s and code-signal check for Rule 2), `config/models.yaml`, cost/savings calculation (using `total_tokens - prompt_tokens` to include thinking tokens), retry and fallback, UTC daily live spend cap
- [x] Unit tests for every rule (including "fix grammar" vs. "fix Python bug" edge cases), the spend cap, and cost maths (29/29 passing)
- [x] 40 more eval tasks, making 60 in total, 20 per difficulty level: 30 for tuning, 30 held out
- [x] Eval runner (`evals/run.py`) with `source="eval"`, `bypass_cache=true`, separate `EVAL_CAP_USD` guard, exact checks where possible, and a rubric judge (`evals/graders.py`)
- [x] Run the three strategies on the tuning set (`evals/results/20261230T084049Z_tune.jsonl`)

Verify: `pytest` passes; `python evals/run.py --set tune` prints cost and pass rate for each strategy without hitting the live daily cap or polluting live stats.

### Phase 3, week 3 (7 h): tune and cache
Covers: R4, R7
- [x] Hand-check 20 judge scores against your own (artifact generated in `phase3_judge_handcheck.md` — ready for your final Agree/Disagree check)
- [x] Adjust `config/routing.yaml` using the tuning set only (`v2.1.0`, guided by logged `rule_id`s: fixed `t18` escalation to flagship and shifted simple short tasks from `mid` to `budget`)
- [x] Add exact-match cache with 24h TTL (`expires_at > now()`) and `cache_hit` logging (`cost_usd = 0`)
- [x] Run the held-out set once and record the result (`evals/results/20261230T091245Z_heldout.jsonl` — router: 28/30 [93.3%], 25.2% cheaper than always-flagship 29/30 [96.7%])

Verify: an identical second live request shows `cache_hit=true` and zero cost; eval runs bypass cache; held-out results are saved.

### Phase 4, week 4 (9 h): dashboard and write-up
Covers: R8, R9
- [x] `/v1/stats` (live traffic only, the two savings figures separate) and `/v1/evals`
- [x] Dashboard with the gateway key entered at runtime, not built into the code
- [x] README with architecture diagram, held-out results, limits and setup guide
- [x] Redeploy (pushed to `main`, Render Blueprint builds `frontend/dist` and serves both API + dashboard)

Verify: dashboard totals match a direct database query on `source = 'live'`; a fresh browser can use the public URL with the key.

If time runs short, cut chart polish and the demo recording. Keep the evals.

## Testing

Unit tests for routing rules (including code vs. grammar edge cases), cost/savings maths, cache keys, and the UTC daily cap. API tests with the model call mocked, so they cost nothing. The eval runner is the only test that spends money.

## Risks

| Risk | How to reduce it |
|---|---|
| Arena API is new, and its docs page does not describe usage or cost fields | Phase 1 experiment. Keep model calls in `gateway.py` so another provider can replace it |
| Judge scores are unreliable or favour the judge's own model family | Exact checks where possible, hand-check 20 scores, use a judge from a different family than the tiers it mostly grades |
| 30 held-out tasks is a small sample (one task is about 3 points) | Report counts with percentages; add tasks if time allows |
| Spend on eval runs or tripping the live daily cap | Separate `EVAL_CAP_USD`, estimate before each run, cache eval outputs locally if iterating on graders, keep a balance limit |
| Render free service sleeps after 15 idle minutes; Supabase free project pauses after 7 idle days | GitHub Actions cron pings `/health` every 3 days to keep Supabase awake. GitHub disables schedules in public repos after 60 days without activity, so check it before a demo or use an external uptime monitor; warm Render too |

## Success measure

On the held-out set, the router costs less than always-flagship and passes within 2 tasks of it. The savings figure is reported as measured, whatever it is.

## Assumptions and open questions

1. You have an Arena API key with funds, and about $10 to $20 is acceptable for development and evals (to be verified against model prices in Phase 1).
2. You have 8 to 10 hours a week.
3. Free hosting is fine.
4. Eval tasks are made-up or public examples, with no personal or confidential data.
5. It is a single-user demo, not a multi-customer service.
