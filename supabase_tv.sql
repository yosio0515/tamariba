create table if not exists public.tamariba_tv_state (
 id text primary key,
 payload jsonb not null default '{}'::jsonb,
 updated_at timestamptz not null default now()
);
alter table public.tamariba_tv_state enable row level security;
revoke all on public.tamariba_tv_state from anon, authenticated;
grant select, insert, update, delete on public.tamariba_tv_state to service_role;
insert into public.tamariba_tv_state(id) values ('main') on conflict (id) do nothing;
notify pgrst, 'reload schema';
