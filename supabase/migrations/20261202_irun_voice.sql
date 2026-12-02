-- AI voice sales caller: South Jersey contractors (B2B only)
create table if not exists irun_voice_leads (
  id bigserial primary key,
  name text not null,
  phone text not null unique,
  category text,
  city text,
  source text default 'osm',
  status text not null default 'new', -- new, calling, called, interested, declined, dnc, skipped
  attempts int not null default 0,
  line_type text,
  last_called_at timestamptz,
  call_sid text,
  outcome text,
  notes text,
  created_at timestamptz not null default now()
);
create table if not exists irun_voice_calls (
  id bigserial primary key,
  lead_id bigint references irun_voice_leads(id) on delete cascade,
  call_sid text,
  turns jsonb not null default '[]',
  outcome text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create unique index if not exists irun_voice_calls_lead on irun_voice_calls(lead_id);
create table if not exists irun_voice_dnc (
  phone text primary key,
  reason text,
  created_at timestamptz not null default now()
);
alter table irun_voice_leads enable row level security;
alter table irun_voice_calls enable row level security;
alter table irun_voice_dnc enable row level security;
