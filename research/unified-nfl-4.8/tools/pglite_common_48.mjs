// Shared PGlite prelude for Research 4.8 local PostgreSQL-engine checks.
// NOT live Supabase. Local HMAC shim + pg_cron/pg_net stubs with deliberately
// broad pre-008 net grants so migration 008 isolation can be proven.
import {
  PRELUDE as PRELUDE47, snapshotArchive, tableCounts, tryQuery,
} from '../../unified-nfl-4.7/tools/pglite_common_47.mjs';

export { snapshotArchive, tryQuery };
export const RECEIPT_KEY = 'pglite-shim-receipt-key-0123456789abcdef0123456789';
export const ATT_KEY_ID = 'research48-verifier-v1';
export const ATT_KEY = 'pglite-test-attestation-key-0123456789abcdef0123456789';

export const PRELUDE = PRELUDE47 + `
  -- Correct local HMAC-SHA256 shim (fixed zero block + standard ipad/opad).
  create or replace function extensions.hmac(p_data bytea, p_key bytea, p_type text)
  returns bytea language plpgsql immutable strict as $$
  declare
    v_key bytea; v_block bytea; v_ipad bytea; v_opad bytea; v_i integer;
  begin
    if p_type <> 'sha256' then raise exception 'unsupported hmac type'; end if;
    v_key := p_key;
    if length(v_key) > 64 then v_key := sha256(v_key); end if;
    v_block := decode(repeat('00', 64), 'hex');
    v_key := v_key || substring(v_block from 1 for 64 - length(v_key));
    v_ipad := v_block; v_opad := v_block;
    for v_i in 0..63 loop
      v_ipad := set_byte(v_ipad, v_i, get_byte(v_key, v_i) # 54);
      v_opad := set_byte(v_opad, v_i, get_byte(v_key, v_i) # 92);
    end loop;
    return sha256(v_opad || sha256(v_ipad || p_data));
  end $$;
  create role bfo_research_worker nologin noinherit;
  create role bfo_research_enqueuer nologin noinherit;
  -- Deliberately excessive pre-008 pg_net grants for broad and research roles.
  grant usage, create on schema net to public, anon, authenticated, service_role, authenticator, bfo_research_worker, bfo_research_enqueuer;
  grant all on all tables in schema net to public, anon, authenticated, service_role, authenticator, bfo_research_worker, bfo_research_enqueuer;
  grant all on all sequences in schema net to public, anon, authenticated, service_role, authenticator, bfo_research_worker, bfo_research_enqueuer;
  grant execute on function net.http_post(text, jsonb, jsonb, jsonb, integer) to public, anon, authenticated, service_role, authenticator, bfo_research_worker, bfo_research_enqueuer;
  create or replace function net.http_get(url text)
  returns bigint language sql as $$ select 1::bigint $$;
  create or replace function net.http_delete(url text)
  returns bigint language sql as $$ select 1::bigint $$;
  create table net.http_request_queue(id bigserial primary key, url text);
  grant execute on all functions in schema net to public, anon, authenticated, service_role, authenticator, bfo_research_worker, bfo_research_enqueuer;
`;

export async function tableCounts48(db) {
  const base = await tableCounts(db);
  const extra = ['prefreeze_inputs', 'prefreeze_bundles', 'publication_bindings',
    'research48_attestation_keys'];
  for (const t of extra) {
    const exists = (await db.query(
      `select to_regclass('bfo_research26.${t}') is not null as ok`
    )).rows[0].ok;
    base[t] = exists
      ? Number((await db.query(`select count(*)::int as c from bfo_research26.${t}`)).rows[0].c)
      : 0;
  }
  return base;
}

export async function roleState48(db) {
  return (await db.query(`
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
      'new_tables_rls', (select coalesce(jsonb_object_agg(c.relname, c.relrowsecurity), '{}'::jsonb)
        from pg_class c join pg_namespace n on n.oid = c.relnamespace
        where n.nspname = 'bfo_research26'
          and c.relname in ('prefreeze_inputs','prefreeze_bundles','publication_bindings','research48_attestation_keys')),
      'new_tables_select', jsonb_build_object(
        'worker', exists(select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace
          where n.nspname = 'bfo_research26' and c.relname in ('prefreeze_inputs','prefreeze_bundles','publication_bindings','research48_attestation_keys')
            and has_table_privilege('bfo_research_worker', c.oid, 'SELECT')),
        'enqueuer', exists(select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace
          where n.nspname = 'bfo_research26' and c.relname in ('prefreeze_inputs','prefreeze_bundles','publication_bindings','research48_attestation_keys')
            and has_table_privilege('bfo_research_enqueuer', c.oid, 'SELECT')),
        'anon', exists(select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace
          where n.nspname = 'bfo_research26' and c.relname in ('prefreeze_inputs','prefreeze_bundles','publication_bindings','research48_attestation_keys')
            and has_table_privilege('anon', c.oid, 'SELECT')),
        'authenticated', exists(select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace
          where n.nspname = 'bfo_research26' and c.relname in ('prefreeze_inputs','prefreeze_bundles','publication_bindings','research48_attestation_keys')
            and has_table_privilege('authenticated', c.oid, 'SELECT')),
        'service_role', exists(select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace
          where n.nspname = 'bfo_research26' and c.relname in ('prefreeze_inputs','prefreeze_bundles','publication_bindings','research48_attestation_keys')
            and has_table_privilege('service_role', c.oid, 'SELECT'))),
      'source_manifest_rls', coalesce((select relrowsecurity from pg_class c join pg_namespace n on n.oid = c.relnamespace
        where n.nspname = 'bfo_research26' and c.relname = 'source_manifest'), false),
      'source_manifest_select', jsonb_build_object(
        'worker', has_table_privilege('bfo_research_worker', 'bfo_research26.source_manifest', 'SELECT'),
        'enqueuer', has_table_privilege('bfo_research_enqueuer', 'bfo_research26.source_manifest', 'SELECT'),
        'anon', has_table_privilege('anon', 'bfo_research26.source_manifest', 'SELECT'),
        'authenticated', has_table_privilege('authenticated', 'bfo_research26.source_manifest', 'SELECT'),
        'service_role', has_table_privilege('service_role', 'bfo_research26.source_manifest', 'SELECT')),
      'guard46_present', (select count(*)::int from pg_proc p join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'bfo_research26' and p.proname in ('guard46_job','guard46_evidence','guard46_card')),
      'guard47_present', (select count(*)::int from pg_proc p join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'bfo_research26' and p.proname in ('guard47_source_ok','guard47_evidence','guard47_card')),
      'guard48_present', (select count(*)::int from pg_proc p join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'bfo_research26' and p.proname like 'guard48_%'),
      'guard48_execute', jsonb_build_object(
        'worker', exists(select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
          where n.nspname = 'bfo_research26' and p.proname like 'guard48_%'
            and has_function_privilege('bfo_research_worker', p.oid, 'EXECUTE')),
        'enqueuer', exists(select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
          where n.nspname = 'bfo_research26' and p.proname like 'guard48_%'
            and has_function_privilege('bfo_research_enqueuer', p.oid, 'EXECUTE')),
        'anon', exists(select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
          where n.nspname = 'bfo_research26' and p.proname like 'guard48_%'
            and has_function_privilege('anon', p.oid, 'EXECUTE')),
        'authenticated', exists(select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
          where n.nspname = 'bfo_research26' and p.proname like 'guard48_%'
            and has_function_privilege('authenticated', p.oid, 'EXECUTE')),
        'service_role', exists(select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
          where n.nspname = 'bfo_research26' and p.proname like 'guard48_%'
            and has_function_privilege('service_role', p.oid, 'EXECUTE'))),
      'pgnet_schema_usage', jsonb_build_object(
        'anon', has_schema_privilege('anon', 'net', 'USAGE'),
        'authenticated', has_schema_privilege('authenticated', 'net', 'USAGE'),
        'service_role', has_schema_privilege('service_role', 'net', 'USAGE'),
        'worker', has_schema_privilege('bfo_research_worker', 'net', 'USAGE'),
        'enqueuer', has_schema_privilege('bfo_research_enqueuer', 'net', 'USAGE'),
        'authenticator', has_schema_privilege('authenticator', 'net', 'USAGE')),
      'pgnet_schema_create', jsonb_build_object(
        'anon', has_schema_privilege('anon', 'net', 'CREATE'),
        'authenticated', has_schema_privilege('authenticated', 'net', 'CREATE'),
        'service_role', has_schema_privilege('service_role', 'net', 'CREATE'),
        'worker', has_schema_privilege('bfo_research_worker', 'net', 'CREATE'),
        'enqueuer', has_schema_privilege('bfo_research_enqueuer', 'net', 'CREATE'),
        'authenticator', has_schema_privilege('authenticator', 'net', 'CREATE')),
      'pgnet_function_execute', jsonb_build_object(
        'anon', exists(select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
          where n.nspname = 'net' and has_function_privilege('anon', p.oid, 'EXECUTE')),
        'authenticated', exists(select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
          where n.nspname = 'net' and has_function_privilege('authenticated', p.oid, 'EXECUTE')),
        'service_role', exists(select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
          where n.nspname = 'net' and has_function_privilege('service_role', p.oid, 'EXECUTE')),
        'worker', exists(select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
          where n.nspname = 'net' and has_function_privilege('bfo_research_worker', p.oid, 'EXECUTE')),
        'enqueuer', exists(select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
          where n.nspname = 'net' and has_function_privilege('bfo_research_enqueuer', p.oid, 'EXECUTE')),
        'authenticator', exists(select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
          where n.nspname = 'net' and has_function_privilege('authenticator', p.oid, 'EXECUTE'))),
      'pgnet_table_access', jsonb_build_object(
        'anon', exists(select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace
          where n.nspname = 'net' and c.relkind in ('r','p','v','m','S')
            and has_table_privilege('anon', c.oid, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')),
        'authenticated', exists(select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace
          where n.nspname = 'net' and c.relkind in ('r','p','v','m','S')
            and has_table_privilege('authenticated', c.oid, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')),
        'service_role', exists(select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace
          where n.nspname = 'net' and c.relkind in ('r','p','v','m','S')
            and has_table_privilege('service_role', c.oid, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')),
        'worker', exists(select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace
          where n.nspname = 'net' and c.relkind in ('r','p','v','m','S')
            and has_table_privilege('bfo_research_worker', c.oid, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')),
        'enqueuer', exists(select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace
          where n.nspname = 'net' and c.relkind in ('r','p','v','m','S')
            and has_table_privilege('bfo_research_enqueuer', c.oid, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'))),
      'pgnet_schema_owner', (select pg_get_userbyid(nspowner) from pg_namespace where nspname = 'net'),
      'pgnet_function_owners', (select coalesce(jsonb_agg(distinct pg_get_userbyid(p.proowner)), '[]'::jsonb)
        from pg_proc p join pg_namespace n on n.oid = p.pronamespace where n.nspname = 'net'),
      'wrapper_definer', (select p.prosecdef from pg_proc p join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'bfo_research26' and p.proname = 'scheduler48_pgnet_post'),
      'wrapper_nargs', (select p.pronargs from pg_proc p join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'bfo_research26' and p.proname = 'scheduler48_pgnet_post'),
      'wrapper_owner', (select pg_get_userbyid(p.proowner) from pg_proc p join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'bfo_research26' and p.proname = 'scheduler48_pgnet_post'),
      'wrapper_api_execute', jsonb_build_object(
        'anon', has_function_privilege('anon', 'bfo_research26.scheduler48_pgnet_post()', 'EXECUTE'),
        'authenticated', has_function_privilege('authenticated', 'bfo_research26.scheduler48_pgnet_post()', 'EXECUTE'),
        'service_role', has_function_privilege('service_role', 'bfo_research26.scheduler48_pgnet_post()', 'EXECUTE'),
        'worker', has_function_privilege('bfo_research_worker', 'bfo_research26.scheduler48_pgnet_post()', 'EXECUTE'),
        'enqueuer', has_function_privilege('bfo_research_enqueuer', 'bfo_research26.scheduler48_pgnet_post()', 'EXECUTE')),
      'cron_command', (select j.command from cron.job j where j.jobname = 'bfo_research26-worker-tick')
    ) as r
  `)).rows[0].r;
}
