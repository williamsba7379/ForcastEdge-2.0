#!/usr/bin/env node
// Independent audit test for the Pareto 3.2 server-clock repair under lock
// contention (commits f99d488 + 00a6ac3, HEAD 69e877d).
//
// Runs the ACTUAL migration and ACTUAL public wrapper
// pareto32_custody.pareto32_reserve_first_lock in PGlite. PGlite's
// clock_timestamp() reads the Node process clock through Date.now, so the
// harness controls the database server clock without changing the SQL.
//
// Disclosed test-environment limits:
// - PGlite is local PostgreSQL-compatible WASM (0.6.3), not live Supabase.
// - PGliteSocketServer uses one backend session, so an open transaction on
//   connection A serializes connection B until A commits/rolls back. This is
//   sufficient to test that B reads the fresh clock after waiting, and to
//   verify advisory-lock metadata in pg_locks. It does not measure real
//   multi-backend throughput.
// - The post-insert recheck test adds an audit-only BEFORE INSERT trigger with
//   pg_sleep; no production SQL is changed. The migration is applied verbatim.
//
// Never uses the live staging project and never creates a real reservation.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PKG = path.resolve(HERE, '..');
const MODULES = process.env.P32_NODE_MODULES || '/tmp/pglite-p32/node_modules';
const argv = process.argv.slice(2);
let outPath = null;
for (let i = 0; i < argv.length; i++) if (argv[i] === '--out') outPath = argv[i + 1];

const realDateNow = Date.now;
let fakeNow = null;
Date.now = () => (fakeNow === null ? realDateNow() : (typeof fakeNow === 'function' ? fakeNow() : fakeNow));
function setFake(iso) { fakeNow = Date.parse(iso); }
function setScaled(startIso, speed) {
  const startReal = realDateNow();
  const startFake = Date.parse(startIso);
  fakeNow = () => startFake + (realDateNow() - startReal) * speed;
}
function realClock() { fakeNow = null; }

const { PGlite } = await import(pathToFileURL(path.join(MODULES, '@electric-sql/pglite/dist/index.js')).href);
const { PGLiteSocketServer } = await import(pathToFileURL(path.join(MODULES, '@electric-sql/pglite-socket/dist/index.js')).href);
const pgmod = await import(pathToFileURL(path.join(MODULES, 'pg/lib/index.js')).href);
const pg = pgmod.default ?? pgmod;
const MIGRATION = fs.readFileSync(path.join(PKG, 'migrations/001_pareto32_custody.sql'), 'utf8');

const checks = [];
function check(name, pass, detail = '') {
  checks.push({ name, pass: !!pass, detail: String(detail).slice(0, 500) });
  console.log(`${pass ? 'PASS' : 'FAIL'} ${name}${detail ? ' :: ' + String(detail).slice(0, 240) : ''}`);
}
const H = (ch) => ch.repeat(64);
const COMMIT = 'e'.repeat(40);
const CUTOFF = {
  16: '2026-12-23T16:00:00.000Z',
  17: '2026-12-30T16:00:00.000Z',
  18: '2027-01-06T16:00:00.000Z',
};
function fieldsFor(week, attempt = H('a')) {
  const cutoffDate = new Date(CUTOFF[week]);
  const locked = new Date(cutoffDate.getTime() - 60 * 60 * 1000).toISOString().replace('.000Z', 'Z');
  const cutoff = CUTOFF[week].replace('.000Z', 'Z');
  return {
    season: 2026, week, attempt, binding: H('b'), canonical: H('c'), lock: H('d'),
    commit: COMMIT, manifest: H('f'), snapshot: H('1'), locked, cutoff, collector: 'audit-collector',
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
async function createEnv() {
  realClock();
  const db = await PGlite.create();
  for (const role of ['anon', 'authenticated', 'service_role', 'authenticator']) {
    try { await db.exec(`create role ${role} nologin`); } catch (e) { /* exists */ }
  }
  await db.exec(MIGRATION);
  await db.exec(MIGRATION);
  const server = new PGLiteSocketServer({ db, host: '127.0.0.1', port: 0, maxConnections: 40 });
  await server.start();
  const port = Number(/:(\d+)/.exec(server.getServerConn())[1]);
  const connectionString = `postgresql://postgres@127.0.0.1:${port}/postgres`;
  const connect = async () => {
    const client = new pg.Client({ connectionString });
    await client.connect();
    return client;
  };
  const close = async () => {
    realClock();
    await server.stop().catch(() => {});
    await db.close().catch(() => {});
  };
  return { db, server, connect, close };
}
async function queryAs(env, role, sql) {
  const client = await env.connect();
  try {
    if (role) await client.query(`set role ${role}`);
    return await client.query(sql);
  } finally {
    try { await client.query('reset role'); } catch (e) { /* ignore */ }
    await client.end().catch(() => {});
  }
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
async function rowCount(env, week) {
  const r = await env.db.query(`select count(*)::int as n from pareto32_custody.reservations where season=2026 and week=$1`, [week]);
  return r.rows[0].n;
}
async function rowsFor(env, week) {
  const r = await env.db.query(`select * from pareto32_custody.reservations where season=2026 and week=$1`, [week]);
  return r.rows;
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

let mainEnv = null;
try {
  // --- Part 1: actual wrapper with controlled DB clock ---
  mainEnv = await createEnv();
  setFake('2026-12-23T15:59:59.500Z');
  const clockRow = await queryAs(mainEnv, null, `select pg_catalog.clock_timestamp() as t`);
  const clockMs = clockRow.rows[0].t instanceof Date ? clockRow.rows[0].t.getTime() : Date.parse(clockRow.rows[0].t);
  check('controlled_clock_drives_actual_clock_timestamp', clockMs === Date.parse('2026-12-23T15:59:59.500Z'), new Date(clockMs).toISOString());

  // Before the real window: wrapper must reject using server clock.
  setFake('2026-12-22T15:59:59.000Z');
  await expectError(queryAs(mainEnv, 'pareto32_custody_runner', publicReserveSql(fieldsFor(16))), 'BEFORE_WINDOW', 'wrapper_before_window_rejected_clock');
  check('before_window_leaves_zero_rows', (await rowCount(mainEnv, 16)) === 0);

  // Wrapper acquires the per-week advisory transaction lock.
  setFake('2026-12-23T15:59:59.500Z');
  {
    const client = await mainEnv.connect();
    try {
      await client.query('begin');
      await client.query('set local role pareto32_custody_runner');
      const r = await client.query(publicReserveSql(fieldsFor(16, H('1'))));
      await client.query('reset role');
      check('wrapper_insert_before_cutoff_in_tx', r.rows[0].r.phase === 'RESERVE', JSON.stringify(r.rows[0].r).slice(0, 160));
      const locks = await client.query(`
        select classid, objid, granted, pid from pg_catalog.pg_locks
         where locktype='advisory' and classid=320026 and objid=16`);
      check('wrapper_acquires_advisory_xact_lock_320026_week', locks.rows.some(l => l.granted === true), JSON.stringify(locks.rows));
      const rv = await client.query('rollback');
      void rv;
    } finally {
      await client.end().catch(() => {});
    }
  }
  check('rollback_leaves_zero_rows_and_no_lock_held', (await rowCount(mainEnv, 16)) === 0 && (await mainEnv.db.query(`select count(*)::int as n from pg_catalog.pg_locks where locktype='advisory' and classid=320026 and objid=16`)).rows[0].n === 0);

  // Normal success just before cutoff.
  const okRow = await queryAs(mainEnv, 'pareto32_custody_runner', publicReserveSql(fieldsFor(16, H('2'))));
  check('wrapper_success_before_cutoff', okRow.rows[0].r.phase === 'RESERVE' && okRow.rows[0].r.attempt_id === H('2'), JSON.stringify(okRow.rows[0].r).slice(0, 200));
  check('successful_row_reserved_before_cutoff', (await rowsFor(mainEnv, 16)).length === 1 && (await rowsFor(mainEnv, 16))[0].reserved_at.toISOString() === '2026-12-23T15:59:59.500Z', JSON.stringify(await rowsFor(mainEnv, 16)));
  await expectError(queryAs(mainEnv, 'pareto32_custody_runner', publicReserveSql(fieldsFor(16, H('3')))), 'RESERVATION_EXISTS', 'duplicate_week_rejected_before_cutoff');
  check('duplicate_leaves_single_original_row', (await rowsFor(mainEnv, 16)).length === 1 && (await rowsFor(mainEnv, 16))[0].attempt_id === H('2'));

  // Exact cutoff and after cutoff.
  setFake('2026-12-30T16:00:00.000Z');
  await expectError(queryAs(mainEnv, 'pareto32_custody_runner', publicReserveSql(fieldsFor(17))), 'DEADLINE_CLOSED', 'wrapper_exact_cutoff_rejected');
  check('exact_cutoff_leaves_week17_zero_rows', (await rowCount(mainEnv, 17)) === 0);
  setFake('2026-12-30T16:00:00.001Z');
  await expectError(queryAs(mainEnv, 'pareto32_custody_runner', publicReserveSql(fieldsFor(17))), 'DEADLINE_CLOSED', 'wrapper_after_cutoff_rejected');
  check('after_cutoff_leaves_week17_zero_rows', (await rowCount(mainEnv, 17)) === 0);

  // Concurrent pre-cutoff race over actual wrapper and 20 connections.
  setFake('2027-01-06T15:10:00.000Z');
  {
    const race = await Promise.all(Array.from({ length: 20 }, (_, i) => (async () => {
      const attempt = i.toString(16).padStart(64, '0');
      const client = await mainEnv.connect();
      try {
        await client.query('set role pareto32_custody_runner');
        const r = await client.query(publicReserveSql(fieldsFor(18, attempt)));
        return { ok: true, attempt, row: r.rows[0].r };
      } catch (err) {
        return { ok: false, attempt, error: err.message };
      } finally {
        try { await client.query('reset role'); } catch (e) { /* ignore */ }
        await client.end().catch(() => {});
      }
    })()));
    const winners = race.filter(r => r.ok);
    const losers = race.filter(r => !r.ok);
    check('concurrent_wrapper_exactly_one_winner', winners.length === 1, `winners=${winners.length}`);
    check('concurrent_wrapper_losers_reservation_exists', losers.length === 19 && losers.every(r => r.error.includes('RESERVATION_EXISTS')), losers.map(r => r.error.split(':')[0]).join(','));
    const stored = await rowsFor(mainEnv, 18);
    check('concurrent_wrapper_single_stored_row', stored.length === 1 && stored[0].attempt_id === winners[0]?.attempt, JSON.stringify(stored).slice(0, 220));
    check('concurrent_wrapper_no_advisory_lock_left', (await mainEnv.db.query(`select count(*)::int as n from pg_catalog.pg_locks where locktype='advisory' and classid=320026`)).rows[0].n === 0);
  }
  await mainEnv.close();
  mainEnv = null;

  // --- Part 2: contention crossing cutoff, first host commits ---
  {
    const env = await createEnv();
    try {
      setFake('2026-12-23T15:59:59.500Z');
      const a = await env.connect();
      await a.query('begin');
      await a.query('set local role pareto32_custody_runner');
      const aw = await a.query(publicReserveSql(fieldsFor(16, H('a'))));
      check('contention_commit_first_host_inside_window', aw.rows[0].r.phase === 'RESERVE');
      let bSettled = false;
      let bResult = null;
      const bPromise = (async () => {
        const b = await env.connect();
        try {
          await b.query('set role pareto32_custody_runner');
          const r = await b.query(publicReserveSql(fieldsFor(16, H('b'))));
          bResult = { ok: true, row: r.rows[0].r };
        } catch (err) {
          bResult = { ok: false, error: err.message };
        } finally {
          try { await b.query('reset role'); } catch (e) { /* ignore */ }
          await b.end().catch(() => {});
        }
        bSettled = true;
      })();
      await sleep(250);
      check('contention_b_waits_until_first_transaction_ends', !bSettled);
      setFake('2026-12-23T16:00:00.100Z');
      await a.query('reset role');
      await a.query('commit');
      await a.end();
      await bPromise;
      check('contention_commit_late_waiter_rejected_deadline',
        bResult && bResult.ok === false && bResult.error.includes('DEADLINE_CLOSED: server time is at or after the cutoff'),
        JSON.stringify(bResult));
      const stored = await rowsFor(env, 16);
      check('contention_commit_single_winner_row_before_cutoff',
        stored.length === 1 && stored[0].attempt_id === H('a') && stored[0].reserved_at.toISOString() === '2026-12-23T15:59:59.500Z',
        JSON.stringify(stored).slice(0, 260));
      check('contention_commit_no_lock_left', (await env.db.query(`select count(*)::int as n from pg_catalog.pg_locks where locktype='advisory' and classid=320026`)).rows[0].n === 0);
    } finally {
      await env.close();
    }
  }

  // --- Part 3: contention crossing cutoff, first host rolls back ---
  {
    const env = await createEnv();
    try {
      setFake('2026-12-23T15:59:59.500Z');
      const a = await env.connect();
      await a.query('begin');
      await a.query('set local role pareto32_custody_runner');
      const aw = await a.query(publicReserveSql(fieldsFor(16, H('c'))));
      check('contention_rollback_first_host_inside_window', aw.rows[0].r.phase === 'RESERVE');
      let bSettled = false;
      let bResult = null;
      const bPromise = (async () => {
        const b = await env.connect();
        try {
          await b.query('set role pareto32_custody_runner');
          const r = await b.query(publicReserveSql(fieldsFor(16, H('d'))));
          bResult = { ok: true, row: r.rows[0].r };
        } catch (err) {
          bResult = { ok: false, error: err.message };
        } finally {
          try { await b.query('reset role'); } catch (e) { /* ignore */ }
          await b.end().catch(() => {});
        }
        bSettled = true;
      })();
      await sleep(250);
      check('contention_rollback_b_waits_until_first_transaction_ends', !bSettled);
      setFake('2026-12-23T16:00:00.100Z');
      await a.query('reset role');
      await a.query('rollback');
      await a.end();
      await bPromise;
      check('contention_rollback_waiter_rejected_deadline_no_stale_insert',
        bResult && bResult.ok === false && bResult.error.includes('DEADLINE_CLOSED: server time is at or after the cutoff'),
        JSON.stringify(bResult));
      check('contention_rollback_leaves_zero_rows', (await rowCount(env, 16)) === 0, JSON.stringify(await rowsFor(env, 16)));
    } finally {
      await env.close();
    }
  }

  // --- Part 4: cutoff crossed between _at clock read and final recheck ---
  {
    const env = await createEnv();
    try {
      await env.db.exec(`
        create or replace function pareto32_custody.audit_slow_insert() returns trigger
        language plpgsql as $$ begin perform pg_catalog.pg_sleep(0.20); return NEW; end $$;
        create trigger audit_slow_insert before insert on pareto32_custody.reservations
        for each row execute function pareto32_custody.audit_slow_insert();
      `);
      setScaled('2026-12-23T15:59:59.100Z', 5);
      await expectError(
        queryAs(env, 'pareto32_custody_runner', publicReserveSql(fieldsFor(16, H('9')))),
        'DEADLINE_CLOSED: cutoff crossed during reservation',
        'post_insert_recheck_rejects_cutoff_crossing',
      );
      realClock();
      check('post_insert_recheck_rolls_back_insert_zero_rows', (await rowCount(env, 16)) === 0, JSON.stringify(await rowsFor(env, 16)));
      check('post_insert_recheck_no_lock_left', (await env.db.query(`select count(*)::int as n from pg_catalog.pg_locks where locktype='advisory' and classid=320026`)).rows[0].n === 0);
    } finally {
      await env.close();
    }
  }
} finally {
  realClock();
  if (mainEnv) await mainEnv.close();
}

const failed = checks.filter(c => !c.pass);
const summary = { status: failed.length ? 'FAIL' : 'PASS', total: checks.length, passed: checks.length - failed.length, failed: failed.length };
const report = {
  checked_utc: new Date().toISOString(),
  engine: 'PGlite 0.6.3 local PostgreSQL-compatible with controlled Node Date.now clock',
  commit_under_audit: '69e877d16117307c5755e40f15e6d7a90abe37a1',
  migration_sha256: (await import('node:crypto')).createHash('sha256').update(MIGRATION).digest('hex'),
  live_project_touched: false,
  warning: 'Local audit only. No live staging call and no real reservation. Research only. NO BET.',
  summary,
  checks,
};
if (outPath) {
  fs.mkdirSync(path.dirname(outPath), { recursive: true });
  fs.writeFileSync(outPath, JSON.stringify(report, null, 2) + '\n');
}
console.log(JSON.stringify(summary));
process.exit(failed.length ? 1 : 0);
