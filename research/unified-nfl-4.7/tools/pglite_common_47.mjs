// Shared PGlite prelude for Research 4.7 local PostgreSQL-engine checks.
// NOT live Supabase. Local HMAC shim + local pg_cron/pg_net stubs.
export const RECEIPT_KEY = 'pglite-shim-receipt-key-0123456789abcdef0123456789';
export const PRELUDE = `
  create role anon nologin;
  create role authenticated nologin;
  create role service_role nologin;
  create role authenticator nologin;
  create schema extensions;
  create or replace function extensions.hmac(p_data bytea, p_key bytea, p_type text)
  returns bytea language plpgsql immutable strict as $$
  declare
    v_key bytea; v_ipad bytea := ''::bytea; v_opad bytea := ''::bytea; v_i integer;
  begin
    if p_type <> 'sha256' then raise exception 'unsupported hmac type'; end if;
    v_key := p_key;
    if length(v_key) > 64 then v_key := sha256(v_key); end if;
    v_key := v_key || decode(repeat('00', 64 - length(v_key)), 'hex');
    for v_i in 0..63 loop
      v_ipad := v_ipad || set_byte('\\\\x00'::bytea, 0, (get_byte(v_key, v_i) # 54));
      v_opad := v_opad || set_byte('\\\\x00'::bytea, 0, (get_byte(v_key, v_i) # 92));
    end loop;
    return sha256(v_opad || sha256(v_ipad || p_data));
  end $$;
  create schema vault;
  create table vault.decrypted_secrets(name text primary key, decrypted_secret text);
  insert into vault.decrypted_secrets(name, decrypted_secret)
    values ('bfo_research26_receipt_key', '${RECEIPT_KEY}');
  create schema cron;
  create table cron.job(jobid bigserial primary key, jobname text unique, schedule text, command text, active boolean default true);
  create or replace function cron.schedule(p_name text, p_schedule text, p_command text)
  returns bigint language plpgsql as $$
  declare v_id bigint;
  begin
    insert into cron.job(jobname, schedule, command, active) values (p_name, p_schedule, p_command, true)
    on conflict (jobname) do update set schedule = excluded.schedule, command = excluded.command, active = true
    returning jobid into v_id;
    return v_id;
  end $$;
  create or replace function cron.unschedule(p_jobid bigint)
  returns boolean language plpgsql as $$ begin delete from cron.job where jobid = p_jobid; return found; end $$;
  create schema net;
  create table net._sent(id bigserial primary key, url text, body jsonb, headers jsonb, timeout_ms integer);
  create table net._http_response(id bigint primary key, status_code integer, timed_out boolean);
  create or replace function net.http_post(url text, body jsonb, params jsonb, headers jsonb, timeout_milliseconds integer)
  returns bigint language plpgsql as $$
  declare v_id bigint;
  begin
    insert into net._sent(url, body, headers, timeout_ms) values (url, body, headers, timeout_milliseconds) returning id into v_id;
    return v_id;
  end $$;
`;

export async function tryQuery(db, sql, params = []) {
  try { return { ok: true, rows: (await db.query(sql, params)).rows }; }
  catch (e) { return { ok: false, message: e.message, code: e.code }; }
}

export async function snapshotArchive(db) {
  const tables = [
    ['jobs', 'id'], ['evidence', 'id'], ['archive_cards', 'id'],
    ['archive_receipts', 'receipt_id'], ['supplements', 'id'], ['audit_events', 'id'],
  ];
  const out = {};
  for (const [table, order] of tables) {
    const rows = (await db.query(`select to_jsonb(t) as r from bfo_research26.${table} t order by ${order}`)).rows.map((x) => x.r);
    out[table] = { count: rows.length, rows };
  }
  return out;
}

export async function tableCounts(db) {
  const out = {};
  for (const t of ['jobs', 'evidence', 'archive_cards', 'archive_receipts', 'supplements',
                   'audit_events', 'runtime_config', 'scheduler_config']) {
    out[t] = Number((await db.query(`select count(*)::int as c from bfo_research26.${t}`)).rows[0].c);
  }
  return out;
}

export async function roleState(db) {
  const doc = (await db.query(`
    select jsonb_build_object(
      'worker_rpcs', (select coalesce(jsonb_agg(p.proname order by p.proname), '[]'::jsonb)
        from pg_proc p join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'bfo_research26' and has_function_privilege('bfo_research_worker', p.oid, 'EXECUTE')),
      'enqueuer_rpcs', (select coalesce(jsonb_agg(p.proname order by p.proname), '[]'::jsonb)
        from pg_proc p join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'bfo_research26' and has_function_privilege('bfo_research_enqueuer', p.oid, 'EXECUTE')),
      'anon_rpcs', (select count(*) from pg_proc p join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'bfo_research26' and has_function_privilege('anon', p.oid, 'EXECUTE')),
      'authenticated_rpcs', (select count(*) from pg_proc p join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'bfo_research26' and has_function_privilege('authenticated', p.oid, 'EXECUTE')),
      'service_role_rpcs', (select count(*) from pg_proc p join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'bfo_research26' and has_function_privilege('service_role', p.oid, 'EXECUTE')),
      'schema_usage', jsonb_build_object(
        'worker', has_schema_privilege('bfo_research_worker', 'bfo_research26', 'USAGE'),
        'enqueuer', has_schema_privilege('bfo_research_enqueuer', 'bfo_research26', 'USAGE'),
        'anon', has_schema_privilege('anon', 'bfo_research26', 'USAGE'),
        'authenticated', has_schema_privilege('authenticated', 'bfo_research26', 'USAGE'),
        'service_role', has_schema_privilege('service_role', 'bfo_research26', 'USAGE')),
      'schema_create', jsonb_build_object(
        'worker', has_schema_privilege('bfo_research_worker', 'bfo_research26', 'CREATE'),
        'enqueuer', has_schema_privilege('bfo_research_enqueuer', 'bfo_research26', 'CREATE'),
        'anon', has_schema_privilege('anon', 'bfo_research26', 'CREATE'),
        'authenticated', has_schema_privilege('authenticated', 'bfo_research26', 'CREATE'),
        'service_role', has_schema_privilege('service_role', 'bfo_research26', 'CREATE')),
      'table_access', jsonb_build_object(
        'worker', exists(select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace
          where n.nspname = 'bfo_research26' and c.relkind = 'r'
            and has_table_privilege('bfo_research_worker', c.oid, 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER')),
        'enqueuer', exists(select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace
          where n.nspname = 'bfo_research26' and c.relkind = 'r'
            and has_table_privilege('bfo_research_enqueuer', c.oid, 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER')),
        'service_role', exists(select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace
          where n.nspname = 'bfo_research26' and c.relkind = 'r'
            and has_table_privilege('service_role', c.oid, 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER')),
        'anon', exists(select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace
          where n.nspname = 'bfo_research26' and c.relkind = 'r'
            and has_table_privilege('anon', c.oid, 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER')),
        'authenticated', exists(select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace
          where n.nspname = 'bfo_research26' and c.relkind = 'r'
            and has_table_privilege('authenticated', c.oid, 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER'))),
      'source_manifest_rls', coalesce((select relrowsecurity from pg_class c join pg_namespace n on n.oid = c.relnamespace
        where n.nspname = 'bfo_research26' and c.relname = 'source_manifest'), false),
      'source_manifest_select', jsonb_build_object(
        'worker', has_table_privilege('bfo_research_worker', 'bfo_research26.source_manifest', 'SELECT'),
        'enqueuer', has_table_privilege('bfo_research_enqueuer', 'bfo_research26.source_manifest', 'SELECT'),
        'anon', has_table_privilege('anon', 'bfo_research26.source_manifest', 'SELECT'),
        'authenticated', has_table_privilege('authenticated', 'bfo_research26.source_manifest', 'SELECT'),
        'service_role', has_table_privilege('service_role', 'bfo_research26.source_manifest', 'SELECT')),
      'guard47_execute', jsonb_build_object(
        'worker', has_function_privilege('bfo_research_worker', 'bfo_research26.guard47_source_ok(text,text,bigint,text,jsonb)', 'EXECUTE')
          or has_function_privilege('bfo_research_worker', 'bfo_research26.guard47_evidence()', 'EXECUTE')
          or has_function_privilege('bfo_research_worker', 'bfo_research26.guard47_card()', 'EXECUTE'),
        'enqueuer', has_function_privilege('bfo_research_enqueuer', 'bfo_research26.guard47_source_ok(text,text,bigint,text,jsonb)', 'EXECUTE')
          or has_function_privilege('bfo_research_enqueuer', 'bfo_research26.guard47_evidence()', 'EXECUTE')
          or has_function_privilege('bfo_research_enqueuer', 'bfo_research26.guard47_card()', 'EXECUTE'),
        'anon', has_function_privilege('anon', 'bfo_research26.guard47_source_ok(text,text,bigint,text,jsonb)', 'EXECUTE'),
        'authenticated', has_function_privilege('authenticated', 'bfo_research26.guard47_source_ok(text,text,bigint,text,jsonb)', 'EXECUTE'),
        'service_role', has_function_privilege('service_role', 'bfo_research26.guard47_source_ok(text,text,bigint,text,jsonb)', 'EXECUTE')),
      'guard46_present', (select count(*)::int from pg_proc p join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'bfo_research26' and p.proname in ('guard46_job','guard46_evidence','guard46_card')),
      'guard47_present', (select count(*)::int from pg_proc p join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'bfo_research26' and p.proname in ('guard47_source_ok','guard47_evidence','guard47_card'))
    ) as r
  `)).rows[0].r;
  return doc;
}
