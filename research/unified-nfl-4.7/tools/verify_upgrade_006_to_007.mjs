// Local PostgreSQL-engine upgrade check: existing 001-006 archive with
// historical rows -> apply additive migration 007. NOT live Supabase.
// Proves historical rows are byte-for-byte unchanged, append-only still holds,
// role grants stay least privilege, guard46 is preserved, new unauthenticated
// evidence is rejected, and zero new test rows remain after rollback.
// Run: PGLITE_SCRATCH=/tmp/pglite-test node verify_upgrade_006_to_007.mjs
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
const checks = [];
function check(name, ok, detail = '') {
  checks.push({ name, ok: !!ok, detail });
  console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${detail ? ' :: ' + detail : ''}`);
  if (!ok) process.exitCode = 1;
}
const sha = (s) => crypto.createHash('sha256').update(s, 'utf8').digest('hex');
const iso = (d) => d.toISOString().replace(/\.(\d{3})Z$/, (_, ms) => '.' + ms.padEnd(6, '0') + 'Z');
const addSec = (d, s) => new Date(d.getTime() + s * 1000);
const WORKER_RPCS = ['archive_research_card', 'block_research_job', 'claim_research_job',
  'claim_research_job_by_id', 'get_research_evidence', 'get_research_receipt',
  'record_research_evidence', 'record_research_supplement', 'research_server_time',
  'scheduler_selfcheck', 'staging_selfcheck'];
const ENQUEUER_RPCS = ['enqueue_research_job', 'research_server_time'];

const db = new PGlite();
await db.waitReady;
await db.exec(PRELUDE);
for (const f of ['001_bfo_research26_schema.sql', '002_bfo_research26_functions.sql',
                 '003_bfo_research26_smoke_test.sql', '004_bfo_research26_restricted_roles.sql',
                 '005_bfo_research26_scheduler_pg_cron.sql']) {
  await db.exec(fs.readFileSync(path.join(ROOT45, f), 'utf8'));
}

// Historical 4.5/4.6-era rows inserted through the 4.5 RPCs before 006 triggers.
const now = (await db.query('select clock_timestamp() as now')).rows[0].now;
const freeze = addSec(now, -5);
const deadline = addSec(freeze, 900);
const kickoff = addSec(freeze, 86400);
const slot = 'hist-r46-w15';
const spec = {
  research_only: true, wager: 'NO BET', season: 2026, week: 15, slot,
  freeze_utc: iso(freeze), deadline_utc: iso(deadline), kickoffs: [iso(kickoff)],
  note: 'historical 4.5/4.6 archive row',
};
const job = (await db.query(
  `select bfo_research26.enqueue_research_job($1,2026,15,$2,$3,$4,$5,$6::jsonb) as j`,
  ['hist-r46-job-1', slot, iso(freeze), iso(deadline), iso(kickoff), JSON.stringify(spec)]
)).rows[0].j;
await db.query('select bfo_research26.claim_research_job_by_id($1,$2,$3)', [job.id, 'hist-worker', 300]);
const raw = 'historical 4.5 evidence text';
await db.query(
  `select bfo_research26.record_research_evidence($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,true,$11,$12::jsonb) as r`,
  [job.id, 'hist:evidence:1', 'historical fixture', 'https://example.invalid/hist-fixture', 'MANIFEST',
   iso(addSec(now, -10)), null, sha(raw), Buffer.byteLength(raw, 'utf8'), 'VERIFIED', raw, '{"week":15}']
);
await db.query(
  `select bfo_research26.record_research_supplement($1,$2,$3::jsonb) as r`,
  [job.id, 'INJURY_TRIAGE', JSON.stringify({ research_only: true, wager: 'NO BET', historical: true })]
);
const card = {
  analysis: 'historical 4.5 archived card', research_only: true, wager: 'NO BET', bet: 'NO BET',
  status: 'RESEARCH_ONLY', slot, count: 1, selected_count: 1, blocked_count: 0,
  games: [{ game_id: 'hist-game-1', selected_status: 'RESEARCH_ONLY', selected_winner: 'HOME',
    research_only: true, wager: 'NO BET' }],
};
const cardText = JSON.stringify(card);
const receipt = (await db.query(
  `select bfo_research26.archive_research_card($1,$2,$3,$4,$5,$6,$7,$8) as r`,
  [job.id, 'hist-worker', 'hist-r46-job-1', cardText, sha(cardText), iso(freeze), iso(deadline), 'bfo_research26-v1']
)).rows[0].r;
check('historical 4.5 row set seals a verified receipt', receipt.verified === true && receipt.signature.length === 64);

// Apply 006 -> existing 001-006 database with historical rows.
await db.exec(fs.readFileSync(path.join(ROOT46, 'migrations', '006_fail_closed_guards.sql'), 'utf8'));
const before = await snapshotArchive(db);
const beforeText = JSON.stringify(before);
check('historical archive populated at 001-006 state',
  Object.values(before).every((t) => t.count >= 1),
  JSON.stringify(Object.fromEntries(Object.entries(before).map(([k, v]) => [k, v.count]))));

// Upgrade 001-006 -> 007.
try {
  await db.exec(fs.readFileSync(path.join(ROOT47, '007_research47_source_auth.sql'), 'utf8'));
  check('migration 007 applies over existing 001-006 archive', true);
} catch (e) {
  check('migration 007 applies over existing 001-006 archive', false, e.message);
}
const after = await snapshotArchive(db);
check('historical archive rows are byte-for-byte unchanged after 007',
  JSON.stringify(after) === beforeText, `${beforeText.length} vs ${JSON.stringify(after).length} chars`);
try {
  await db.exec(fs.readFileSync(path.join(ROOT47, '007_research47_source_auth.sql'), 'utf8'));
  const again = await snapshotArchive(db);
  check('migration 007 re-applies safely with historical rows unchanged',
    JSON.stringify(again) === beforeText);
} catch (e) {
  check('migration 007 re-applies safely with historical rows unchanged', false, e.message);
}

const rs = await roleState(db);
const sc = (await db.query('select bfo_research26.staging_selfcheck() as s')).rows[0].s;
check('upgraded archive keeps 4.5 selfcheck and broad-role revocation',
  sc.migration_version === '4.5' && sc.service_role_schema_usage === false &&
  sc.anon_schema_usage === false && sc.authenticated_schema_usage === false);
check('upgraded archive keeps guard46 and adds guard47',
  rs.guard46_present === 3 && rs.guard47_present === 3,
  JSON.stringify({ g46: rs.guard46_present, g47: rs.guard47_present }));
check('upgraded least-privilege worker RPC grants exact (11)',
  JSON.stringify(rs.worker_rpcs) === JSON.stringify(WORKER_RPCS), JSON.stringify(rs.worker_rpcs));
check('upgraded least-privilege enqueuer RPC grants exact (2)',
  JSON.stringify(rs.enqueuer_rpcs) === JSON.stringify(ENQUEUER_RPCS), JSON.stringify(rs.enqueuer_rpcs));
check('upgraded archive has no broad role RPC execute',
  rs.anon_rpcs === 0 && rs.authenticated_rpcs === 0 && rs.service_role_rpcs === 0);
check('upgraded archive has no schema or table exposure',
  rs.schema_usage.anon === false && rs.schema_usage.authenticated === false &&
  rs.schema_usage.service_role === false &&
  Object.values(rs.schema_create).every((v) => v === false) &&
  Object.values(rs.table_access).every((v) => v === false) &&
  rs.source_manifest_rls === true &&
  Object.values(rs.source_manifest_select).every((v) => v === false) &&
  Object.values(rs.guard47_execute).every((v) => v === false));

// Append-only rows still blocked and historical receipt still readable.
const upd = await tryQuery(db, "update bfo_research26.archive_cards set key_id = 'tampered'");
check('append-only trigger still blocks historical card update',
  !upd.ok && /BFO_RESEARCH26_APPEND_ONLY/.test(upd.message), upd.message || '');
const del = await tryQuery(db, 'delete from bfo_research26.jobs where id = $1', [job.id]);
check('append-only trigger still blocks historical job delete',
  !del.ok && /BFO_RESEARCH26_APPEND_ONLY/.test(del.message), del.message || '');
await db.exec('set role bfo_research_worker');
const stored = await tryQuery(db, 'select bfo_research26.get_research_receipt($1) as r', [job.id]);
const evRead = await tryQuery(db, 'select bfo_research26.get_research_evidence($1) as e', [job.id]);
await db.exec('reset role');
check('worker reads historical receipt and evidence through upgraded RPCs',
  stored.ok && stored.rows[0].r.signature === receipt.signature &&
  evRead.ok && evRead.rows[0].e.length === 1,
  stored.ok ? '' : stored.message);

// New evidence after 007 still fail-closed, inside a rolled-back transaction.
const countsBefore = await tableCounts(db);
await db.exec('begin');
{
  const f16 = new Date('2026-12-23T16:00:00Z');
  const d16 = addSec(f16, 30 * 60);
  const k16 = addSec(f16, 86400);
  const slot16 = 'r47-upgrade-check';
  const spec16 = {
    research_only: true, wager: 'NO BET', season: 2026, week: 16, slot: slot16,
    freeze_utc: iso(f16), deadline_utc: iso(d16), kickoffs: [iso(k16)],
  };
  const j16 = (await db.query(
    `select bfo_research26.enqueue_research_job($1,2026,16,$2,$3,$4,$5,$6::jsonb) as j`,
    ['r47-upgrade-1', slot16, iso(f16), iso(d16), iso(k16), JSON.stringify(spec16)]
  )).rows[0].j;
  await db.query('select bfo_research26.claim_research_job_by_id($1,$2,$3)', [j16.id, 'r47-worker', 300]);
  const raw2 = 'post-007 authenticated evidence';
  const auth = {
    verified: true, source_id: 'nflverse-data-release', host: 'github.com',
    publisher: 'nflverse-data', digest: sha(raw2), bytes: Buffer.byteLength(raw2, 'utf8'),
    raw_present: true, binary_verified: false, signature_verified: false,
  };
  await db.exec('savepoint up_bad');
  const bad = await tryQuery(db,
    `select bfo_research26.record_research_evidence($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,true,$11,$12::jsonb) as r`,
    [j16.id, 'bad', 'test', 'https://example.invalid/x', 'MANIFEST',
     iso(addSec(now, -3600)), iso(addSec(now, -7200)), sha(raw2), Buffer.byteLength(raw2, 'utf8'),
     'VERIFIED', raw2, JSON.stringify({ source_auth: auth })]);
  await db.exec('rollback to savepoint up_bad');
  check('post-007 database rejects new unauthenticated evidence (example.invalid)',
    !bad.ok && /G47_EVIDENCE_UNAUTHENTICATED/.test(bad.message), bad.message || '');
  await db.exec('savepoint up_good');
  const good = await tryQuery(db,
    `select bfo_research26.record_research_evidence($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,true,$11,$12::jsonb) as r`,
    [j16.id, 'good', 'nflverse-data GitHub releases',
     'https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz',
     'NFLVERSE_FILE', iso(addSec(now, -3600)), iso(addSec(now, -7200)),
     sha(raw2), Buffer.byteLength(raw2, 'utf8'), 'VERIFIED', raw2,
     JSON.stringify({ source_auth: auth })]);
  await db.exec('rollback to savepoint up_good');
  check('post-007 database accepts authenticated pre-freeze evidence',
    good.ok && good.rows[0].r.duplicate === false, good.message || '');
  await db.exec('rollback');
}
const countsAfter = await tableCounts(db);
check('zero new test rows remain after upgrade check rollback',
  JSON.stringify(countsAfter) === JSON.stringify(countsBefore),
  `${JSON.stringify(countsBefore)} vs ${JSON.stringify(countsAfter)}`);
check('historical archive still byte-for-byte unchanged at end',
  JSON.stringify(await snapshotArchive(db)) === beforeText);

await db.close();
const passed = checks.filter((c) => c.ok).length;
console.log(JSON.stringify({
  engine: 'PGlite PostgreSQL 19 WASM + local HMAC shim + local pg_cron/pg_net stubs',
  live_supabase: false,
  upgrade: '001-006 with historical rows -> 007',
  passed, total: checks.length, checks,
}, null, 2));
