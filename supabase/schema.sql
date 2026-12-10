-- Warehouse & Logistics dashboard: Supabase schema.
-- Only the server (service role key) touches these tables. Row level security is on
-- with no policies, so the public anon key can read or write nothing.

-- Trucks: one row per truck on the board, rebuilt by every hourly refresh.
create table if not exists public.loads (
  id            text primary key,
  pickup_date   date,
  delivery_date date,
  data          jsonb not null,
  updated_at    timestamptz not null default now()
);
create index if not exists loads_pickup_date_idx on public.loads (pickup_date);

-- Team data, kept as documents grouped by collection (same layout as the first board):
--   status/<truck id>     received / shipped ticks, arrival times, follow-ups
--   edits/<truck id>      manual changes to times, carriers, Nashua appointments
--   deleted/<truck id>    trucks removed from the board (owner can restore)
--   lateclear/<truck id>  late flags the owner cleared
--   access/editors        { people: { email: {by, at} } }  who may edit
--   lists/carriers        { names: [...] }
--   meta/sync             last refresh, recent changes, review list
create table if not exists public.docs (
  collection text not null check (collection in
    ('meta','status','edits','deleted','admin','access','lists','lateclear','weeks')),
  id         text not null check (id ~ '^[A-Za-z0-9._:\-]{1,200}$'),
  data       jsonb not null,
  updated_at timestamptz not null default now(),
  updated_by text,
  primary key (collection, id)
);

-- Every data refresh, health check and server error.
create table if not exists public.sync_log (
  id          bigserial primary key,
  started_at  timestamptz,
  finished_at timestamptz not null default now(),
  ok          boolean not null,
  source      text not null default 'refresh',   -- refresh | health | web
  trucks      integer,
  summary     text,
  error       text
);
create index if not exists sync_log_finished_idx on public.sync_log (finished_at desc);

-- People who have signed in (for names on ticks and the User rights search).
create table if not exists public.app_users (
  email      text primary key,
  name       text,
  oid        text,
  last_login timestamptz
);

-- The refresh's saved email extracts (pipeline/state/*.json), so they survive between runs.
create table if not exists public.pipeline_state (
  name       text primary key,
  data       jsonb not null,
  updated_at timestamptz not null default now()
);

alter table public.loads          enable row level security;
alter table public.docs           enable row level security;
alter table public.sync_log       enable row level security;
alter table public.app_users      enable row level security;
alter table public.pipeline_state enable row level security;

create or replace function public.touch_updated_at() returns trigger
language plpgsql set search_path = '' as $$
begin new.updated_at := now(); return new; end $$;

drop trigger if exists docs_touch on public.docs;
create trigger docs_touch before update on public.docs
  for each row execute function public.touch_updated_at();

-- Swap the whole truck list in one transaction. Refuses an empty list or duplicate ids,
-- so a broken refresh can never blank the board.
create or replace function public.replace_loads(payload jsonb) returns integer
language plpgsql security invoker set search_path = '' as $$
declare n integer;
begin
  if jsonb_typeof(payload) <> 'array' or jsonb_array_length(payload) = 0 then
    raise exception 'replace_loads: empty or not a list';
  end if;
  if (select count(distinct e->>'id') from jsonb_array_elements(payload) e)
     <> jsonb_array_length(payload)
     or exists (select 1 from jsonb_array_elements(payload) e where coalesce(e->>'id','') = '') then
    raise exception 'replace_loads: missing or duplicate truck ids';
  end if;
  delete from public.loads where true;
  insert into public.loads (id, pickup_date, delivery_date, data)
  select e->>'id',
         nullif(e->>'pickup_date','')::date,
         nullif(e->>'delivery_date','')::date,
         e
  from jsonb_array_elements(payload) e;
  get diagnostics n = row_count;
  return n;
end $$;

revoke all on function public.replace_loads(jsonb) from public, anon, authenticated;
grant execute on function public.replace_loads(jsonb) to service_role;
