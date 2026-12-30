create table requests (
  id bigint generated always as identity primary key,
  time timestamptz not null default now(),
  source text not null check (source in ('live', 'eval')),
  prompt_hash text not null,
  tier text not null,
  model text not null,
  response_model text,
  reason text not null,
  input_tokens integer,
  output_tokens integer,
  cost_usd numeric(12, 6),
  saved_by_routing_usd numeric(12, 6),
  saved_by_cache_usd numeric(12, 6),
  latency_ms integer,
  cache_hit boolean not null default false,
  status text not null check (status in ('ok', 'error')),
  error text
);
create index requests_source_time on requests (source, time);

create table cache (
  key text primary key,
  response text not null,
  model text not null,
  input_tokens integer,
  output_tokens integer,
  expires_at timestamptz not null
);

create table eval_runs (
  id bigint generated always as identity primary key,
  time timestamptz not null default now(),
  config_version text not null,
  strategy text not null
);

create table eval_results (
  run_id bigint not null references eval_runs (id) on delete cascade,
  task_id text not null,
  model text not null,
  passed boolean not null,
  score numeric,
  cost_usd numeric(12, 6),
  judge_cost_usd numeric(12, 6),
  latency_ms integer,
  primary key (run_id, task_id)
);

-- Row-level security with no policies: only the backend's secret key gets in.
alter table requests enable row level security;
alter table cache enable row level security;
alter table eval_runs enable row level security;
alter table eval_results enable row level security;

grant all on requests, cache, eval_runs, eval_results to service_role;
