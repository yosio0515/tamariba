create table if not exists public.tamariba_tv_likes (
 video_id text not null,
 voter_key text not null,
 title text not null,
 genre text not null,
 broadcast_started_at double precision not null,
 created_at timestamptz not null default now(),
 primary key (video_id,voter_key)
);
alter table public.tamariba_tv_likes enable row level security;
revoke all on public.tamariba_tv_likes from anon, authenticated;
grant select, insert on public.tamariba_tv_likes to service_role;
notify pgrst, 'reload schema';
