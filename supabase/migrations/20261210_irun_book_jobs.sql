-- iRun Book to Movie: owner-only jobs that adapt a book into episodes and film them. Service role only (RLS on, no policies).
create table if not exists irun_book_jobs (
  id uuid primary key default gen_random_uuid(),
  title text not null check (length(title) between 1 and 80),
  author text not null default 'Elvin Torres Sr.',
  file_path text,
  series text check (series is null or series ~ '^[a-z0-9-]{2,60}$'),
  chapters text not null default 'all',
  eps text not null default 'auto',
  aspect text not null default '9:16' check (aspect in ('9:16','16:9','both')),
  status text not null default 'queued' check (status in ('queued','adapting','ready','render_queued','rendering','failed')),
  plan jsonb,
  render_eps int[] not null default '{}',
  videos jsonb not null default '[]'::jsonb,
  progress text,
  error text,
  created_at timestamptz not null default now(),
  started_at timestamptz,
  updated_at timestamptz not null default now(),
  check (file_path is not null or series is not null)
);
create index if not exists irun_book_jobs_queue on irun_book_jobs (status, updated_at);
alter table irun_book_jobs enable row level security;
