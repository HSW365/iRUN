-- iRun Edit Studio: owner-only timeline renders (editor.html -> irun-edit function -> engine/edit_jobs.py).
-- Service role only (RLS on, no policies).
create table if not exists irun_edit_jobs (
  id uuid primary key default gen_random_uuid(),
  title text not null check (length(title) between 1 and 80),
  spec jsonb not null,
  status text not null default 'queued' check (status in ('queued','rendering','done','failed')),
  pct int not null default 0 check (pct between 0 and 100),
  progress text,
  outputs jsonb not null default '[]'::jsonb,
  error text,
  created_at timestamptz not null default now(),
  started_at timestamptz,
  updated_at timestamptz not null default now()
);
create index if not exists irun_edit_jobs_queue on irun_edit_jobs (status, updated_at);
alter table irun_edit_jobs enable row level security;

-- Private bucket for the owner's raw footage, photos and audio (signed uploads from the Edit Studio).
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('irun-edit', 'irun-edit', false, 524288000,
        array['video/mp4','video/quicktime','video/webm','video/x-matroska','video/x-m4v',
              'image/jpeg','image/png','image/webp',
              'audio/mpeg','audio/mp3','audio/wav','audio/x-wav','audio/wave','audio/mp4','audio/x-m4a','audio/m4a',
              'audio/aac','audio/ogg'])
on conflict (id) do update set file_size_limit = excluded.file_size_limit, allowed_mime_types = excluded.allowed_mime_types;
