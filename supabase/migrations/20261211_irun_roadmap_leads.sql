-- Growth Roadmap lead magnet (roadmap.html): one row per owner who unlocks their stage plan.
create table if not exists irun_roadmap_leads (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  email text not null,
  business text,
  phone text,
  stage int not null check (stage between 1 and 6),
  bottleneck text,
  answers jsonb,
  source text,
  ip text,
  created_at timestamptz not null default now()
);
create index if not exists irun_roadmap_leads_created on irun_roadmap_leads (created_at desc);
create index if not exists irun_roadmap_leads_email on irun_roadmap_leads (email);
alter table irun_roadmap_leads enable row level security; -- no policies: service role only
