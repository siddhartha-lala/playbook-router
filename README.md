# Playbook Router

LLM gateway that will route tasks by difficulty and measure cost against quality.
Plan: `docs/implementation-plan.md`. Current state: Phase 1 (fixed mid-tier model, no spend cap yet).

## Run locally
    python3.13 -m venv .venv && . .venv/bin/activate
    pip install -r backend/requirements-dev.txt
    cd backend && pytest

## Go live
1. Supabase: run `supabase/migrations/0001_init.sql` in the SQL editor.
2. Get a free Gemini API key at https://aistudio.google.com/apikey (no credit card required).
3. Copy `.env.example` to `.env` and fill in `GEMINI_API_KEY`, `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, and `GATEWAY_KEY`.
4. `python scripts/check_models.py` lists models. `python scripts/check_models.py gemini-3-flash-preview` should print an answer and token usage.
5. `uvicorn app.main:app --app-dir backend`
6. Push to GitHub, create a Render Blueprint from the repo, enter the variables.
7. In GitHub, set the repository variable `APP_URL`.
8. Check:

       curl -X POST "$APP_URL/v1/route" -H "Authorization: Bearer $GATEWAY_KEY" \
         -H "Content-Type: application/json" -d '{"messages":[{"role":"user","content":"Hello"}]}'

Free-tier Gemini prompts may be used by Google to improve its products, so send no personal or confidential data.
