create table public.irun_enterprise_deals (
 email text primary key references public.irun_sales_leads(email) on delete cascade,
 product text not null check (product in ('QUEENEE','CALLTWIN','ESTIMATES365','SECURED365','Custom AI','Enterprise bundle')),
 stage text not null default 'research' check (stage in ('research','qualified','meeting','proposal','won','lost')),
 need text not null default '', authority text not null default '', budget text not null default '', timing text not null default '',
 scope text not null default '', meeting_at timestamptz, meeting_confirmed boolean not null default false,
 next_action text not null default '', next_due date,
 proposed_value numeric(12,2) not null default 0 check (proposed_value >= 0),
 collected_value numeric(12,2) not null default 0 check (collected_value >= 0 and collected_value <= proposed_value),
 contract_ref text not null default '',
 updated_at timestamptz not null default now(),
 check (stage in ('research','lost') or (length(trim(need))>0 and length(trim(authority))>0 and length(trim(budget))>0 and length(trim(timing))>0)),
 check (stage <> 'meeting' or (meeting_confirmed and meeting_at is not null)),
 check (stage not in ('proposal','won') or (proposed_value > 0 and length(trim(scope))>0)),
 check (stage <> 'won' or length(trim(contract_ref))>0),
 check (stage = 'won' or collected_value = 0)
);
alter table public.irun_enterprise_deals enable row level security;
revoke all on public.irun_enterprise_deals from public, anon, authenticated;
grant select, insert, update, delete on public.irun_enterprise_deals to service_role;