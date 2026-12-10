-- Token-protected write path for the hourly refresh (run after schema.sql).
--
-- The refresh runs in Vivek's Claude session, which holds no Supabase service key.
-- It calls these functions with the public anon key plus a long random token.
-- Only the token's SHA-256 hash is stored here. To issue a token:
--   python -c "import secrets,hashlib;t=secrets.token_urlsafe(40);print(t);print(hashlib.sha256(t.encode()).hexdigest())"
--   insert into private.ingest_tokens (hash, label) values ('<hash>', 'hourly refresh');
-- To revoke: delete from private.ingest_tokens where label = 'hourly refresh';

create schema if not exists private;
revoke all on schema private from public, anon, authenticated;

create table if not exists private.ingest_tokens (
  hash       text primary key,
  label      text,
  created_at timestamptz not null default now()
);

create or replace function private.check_token(token text) returns void
language plpgsql security definer set search_path = '' as $$
begin
  if token is null or not exists (
      select 1 from private.ingest_tokens
      where hash = encode(pg_catalog.sha256(convert_to(token, 'UTF8')), 'hex')) then
    raise exception 'not allowed' using errcode = '42501';
  end if;
end $$;

-- One hourly refresh: swap trucks, save meta/sync, log the run. All or nothing.
-- Refuses to drop a truck id (team ticks hang off ids) unless listed in allow_removed.
create or replace function public.ingest_refresh(token text, loads jsonb, meta jsonb,
    summary text default '', allow_removed text[] default '{}') returns integer
language plpgsql security definer set search_path = '' as $$
declare gone text[]; n integer;
begin
  perform private.check_token(token);
  select coalesce(array_agg(l.id order by l.id), '{}') into gone
  from public.loads l
  where l.id not in (select e->>'id' from jsonb_array_elements(loads) e)
    and not (l.id = any(allow_removed));
  if array_length(gone, 1) > 0 then
    raise exception 'truck ids would be removed: %', array_to_string(gone, ', ');
  end if;
  n := public.replace_loads(loads);
  insert into public.docs (collection, id, data, updated_by) values ('meta', 'sync', meta, 'refresh')
    on conflict (collection, id) do update set data = excluded.data, updated_by = excluded.updated_by;
  insert into public.sync_log (ok, source, trucks, summary) values (true, 'refresh', n, left(summary, 2000));
  return n;
end $$;

-- A refresh that failed before it could save: still recorded.
create or replace function public.ingest_failure(token text, error text) returns void
language plpgsql security definer set search_path = '' as $$
begin
  perform private.check_token(token);
  insert into public.sync_log (ok, source, error) values (false, 'refresh', left(error, 2000));
end $$;

-- Saved email extracts between runs (pipeline/state/*.json).
create or replace function public.ingest_state(token text, files jsonb) returns integer
language plpgsql security definer set search_path = '' as $$
declare n integer;
begin
  perform private.check_token(token);
  insert into public.pipeline_state (name, data)
  select f.key, f.value from jsonb_each(files) f
  on conflict (name) do update set data = excluded.data, updated_at = now();
  get diagnostics n = row_count;
  return n;
end $$;

revoke all on function private.check_token(text) from public, anon, authenticated;
revoke all on function public.ingest_refresh(text, jsonb, jsonb, text, text[]) from public, authenticated;
revoke all on function public.ingest_failure(text, text) from public, authenticated;
revoke all on function public.ingest_state(text, jsonb) from public, authenticated;
grant execute on function public.ingest_refresh(text, jsonb, jsonb, text, text[]) to anon, service_role;
grant execute on function public.ingest_failure(text, text) to anon, service_role;
grant execute on function public.ingest_state(text, jsonb) to anon, service_role;
