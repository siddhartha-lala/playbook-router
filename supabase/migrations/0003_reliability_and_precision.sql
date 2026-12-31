begin;

alter table public.cache
  add column tier text,
  add column finish_reason text,
  add column config_version text,
  add column created_at timestamptz not null default now();
create index cache_expiry on public.cache (expires_at);

-- Historical attempts cannot be regrouped reliably. Treat each as a final row.
alter table public.requests
  add column request_id uuid,
  add column attempt_number integer check (attempt_number >= 0),
  add column is_final boolean not null default true,
  add column provider text,
  add column total_latency_ms integer,
  alter column cost_usd type numeric(14,8),
  alter column saved_by_routing_usd type numeric(14,8),
  alter column saved_by_cache_usd type numeric(14,8);
create unique index requests_one_final on public.requests (request_id) where is_final;

alter table public.eval_runs
  add column status text check (status in ('running','completed','failed')),
  add column expected_tasks integer check (expected_tasks > 0);
alter table public.eval_results
  alter column cost_usd type numeric(14,8),
  alter column judge_cost_usd type numeric(14,8);

-- Charge the UTC day the attempt started. Uncertain outcomes retain their
-- holds for that day. An RPC failure must never implicitly release a hold.
create table public.live_budget_holds (
  request_id uuid not null,
  attempt_number integer not null check (attempt_number > 0),
  started_at timestamptz not null default clock_timestamp(),
  amount_usd numeric(14,8) not null check (amount_usd > 0),
  primary key (request_id, attempt_number)
);
alter table public.live_budget_holds enable row level security;
revoke all on public.live_budget_holds from public, anon, authenticated;
create index live_budget_hold_time on public.live_budget_holds (started_at);

create function public.reserve_live_budget(
  p_request_id uuid, p_attempt integer, p_amount numeric, p_cap numeric
) returns boolean language plpgsql security definer set search_path = '' as $$
declare
  day_start timestamptz;
  started timestamptz;
  spent numeric;
  held numeric;
begin
  if p_amount is null or p_cap is null or p_amount <= 0 or p_cap <= 0
     or p_cap >= 'Infinity'::numeric or p_amount <> round(p_amount, 8) then
    return false;
  end if;
  -- One short transaction lock for the single gateway. No lock spans a model call.
  perform pg_advisory_xact_lock(759048, 3);
  started := clock_timestamp();
  day_start := date_trunc('day', started, 'UTC');
  select coalesce(sum(cost_usd), 0) into spent from public.requests
    where source = 'live' and time >= day_start;
  select coalesce(sum(amount_usd), 0) into held from public.live_budget_holds
    where started_at >= day_start;
  if spent + held + p_amount > p_cap then return false; end if;
  insert into public.live_budget_holds (request_id, attempt_number, started_at, amount_usd)
    values (p_request_id, p_attempt, started, p_amount);
  return true;
end;
$$;

-- Replace a hold with its actual spend in the same transaction as logging.
create function public.finalize_live_budget(p_row jsonb)
returns boolean language plpgsql security definer set search_path = '' as $$
declare
  r public.requests;
  started timestamptz;
begin
  r := jsonb_populate_record(null::public.requests, p_row);
  if r.cost_usd is null or r.cost_usd < 0 then return false; end if;
  perform pg_advisory_xact_lock(759048, 3);
  delete from public.live_budget_holds
    where request_id = r.request_id and attempt_number = r.attempt_number
    returning started_at into started;
  if not found then return false; end if;
  insert into public.requests (
    time, source, request_id, attempt_number, is_final, provider, prompt_hash,
    tier, model, reason, response_model, input_tokens, output_tokens, cost_usd,
    saved_by_routing_usd, saved_by_cache_usd, latency_ms, total_latency_ms, status
  ) values (
    started, 'live', r.request_id, r.attempt_number, true, r.provider, r.prompt_hash,
    r.tier, r.model, r.reason, r.response_model, r.input_tokens, r.output_tokens,
    r.cost_usd, r.saved_by_routing_usd, r.saved_by_cache_usd, r.latency_ms,
    r.total_latency_ms, 'ok'
  );
  return true;
end;
$$;

create function public.release_live_budget(p_request_id uuid, p_attempt integer)
returns boolean language plpgsql security definer set search_path = '' as $$
begin
  perform pg_advisory_xact_lock(759048, 3);
  delete from public.live_budget_holds
    where request_id = p_request_id and attempt_number = p_attempt;
  return found;
end;
$$;

-- Inspect unresolved attempts before cleanup. Match IDs to finalization logs:
-- select request_id, attempt_number, started_at, amount_usd
-- from public.live_budget_holds order by started_at;
-- Allow time for in-flight requests, e.g. UTC midnight minus one hour.
create function public.purge_expired_live_budget_holds(p_before timestamptz)
returns bigint language plpgsql security definer set search_path = '' as $$
declare
  removed bigint;
begin
  if p_before is null or p_before > date_trunc('day', clock_timestamp(), 'UTC') then
    raise exception 'Cutoff must be at or before the start of the current UTC day'
      using errcode = '22023';
  end if;
  perform pg_advisory_xact_lock(759048, 3);
  delete from public.live_budget_holds where started_at < p_before;
  get diagnostics removed = row_count;
  return removed;
end;
$$;

create function public.purge_expired_cache()
returns bigint language sql security definer set search_path = '' as $$
  with expired as (
    delete from public.cache where expires_at <= now() returning 1
  ) select count(*) from expired;
$$;

revoke all on function public.reserve_live_budget(uuid,integer,numeric,numeric),
  public.finalize_live_budget(jsonb), public.release_live_budget(uuid,integer),
  public.purge_expired_live_budget_holds(timestamptz), public.purge_expired_cache()
  from public, anon, authenticated;
grant execute on function public.reserve_live_budget(uuid,integer,numeric,numeric),
  public.finalize_live_budget(jsonb), public.release_live_budget(uuid,integer),
  public.purge_expired_live_budget_holds(timestamptz), public.purge_expired_cache()
  to service_role;

commit;
