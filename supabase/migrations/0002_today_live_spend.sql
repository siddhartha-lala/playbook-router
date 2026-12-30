-- Aggregate today's UTC live spend in Postgres so PostgREST's 1,000-row cap cannot truncate spend cap checks.
create or replace function today_live_spend_usd(p_start_utc timestamptz)
returns numeric
language sql
stable
security definer
set search_path = public
as $$
  select coalesce(sum(cost_usd), 0)
  from requests
  where source = 'live'
    and time >= p_start_utc;
$$;

revoke all on function today_live_spend_usd(timestamptz) from public, anon, authenticated;
grant execute on function today_live_spend_usd(timestamptz) to service_role;
