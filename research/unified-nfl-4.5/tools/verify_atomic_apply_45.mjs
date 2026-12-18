// Local PostgreSQL-engine verification of the atomic 4.5 migration apply path.
// NOT live Supabase. PGlite PostgreSQL 19 WASM + local HMAC shim + local
// pg_cron/pg_net stubs.
//
// Proves:
//   1) Naive file-by-file apply leaves a real service_role access window
//      between migration 002 and migration 004.
//   2) The atomic script produced by live_staging.build_atomic_migration_sql()
//      runs 001-005 in one transaction and leaves service_role, anon, and
//      authenticated with no schema/table/function access to bfo_research26.
//   3) Migration 003 smoke rows roll back inside the savepoint and never persist.
//   4) If the atomic transaction fails before 004, every change rolls back:
//      no schema and no roles remain from the partial run.
//
// Run: PGLITE_SCRATCH=/path/to/scratch MIGRATIONS_DIR=.../4.5/migrations \
//      PKG_DIR=.../4.5 node verify_atomic_apply_45.mjs
import fs from 'node:fs';
import crypto from 'node:crypto';
import path from 'node:path';
import { execFileSync } from 'node:child_process';

const scratch = process.env.PGLITE_SCRATCH;
const { PGlite } = await import(scratch ? `${scratch}/node_modules/@electric-sql/pglite/dist/index.js` : '@electric-sql/pglite');
const PKG = process.env.PKG_DIR || '/workspace/chats/f08de51b29bcc5f0a44bc618/repo_unified44/research/unified-nfl-4.5';
const ROOT = process.env.MIGRATIONS_DIR || path.join(PKG, 'migrations');
const PYTHON = process.env.PYTHON || 'python3';
const RECEIPT_KEY = 'pglite-shim-receipt-key-0123456789abcdef0123456789';

const checks = [];
function check(name, ok, detail = '') {
  checks.push({ name, ok: !!ok, detail });
  console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${detail ? ' :: ' + detail : ''}`);
  if (!ok) process.exitCode = 1;
}
const sha256hex = (s) => crypto.createHash('sha256').update(s, 'utf8').digest('hex');

const atomicSql = execFileSync(PYTHON, [
  '-c',
  'import sys; sys.path.insert(0, sys.argv[1]); import live_staging; sys.stdout.write(live_staging.build_atomic_migration_sql(sys.argv[2]))',
  PKG,
  ROOT,
], { encoding: 'utf8' });

async function prelude(db) {
  await db.exec(`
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
        v_ipad := v_ipad || set_byte('\\x00'::bytea, 0, (get_byte(v_key, v_i) # 54));
        v_opad := v_opad || set_byte('\\x00'::bytea, 0, (get_byte(v_key, v_i) # 92));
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
  `);
}

async function tryQuery(db, sql, params = []) {
  try { return { ok: true, rows: (await db.query(sql, params)).rows }; }
  catch (e) { return { ok: false, message: e.message, code: e.code }; }
}

async function broadAccessReport(db) {
  const doc = (await db.query(`
    select jsonb_build_object(
      'schema_usage', jsonb_build_object(
        'service_role', has_schema_privilege('service_role', 'bfo_research26', 'USAGE'),
        'anon', has_schema_privilege('anon', 'bfo_research26', 'USAGE'),
        'authenticated', has_schema_privilege('authenticated', 'bfo_research26', 'USAGE')
      ),
      'schema_create', jsonb_build_object(
        'service_role', has_schema_privilege('service_role', 'bfo_research26', 'CREATE'),
        'anon', has_schema_privilege('anon', 'bfo_research26', 'CREATE'),
        'authenticated', has_schema_privilege('authenticated', 'bfo_research26', 'CREATE')
      ),
      'table_privileges', jsonb_build_object(
        'service_role', exists(select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace
          where n.nspname = 'bfo_research26' and c.relkind = 'r'
            and has_table_privilege('service_role', c.oid, 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER')),
        'anon', exists(select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace
          where n.nspname = 'bfo_research26' and c.relkind = 'r'
            and has_table_privilege('anon', c.oid, 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER')),
        'authenticated', exists(select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace
          where n.nspname = 'bfo_research26' and c.relkind = 'r'
            and has_table_privilege('authenticated', c.oid, 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER'))
      ),
      'function_execute', jsonb_build_object(
        'service_role', exists(select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
          where n.nspname = 'bfo_research26' and has_function_privilege('service_role', p.oid, 'EXECUTE')),
        'anon', exists(select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
          where n.nspname = 'bfo_research26' and has_function_privilege('anon', p.oid, 'EXECUTE')),
        'authenticated', exists(select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
          where n.nspname = 'bfo_research26' and has_function_privilege('authenticated', p.oid, 'EXECUTE'))
      )
    ) as r
  `)).rows[0].r;
  return doc;
}

function allFalse(doc) {
  return ['schema_usage', 'schema_create', 'table_privileges', 'function_execute'].every((section) =>
    ['service_role', 'anon', 'authenticated'].every((role) => doc[section][role] === false));
}

// --- 1) Naive file-by-file apply shows the service_role window. ---
{
  const db = new PGlite();
  await db.waitReady;
  await prelude(db);
  for (const f of ['001_bfo_research26_schema.sql', '002_bfo_research26_functions.sql']) {
    await db.exec(fs.readFileSync(path.join(ROOT, f), 'utf8'));
  }
  const mid = await broadAccessReport(db);
  check('naive apply leaves service_role schema usage + execute open after 002 before 004',
    mid.schema_usage.service_role === true && mid.function_execute.service_role === true,
    JSON.stringify({ schema_usage: mid.schema_usage.service_role, function_execute: mid.function_execute.service_role }));
  for (const f of ['004_bfo_research26_restricted_roles.sql', '005_bfo_research26_scheduler_pg_cron.sql']) {
    await db.exec(fs.readFileSync(path.join(ROOT, f), 'utf8'));
  }
  const end = await broadAccessReport(db);
  check('naive apply only closes service_role after 004 commits separately', allFalse(end));
  await db.close();
}

// --- 2) Atomic apply: one transaction, final broad-role revocation, smoke rollback. ---
{
  const db = new PGlite();
  await db.waitReady;
  await prelude(db);
  const atomicBody = atomicSql.split('\n').filter((line) => !line.trim().startsWith('--')).join('\n');
  check('atomic SQL has one outer BEGIN and one outer COMMIT',
    (atomicBody.match(/^\s*begin\s*;\s*$/gim) || []).length === 1 &&
    (atomicBody.match(/^\s*commit\s*;\s*$/gim) || []).length === 1 &&
    atomicBody.trim().toLowerCase().startsWith('begin;') &&
    atomicBody.trim().toLowerCase().endsWith('commit;'));
  await db.exec(atomicSql);
  check('atomic migration transaction committed on PostgreSQL engine', true);
  const sc = (await db.query('select bfo_research26.staging_selfcheck() as s')).rows[0].s;
  check('selfcheck reports 4.5 and all broad roles revoked',
    sc.migration_version === '4.5' && sc.service_role_schema_usage === false &&
    sc.anon_schema_usage === false && sc.authenticated_schema_usage === false && allFalse(await broadAccessReport(db)),
    JSON.stringify(sc.broad_roles_schema_usage));
  const roles = (await db.query("select rolname from pg_roles where rolname in ('bfo_research_worker','bfo_research_enqueuer') order by 1")).rows.map((r) => r.rolname);
  check('restricted worker and enqueuer roles exist after atomic commit', roles.join(',') === 'bfo_research_enqueuer,bfo_research_worker', roles.join(','));
  const tableCounts = {};
  for (const t of ['jobs', 'evidence', 'archive_cards', 'archive_receipts', 'supplements', 'audit_events', 'runtime_config', 'scheduler_config']) {
    tableCounts[t] = Number((await db.query(`select count(*)::int as c from bfo_research26.${t}`)).rows[0].c);
  }
  check('003 smoke probe rows rolled back inside the savepoint (all tables empty)',
    Object.values(tableCounts).every((c) => c === 0), JSON.stringify(tableCounts));

  await db.exec('set role service_role');
  const srSelect = await tryQuery(db, 'select count(*) from bfo_research26.jobs');
  const srRpc = await tryQuery(db, 'select bfo_research26.research_server_time() as t');
  await db.exec('reset role');
  check('service_role cannot read tables or call research RPCs after atomic apply',
    !srSelect.ok && /permission denied/i.test(srSelect.message) &&
    !srRpc.ok && /permission denied/i.test(srRpc.message), srRpc.message || '');
  await db.exec('set role anon');
  const anonSelect = await tryQuery(db, 'select count(*) from bfo_research26.jobs');
  const anonRpc = await tryQuery(db, 'select bfo_research26.research_server_time() as t');
  await db.exec('reset role');
  check('anon cannot read tables or call research RPCs after atomic apply',
    !anonSelect.ok && !anonRpc.ok, anonRpc.message || '');
  await db.exec('set role authenticated');
  const authSelect = await tryQuery(db, 'select count(*) from bfo_research26.jobs');
  const authRpc = await tryQuery(db, 'select bfo_research26.research_server_time() as t');
  await db.exec('reset role');
  check('authenticated cannot read tables or call research RPCs after atomic apply',
    !authSelect.ok && !authRpc.ok, authRpc.message || '');
  const sched = (await db.query('select bfo_research26.scheduler_selfcheck() as s')).rows[0].s;
  check('scheduler job scheduled after atomic apply', sched.job && sched.job.job_scheduled && sched.job.active);
  await db.close();
}

// --- 3) Failure before 004 rolls back the whole set (no partial grants/objects). ---
{
  const db = new PGlite();
  await db.waitReady;
  await prelude(db);
  const marker = '-- 004_bfo_research26_restricted_roles.sql';
  check('atomic SQL contains 004 marker for failure injection', atomicSql.includes(marker));
  const broken = atomicSql.replace(marker, () => "do $$ begin raise exception 'INJECTED_FAILURE_BEFORE_004'; end $$;\n" + marker);
  let failed = false;
  let message = '';
  try { await db.exec(broken); } catch (e) { failed = true; message = e.message; }
  try { await db.exec('rollback;'); } catch (e) { message += ' rollback: ' + e.message; }
  check('injected failure before 004 aborts the atomic transaction', failed && /INJECTED_FAILURE_BEFORE_004/.test(message), message.slice(0, 200));
  const schemaExists = (await db.query("select exists(select 1 from pg_namespace where nspname = 'bfo_research26') as e")).rows[0].e;
  const workerExists = (await db.query("select exists(select 1 from pg_roles where rolname = 'bfo_research_worker') as e")).rows[0].e;
  check('failed atomic migration leaves no schema and no restricted roles (no committed service_role window)',
    schemaExists === false && workerExists === false, JSON.stringify({ schemaExists, workerExists }));
  await db.close();
}

const passed = checks.filter((c) => c.ok).length;
console.log(JSON.stringify({
  engine: 'PGlite PostgreSQL 19 WASM + local HMAC shim + local pg_cron/pg_net stubs',
  live_supabase: false,
  atomic_builder: 'live_staging.build_atomic_migration_sql',
  passed, total: checks.length, checks,
}, null, 2));
