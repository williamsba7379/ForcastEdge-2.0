// Local PostgreSQL-engine upgrade check: existing 001-006 archive with
// historical rows -> apply additive migration 007 -> apply additive 008.
// NOT live Supabase. Proves historical rows are byte-for-byte unchanged,
// append-only still holds, role grants stay least privilege, guard46/47 are
// preserved, new 4.8 evidence is attested/bound, pg_net grants are revoked,
// and zero new test rows remain.
// Run: PGLITE_SCRATCH=/tmp/pglite-test node verify_upgrade_006_to_008.mjs
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';
import {
  ATT_KEY, ATT_KEY_ID, PRELUDE, RECEIPT_KEY, roleState48, snapshotArchive,
  tableCounts48, tryQuery,
} from './pglite_common_48.mjs';
import {
  addSec, buildCard, computeBindings, createWeek16Job, iso, persistInputs,
  sealBundle, seedAttestationKey, sha, signAtt, week16Items,
} from './pglite_flow_48.mjs';

const scratch = process.env.PGLITE_SCRATCH;
const { PGlite } = await import(scratch ? `${scratch}/node_modules/@electric-sql/pglite/dist/index.js` : '@electric-sql/pglite');
const HERE = path.dirname(fileURLToPath(import.meta.url));
const PKG = process.env.PKG_DIR || path.resolve(HERE, '..');
const ROOT45 = process.env.MIGRATIONS_45_DIR || path.resolve(PKG, '..', 'unified-nfl-4.5', 'migrations');
const ROOT46 = process.env.MIGRATIONS_46_DIR || path.resolve(PKG, '..', 'unified-nfl-4.6');
const ROOT47 = process.env.MIGRATIONS_47_DIR || path.resolve(PKG, '..', 'unified-nfl-4.7', 'migrations');
const ROOT48 = process.env.MIGRATIONS_48_DIR || path.resolve(PKG, 'migrations');
const checks = [];
function check(name, ok, detail = '') {
  checks.push({ name, ok: !!ok, detail });
  console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${detail ? ' :: ' + detail : ''}`);
  if (!ok) process.exitCode = 1;
}
const shaText = (s) => crypto.createHash('sha256').update(s, 'utf8').digest('hex');
const WORKER_RPCS = [
  'archive_research_card', 'block_research_job', 'claim_research_job',
  'claim_research_job_by_id', 'get_research_binding', 'get_research_bundle',
  'get_research_evidence', 'get_research_receipt', 'record_research_evidence',
  'record_research_input', 'record_research_supplement', 'research_server_time',
  'scheduler_selfcheck', 'seal_research_bundle', 'staging_selfcheck',
];
const ENQUEUER_RPCS = ['enqueue_research_job', 'research_server_time'];

const db = new PGlite();
await db.waitReady;
await db.exec(PRELUDE);
for (const f of ['001_bfo_research26_schema.sql', '002_bfo_research26_functions.sql',
                 '003_bfo_research26_smoke_test.sql', '004_bfo_research26_restricted_roles.sql',
                 '005_bfo_research26_scheduler_pg_cron.sql']) {
  await db.exec(fs.readFileSync(path.join(ROOT45, f), 'utf8'));
}

// Historical 4.5-era rows before 006/007/008 triggers.
const now = (await db.query('select clock_timestamp() as now')).rows[0].now;
const freeze = addSec(now, -5);
const deadline = addSec(freeze, 900);
const kickoff = addSec(freeze, 86400);
const slot = 'hist-r48-w15';
const spec = {
  research_only: true, wager: 'NO BET', season: 2026, week: 15, slot,
  freeze_utc: iso(freeze), deadline_utc: iso(deadline), kickoffs: [iso(kickoff)],
  note: 'historical 4.5/4.6 archive row',
};
const job = (await db.query(
  `select bfo_research26.enqueue_research_job($1,2026,15,$2,$3,$4,$5,$6::jsonb) as j`,
  ['hist-r48-job-1', slot, iso(freeze), iso(deadline), iso(kickoff), JSON.stringify(spec)]
)).rows[0].j;
await db.query('select bfo_research26.claim_research_job_by_id($1,$2,$3)', [job.id, 'hist-worker', 300]);
const raw = 'historical 4.5 evidence text';
await db.query(
  `select bfo_research26.record_research_evidence($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,true,$11,$12::jsonb) as r`,
  [job.id, 'hist:evidence:1', 'historical fixture', 'https://example.invalid/hist-fixture', 'MANIFEST',
   iso(addSec(now, -10)), null, shaText(raw), Buffer.byteLength(raw, 'utf8'), 'VERIFIED', raw, '{"week":15}']
);
await db.query(
  `select bfo_research26.record_research_supplement($1,$2,$3::jsonb) as r`,
  [job.id, 'INJURY_TRIAGE', JSON.stringify({ research_only: true, wager: 'NO BET', historical: true })]
);
const histCard = {
  analysis: 'historical 4.5 archived card', research_only: true, wager: 'NO BET', bet: 'NO BET',
  status: 'RESEARCH_ONLY', slot, count: 1, selected_count: 1, blocked_count: 0,
  games: [{ game_id: 'hist-game-1', selected_status: 'RESEARCH_ONLY', selected_winner: 'HOME',
    research_only: true, wager: 'NO BET' }],
};
const histText = JSON.stringify(histCard);
const receipt = (await db.query(
  `select bfo_research26.archive_research_card($1,$2,$3,$4,$5,$6,$7,$8) as r`,
  [job.id, 'hist-worker', 'hist-r48-job-1', histText, shaText(histText),
   iso(freeze), iso(deadline), 'bfo_research26-v1']
)).rows[0].r;
check('historical 4.5 row set seals a verified receipt',
  receipt.verified === true && receipt.signature.length === 64);
await db.exec(fs.readFileSync(path.join(ROOT46, 'migrations', '006_fail_closed_guards.sql'), 'utf8'));
const before = await snapshotArchive(db);
const beforeText = JSON.stringify(before);
check('historical archive populated at 001-006 state',
  Object.values(before).every((t) => t.count >= 1),
  JSON.stringify(Object.fromEntries(Object.entries(before).map(([k, v]) => [k, v.count]))));

try {
  await db.exec(fs.readFileSync(path.join(ROOT47, '007_research47_source_auth.sql'), 'utf8'));
  check('migration 007 applies over existing 001-006 archive', true);
} catch (e) { check('migration 007 applies over existing 001-006 archive', false, e.message); }
const after7 = await snapshotArchive(db);
check('historical archive rows byte-for-byte unchanged after 007',
  JSON.stringify(after7) === beforeText);
try {
  await db.exec(fs.readFileSync(path.join(ROOT48, '008_research48_bindings_pgnet.sql'), 'utf8'));
  check('migration 008 applies over existing 001-007 archive', true);
} catch (e) { check('migration 008 applies over existing 001-007 archive', false, e.message); }
const after8 = await snapshotArchive(db);
check('historical archive rows byte-for-byte unchanged after 008',
  JSON.stringify(after8) === beforeText);
try {
  await db.exec(fs.readFileSync(path.join(ROOT48, '008_research48_bindings_pgnet.sql'), 'utf8'));
  check('migration 008 re-applies safely with historical rows unchanged',
    JSON.stringify(await snapshotArchive(db)) === beforeText);
} catch (e) { check('migration 008 re-applies safely with historical rows unchanged', false, e.message); }

const rs = await roleState48(db);
check('upgraded archive keeps guard46/47 and adds guard48',
  rs.guard46_present === 3 && rs.guard47_present === 3 && rs.guard48_present === 8,
  JSON.stringify({ g46: rs.guard46_present, g47: rs.guard47_present, g48: rs.guard48_present }));
check('upgraded least-privilege worker RPC grants exact (15)',
  JSON.stringify(rs.worker_rpcs) === JSON.stringify(WORKER_RPCS), JSON.stringify(rs.worker_rpcs));
check('upgraded least-privilege enqueuer RPC grants exact (2)',
  JSON.stringify(rs.enqueuer_rpcs) === JSON.stringify(ENQUEUER_RPCS), JSON.stringify(rs.enqueuer_rpcs));
check('upgraded archive has no broad role RPC execute',
  rs.anon_rpcs === 0 && rs.authenticated_rpcs === 0 && rs.service_role_rpcs === 0);
check('upgraded archive has no schema/table exposure and 4.8 tables RLS-locked',
  rs.schema_usage.anon === false && rs.schema_usage.authenticated === false &&
  rs.schema_usage.service_role === false &&
  Object.values(rs.schema_create).every((v) => v === false) &&
  Object.values(rs.table_access).every((v) => v === false) &&
  Object.values(rs.new_tables_select).every((v) => v === false) &&
  Object.values(rs.new_tables_rls).every((v) => v === true) &&
  rs.source_manifest_rls === true && Object.values(rs.source_manifest_select).every((v) => v === false));
check('upgraded pg_net grants revoked from broad and research roles',
  Object.values(rs.pgnet_schema_usage).every((v) => v === false) &&
  Object.values(rs.pgnet_schema_create).every((v) => v === false) &&
  Object.values(rs.pgnet_function_execute).every((v) => v === false) &&
  Object.values(rs.pgnet_table_access).every((v) => v === false));
check('upgraded scheduler wrapper is no-arg SECURITY DEFINER with zero API execute',
  rs.wrapper_definer === true && rs.wrapper_nargs === 0 &&
  /scheduler48_pgnet_post/.test(rs.cron_command || '') &&
  Object.values(rs.wrapper_api_execute).every((v) => v === false));

// Historical append-only and receipt readability.
const upd = await tryQuery(db, "update bfo_research26.archive_cards set key_id = 'tampered'");
check('append-only trigger blocks historical card update',
  !upd.ok && /BFO_RESEARCH26_APPEND_ONLY/.test(upd.message), upd.message || '');
const del = await tryQuery(db, 'delete from bfo_research26.jobs where id = $1', [job.id]);
check('append-only trigger blocks historical job delete',
  !del.ok && /BFO_RESEARCH26_APPEND_ONLY/.test(del.message), del.message || '');
await db.exec('set role bfo_research_worker');
const stored = await tryQuery(db, 'select bfo_research26.get_research_receipt($1) as r', [job.id]);
const evRead = await tryQuery(db, 'select bfo_research26.get_research_evidence($1) as e', [job.id]);
const histBundle = await tryQuery(db, 'select bfo_research26.get_research_bundle($1) as b', [job.id]);
await db.exec('reset role');
check('worker reads historical receipt/evidence and gets null 4.8 bundle',
  stored.ok && stored.rows[0].r.signature === receipt.signature &&
  evRead.ok && evRead.rows[0].e.length === 1 && histBundle.ok && histBundle.rows[0].b === null);

const countsBefore = await tableCounts48(db);
const origBefore = JSON.stringify(await snapshotArchive(db));
await db.exec('begin');
{
  await seedAttestationKey(db);
  const dbNow = (await db.query('select clock_timestamp() as now')).rows[0].now;
  const job16 = await createWeek16Job(db, { idempotencyKey: 'pglite48-upg-1', slot: 'pglite48-upg-1' });
  const items = week16Items('pglite48u');
  const bindings = computeBindings(job16.job.id, items);

  // Forged attestation rejected on upgraded database.
  const badAtt = signAtt({
    jobId: job16.job.id, key: items[0].evidence_key, kind: items[0].kind,
    url: items[0].url, sha256: items[0].sha256, bytes: items[0].bytes,
    sourceId: items[0].source_id, publisher: items[0].publisher, pred: bindings.pred,
  });
  badAtt.signature = '0'.repeat(64);
  await db.exec('savepoint sp_up_bad');
  const bad = await tryQuery(db,
    `select bfo_research26.record_research_input($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13::jsonb,$14::jsonb) as r`,
    [job16.job.id, items[0].evidence_key, items[0].source, items[0].url, items[0].kind,
     items[0].sha256, items[0].bytes, items[0].raw_text, null, items[0].source_id,
     items[0].publisher, bindings.pred, JSON.stringify(badAtt), '{}']);
  await db.exec('rollback to savepoint sp_up_bad');
  check('post-008 upgraded database rejects forged attestation',
    !bad.ok && /G48_ATTESTATION_INVALID/.test(bad.message), bad.message || '');

  await persistInputs(db, job16.job, items, bindings, iso(addSec(dbNow, -3600)));
  const sealed = await sealBundle(db, job16.job, bindings);
  const card = buildCard(job16.job, bindings, { bundleSha: sealed.bundleSha });
  const cardText = JSON.stringify(card);
  const cardIns = await tryQuery(db,
    `insert into bfo_research26.archive_cards(
       id, job_id, season, week, slot, idempotency_key, card_text, card, card_sha256,
       freeze_at, deadline_at, sealed_at, key_id)
     values (gen_random_uuid(), $1, 2026, 16, $2, $3, $4::text, $4::jsonb, $5,
       $6::timestamptz, $7::timestamptz, $6::timestamptz, 'bfo_research26-v1') returning id`,
    [job16.job.id, job16.job.slot, job16.job.idempotency_key, cardText, sha(cardText),
     iso(job16.freeze), iso(job16.deadline)]);
  check('upgraded database accepts valid attested Week 16 input flow and card',
    cardIns.ok, cardIns.ok ? '' : cardIns.message);
  const bind = await tryQuery(db,
    'select prediction_input_sha256 from bfo_research26.publication_bindings where job_id=$1',
    [job16.job.id]);
  check('upgraded database creates publication binding with prediction hash',
    bind.ok && bind.rows[0].prediction_input_sha256 === bindings.pred);
  await db.exec('rollback');
}
const countsAfter = await tableCounts48(db);
check('zero new test rows remain after upgrade check rollback (historical rows unchanged)',
  JSON.stringify(countsAfter) === JSON.stringify(countsBefore),
  JSON.stringify({ before: countsBefore, after: countsAfter }));
check('historical archive still byte-for-byte unchanged at end',
  JSON.stringify(await snapshotArchive(db)) === origBefore);

await db.close();
const passed = checks.filter((c) => c.ok).length;
console.log(JSON.stringify({
  engine: 'PGlite PostgreSQL 19 WASM + local HMAC shim + local pg_cron/pg_net stubs',
  live_supabase: false,
  upgrade: '001-006 with historical rows -> 007 -> 008',
  passed, total: checks.length, checks,
}, null, 2));
if (passed !== checks.length) process.exitCode = 1;
