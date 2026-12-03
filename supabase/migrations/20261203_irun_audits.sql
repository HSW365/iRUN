create table if not exists irun_audits (
  id uuid primary key default gen_random_uuid(),
  url text not null,
  name text,
  email text not null,
  stage text,
  budget text,
  ip text,
  score int,
  report jsonb,
  created_at timestamptz not null default now()
);
alter table irun_audits enable row level security; -- no policies: service role only
