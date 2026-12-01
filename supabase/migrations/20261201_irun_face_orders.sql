-- iRun Talking Faces: paid video packs and their render jobs. Service role only (RLS on, no policies).
create table if not exists irun_face_packs (
  id uuid primary key default gen_random_uuid(),
  key text not null default replace(gen_random_uuid()::text, '-', ''),
  name text not null check (length(name) between 2 and 80),
  email text not null check (length(email) <= 254),
  videos int not null check (videos > 0),
  amount_cents int not null check (amount_cents >= 0),
  ref text not null,
  status text not null default 'pending' check (status in ('pending','sent','paid','rejected')),
  created_at timestamptz not null default now(),
  paid_at timestamptz
);
create table if not exists irun_face_jobs (
  id uuid primary key default gen_random_uuid(),
  pack_id uuid not null references irun_face_packs(id) on delete cascade,
  script jsonb not null,
  face_prompt text,
  photo_path text,
  consent boolean not null default false,
  brand text,
  accent text,
  link text,
  status text not null default 'queued' check (status in ('queued','rendering','done','failed')),
  video_url text,
  error text,
  created_at timestamptz not null default now(),
  started_at timestamptz,
  finished_at timestamptz
);
create index if not exists irun_face_jobs_queue on irun_face_jobs (status, created_at);
alter table irun_face_packs enable row level security;
alter table irun_face_jobs enable row level security;
