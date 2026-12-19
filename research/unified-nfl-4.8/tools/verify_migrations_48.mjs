// Local PostgreSQL-engine verification for Research 4.8: fresh 001-008.
// NOT live Supabase. PGlite PostgreSQL 19 WASM + local HMAC shim + local
// pg_cron/pg_net stubs. Proves migrations, least privilege, server-side
// attestations, complete coverage, card/publication binding, append-only,
// pg_net lockdown and zero leftover test rows.
// Run: PGLITE_SCRATCH=/tmp/pglite-test node verify_migrations_48.mjs
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';
import {
  ATT_KEY, ATT_KEY_ID, PRELUDE, RECEIPT_KEY, roleState48, snapshotArchive,
  tableCounts48, tryQuery,
} from './pglite_common_48.mjs';
import {
  addSec, buildCard, computeBindings, createWeek16Job, insertCard, iso, persistInputs,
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
const WORKER_RPCS = [
  'archive_research_card', 'block_research_job', 'claim_research_job',
  'claim_research_job_by_id', 'get_research_binding', 'get_research_bundle',
  'get_research_evidence', 'get_research_receipt', 'record_research_evidence',
  'record_research_input', 'record_research_supplement', 'research_server_time',
  'scheduler_selfcheck', 'seal_research_bundle', 'staging_selfcheck',
];
const ENQUEUER_RPCS = ['enqueue_research_job', 'research_server_time'];

async function freshDb() {
  const db = new PGlite();
  await db.waitReady;
  await db.exec(PRELUDE);
  return db;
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
async function apply48(db) {
  await db.exec(fs.readFileSync(path.join(ROOT48, '008_research48_bindings_pgnet.sql'), 'utf8'));
}

async function expectFail(db, label, sql, params, pattern) {
  await db.exec('savepoint sp_expect');
  const result = await tryQuery(db, sql, params);
  await db.exec('rollback to savepoint sp_expect');
  check(label, !result.ok && pattern.test(result.message || ''),
    result.ok ? 'unexpected success' : (result.message || '').slice(0, 180));
}

// --- Fresh 001-008 main checks. ---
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
  for (const [label, fn] of [['006', apply46], ['007', apply47], ['008', apply48]]) {
    try {
      await fn(db);
      check(`4.8 fresh migration ${label} applies`, true);
    } catch (e) { check(`4.8 fresh migration ${label} applies`, false, e.message); }
  }
  try {
    await apply48(db);
    check('4.8 fresh migration 008 re-applies safely', true);
  } catch (e) { check('4.8 fresh migration 008 re-applies safely', false, e.message); }

  const rs = await roleState48(db);
  const sc = (await db.query('select bfo_research26.staging_selfcheck() as s')).rows[0].s;
  check('4.5 selfcheck still reports broad roles revoked',
    sc.migration_version === '4.5' && sc.service_role_schema_usage === false &&
    sc.anon_schema_usage === false && sc.authenticated_schema_usage === false);
  check('guard46 (3), guard47 (3) and guard48 (8) all preserved/added',
    rs.guard46_present === 3 && rs.guard47_present === 3 && rs.guard48_present === 8,
    JSON.stringify({ g46: rs.guard46_present, g47: rs.guard47_present, g48: rs.guard48_present }));
  check('worker RPC grant is exact least privilege (15 RPCs)',
    JSON.stringify(rs.worker_rpcs) === JSON.stringify(WORKER_RPCS), JSON.stringify(rs.worker_rpcs));
  check('enqueuer RPC grant is exact least privilege (2 RPCs)',
    JSON.stringify(rs.enqueuer_rpcs) === JSON.stringify(ENQUEUER_RPCS), JSON.stringify(rs.enqueuer_rpcs));
  check('anon/authenticated/service_role have zero archive RPC execute grants',
    rs.anon_rpcs === 0 && rs.authenticated_rpcs === 0 && rs.service_role_rpcs === 0,
    JSON.stringify({ anon: rs.anon_rpcs, auth: rs.authenticated_rpcs, service: rs.service_role_rpcs }));
  check('no archive schema exposure: only worker/enqueuer USAGE, no CREATE',
    rs.schema_usage.worker === true && rs.schema_usage.enqueuer === true &&
    rs.schema_usage.anon === false && rs.schema_usage.authenticated === false &&
    rs.schema_usage.service_role === false && Object.values(rs.schema_create).every((v) => v === false));
  check('no direct archive table access for any API role (including 4.8 tables)',
    Object.values(rs.table_access).every((v) => v === false), JSON.stringify(rs.table_access));
  check('4.8 tables are RLS-locked and unreadable by every API role',
    ['prefreeze_inputs', 'prefreeze_bundles', 'publication_bindings', 'research48_attestation_keys']
      .every((t) => rs.new_tables_rls[t] === true) &&
    Object.values(rs.new_tables_select).every((v) => v === false),
    JSON.stringify(rs.new_tables_select));
  check('source_manifest remains RLS-locked with zero API select',
    rs.source_manifest_rls === true && Object.values(rs.source_manifest_select).every((v) => v === false));
  check('guard48 helper/trigger functions have zero API execute grants',
    Object.values(rs.guard48_execute).every((v) => v === false), JSON.stringify(rs.guard48_execute));
  check('pg_net schema USAGE/CREATE revoked from broad and research roles',
    Object.values(rs.pgnet_schema_usage).every((v) => v === false) &&
    Object.values(rs.pgnet_schema_create).every((v) => v === false),
    JSON.stringify({ usage: rs.pgnet_schema_usage, create: rs.pgnet_schema_create }));
  check('pg_net functions have zero EXECUTE for broad and research roles',
    Object.values(rs.pgnet_function_execute).every((v) => v === false),
    JSON.stringify(rs.pgnet_function_execute));
  check('pg_net tables have zero access for broad and research roles',
    Object.values(rs.pgnet_table_access).every((v) => v === false),
    JSON.stringify(rs.pgnet_table_access));
  check('pg_net owner diagnostic available (local stub owner)',
    typeof rs.pgnet_schema_owner === 'string' && rs.pgnet_schema_owner.length > 0 &&
    Array.isArray(rs.pgnet_function_owners),
    `schema_owner=${rs.pgnet_schema_owner} functions=${JSON.stringify(rs.pgnet_function_owners)}`);
  check('scheduler48_pgnet_post is no-argument SECURITY DEFINER, zero API execute',
    rs.wrapper_definer === true && rs.wrapper_nargs === 0 &&
    Object.values(rs.wrapper_api_execute).every((v) => v === false),
    JSON.stringify(rs.wrapper_api_execute));
  check('cron job routes through pinned no-argument wrapper',
    /scheduler48_pgnet_post/.test(rs.cron_command || ''), rs.cron_command || '');

  // Runtime role enforcement.
  await db.exec('set role bfo_research_worker');
  const wEnqueue = await tryQuery(db, "select bfo_research26.enqueue_research_job('role-x',2026,16,'role-x','2026-12-23T16:00:00Z','2026-12-23T16:30:00Z','2026-12-24T16:00:00Z','{}'::jsonb) as j");
  const wSelect = await tryQuery(db, 'select count(*) from bfo_research26.prefreeze_inputs');
  const wNet = await tryQuery(db, "select net.http_post('https://evil.invalid', '{}'::jsonb, '{}'::jsonb, '{}'::jsonb, 1000)");
  const wWrapper = await tryQuery(db, 'select bfo_research26.scheduler48_pgnet_post() as r');
  await db.exec('reset role');
  check('worker cannot enqueue, read inputs directly, call pg_net or wrapper',
    !wEnqueue.ok && !wSelect.ok && !wNet.ok && !wWrapper.ok &&
    /permission denied/i.test(wEnqueue.message) && /permission denied/i.test(wNet.message) &&
    /permission denied/i.test(wWrapper.message),
    [wEnqueue.message, wNet.message].join(' | ').slice(0, 180));
  await db.exec('set role bfo_research_enqueuer');
  const eClaim = await tryQuery(db, "select bfo_research26.claim_research_job('w',300) as j");
  const eBundle = await tryQuery(db, "select bfo_research26.get_research_bundle('00000000-0000-4000-8000-000000000001') as e");
  await db.exec('reset role');
  check('enqueuer cannot claim or read 4.8 bundle',
    !eClaim.ok && !eBundle.ok && /permission denied/i.test(eClaim.message) && /permission denied/i.test(eBundle.message));
  await db.exec('set role service_role');
  const sTime = await tryQuery(db, 'select bfo_research26.research_server_time() as t');
  const sJobs = await tryQuery(db, 'select count(*) from bfo_research26.jobs');
  await db.exec('reset role');
  check('service_role has zero archive RPC or table access',
    !sTime.ok && !sJobs.ok && /permission denied/i.test(sTime.message));
  await db.exec('set role anon');
  const aNet = await tryQuery(db, "select net.http_post('https://evil.invalid', '{}'::jsonb, '{}'::jsonb, '{}'::jsonb, 1000)");
  const aQueue = await tryQuery(db, 'select count(*) from net.http_request_queue');
  await db.exec('reset role');
  check('anon has no pg_net function or table access',
    !aNet.ok && !aQueue.ok && /permission denied/i.test(aNet.message));

  // Pinned wrapper call as owner in rolled-back transaction.
  await db.exec('begin');
  await db.query("insert into bfo_research26.scheduler_config(name,value) values ('worker_tick_url','https://staging.example.invalid/tick') on conflict (name) do update set value=excluded.value");
  await db.query("insert into bfo_research26.scheduler_config(name,value) values ('worker_hmac','unit-test-only-scheduler-hmac-key-0123456789abcdef') on conflict (name) do update set value=excluded.value");
  const wrap = await tryQuery(db, 'select bfo_research26.scheduler48_pgnet_post() as r');
  const sent = await tryQuery(db, "select url, headers, body from net._sent order by id desc limit 1");
  await db.exec('rollback');
  check('pinned wrapper posts to configured URL with fixed headers and no caller input',
    wrap.ok && wrap.rows[0].r.requested === true && sent.ok &&
    sent.rows[0].url === 'https://staging.example.invalid/tick' &&
    sent.rows[0].headers['User-Agent'] === 'ForecastEdge-Research48-pg-cron' &&
    typeof sent.rows[0].headers['X-Research42-Signature'] === 'string',
    wrap.ok ? '' : wrap.message);

  // Full prospective database flow and forged matrix inside one rolled-back transaction.
  await db.exec('begin');
  await seedAttestationKey(db);
  const now = (await db.query('select clock_timestamp() as now')).rows[0].now;
  const job1 = await createWeek16Job(db, { idempotencyKey: 'pglite48-job-1', slot: 'pglite48-slot-1' });
  const items1 = week16Items('pglite48a');
  const bindings1 = computeBindings(job1.job.id, items1);
  const stored1 = await persistInputs(db, job1.job, items1, bindings1, iso(addSec(now, -3600)));
  check('both raw and binary pre-freeze inputs and evidence commit', stored1.length === 2 &&
    stored1.every((s) => s.evResult.duplicate === false));
  const sealed1 = await sealBundle(db, job1.job, bindings1);
  check('sealed pre-freeze bundle returned duplicate=false', sealed1.sealed.duplicate === false);
  const gotBundle = await tryQuery(db, 'select bfo_research26.get_research_bundle($1) as b', [job1.job.id]);
  check('worker bundle RPC returns persisted bundle and complete inputs',
    gotBundle.ok && gotBundle.rows[0].b.input_count === 2 &&
    gotBundle.rows[0].b.bundle_sha256 === sealed1.bundleSha &&
    gotBundle.rows[0].b.inputs.length === 2 &&
    gotBundle.rows[0].b.inputs.some((i) => i.content_base64 !== null));

  // Forged matrix.
  const rawItem = items1[0];
  const binaryItem = items1[1];
  const forgedSig = signAtt({
    jobId: job1.job.id, key: 'pglite48:forged-input', kind: rawItem.kind,
    url: rawItem.url, sha256: rawItem.sha256, bytes: rawItem.bytes,
    sourceId: rawItem.source_id, publisher: rawItem.publisher, pred: bindings1.pred,
  });
  forgedSig.signature = '0'.repeat(64);
  await expectFail(db, 'forged source attestation signature rejected',
    `select bfo_research26.record_research_input($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13::jsonb,$14::jsonb) as r`,
    [job1.job.id, 'pglite48:forged-input', rawItem.source, rawItem.url, rawItem.kind,
     rawItem.sha256, rawItem.bytes, rawItem.raw_text, null, rawItem.source_id,
     rawItem.publisher, bindings1.pred, JSON.stringify(forgedSig), '{}'],
    /G48_ATTESTATION_INVALID/);

  const forgedBinAtt = signAtt({
    jobId: job1.job.id, key: 'pglite48:forged-bin', kind: rawItem.kind,
    url: rawItem.url, sha256: rawItem.sha256, bytes: rawItem.bytes,
    sourceId: rawItem.source_id, publisher: rawItem.publisher, pred: bindings1.pred,
  });
  await expectFail(db, 'forged binary_verified flag on raw input rejected',
    `select bfo_research26.record_research_input($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13::jsonb,$14::jsonb) as r`,
    [job1.job.id, 'pglite48:forged-bin', rawItem.source, rawItem.url, rawItem.kind,
     rawItem.sha256, rawItem.bytes, rawItem.raw_text, null, rawItem.source_id,
     rawItem.publisher, bindings1.pred, JSON.stringify(forgedBinAtt),
     JSON.stringify({ source_auth: { binary_verified: true } })],
    /G48_FORGED_BINARY_FLAG/);

  const badSha = '0'.repeat(64);
  const tamperedAtt = signAtt({
    jobId: job1.job.id, key: 'pglite48:tampered', kind: rawItem.kind,
    url: rawItem.url, sha256: badSha, bytes: rawItem.bytes,
    sourceId: rawItem.source_id, publisher: rawItem.publisher, pred: bindings1.pred,
  });
  await expectFail(db, 'tampered content digest rejected',
    `select bfo_research26.record_research_input($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13::jsonb,$14::jsonb) as r`,
    [job1.job.id, 'pglite48:tampered', rawItem.source, rawItem.url, rawItem.kind,
     badSha, rawItem.bytes, rawItem.raw_text, null, rawItem.source_id,
     rawItem.publisher, bindings1.pred, JSON.stringify(tamperedAtt), '{}'],
    /G48_INPUT_DIGEST_MISMATCH/);

  await expectFail(db, 'forged unauthenticated host evidence rejected',
    `select bfo_research26.record_research_evidence($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,true,$11,$12::jsonb) as r`,
    [job1.job.id, 'pglite48:forged-host', 'test', 'https://example.invalid/page', 'MANIFEST',
     iso(addSec(now, -3600)), null, rawItem.sha256, rawItem.bytes, 'VERIFIED',
     rawItem.raw_text, JSON.stringify(stored1[0].meta)],
    /G47_EVIDENCE_UNAUTHENTICATED/);

  const swapMeta = JSON.parse(JSON.stringify(stored1[0].meta));
  swapMeta.source_auth = {
    verified: true, source_id: rawItem.source_id, host: 'github.com',
    publisher: rawItem.publisher, digest: rawItem.sha256, bytes: rawItem.bytes,
    raw_present: false, binary_verified: true, signature_verified: false,
  };
  swapMeta.prefreeze_input_key = binaryItem.evidence_key;
  swapMeta.attestation = stored1[1].att;
  await expectFail(db, 'swapped evidence against another persisted input rejected',
    `select bfo_research26.record_research_evidence($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,true,$11,$12::jsonb) as r`,
    [job1.job.id, 'pglite48:swap', rawItem.source, rawItem.url, rawItem.kind,
     iso(addSec(now, -3600)), null, rawItem.sha256, rawItem.bytes, 'VERIFIED', null,
     JSON.stringify(swapMeta)],
    /G48_EVIDENCE_MISMATCH/);

  await expectFail(db, 'card with mismatched prediction binding rejected',
    `insert into bfo_research26.archive_cards(
       id, job_id, season, week, slot, idempotency_key, card_text, card, card_sha256,
       freeze_at, deadline_at, sealed_at, key_id)
     values (gen_random_uuid(), $1, 2026, 16, $2, $3, $4::text, $4::jsonb, $5,
       $6::timestamptz, $7::timestamptz, $6::timestamptz, 'bfo_research26-v1')`,
    (() => {
      const c = buildCard(job1.job, bindings1, {
        bundleSha: sealed1.bundleSha,
        evidence: { prediction_input_sha256: '0'.repeat(64) },
      });
      const t = JSON.stringify(c);
      return [job1.job.id, job1.job.slot, job1.job.idempotency_key, t, sha(t),
        iso(job1.freeze), iso(job1.deadline)];
    })(),
    /G48_CARD_BINDING_MISMATCH/);

  // Missing evidence item: persisted inputs and bundle exist, one evidence row omitted.
  const job2 = await createWeek16Job(db, { idempotencyKey: 'pglite48-job-2', slot: 'pglite48-slot-2' });
  const items2 = week16Items('pglite48m');
  const bindings2 = computeBindings(job2.job.id, items2);
  await persistInputs(db, job2.job, items2, bindings2, iso(addSec(now, -3600)),
    { skipEvidenceFor: [items2[1].evidence_key] });
  const sealed2 = await sealBundle(db, job2.job, bindings2);
  await expectFail(db, 'card missing one evidence item rejected',
    `insert into bfo_research26.archive_cards(
       id, job_id, season, week, slot, idempotency_key, card_text, card, card_sha256,
       freeze_at, deadline_at, sealed_at, key_id)
     values (gen_random_uuid(), $1, 2026, 16, $2, $3, $4::text, $4::jsonb, $5,
       $6::timestamptz, $7::timestamptz, $6::timestamptz, 'bfo_research26-v1')`,
    (() => {
      const c = buildCard(job2.job, bindings2, { bundleSha: sealed2.bundleSha });
      const t = JSON.stringify(c);
      return [job2.job.id, job2.job.slot, job2.job.idempotency_key, t, sha(t),
        iso(job2.freeze), iso(job2.deadline)];
    })(),
    /G47_CARD_EVIDENCE_INVALID|G48_CARD_BINDING_MISMATCH|G48_CARD_COVERAGE_MISMATCH/);

  // Valid card with complete attested coverage and matching binding.
  const validCard = buildCard(job1.job, bindings1, { bundleSha: sealed1.bundleSha });
  const validIns = await tryQuery(db,
    `insert into bfo_research26.archive_cards(
       id, job_id, season, week, slot, idempotency_key, card_text, card, card_sha256,
       freeze_at, deadline_at, sealed_at, key_id)
     values (gen_random_uuid(), $1, 2026, 16, $2, $3, $4::text, $4::jsonb, $5,
       $6::timestamptz, $7::timestamptz, $6::timestamptz, 'bfo_research26-v1') returning id`,
    [job1.job.id, job1.job.slot, job1.job.idempotency_key, JSON.stringify(validCard),
     sha(JSON.stringify(validCard)), iso(job1.freeze), iso(job1.deadline)]);
  check('valid card with complete attested coverage and binding passes guards 46/47/48',
    validIns.ok, validIns.ok ? '' : validIns.message);
  const bindingRow = await tryQuery(db,
    'select to_jsonb(pb) as b from bfo_research26.publication_bindings pb where pb.job_id=$1',
    [job1.job.id]);
  check('publication binding record stores exact bundle/evidence/input hashes',
    bindingRow.ok && bindingRow.rows[0].b &&
    bindingRow.rows[0].b.bundle_sha256 === sealed1.bundleSha &&
    bindingRow.rows[0].b.input_keys_sha256 === bindings1.keysSha &&
    bindingRow.rows[0].b.evidence_set_sha256 === bindings1.setSha &&
    bindingRow.rows[0].b.prediction_input_sha256 === bindings1.pred &&
    bindingRow.rows[0].b.input_count === 2,
    bindingRow.ok ? '' : bindingRow.message);
  const gotBinding = await tryQuery(db,
    'select bfo_research26.get_research_binding($1) as b', [job1.job.id]);
  check('worker binding RPC returns the publication binding record',
    gotBinding.ok && gotBinding.rows[0].b.prediction_input_sha256 === bindings1.pred);

  await expectFail(db, 'append-only trigger blocks input update',
    'update bfo_research26.prefreeze_inputs set source = $1 where job_id = $2',
    ['tampered', job1.job.id], /BFO_RESEARCH26_APPEND_ONLY/);
  await expectFail(db, 'append-only trigger blocks bundle delete',
    'delete from bfo_research26.prefreeze_bundles where job_id = $1',
    [job1.job.id], /BFO_RESEARCH26_APPEND_ONLY/);
  await expectFail(db, 'append-only trigger blocks publication binding update',
    'update bfo_research26.publication_bindings set input_count = 99 where job_id = $1',
    [job1.job.id], /BFO_RESEARCH26_APPEND_ONLY/);

  await db.exec('rollback');
  const remaining = await tableCounts48(db);
  check('zero leftover test rows after fresh 001-008 transaction rollback',
    Object.values(remaining).every((n) => n === 0), JSON.stringify(remaining));
  await db.close();
}

// --- 4.6 rollback guard compatibility on a separate 001-006 database. ---
{
  const db = await freshDb();
  await apply45(db);
  await apply46(db);
  let err = '';
  try {
    const rollback46 = fs.readFileSync(path.resolve(ROOT46, 'tests', 'rollback_regression.sql'), 'utf8');
    await db.exec(rollback46);
  } catch (e) { err = e.message; }
  check('4.6 rollback regression passes 19 assertions on 001-006', err === '', err.slice(0, 180));
  const counts46 = await tableCounts48(db);
  check('4.6 rollback regression leaves zero test rows',
    Object.values(counts46).every((n) => n === 0), JSON.stringify(counts46));
  const snapBefore = JSON.stringify(await snapshotArchive(db));
  await apply47(db);
  await apply48(db);
  check('001-006 -> 007 -> 008 leaves existing archive rows byte-for-byte unchanged',
    JSON.stringify(await snapshotArchive(db)) === snapBefore);
  const rs = await roleState48(db);
  check('upgraded database keeps guard46/47 and adds guard48',
    rs.guard46_present === 3 && rs.guard47_present === 3 && rs.guard48_present === 8);
  await db.close();
}

const passed = checks.filter((c) => c.ok).length;
console.log(JSON.stringify({
  engine: 'PGlite PostgreSQL 19 WASM + local HMAC shim + local pg_cron/pg_net stubs',
  live_supabase: false,
  fresh_migrations: '001-008',
  passed, total: checks.length, checks,
}, null, 2));
if (passed !== checks.length) process.exitCode = 1;
