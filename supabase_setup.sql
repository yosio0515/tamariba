-- Run only in the dedicated TAMARIBA Supabase project.
create table if not exists public.tamariba_residents (
  id bigint generated always as identity primary key,
  login_id text unique not null,
  nickname text not null,
  avatar integer not null check (avatar between 0 and 7),
  password_hash text not null,
  recovery_hash text not null
);
create table if not exists public.tamariba_sessions (
  token_hash text primary key,
  resident_id bigint not null references public.tamariba_residents(id) on delete cascade,
  expires_at timestamptz not null
);
alter table public.tamariba_residents enable row level security;
alter table public.tamariba_sessions enable row level security;
revoke all on public.tamariba_residents, public.tamariba_sessions from anon, authenticated;
grant select, insert, update, delete on public.tamariba_residents, public.tamariba_sessions to service_role;
grant usage, select on sequence public.tamariba_residents_id_seq to service_role;
