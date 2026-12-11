-- TAMARIBA: private incident reports. Run once in Supabase SQL Editor.
create table if not exists public.tamariba_reports (
  id uuid primary key,
  created_at timestamptz not null default now(),
  reviewed boolean not null default false,
  payload jsonb not null
);
alter table public.tamariba_reports enable row level security;
revoke all on table public.tamariba_reports from anon, authenticated;
grant select, insert, update, delete on table public.tamariba_reports to service_role;
create index if not exists tamariba_reports_created_at_idx on public.tamariba_reports(created_at desc);
notify pgrst, 'reload schema';
