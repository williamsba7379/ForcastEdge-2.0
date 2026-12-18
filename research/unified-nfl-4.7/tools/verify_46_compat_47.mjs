// Research 4.7 compatibility check for the unchanged 4.6 guards and rollback
// regression. NOT live Supabase. PGlite PostgreSQL 19 WASM.
//   * 001-006: 4.6 rollback regression passes and leaves zero rows.
//   * 001-007: guard46 functions remain installed and still reject bad jobs.
//   * 001-007: 4.7 source authentication closes the example.invalid gap.
//   * Zero test rows remain after rollback.
// Run: PGLITE_SCRATCH=/tmp/pglite-test node verify_46_compat_47.mjs
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { PRELUDE, tableCounts, tryQuery } from './pglite_common_47.mjs';

const scratch = process.env.PGLITE_SCRATCH;
const { PGlite } = await import(scratch ? `${scratch}/node_modules/@electric-sql/pglite/dist/index.js` : '@electric-sql/pglite');
const HERE = path.dirname(fileURLToPath(import.meta.url));
const PKG = process.env.PKG_DIR || path.resolve(HERE, '..');
const ROOT45 = process.env.MIGRATIONS_45_DIR || path.resolve(PKG, '..', 'unified-nfl-4.5', 'migrations');
const ROOT46 = process.env.MIGRATIONS_46_DIR || path.resolve(PKG, '..', 'unified-nfl-4.6');
const ROOT47 = process.env.MIGRATIONS_DIR || path.resolve(PKG, 'migrations');
const checks = [];
function check(name, ok, detail = '') {
  checks.push({ name, ok: !!ok, detail });
  console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${detail ? ' :: ' + detail : ''}`);
  if (!ok) process.exitCode = 1;
}

async function apply45(db) {
  for (const f of ['001_bfo_research26_schema.sql', '002_bfo_research26_functions.sql',
                   '003_bfo_research26_smoke_test.sql', '004_bfo_research26_restricted_roles.sql',
                   '005_bfo_research26_scheduler_pg_cron.sql']) {
    await db.exec(fs.readFileSync(path.join(ROOT45, f), 'utf8'));
  }
}
async function apply46(db) {
  await db.exec(fs.readFileSync(path.join(ROOT46, 'migrations', '006_fail_closed_guards.sql'), 'utf8'));
}
async function apply47(db) {
  await db.exec(fs.readFileSync(path.join(ROOT47, '007_research47_source_auth.sql'), 'utf8'));
}

const rollbackSql = fs.readFileSync(path.join(ROOT46, 'tests', 'rollback_regression.sql'), 'utf8');

// 1) Unchanged 4.6 rollback regression on 001-006.
{
  const db = new PGlite();
  await db.waitReady;
  await db.exec(PRELUDE);
  await apply45(db);
  await apply46(db);
  let err = '';
  try { await db.exec(rollbackSql); } catch (e) { err = e.message; }
  check('4.6 rollback regression executes on fresh 001-006 (19 assertions)', err === '', err.slice(0, 200));
  const c = await tableCounts(db);
  check('4.6 rollback regression leaves zero rows in all archive tables',
    Object.values(c).every((n) => n === 0), JSON.stringify(c));
  await db.close();
}

// 2) 001-007: guard46 still rejects bad job specs, 4.7 rejects example.invalid.
{
  const db = new PGlite();
  await db.waitReady;
  await db.exec(PRELUDE);
  await apply45(db);
  await apply46(db);
  await apply47(db);
  await db.exec('begin');
  const f = '2026-12-23T16:00:00.000000Z';
  const d = '2026-12-23T16:30:00.000000Z';
  const k = '2026-12-24T16:00:00.000000Z';
  const spec = { research_only: true, wager: 'NO BET', season: 2026, week: 16, slot: 'g46-compat',
    freeze_utc: f, deadline_utc: d, kickoffs: [k] };
  await db.exec('savepoint s1');
  const badFreeze = '2026-12-30T16:00:00.000000Z';
  const badDeadline = '2026-12-30T16:30:00.000000Z';
  const badKickoff = '2026-12-31T16:00:00.000000Z';
  const badSpec = { ...spec, slot: 'g46-compat-bad', freeze_utc: badFreeze, deadline_utc: badDeadline, kickoffs: [badKickoff] };
  const wrongFreeze = await tryQuery(db,
    `select bfo_research26.enqueue_research_job('g46-compat-1',2026,16,'g46-compat-bad',$1,$2,$3,$4::jsonb) as j`,
    [badFreeze, badDeadline, badKickoff, JSON.stringify(badSpec)]);
  await db.exec('rollback to savepoint s1');
  check('guard46 still rejects wrong freeze after 007',
    !wrongFreeze.ok && /G46_WRONG_FREEZE/.test(wrongFreeze.message), wrongFreeze.message || '');
  const job = (await db.query(
    `select bfo_research26.enqueue_research_job('g46-compat-2',2026,16,'g46-compat',$1,$2,$3,$4::jsonb) as j`,
    [f, d, k, JSON.stringify(spec)]
  )).rows[0].j;
  check('guard46 accepts valid week 16 job and guard47 preserves it', job && job.status === 'QUEUED');
  const raw = 'example.invalid compatibility probe';
  const crypto = await import('node:crypto');
  const h = crypto.createHash('sha256').update(raw, 'utf8').digest('hex');
  const auth = { verified: true, source_id: 'nflverse-data-release', host: 'github.com',
    publisher: 'nflverse-data', digest: h, bytes: Buffer.byteLength(raw, 'utf8'),
    raw_present: true, binary_verified: false, signature_verified: false };
  await db.exec('savepoint s2');
  const bad = await tryQuery(db,
    `select bfo_research26.record_research_evidence($1,'ev','test','https://example.invalid/x','MANIFEST',
      clock_timestamp() - interval '1 hour', clock_timestamp() - interval '2 hours', $2, $3, 'VERIFIED', true, $4, $5::jsonb) as r`,
    [job.id, h, Buffer.byteLength(raw, 'utf8'), raw, JSON.stringify({ source_auth: auth })]);
  await db.exec('rollback to savepoint s2');
  check('007 closes the 4.6 example.invalid source-authenticity gap',
    !bad.ok && /G47_EVIDENCE_UNAUTHENTICATED/.test(bad.message), bad.message || '');
  await db.exec('rollback');
  const c = await tableCounts(db);
  check('zero test rows remain after 4.6 compatibility rollback',
    Object.values(c).every((n) => n === 0), JSON.stringify(c));
  await db.close();
}

const passed = checks.filter((c) => c.ok).length;
console.log(JSON.stringify({
  engine: 'PGlite PostgreSQL 19 WASM + local HMAC shim + local pg_cron/pg_net stubs',
  live_supabase: false,
  compatibility: '4.6 guards and rollback regression with 4.7 migration 007',
  passed, total: checks.length, checks,
}, null, 2));
