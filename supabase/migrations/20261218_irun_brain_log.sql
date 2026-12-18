-- iRun Brain: one row per AI job (which models answered, who won, how long it took). Server-only.
create table if not exists public.irun_brain_log (
  id bigint generated always as identity primary key,
  created_at timestamptz not null default now(),
  job text,
  mode text,
  winner text,
  lanes jsonb,
  ms integer,
  ok boolean,
  errors jsonb
);
alter table public.irun_brain_log enable row level security;
create index if not exists irun_brain_log_created on public.irun_brain_log (created_at desc);
