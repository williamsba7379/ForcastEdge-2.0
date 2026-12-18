// Local PostgreSQL-engine verification for Research 4.7: fresh 001-007.
// NOT live Supabase. PGlite PostgreSQL 19 WASM + local HMAC shim + local
// pg_cron/pg_net stubs. Proves:
//   * 001-007 apply and re-apply (006/007 additive),
//   * least-privilege RPC grants and no schema/table exposure,
//   * 4.6 rollback regression (001-006) passes and leaves zero rows,
//   * 4.7 rollback regression passes and leaves zero rows,
//   * append-only rows, guard47 source auth, binary metadata and card gate,
//   * zero remaining test rows after rollback.
// Run: PGLITE_SCRATCH=/tmp/pglite-test MIGRATIONS_DIR=... node verify_migrations_47.mjs
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';
import {
  PRELUDE, RECEIPT_KEY, roleState, snapshotArchive, tableCounts, tryQuery,
} from './pglite_common_47.mjs';

const scratch = process.env.PGLITE_SCRATCH;
const { PGlite } = await import(scratch ? `${scratch}/node_modules/@electric-sql/pglite/dist/index.js` : '@electric-sql/pglite');
const HERE = path.dirname(fileURLToPath(import.meta.url));
const PKG = process.env.PKG_DIR || path.resolve(HERE, '..');
const ROOT45 = process.env.MIGRATIONS_45_DIR || path.resolve(PKG, '..', 'unified-nfl-4.5', 'migrations');
const ROOT46 = process.env.MIGRATIONS_46_DIR || path.resolve(PKG, '..', 'unified-nfl-4.6');
const ROOT47 = process.env.MIGRATIONS_DIR || path.resolve(PKG, 'migrations');
const ROLLBACK46 = process.env.ROLLBACK46 || path.resolve(ROOT46, 'tests', 'rollback_regression.sql');
const ROLLBACK47 = process.env.ROLLBACK47 || path.resolve(PKG, 'tests', 'rollback_regression_47.sql');
const checks = [];
function check(name, ok, detail = '') {
  checks.push({ name, ok: !!ok, detail });
  console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${detail ? ' :: ' + detail : ''}`);
  if (!ok) process.exitCode = 1;
}
const WORKER_RPCS = ['archive_research_card', 'block_research_job', 'claim_research_job',
  'claim_research_job_by_id', 'get_research_evidence', 'get_research_receipt',
  'record_research_evidence', 'record_research_supplement', 'research_server_time',
  'scheduler_selfcheck', 'staging_selfcheck'];
const ENQUEUER_RPCS = ['enqueue_research_job', 'research_server_time'];

async function freshDb() {
  const db = new PGlite();
  await db.waitReady;
  await db.exec(PRELUDE);
  return db;
}

// --- 1) 4.6 guard and rollback regression on 001-006. ---
{
  const db = await freshDb();
  for (const f of ['001_bfo_research26_schema.sql', '002_bfo_research26_functions.sql',
                   '003_bfo_research26_smoke_test.sql', '004_bfo_research26_restricted_roles.sql',
                   '005_bfo_research26_scheduler_pg_cron.sql']) {
    await db.exec(fs.readFileSync(path.join(ROOT45, f), 'utf8'));
  }
  await db.exec(fs.readFileSync(path.join(ROOT46, 'migrations', '006_fail_closed_guards.sql'), 'utf8'));
  check('001-006 apply before 4.6 rollback regression', true);
  let err = '';
  try { await db.exec(fs.readFileSync(ROLLBACK46, 'utf8')); } catch (e) { err = e.message; }
  check('4.6 rollback regression passes 19 assertions (001-006)', err === '', err.slice(0, 200));
  const c46 = await tableCounts(db);
  check('4.6 rollback regression leaves zero test rows', Object.values(c46).every((n) => n === 0), JSON.stringify(c46));
  await db.close();
}

// --- 2) Fresh 001-007 main checks. ---
{
  const db = await freshDb();
  for (const f of ['001_bfo_research26_schema.sql', '002_bfo_research26_functions.sql',
                   '003_bfo_research26_smoke_test.sql', '004_bfo_research26_restricted_roles.sql',
                   '005_bfo_research26_scheduler_pg_cron.sql']) {
    try {
      await db.exec(fs.readFileSync(path.join(ROOT45, f), 'utf8'));
      check(`4.5 migration ${f.slice(0, 3)} applies`, true);
    } catch (e) { check(`4.5 migration ${f.slice(0, 3)} applies`, false, e.message); }
  }
  for (const [label, file] of [
    ['006', path.join(ROOT46, 'migrations', '006_fail_closed_guards.sql')],
    ['007', path.join(ROOT47, '007_research47_source_auth.sql')],
  ]) {
    try {
      await db.exec(fs.readFileSync(file, 'utf8'));
      check(`4.7 fresh migration ${label} applies`, true);
    } catch (e) { check(`4.7 fresh migration ${label} applies`, false, e.message); }
  }
  // Re-apply additive 007 to prove idempotency (006 is unchanged from 4.6 and
  // uses create function, so it is applied once on a fresh database).
  try {
    await db.exec(fs.readFileSync(path.join(ROOT47, '007_research47_source_auth.sql'), 'utf8'));
    check('4.7 fresh migration 007 re-applies safely', true);
  } catch (e) { check('4.7 fresh migration 007 re-applies safely', false, e.message); }

  const sc = (await db.query('select bfo_research26.staging_selfcheck() as s')).rows[0].s;
  check('4.5 selfcheck still reports 4.5 and broad roles revoked',
    sc.migration_version === '4.5' && sc.service_role_schema_usage === false &&
    sc.anon_schema_usage === false && sc.authenticated_schema_usage === false);
  const rs = await roleState(db);
  check('guard46 functions preserved after 007', rs.guard46_present === 3, String(rs.guard46_present));
  check('guard47 functions present', rs.guard47_present === 3, String(rs.guard47_present));
  check('worker RPC grant is exact least privilege (11 RPCs)',
    JSON.stringify(rs.worker_rpcs) === JSON.stringify(WORKER_RPCS), JSON.stringify(rs.worker_rpcs));
  check('enqueuer RPC grant is exact least privilege (2 RPCs)',
    JSON.stringify(rs.enqueuer_rpcs) === JSON.stringify(ENQUEUER_RPCS), JSON.stringify(rs.enqueuer_rpcs));
  check('anon/authenticated/service_role have zero RPC execute grants',
    rs.anon_rpcs === 0 && rs.authenticated_rpcs === 0 && rs.service_role_rpcs === 0,
    JSON.stringify({ anon: rs.anon_rpcs, authenticated: rs.authenticated_rpcs, service_role: rs.service_role_rpcs }));
  check('no schema exposure: only worker/enqueuer have schema USAGE, no role has CREATE',
    rs.schema_usage.worker === true && rs.schema_usage.enqueuer === true &&
    rs.schema_usage.anon === false && rs.schema_usage.authenticated === false && rs.schema_usage.service_role === false &&
    Object.values(rs.schema_create).every((v) => v === false), JSON.stringify(rs.schema_usage));
  check('no direct table access for any API role (including source_manifest)',
    Object.values(rs.table_access).every((v) => v === false), JSON.stringify(rs.table_access));
  check('source_manifest is RLS-locked and unreadable by every API role',
    rs.source_manifest_rls === true &&
    Object.values(rs.source_manifest_select).every((v) => v === false), JSON.stringify(rs.source_manifest_select));
  check('guard47 helper/trigger functions have zero API execute grants',
    Object.values(rs.guard47_execute).every((v) => v === false), JSON.stringify(rs.guard47_execute));
  const manifestCount = Number((await db.query('select count(*)::int as c from bfo_research26.source_manifest')).rows[0].c);
  check('source manifest seeded with approved hosts and no example.invalid',
    manifestCount >= 36 && !(await db.query("select 1 from bfo_research26.source_manifest where host like '%example.invalid%'")).rows.length,
    String(manifestCount));

  // Runtime role enforcement via SET ROLE.
  {
    await db.exec('set role bfo_research_worker');
    const deniedEnq = await tryQuery(db, "select bfo_research26.enqueue_research_job('role-x',2026,16,'role-x','2026-12-23T16:00:00Z','2026-12-23T16:30:00Z','2026-12-24T16:00:00Z','{}'::jsonb) as j");
    check('worker role cannot call enqueue_research_job at DB layer',
      !deniedEnq.ok && /permission denied/i.test(deniedEnq.message), deniedEnq.message || '');
    const deniedSelect = await tryQuery(db, 'select count(*) from bfo_research26.source_manifest');
    check('worker role cannot read source_manifest table directly',
      !deniedSelect.ok && /permission denied/i.test(deniedSelect.message), deniedSelect.message || '');
    await db.exec('reset role');
    await db.exec('set role bfo_research_enqueuer');
    const deniedClaim = await tryQuery(db, "select bfo_research26.claim_research_job('w',300) as j");
    const deniedEvidence = await tryQuery(db, "select bfo_research26.get_research_evidence('00000000-0000-4000-8000-000000000001') as e");
    check('enqueuer role cannot claim or read evidence',
      !deniedClaim.ok && !deniedEvidence.ok && /permission denied/i.test(deniedClaim.message) &&
      /permission denied/i.test(deniedEvidence.message), deniedEvidence.message || '');
    await db.exec('reset role');
    await db.exec('set role service_role');
    const srRpc = await tryQuery(db, 'select bfo_research26.research_server_time() as t');
    const srGet = await tryQuery(db, 'select count(*) from bfo_research26.jobs');
    check('service_role has no archive RPC or table access',
      !srRpc.ok && !srGet.ok && /permission denied/i.test(srRpc.message), srRpc.message || '');
    await db.exec('reset role');
  }
  await db.exec('begin');

  // 4.7 rollback-only regression inside its own DO block.
  let r47err = '';
  try { await db.exec(fs.readFileSync(ROLLBACK47, 'utf8')); } catch (e) { r47err = e.message; }
  check('4.7 rollback regression passes 10 assertions', r47err === '', r47err.slice(0, 200));

  // Valid authenticated flow inside the transaction, then rollback all test rows.
  const now = (await db.query('select clock_timestamp() as now')).rows[0].now;
  const iso = (d) => d.toISOString().replace(/\.(\d{3})Z$/, (_, ms) => '.' + ms.padEnd(6, '0') + 'Z');
  const addSec = (d, s) => new Date(d.getTime() + s * 1000);
  // Use the fixed approved week 16 window (current date is before 2026-12-23).
  const freeze = new Date('2026-12-23T16:00:00Z');
  const deadline = addSec(freeze, 30 * 60);
  const kickoff = addSec(freeze, 86400);
  const slot = 'r47-pglite-a';
  const spec = {
    research_only: true, wager: 'NO BET', season: 2026, week: 16, slot,
    freeze_utc: iso(freeze), deadline_utc: iso(deadline), kickoffs: [iso(kickoff)],
  };
  const job = (await db.query(
    `select bfo_research26.enqueue_research_job($1,2026,16,$2,$3,$4,$5,$6::jsonb) as j`,
    ['r47-pglite-1', slot, iso(freeze), iso(deadline), iso(kickoff), JSON.stringify(spec)]
  )).rows[0].j;
  check('4.7 valid week 16 job enqueues', job && job.status === 'QUEUED' && job.duplicate === false);
  const claimed = (await db.query('select bfo_research26.claim_research_job_by_id($1,$2,$3) as j',
    [job.id, 'pglite-47-worker', 300])).rows[0].j;
  check('worker claims job by id', claimed && claimed.status === 'CLAIMED');

  const raw = 'pglite authenticated raw evidence';
  const sha = (s) => crypto.createHash('sha256').update(s, 'utf8').digest('hex');
  const rawHash = sha(raw);
  const authRaw = {
    verified: true, source_id: 'nflverse-data-release', host: 'github.com',
    publisher: 'nflverse-data', digest: rawHash, bytes: Buffer.byteLength(raw, 'utf8'),
    raw_present: true, binary_verified: false, signature_verified: false,
  };
  // Unauthenticated host rejected by guard47.
  await db.exec('savepoint s47bad');
  const badHost = await tryQuery(db,
    `select bfo_research26.record_research_evidence($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,true,$11,$12::jsonb) as r`,
    [job.id, 'bad-host', 'test', 'https://example.invalid/page', 'MANIFEST',
     iso(addSec(now, -3600)), iso(addSec(now, -7200)), rawHash, Buffer.byteLength(raw, 'utf8'),
     'VERIFIED', raw, JSON.stringify({ source_auth: authRaw })]);
  await db.exec('rollback to savepoint s47bad');
  check('guard47 rejects unauthenticated host example.invalid',
    !badHost.ok && /G47_EVIDENCE_UNAUTHENTICATED/.test(badHost.message), badHost.message || '');
  // Valid authenticated evidence accepted through existing worker RPC.
  await db.exec('set role bfo_research_worker');
  const good = await tryQuery(db,
    `select bfo_research26.record_research_evidence($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,true,$11,$12::jsonb) as r`,
    [job.id, 'auth-raw', 'nflverse-data GitHub releases',
     'https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz',
     'NFLVERSE_FILE', iso(addSec(now, -3600)), iso(addSec(now, -7200)),
     rawHash, Buffer.byteLength(raw, 'utf8'), 'VERIFIED', raw,
     JSON.stringify({ source_auth: authRaw })]);
  check('worker role records authenticated evidence before freeze', good.ok && good.rows[0].r.duplicate === false,
    good.message || '');
  const ev = await tryQuery(db, 'select bfo_research26.get_research_evidence($1) as e', [job.id]);
  check('worker role reads evidence through get_research_evidence RPC',
    ev.ok && Array.isArray(ev.rows[0].e) && ev.rows[0].e.length === 1, ev.message || '');
  await db.exec('reset role');

  // Append-only protection blocks update and delete on test rows.
  await db.exec('savepoint s47upd');
  const upd = await tryQuery(db, "update bfo_research26.evidence set source = 'tampered' where job_id = $1", [job.id]);
  await db.exec('rollback to savepoint s47upd');
  check('append-only trigger blocks evidence update', !upd.ok && /BFO_RESEARCH26_APPEND_ONLY/.test(upd.message), upd.message || '');
  await db.exec('savepoint s47del');
  const del = await tryQuery(db, 'delete from bfo_research26.jobs where id = $1', [job.id]);
  await db.exec('rollback to savepoint s47del');
  check('append-only trigger blocks job delete', !del.ok && /BFO_RESEARCH26_APPEND_ONLY/.test(del.message), del.message || '');

  // Valid card with authenticated pre-freeze evidence passes guard46 + guard47.
  const card = {
    research_only: true, wager: 'NO BET', bet: 'NO BET', status: 'RESEARCH_ONLY',
    slot, season: 2026, week: 16, production_changes: false, hypothetical_qb_applied: false,
    evidence: { official_verified: true, input_verified: true, source_authenticated: true, pre_freeze_verified_count: 1 },
    count: 1, selected_count: 1, blocked_count: 0,
    games: [{ game_id: 'pglite-game', selected_status: 'RESEARCH_ONLY', selected_winner: 'HOME', wager: 'NO BET' }],
  };
  const cardText = JSON.stringify(card);
  const cardSha = sha(cardText);
  await db.exec('savepoint s47card');
  const cardIns = await tryQuery(db, `insert into bfo_research26.archive_cards(
      id, job_id, season, week, slot, idempotency_key, card_text, card, card_sha256,
      freeze_at, deadline_at, sealed_at, key_id)
    values (gen_random_uuid(), $1, 2026, 16, $2, 'r47-pglite-1', $3::text, $4::jsonb, $5, $6::timestamptz, $7::timestamptz, $6::timestamptz, 'bfo_research26-v1')`,
    [job.id, slot, cardText, cardText, cardSha, iso(freeze), iso(deadline)]);
  check('valid card with pre-freeze authenticated evidence passes guards 46 and 47', cardIns.ok, cardIns.message || '');
  await db.exec('rollback to savepoint s47card');

  await db.exec('rollback');
  const remaining = await tableCounts(db);
  check('zero remaining test rows after migration checks rollback',
    Object.values(remaining).every((n) => n === 0), JSON.stringify(remaining));
  await db.close();
}

const passed = checks.filter((c) => c.ok).length;
console.log(JSON.stringify({
  engine: 'PGlite PostgreSQL 19 WASM + local HMAC shim + local pg_cron/pg_net stubs',
  live_supabase: false,
  fresh_migrations: '001-007',
  passed, total: checks.length, checks,
}, null, 2));
