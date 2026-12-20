#!/usr/bin/env node
// Local PostgreSQL-compatible verification of Pareto 3.2 custody SQL.
//
// Uses PGlite + PGliteSocketServer + pg from a scratch install, never a live
// Supabase project. Tests migration, permissions, immutability, server-side
// deadlines, exact binding checks and concurrent first-lock races over real
// PostgreSQL wire connections.
//
// Setup:
//   mkdir -p /tmp/pglite-p32 && cd /tmp/pglite-p32 && npm init -y
//   npm install @electric-sql/pglite@0.6.3 @electric-sql/pglite-socket@0.3.4 pg@8.23.1
// Run:
//   P32_NODE_MODULES=/tmp/pglite-p32/node_modules node tools/verify_p32_sql.mjs \
//     --out results/sql_security_concurrency.json
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PKG = path.resolve(HERE, '..');
const MODULES = process.env.P32_NODE_MODULES || '/tmp/pglite-p32/node_modules';
const args = process.argv.slice(2);
let outPath = null;
for (let i = 0; i < args.length; i++) {
  if (args[i] === '--out') outPath = args[i + 1];
}

const { PGlite } = await import(pathToFileURL(path.join(MODULES, '@electric-sql/pglite/dist/index.js')).href);
const { PGLiteSocketServer } = await import(pathToFileURL(path.join(MODULES, '@electric-sql/pglite-socket/dist/index.js')).href);
const pgmod = await import(pathToFileURL(path.join(MODULES, 'pg/lib/index.js')).href);
const pg = pgmod.default ?? pgmod;

const checks = [];
function check(name, pass, detail = '') {
  checks.push({ name, pass: !!pass, detail: String(detail).slice(0, 400) });
  console.log(`${pass ? 'PASS' : 'FAIL'} ${name}${detail ? ' :: ' + String(detail).slice(0, 200) : ''}`);
}
async function expectError(promise, prefix, name) {
  try {
    await promise;
    check(name, false, 'no error was raised');
  } catch (err) {
    const msg = String(err && err.message ? err.message : err);
    check(name, msg.includes(prefix), msg);
  }
}
const hex = (ch, n) => ch.repeat(n);
const H = (ch) => hex(ch, 64);
const COMMIT = hex('e', 40);
const CUTOFF16 = '2026-12-23T16:00:00Z';
const LOCK16 = '2026-12-23T15:00:00Z';
const NOW16 = '2026-12-23T15:05:00Z';
const FIELDS16 = {
  season: 2026, week: 16, attempt: H('a'), binding: H('b'), canonical: H('c'),
  lock: H('d'), commit: COMMIT, manifest: H('f'), snapshot: H('1'),
  locked: LOCK16, cutoff: CUTOFF16, collector: 'collector-test',
};
function reserveSql(fields, now, tag = '') {
  return {
    text: `select pareto32_custody.pareto32_reserve_first_lock_at(
      $1::int,$2::int,$3::text,$4::text,$5::text,$6::text,$7::text,$8::text,$9::text,
      $10::timestamptz,$11::timestamptz,$12::text,$13::timestamptz) as r`,
    values: [fields.season, fields.week, fields.attempt, fields.binding, fields.canonical,
      fields.lock, fields.commit, fields.manifest, fields.snapshot, fields.locked,
      fields.cutoff, fields.collector, now],
  };
}
function requireSql(fields, phase, now) {
  return {
    text: `select pareto32_custody.pareto32_require_binding_at(
      $1::int,$2::int,$3::text,$4::text,$5::text,$6::text,$7::text,$8::text,$9::text,
      $10::timestamptz,$11::timestamptz,$12::text,$13::text,$14::timestamptz) as r`,
    values: [fields.season, fields.week, fields.attempt, fields.binding, fields.canonical,
      fields.lock, fields.commit, fields.manifest, fields.snapshot, fields.locked,
      fields.cutoff, fields.collector, phase, now],
  };
}
function publicReserveSql(fields) {
  return {
    text: `select pareto32_custody.pareto32_reserve_first_lock(
      $1::int,$2::int,$3::text,$4::text,$5::text,$6::text,$7::text,$8::text,$9::text,
      $10::timestamptz,$11::timestamptz,$12::text) as r`,
    values: [fields.season, fields.week, fields.attempt, fields.binding, fields.canonical,
      fields.lock, fields.commit, fields.manifest, fields.snapshot, fields.locked,
      fields.cutoff, fields.collector],
  };
}
function publicRequireSql(fields, phase) {
  return {
    text: `select pareto32_custody.pareto32_require_binding(
      $1::int,$2::int,$3::text,$4::text,$5::text,$6::text,$7::text,$8::text,$9::text,
      $10::timestamptz,$11::timestamptz,$12::text,$13::text) as r`,
    values: [fields.season, fields.week, fields.attempt, fields.binding, fields.canonical,
      fields.lock, fields.commit, fields.manifest, fields.snapshot, fields.locked,
      fields.cutoff, fields.collector, phase],
  };
}

const db = await PGlite.create();
const server = new PGLiteSocketServer({ db, host: '127.0.0.1', port: 0, maxConnections: 40 });
await server.start();
const conn = server.getServerConn();
const port = Number(/:(\d+)/.exec(conn)[1]);
const connectionString = `postgresql://postgres@127.0.0.1:${port}/postgres`;
async function connect() {
  const client = new pg.Client({ connectionString });
  await client.connect();
  return client;
}
async function queryAs(role, sql) {
  const client = await connect();
  try {
    if (role) await client.query(`set role ${role}`);
    return await client.query(sql);
  } finally {
    // PGlite's single-connection multiplexer shares session state; always
    // reset role before returning the connection slot.
    try { await client.query('reset role'); } catch (e) { /* ignore */ }
    await client.end().catch(() => {});
  }
}
async function expectDenied(role, sql, name, expected = /permission denied|must be member|42501/i) {
  const client = await connect();
  try {
    if (role) await client.query(`set role ${role}`);
    await client.query(sql);
    check(name, false, 'query was allowed');
  } catch (err) {
    check(name, expected.test(String(err.message)) || expected.test(String(err.code)), String(err.message));
  } finally {
    try { await client.query('reset role'); } catch (e) { /* ignore */ }
    await client.end().catch(() => {});
  }
}

try {
  // Supabase-like roles exist on the staging project. Create them locally
  // before applying the migration so the revoke/grant statements run.
  for (const role of ['anon', 'authenticated', 'service_role', 'authenticator']) {
    try { await db.exec(`create role ${role} nologin`); } catch (e) { /* exists */ }
  }
  const migration = fs.readFileSync(path.join(PKG, 'migrations/001_pareto32_custody.sql'), 'utf8');
  await db.exec(migration);
  check('migration_apply', true);
  await db.exec(migration);
  check('migration_reapply_idempotent', true);

  // Read-only catalog checks.
  const cat = await db.query(`
    select c.relrowsecurity,
      has_table_privilege('pareto32_custody_runner','pareto32_custody.reservations','SELECT') as runner_select,
      has_table_privilege('pareto32_custody_runner','pareto32_custody.reservations','INSERT') as runner_insert,
      has_table_privilege('anon','pareto32_custody.reservations','SELECT') as anon_select,
      has_schema_privilege('pareto32_custody_runner','pareto32_custody','USAGE') as runner_usage,
      has_schema_privilege('pareto32_custody_runner','pareto32_custody','CREATE') as runner_create,
      has_schema_privilege('anon','pareto32_custody','USAGE') as anon_usage,
      has_function_privilege('pareto32_custody_runner','pareto32_custody.pareto32_reserve_first_lock(integer,integer,text,text,text,text,text,text,text,timestamptz,timestamptz,text)','EXECUTE') as runner_reserve_exec,
      has_function_privilege('pareto32_custody_runner','pareto32_custody.pareto32_reserve_first_lock_at(integer,integer,text,text,text,text,text,text,text,timestamptz,timestamptz,text,timestamptz)','EXECUTE') as runner_core_exec,
      has_function_privilege('anon','pareto32_custody.pareto32_reserve_first_lock(integer,integer,text,text,text,text,text,text,text,timestamptz,timestamptz,text)','EXECUTE') as anon_reserve_exec
    from pg_class c join pg_namespace n on n.oid=c.relnamespace
    where n.nspname='pareto32_custody' and c.relname='reservations'`).then(r => r.rows[0]);
  check('rls_enabled', cat.relrowsecurity === true, JSON.stringify(cat));
  check('runner_no_direct_table_access', cat.runner_select === false && cat.runner_insert === false);
  check('anon_no_table_access', cat.anon_select === false);
  check('runner_schema_usage_only', cat.runner_usage === true && cat.runner_create === false);
  check('anon_no_schema_usage', cat.anon_usage === false);
  check('runner_can_execute_public_rpc', cat.runner_reserve_exec === true);
  check('runner_cannot_execute_internal_core', cat.runner_core_exec === false);
  check('anon_cannot_execute_rpc', cat.anon_reserve_exec === false);
  const acl = await db.query(`
    select count(*)::int as bad from pg_proc p join pg_namespace n on n.oid=p.pronamespace
    where n.nspname='pareto32_custody' and p.proacl is not null and exists (
      select 1 from unnest(p.proacl) a where a::text like '=X/%' or a::text like 'anon=X/%'
      or a::text like 'authenticated=X/%' or a::text like 'service_role=X/%')`).then(r => r.rows[0]);
  check('no_public_or_broad_function_acl', Number(acl.bad) === 0, JSON.stringify(acl));
  const auth = await db.query(`
    select pg_has_role('authenticator','pareto32_custody_runner','MEMBER') as member,
           pg_has_role('anon','pareto32_custody_runner','MEMBER') as anon_member,
           pg_has_role('authenticated','pareto32_custody_runner','MEMBER') as authenticated_member`).then(r => r.rows[0]);
  check('authenticator_member_of_runner', auth.member === true, JSON.stringify(auth));
  check('anon_and_authenticated_not_runner_members', auth.anon_member === false && auth.authenticated_member === false, JSON.stringify(auth));

  // Role access checks over wire connections.
  await queryAs('pareto32_custody_runner', `select pareto32_custody.pareto32_server_time() as t`)
    .then(r => check('runner_can_call_server_time', !!r.rows[0].t.server_now, JSON.stringify(r.rows[0].t)));
  await expectDenied('pareto32_custody_runner', `select * from pareto32_custody.reservations`, 'runner_table_select_denied');
  await expectDenied('pareto32_custody_runner', `insert into pareto32_custody.reservations(season,week,attempt_id,binding_sha256,canonical_digest,lock_sha256,execution_commit,source_manifest_sha256,snapshot_bundle_sha256,locked_at,cutoff_at,collector) values (2026,18,'${H('a')}','${H('b')}','${H('c')}','${H('d')}','${COMMIT}','${H('f')}','${H('1')}','${LOCK16}','${CUTOFF16}','x')`, 'runner_table_insert_denied');
  await expectDenied('pareto32_custody_runner', `select pareto32_custody.pareto32_reserve_first_lock_at(2026,16,'${H('a')}','${H('b')}','${H('c')}','${H('d')}','${COMMIT}','${H('f')}','${H('1')}','${LOCK16}','${CUTOFF16}','x','${NOW16}')`, 'runner_internal_core_denied');
  await expectDenied('pareto32_custody_runner', `select pareto32_custody.pareto32_forbid_mutation()`, 'runner_trigger_function_denied');
  for (const role of ['anon', 'authenticated', 'service_role']) {
    await expectDenied(role, `select pareto32_custody.pareto32_server_time()`, `${role}_rpc_denied`);
    await expectDenied(role, `select * from pareto32_custody.reservations`, `${role}_table_denied`);
  }
  // Test authenticator -> runner switching explicitly, then reset role.
  {
    const client = await connect();
    try {
      await client.query('set role authenticator');
      await client.query('set role pareto32_custody_runner');
      const r = await client.query(`select pareto32_custody.pareto32_server_time() as t`);
      check('authenticator_can_switch_to_runner', !!r.rows[0].t.server_now, JSON.stringify(r.rows[0].t));
    } catch (e) {
      check('authenticator_can_switch_to_runner', false, e.message);
    } finally {
      try { await client.query('reset role'); } catch (e) { /* ignore */ }
      await client.end().catch(() => {});
    }
  }

  // Public wrapper uses server clock_timestamp(); current date is before the
  // Dec 22 16:00Z window, so it must fail closed with BEFORE_WINDOW.
  await expectError(queryAs('pareto32_custody_runner', publicReserveSql(FIELDS16)), 'BEFORE_WINDOW', 'public_reserve_before_window_rejected');
  await expectError(queryAs('pareto32_custody_runner', publicRequireSql(FIELDS16, 'VERIFY')), 'RESERVATION_MISSING', 'public_require_missing_rejected');

  // Internal core with simulated server time tests deadlines and boundaries.
  await expectError(queryAs(null, reserveSql(FIELDS16, '2026-12-22T15:59:59Z')), 'BEFORE_WINDOW', 'reserve_before_window_rejected');
  await expectError(queryAs(null, reserveSql({ ...FIELDS16, locked: '2026-12-22T15:59:59Z' }, NOW16)), 'LOCK_OUTSIDE_WINDOW', 'locked_before_window_rejected');
  await expectError(queryAs(null, reserveSql(FIELDS16, CUTOFF16)), 'DEADLINE_CLOSED', 'reserve_at_exact_cutoff_rejected');
  await expectError(queryAs(null, reserveSql({ ...FIELDS16, locked: CUTOFF16 }, NOW16)), 'LOCK_OUTSIDE_WINDOW', 'locked_at_exact_cutoff_rejected');
  await expectError(queryAs(null, reserveSql({ ...FIELDS16, cutoff: '2026-12-23T16:00:01Z' }, NOW16)), 'INVALID_CUTOFF', 'wrong_cutoff_rejected');
  await expectError(queryAs(null, reserveSql({ ...FIELDS16, locked: '2026-12-23T15:10:00Z' }, NOW16)), 'LOCK_IN_FUTURE', 'future_lock_rejected');
  await expectError(queryAs(null, reserveSql({ ...FIELDS16, season: 2027 }, NOW16)), 'INVALID_SEASON_WEEK', 'wrong_season_rejected');
  await expectError(queryAs(null, reserveSql({ ...FIELDS16, week: 15 }, NOW16)), 'INVALID_SEASON_WEEK', 'wrong_week_rejected');
  await expectError(queryAs(null, reserveSql({ ...FIELDS16, binding: 'B'.repeat(64) }, NOW16)), 'INVALID_BINDING', 'uppercase_hash_rejected');
  await expectError(queryAs(null, reserveSql({ ...FIELDS16, collector: '   ' }, NOW16)), 'INVALID_COLLECTOR', 'blank_collector_rejected');

  // Concurrent first-lock race over 20 independent database connections.
  const workers = [];
  for (let i = 0; i < 20; i++) {
    const attempt = i.toString(16).padStart(64, '0');
    workers.push((async () => {
      const local = await connect();
      try {
        const r = await local.query(reserveSql({ ...FIELDS16, attempt }, '2026-12-23T15:10:00Z'));
        return { ok: true, attempt, row: r.rows[0].r };
      } catch (err) {
        return { ok: false, attempt, error: err.message };
      } finally {
        await local.end().catch(() => {});
      }
    })());
  }
  const race = await Promise.all(workers);
  const winners = race.filter(r => r.ok);
  const losers = race.filter(r => !r.ok);
  check('concurrent_race_exactly_one_winner', winners.length === 1, `winners=${winners.length}`);
  check('concurrent_race_all_losers_reservation_exists',
    losers.length === 19 && losers.every(r => r.error.includes('RESERVATION_EXISTS')),
    losers.map(r => r.error.split(':')[0]).join(','));
  const winnerFields = { ...FIELDS16, attempt: winners[0]?.attempt };
  const stored = await db.query(`select * from pareto32_custody.reservations where season=2026 and week=16`).then(r => r.rows);
  check('race_single_stored_row', stored.length === 1 && stored[0].attempt_id === winners[0]?.attempt, JSON.stringify(stored));
  check('race_winner_binding_matches', stored[0]?.binding_sha256 === FIELDS16.binding && stored[0]?.canonical_digest === FIELDS16.canonical);

  // A second week is independent, then the original week remains immutable.
  await expectError(queryAs(null, reserveSql({ ...winnerFields, binding: H('2') }, NOW16)), 'RESERVATION_EXISTS', 'duplicate_week_rejected');
  const F17 = { ...winnerFields, week: 17, binding: H('2'), cutoff: '2026-12-30T16:00:00Z', locked: '2026-12-30T15:00:00Z' };
  await queryAs(null, reserveSql(F17, '2026-12-30T15:05:00Z'));
  check('independent_week_17_reserved', true);

  // Immutable digest binding and row: any changed field must fail.
  const mismatches = [
    ['attempt', H('9')], ['binding', H('2')], ['canonical', H('3')], ['lock', H('4')],
    ['commit', hex('9', 40)], ['manifest', H('5')], ['snapshot', H('6')],
    ['locked', '2026-12-23T15:00:01Z'], ['collector', 'other-collector'],
  ];
  for (const [field, value] of mismatches) {
    await expectError(queryAs(null, requireSql({ ...winnerFields, [field]: value }, 'VERIFY', NOW16)), 'BINDING_MISMATCH', `binding_mismatch_${field}_rejected`);
  }
  await expectError(queryAs(null, requireSql(winnerFields, 'VERIFY', '2026-12-23T14:59:59Z')), 'SERVER_TIME_BEFORE_LOCK', 'require_before_lock_rejected');
  await expectError(queryAs(null, requireSql(winnerFields, 'GRADE', '2026-12-23T15:59:59Z')), 'GRADE_BEFORE_CUTOFF', 'grade_before_cutoff_rejected');
  await expectError(queryAs(null, requireSql(winnerFields, 'BAD', NOW16)), 'INVALID_PHASE', 'invalid_phase_rejected');
  const verified = await queryAs(null, requireSql(winnerFields, 'VERIFY', NOW16));
  check('verify_exact_binding_ok', verified.rows[0].r.phase === 'VERIFY' && verified.rows[0].r.binding_sha256 === winnerFields.binding, JSON.stringify(verified.rows[0].r));
  const graded = await queryAs(null, requireSql(winnerFields, 'GRADE', CUTOFF16));
  check('grade_at_cutoff_boundary_ok', graded.rows[0].r.phase === 'GRADE', JSON.stringify(graded.rows[0].r));
  await expectError(queryAs(null, requireSql({ ...winnerFields, week: 18, cutoff: '2027-01-06T16:00:00Z' }, 'VERIFY', '2027-01-06T16:05:00Z')), 'RESERVATION_MISSING', 'require_missing_week_rejected');

  // Immutability triggers reject update/delete/truncate even for the owner.
  await expectError(queryAs(null, `update pareto32_custody.reservations set binding_sha256='${H('0')}' where season=2026 and week=16`), 'IMMUTABLE_RESERVATION', 'update_rejected');
  await expectError(queryAs(null, `delete from pareto32_custody.reservations where season=2026 and week=16`), 'IMMUTABLE_RESERVATION', 'delete_rejected');
  await expectError(queryAs(null, `truncate table pareto32_custody.reservations`), 'IMMUTABLE_RESERVATION', 'truncate_rejected');
  const after = await db.query(`select count(*)::int as n from pareto32_custody.reservations`).then(r => r.rows[0].n);
  check('rows_unchanged_after_immutability_checks', after === 2, `rows=${after}`);

  // Public wrapper still fails closed before the real window; it uses the
  // database clock, not a client-supplied timestamp.
  await expectError(queryAs('pareto32_custody_runner', publicReserveSql({ ...FIELDS16, week: 18, cutoff: '2027-01-06T16:00:00Z', locked: '2027-01-06T15:00:00Z' })), 'BEFORE_WINDOW', 'public_wrapper_server_clock_before_window');
} finally {
  await server.stop().catch(() => {});
  await db.close().catch(() => {});
}

const failed = checks.filter(c => !c.pass);
const summary = { status: failed.length ? 'FAIL' : 'PASS', total: checks.length, passed: checks.length - failed.length, failed: failed.length };
const report = { checked_utc: new Date().toISOString(), engine: 'PGlite 0.6.3 local PostgreSQL-compatible', summary, checks };
if (outPath) {
  fs.mkdirSync(path.dirname(outPath), { recursive: true });
  fs.writeFileSync(outPath, JSON.stringify(report, null, 2) + '\n');
}
console.log(JSON.stringify(summary));
process.exit(failed.length ? 1 : 0);
