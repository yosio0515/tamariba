alter table public.tamariba_residents add column if not exists appearance jsonb not null default '{}'::jsonb;
notify pgrst, 'reload schema';
