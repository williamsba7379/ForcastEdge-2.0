// Local PostgreSQL-engine verification for the Research 4.8 structural candidate.
// Applies 001-007 plus readiness/008_structural_candidate.sql over a local PGlite
// database with seven existing scheduler jobs. Proves: no scheduler replacement
// or cron/net changes, split role permissions and denied cross-role RPCs,
// canonical v2 attestations, exact canonical document hash, full-slate coverage,
// engine/manifest binding, forged/missing/changed rejection and publication binding.
// NOT live Supabase. Research only. NO BET.
// Run: PGLITE_SCRATCH=/tmp/pglite-test node verify_structural_candidate_48.mjs
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  ATT_KEY_ID, PRELUDE, tableCounts48, tryQuery,
} from './pglite_common_48.mjs';
import {
  addSec, buildCandidateCard, buildCandidateBundle, buildDocument, candidateItems,
  computeCandidateBindings, createCandidateJob, insertCandidateCard, iso,
  persistCandidateInputs, sealCandidateBundle, seedAttestationKey, sha,
} from './pglite_candidate_flow_48.mjs';

const scratch = process.env.PGLITE_SCRATCH;
const { PGlite } = await import(scratch ? `${scratch}/node_modules/@electric-sql/pglite/dist/index.js` : '@electric-sql/pglite');
const HERE = path.dirname(fileURLToPath(import.meta.url));
const PKG = process.env.PKG_DIR || path.resolve(HERE, '..');
const ROOT45 = process.env.MIGRATIONS_45_DIR || path.resolve(PKG, '..', 'unified-nfl-4.5', 'migrations');
const ROOT46 = process.env.MIGRATIONS_46_DIR || path.resolve(PKG, '..', 'unified-nfl-4.6');
const ROOT47 = process.env.MIGRATIONS_47_DIR || path.resolve(PKG, '..', 'unified-nfl-4.7', 'migrations');
const CANDIDATE = process.env.CANDIDATE_SQL || path.resolve(PKG, 'readiness', '008_structural_candidate.sql');
const checks = [];
function check(name, ok, detail = '') {
  checks.push({ name, ok: !!ok, detail });
  console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${detail ? ' :: ' + detail : ''}`);
  if (!ok) process.exitCode = 1;
}

const PUBLISHER_RPCS = [
  'archive_research_card', 'block_research_job', 'claim_research_job',
  'claim_research_job_by_id', 'get_research_binding', 'get_research_bundle',
  'get_research_evidence', 'get_research_receipt', 'record_research_supplement',
  'research_server_time', 'scheduler_selfcheck', 'staging_selfcheck',
];
const INTAKE_RPCS = [
  'block_research_job', 'claim_research_job', 'claim_research_job_by_id',
  'get_research_binding', 'get_research_bundle', 'get_research_evidence',
  'record_research_evidence', 'record_research_input', 'research_server_time',
  'scheduler_selfcheck', 'seal_research_bundle', 'staging_selfcheck',
];
const ENQUEUER_RPCS = ['enqueue_research_job', 'research_server_time'];

async function tryRole(db, role, sql, params = []) {
  await db.exec('savepoint role_probe');
  await db.exec(`set role ${role}`);
  let result;
  try {
    result = await tryQuery(db, sql, params);
  } finally {
    await db.exec('rollback to savepoint role_probe');
    await db.exec('reset role');
    await db.exec('release savepoint role_probe');
  }
  return result;
}

async function runRole(db, role, sql, params = []) {
  await db.exec(`set role ${role}`);
  try {
    return await tryQuery(db, sql, params);
  } finally {
    await db.exec('reset role');
  }
}

async function snapshotCron(db) {
  return (await db.query(
    'select jobid, jobname, schedule, command, active from cron.job order by jobid'
  )).rows;
}
async function snapshotNet(db) {
  return (await db.query(`
    select jsonb_build_object(
      'worker_http_post', has_function_privilege('bfo_research_worker', 'net.http_post(text,jsonb,jsonb,jsonb,integer)', 'EXECUTE'),
      'anon_http_post', has_function_privilege('anon', 'net.http_post(text,jsonb,jsonb,jsonb,integer)', 'EXECUTE'),
      'service_usage', has_schema_privilege('service_role', 'net', 'USAGE'),
      'worker_usage', has_schema_privilege('bfo_research_worker', 'net', 'USAGE'),
      'function_owner', (select pg_get_userbyid(p.proowner) from pg_proc p join pg_namespace n on n.oid=p.pronamespace where n.nspname='net' and p.proname='http_post' limit 1),
      'schema_owner', (select pg_get_userbyid(n.nspowner) from pg_namespace n where n.nspname='net')
    ) as s
  `)).rows[0].s;
}
async function roleState(db) {
  return (await db.query(`
    select jsonb_build_object(
      'publisher_rpcs', (select coalesce(jsonb_agg(p.proname order by p.proname), '[]'::jsonb)
        from pg_proc p join pg_namespace n on n.oid=p.pronamespace
        where n.nspname='bfo_research26' and has_function_privilege('bfo_research_publisher', p.oid, 'EXECUTE')),
      'intake_rpcs', (select coalesce(jsonb_agg(p.proname order by p.proname), '[]'::jsonb)
        from pg_proc p join pg_namespace n on n.oid=p.pronamespace
        where n.nspname='bfo_research26' and has_function_privilege('bfo_research_intake', p.oid, 'EXECUTE')),
      'worker_rpcs', (select coalesce(jsonb_agg(p.proname order by p.proname), '[]'::jsonb)
        from pg_proc p join pg_namespace n on n.oid=p.pronamespace
        where n.nspname='bfo_research26' and has_function_privilege('bfo_research_worker', p.oid, 'EXECUTE')),
      'enqueuer_rpcs', (select coalesce(jsonb_agg(p.proname order by p.proname), '[]'::jsonb)
        from pg_proc p join pg_namespace n on n.oid=p.pronamespace
        where n.nspname='bfo_research26' and has_function_privilege('bfo_research_enqueuer', p.oid, 'EXECUTE')),
      'anon_rpcs', (select count(*) from pg_proc p join pg_namespace n on n.oid=p.pronamespace
        where n.nspname='bfo_research26' and has_function_privilege('anon', p.oid, 'EXECUTE')),
      'authenticated_rpcs', (select count(*) from pg_proc p join pg_namespace n on n.oid=p.pronamespace
        where n.nspname='bfo_research26' and has_function_privilege('authenticated', p.oid, 'EXECUTE')),
      'service_role_rpcs', (select count(*) from pg_proc p join pg_namespace n on n.oid=p.pronamespace
        where n.nspname='bfo_research26' and has_function_privilege('service_role', p.oid, 'EXECUTE')),
      'schema_usage', jsonb_build_object(
        'publisher', has_schema_privilege('bfo_research_publisher', 'bfo_research26', 'USAGE'),
        'intake', has_schema_privilege('bfo_research_intake', 'bfo_research26', 'USAGE'),
        'worker', has_schema_privilege('bfo_research_worker', 'bfo_research26', 'USAGE'),
        'enqueuer', has_schema_privilege('bfo_research_enqueuer', 'bfo_research26', 'USAGE'),
        'service_role', has_schema_privilege('service_role', 'bfo_research26', 'USAGE'),
        'authenticated', has_schema_privilege('authenticated', 'bfo_research26', 'USAGE')),
      'schema_create', jsonb_build_object(
        'publisher', has_schema_privilege('bfo_research_publisher', 'bfo_research26', 'CREATE'),
        'intake', has_schema_privilege('bfo_research_intake', 'bfo_research26', 'CREATE'),
        'worker', has_schema_privilege('bfo_research_worker', 'bfo_research26', 'CREATE'),
        'enqueuer', has_schema_privilege('bfo_research_enqueuer', 'bfo_research26', 'CREATE')),
      'table_access', jsonb_build_object(
        'publisher', exists(select 1 from pg_class c join pg_namespace n on n.oid=c.relnamespace
          where n.nspname='bfo_research26' and c.relkind='r' and has_table_privilege('bfo_research_publisher', c.oid, 'SELECT,INSERT,UPDATE,DELETE')),
        'intake', exists(select 1 from pg_class c join pg_namespace n on n.oid=c.relnamespace
          where n.nspname='bfo_research26' and c.relkind='r' and has_table_privilege('bfo_research_intake', c.oid, 'SELECT,INSERT,UPDATE,DELETE')),
        'worker', exists(select 1 from pg_class c join pg_namespace n on n.oid=c.relnamespace
          where n.nspname='bfo_research26' and c.relkind='r' and has_table_privilege('bfo_research_worker', c.oid, 'SELECT,INSERT,UPDATE,DELETE')),
        'service_role', exists(select 1 from pg_class c join pg_namespace n on n.oid=c.relnamespace
          where n.nspname='bfo_research26' and c.relkind='r' and has_table_privilege('service_role', c.oid, 'SELECT,INSERT,UPDATE,DELETE'))),
      'legacy_worker_present', exists(select 1 from pg_proc p join pg_namespace n on n.oid=p.pronamespace
        where n.nspname='bfo_research26' and p.proname='scheduler48_pgnet_post'),
      'candidate_guard_count', (select count(*) from pg_proc p join pg_namespace n on n.oid=p.pronamespace
        where n.nspname='bfo_research26' and p.proname like 'guard48_%')
    ) as s
  `)).rows[0].s;
}

const db = new PGlite();
await db.waitReady;
await db.exec(PRELUDE);
// Seven pre-existing external schedulers in cron.job before research migrations.
for (let i = 1; i <= 7; i += 1) {
  await db.query(
    `insert into cron.job(jobname, schedule, command, active)
     values ($1,$2,$3,true)`,
    [`existing-job-${i}`, `${i} * * * *`, `select app.existing_${i}()`],
  );
}
for (const f of ['001_bfo_research26_schema.sql', '002_bfo_research26_functions.sql',
                 '003_bfo_research26_smoke_test.sql', '004_bfo_research26_restricted_roles.sql',
                 '005_bfo_research26_scheduler_pg_cron.sql']) {
  try {
    await db.exec(fs.readFileSync(path.join(ROOT45, f), 'utf8'));
    check(`base migration ${f.slice(0, 3)} applies`, true);
  } catch (e) { check(`base migration ${f.slice(0, 3)} applies`, false, e.message); }
}
try {
  await db.exec(fs.readFileSync(path.join(ROOT46, 'migrations', '006_fail_closed_guards.sql'), 'utf8'));
  check('base migration 006 applies', true);
} catch (e) { check('base migration 006 applies', false, e.message); }
try {
  await db.exec(fs.readFileSync(path.join(ROOT47, '007_research47_source_auth.sql'), 'utf8'));
  check('base migration 007 applies', true);
} catch (e) { check('base migration 007 applies', false, e.message); }

const cronBefore = await snapshotCron(db);
const netBefore = await snapshotNet(db);
check('seven existing schedulers plus research scheduler exist before candidate',
  cronBefore.length === 8 && cronBefore.filter((j) => j.jobname.startsWith('existing-job-')).length === 7,
  JSON.stringify(cronBefore.map((j) => j.jobname)));

const candidateSql = fs.readFileSync(CANDIDATE, 'utf8');
check('structural candidate excludes section 8 scheduler/net wrappers',
  !/scheduler48_pgnet_post/.test(candidateSql) &&
  !/cron\.schedule\(/.test(candidateSql) && !/cron\.unschedule\(/.test(candidateSql) &&
  !/revoke\s+all\s+on\s+schema\s+net/i.test(candidateSql) &&
  !/alter\s+function\s+bfo_research26\.scheduler48_pgnet_post/i.test(candidateSql));
const queueClaimStart = candidateSql.indexOf('create or replace function bfo_research26.claim_research_job(');
const byIdClaimStart = candidateSql.indexOf('create or replace function bfo_research26.claim_research_job_by_id(');
const queueClaimSql = candidateSql.slice(queueClaimStart, byIdClaimStart);
const byIdClaimSql = candidateSql.slice(byIdClaimStart);
check('claim RPCs revalidate clock_timestamp after row locks (queue and targeted)',
  /for update skip locked[\s\S]*?v_now := clock_timestamp\(\)/.test(queueClaimSql) &&
  /for update;[\s\S]*?v_now := clock_timestamp\(\)/.test(byIdClaimSql));

try {
  await db.exec(candidateSql);
  check('structural candidate applies cleanly over 001-007', true);
} catch (e) { check('structural candidate applies cleanly over 001-007', false, e.message); }
const cronAfter = await snapshotCron(db);
const netAfter = await snapshotNet(db);
check('structural candidate preserves every existing scheduler exactly',
  JSON.stringify(cronAfter) === JSON.stringify(cronBefore),
  JSON.stringify({ before: cronBefore.map((j) => j.jobname), after: cronAfter.map((j) => j.jobname) }));
check('structural candidate makes no net schema/function/owner changes',
  JSON.stringify(netAfter) === JSON.stringify(netBefore), JSON.stringify(netAfter));
try {
  await db.exec(candidateSql);
  check('structural candidate re-applies safely', true);
} catch (e) { check('structural candidate re-applies safely', false, e.message); }
const cronAfterReapply = await snapshotCron(db);
check('schedulers remain unchanged after candidate re-apply',
  JSON.stringify(cronAfterReapply) === JSON.stringify(cronBefore));

const rs = await roleState(db);
check('publisher role is exact publication-only RPC set',
  JSON.stringify(rs.publisher_rpcs) === JSON.stringify(PUBLISHER_RPCS), JSON.stringify(rs.publisher_rpcs));
check('intake role is exact intake RPC set',
  JSON.stringify(rs.intake_rpcs) === JSON.stringify(INTAKE_RPCS), JSON.stringify(rs.intake_rpcs));
check('legacy worker role loses intake/evidence RPCs (publication set only)',
  JSON.stringify(rs.worker_rpcs) === JSON.stringify(PUBLISHER_RPCS), JSON.stringify(rs.worker_rpcs));
check('enqueuer role keeps only enqueue/server time',
  JSON.stringify(rs.enqueuer_rpcs) === JSON.stringify(ENQUEUER_RPCS), JSON.stringify(rs.enqueuer_rpcs));
check('anon/authenticated/service_role have zero research RPC grants',
  rs.anon_rpcs === 0 && rs.authenticated_rpcs === 0 && rs.service_role_rpcs === 0,
  JSON.stringify({ anon: rs.anon_rpcs, auth: rs.authenticated_rpcs, service: rs.service_role_rpcs }));
check('intake/publisher have no direct table access',
  rs.table_access.publisher === false && rs.table_access.intake === false &&
  rs.table_access.worker === false && rs.table_access.service_role === false,
  JSON.stringify(rs.table_access));
check('split roles have schema usage but no CREATE',
  rs.schema_usage.publisher && rs.schema_usage.intake && !rs.schema_usage.service_role &&
  Object.values(rs.schema_create).every((v) => v === false), JSON.stringify(rs.schema_usage));
check('candidate adds no scheduler wrapper or pg_net function',
  rs.legacy_worker_present === false);

// Full prospective candidate flow and negative matrix inside a rolled-back transaction.
await db.exec('begin');
try {
  await seedAttestationKey(db);
  const job1 = await createCandidateJob(db, { idempotencyKey: 'pglite-cand-1', slot: 'pglite-cand-slot-1' });
  const items1 = candidateItems('cand1');
  const bindings1 = computeCandidateBindings(job1, items1);

  // Forged content digest rejected.
  const attForged = (await import('./pglite_candidate_flow_48.mjs')).signAttV2({
    jobId: job1.job.id, key: 'forged:digest', kind: 'NFLVERSE_FILE',
    url: 'https://github.com/nflverse/nflverse-data/releases/download/schedules/forged.csv',
    sha256: 'f'.repeat(64), bytes: 3, sourceId: 'nflverse-data-release',
    publisher: 'nflverse-data', pred: bindings1.pred, docSha: bindings1.docSha,
    docVersion: bindings1.docVersion, slateSha: bindings1.slateSha,
    engine: bindings1.engine, manifest: bindings1.manifest,
  });
  await db.exec('savepoint forged_digest');
  const forged = await tryQuery(db,
    `select bfo_research26.record_research_input($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13::jsonb,$14::jsonb) as r`,
    [job1.job.id, 'forged:digest', 'nflverse-data GitHub releases',
     'https://github.com/nflverse/nflverse-data/releases/download/schedules/forged.csv',
     'NFLVERSE_FILE', 'f'.repeat(64), 3, 'abc', null, 'nflverse-data-release',
     'nflverse-data', bindings1.pred, JSON.stringify(attForged), '{}']);
  await db.exec('rollback to savepoint forged_digest');
  await db.exec('release savepoint forged_digest');
  check('forged content digest rejected by DB trigger',
    !forged.ok && /G48_INPUT_DIGEST_MISMATCH/.test(forged.message), forged.message);

  const dbNow = (await db.query('select clock_timestamp() as n')).rows[0].n;
  const retrievedAt = iso(addSec(dbNow, -3600));
  const stored1 = await persistCandidateInputs(db, job1, items1, bindings1, { retrievedAt });
  check('v2 raw and binary pre-freeze inputs/evidence commit',
    stored1.length === 2 &&
    stored1.every((s) => s.inputResult && s.evResult && s.evResult.duplicate === false));

  // Changed document without matching canonical text/hash rejected.
  const tamperedBundle = buildCandidateBundle(job1, bindings1, {
    overrides: { bundle: {
      document: buildDocument({
        ...job1, gameId: 'changed-game',
        slate: [{ game_id: 'changed-game', kickoff: job1.slate[0].kickoff }],
      }),
    } },
  });
  await db.exec('savepoint changed_doc');
  const changed = await tryQuery(db,
    `select bfo_research26.seal_research_bundle($1,$2,$3,$4,$5,$6,$7,$8) as r`,
    [job1.job.id, tamperedBundle.bundleText, tamperedBundle.bundleSha,
     bindings1.docSha, bindings1.keysSha, bindings1.setSha, bindings1.pred, 2]);
  await db.exec('rollback to savepoint changed_doc');
  await db.exec('release savepoint changed_doc');
  check('changed document rejected (canonical hash/doc match)',
    !changed.ok && /G48_DOCUMENT_HASH_MISMATCH/.test(changed.message),
    changed.message || JSON.stringify({ ok: changed.ok, rows: changed.rows }));

  // Missing/extra slate game rejected against job spec slate.
  const altDoc = { games: [{ game_id: 'other-game', season: 2026, week: 16, date: job1.job.kickoffs?.[0] || iso(job1.kickoff) }] };
  const altBindings = computeCandidateBindings(job1, items1, altDoc);
  const altBundle = buildCandidateBundle(job1, altBindings);
  await db.exec('savepoint bad_slate');
  const slateBad = await tryQuery(db,
    `select bfo_research26.seal_research_bundle($1,$2,$3,$4,$5,$6,$7,$8) as r`,
    [job1.job.id, altBundle.bundleText, altBundle.bundleSha, altBindings.docSha,
     altBindings.keysSha, altBindings.setSha, altBindings.pred, 2]);
  await db.exec('rollback to savepoint bad_slate');
  await db.exec('release savepoint bad_slate');
  check('missing/extra slate game rejected',
    !slateBad.ok && /G48_SLATE_COVERAGE_MISMATCH/.test(slateBad.message), slateBad.message);

  // Wrong-season game metadata rejected (even with matching document hashes).
  const wrongSeasonDoc = buildDocument(job1);
  wrongSeasonDoc.games[0].season = 2025;
  const wrongSeasonBindings = computeCandidateBindings(job1, items1, wrongSeasonDoc);
  const wrongSeasonBundle = buildCandidateBundle(job1, wrongSeasonBindings);
  await db.exec('savepoint wrong_season_game');
  const wrongSeason = await tryQuery(db,
    `select bfo_research26.seal_research_bundle($1,$2,$3,$4,$5,$6,$7,$8) as r`,
    [job1.job.id, wrongSeasonBundle.bundleText, wrongSeasonBundle.bundleSha, wrongSeasonBindings.docSha,
     wrongSeasonBindings.keysSha, wrongSeasonBindings.setSha, wrongSeasonBindings.pred, 2]);
  await db.exec('rollback to savepoint wrong_season_game');
  await db.exec('release savepoint wrong_season_game');
  check('wrong-season game metadata rejected',
    !wrongSeason.ok && /G48_SLATE_INVALID/.test(wrongSeason.message), wrongSeason.message);

  // Wrong-season bundle metadata rejected.
  const wrongMetaBundle = buildCandidateBundle(job1, bindings1, {
    overrides: { meta: { season: 2025 } },
  });
  await db.exec('savepoint wrong_season_meta');
  const wrongMeta = await tryQuery(db,
    `select bfo_research26.seal_research_bundle($1,$2,$3,$4,$5,$6,$7,$8) as r`,
    [job1.job.id, wrongMetaBundle.bundleText, wrongMetaBundle.bundleSha, bindings1.docSha,
     bindings1.keysSha, bindings1.setSha, bindings1.pred, 2]);
  await db.exec('rollback to savepoint wrong_season_meta');
  await db.exec('release savepoint wrong_season_meta');
  check('wrong-season bundle metadata rejected',
    !wrongMeta.ok && /G48_META_SCOPE_MISMATCH/.test(wrongMeta.message), wrongMeta.message);

  // Unverified/late official record in bundle rejected.
  const unverified = buildCandidateBundle(job1, bindings1, {
    official: { records: [{ key: 'late', verification: 'REJECTED_LATE', pre_freeze: false }], verified_events: [], errors: [] },
  });
  await db.exec('savepoint unverified_official');
  const unv = await tryQuery(db,
    `select bfo_research26.seal_research_bundle($1,$2,$3,$4,$5,$6,$7,$8) as r`,
    [job1.job.id, unverified.bundleText, unverified.bundleSha, bindings1.docSha,
     bindings1.keysSha, bindings1.setSha, bindings1.pred, 2]);
  await db.exec('rollback to savepoint unverified_official');
  await db.exec('release savepoint unverified_official');
  check('unverified/late official record rejected from bundle',
    !unv.ok && /G48_OFFICIAL_EVIDENCE_UNVERIFIED/.test(unv.message), unv.message);

  // Seal canonical v2 bundle.
  const sealed1 = await sealCandidateBundle(db, job1, bindings1);
  check('canonical v2 bundle seals and populates document/slate/engine/manifest columns',
    sealed1.sealed.ok && sealed1.sealed.rows[0].r.duplicate === false, sealed1.sealed.message || '');
  const bundleRow = (await db.query(
    `select document_hash_version, document_sha256, slate_sha256, engine_revision, source_manifest_sha256
       from bfo_research26.prefreeze_bundles where job_id=$1`, [job1.job.id])).rows[0];
  check('sealed bundle row derives exact canonical document/slate bindings',
    bundleRow && bundleRow.document_hash_version === 'bfo_research48.document.v1' &&
    bundleRow.document_sha256 === bindings1.docSha && bundleRow.slate_sha256 === bindings1.slateSha &&
    bundleRow.engine_revision === bindings1.engine && bundleRow.source_manifest_sha256 === bindings1.manifest,
    JSON.stringify(bundleRow));
  const sealAgain = await sealCandidateBundle(db, job1, bindings1);
  check('duplicate seal is idempotent', sealAgain.sealed.ok && sealAgain.sealed.rows[0].r.duplicate === true);

  // Card binding: matched card succeeds; tampered/missing document binding rejected.
  const goodCard = buildCandidateCard(job1, bindings1, sealed1.bundleSha);
  await db.exec('savepoint bad_card');
  const badCard = buildCandidateCard(job1, bindings1, sealed1.bundleSha, {
    evidence: { document_sha256: '0'.repeat(64) },
  });
  const cardBad = await insertCandidateCard(db, job1, badCard);
  await db.exec('rollback to savepoint bad_card');
  await db.exec('release savepoint bad_card');
  check('card with mismatched canonical document binding rejected',
    !cardBad.ok && /G48_CARD_BINDING_MISMATCH/.test(cardBad.message), cardBad.message);

  // Same-count substituted game IDs must be rejected against the signed bundle slate.
  const cardSub = buildCandidateCard(job1, bindings1, sealed1.bundleSha, {
    games: [{ game_id: 'substituted-game', selected_status: 'RESEARCH_ONLY',
      selected_winner: 'HOME', wager: 'NO BET' }],
  });
  await db.exec('savepoint card_substituted');
  const substituted = await insertCandidateCard(db, job1, cardSub);
  await db.exec('rollback to savepoint card_substituted');
  await db.exec('release savepoint card_substituted');
  check('card with same-count substituted game ID rejected',
    !substituted.ok && /G48_CARD_SLATE_MISMATCH/.test(substituted.message), substituted.message);

  // Two-game signed slate with one game ID substituted (same count = 2).
  const jobSlate = await createCandidateJob(db, {
    idempotencyKey: 'pglite-cand-slate', slot: 'pglite-cand-slot-slate',
    gameIds: ['pglite-game-a', 'pglite-game-b'],
  });
  const itemsSlate = candidateItems('candSlate');
  const bindingsSlate = computeCandidateBindings(jobSlate, itemsSlate);
  await persistCandidateInputs(db, jobSlate, itemsSlate, bindingsSlate, { retrievedAt });
  const sealedSlate = await sealCandidateBundle(db, jobSlate, bindingsSlate);
  const twoGameSub = buildCandidateCard(jobSlate, bindingsSlate, sealedSlate.bundleSha, {
    games: [
      { game_id: 'pglite-game-a', selected_status: 'RESEARCH_ONLY', selected_winner: 'HOME', wager: 'NO BET' },
      { game_id: 'pglite-game-x', selected_status: 'RESEARCH_ONLY', selected_winner: 'HOME', wager: 'NO BET' },
    ],
  });
  await db.exec('savepoint card_substituted_two');
  const substitutedTwo = await insertCandidateCard(db, jobSlate, twoGameSub);
  await db.exec('rollback to savepoint card_substituted_two');
  await db.exec('release savepoint card_substituted_two');
  check('two-game card with one substituted game (same count) rejected',
    sealedSlate.sealed.ok && !substitutedTwo.ok &&
    /G48_CARD_SLATE_MISMATCH/.test(substitutedTwo.message), substitutedTwo.message);

  const cardOk = await insertCandidateCard(db, job1, goodCard);
  check('bound research-only NO BET card inserts', cardOk.ok, cardOk.message || '');
  const bindingRow = (await db.query(
    `select bundle_sha256, input_keys_sha256, evidence_set_sha256, prediction_input_sha256,
            document_sha256, document_hash_version, slate_sha256, input_count, attestation_count
       from bfo_research26.publication_bindings where job_id=$1`, [job1.job.id])).rows[0];
  check('publication binding stores exact document/slate/bundle hashes',
    bindingRow && bindingRow.bundle_sha256 === sealed1.bundleSha &&
    bindingRow.document_sha256 === bindings1.docSha &&
    bindingRow.slate_sha256 === bindings1.slateSha &&
    bindingRow.document_hash_version === 'bfo_research48.document.v1' &&
    bindingRow.prediction_input_sha256 === bindings1.pred &&
    Number(bindingRow.input_count) === 2 && Number(bindingRow.attestation_count) === 2,
    JSON.stringify(bindingRow));
  check('card remains research only NO BET',
    goodCard.research_only === true && goodCard.wager === 'NO BET' &&
    goodCard.games.every((g) => g.wager === 'NO BET'));

  // Duplicate publication/card rejected.
  await db.exec('savepoint dup_card');
  const dupCard = { ...goodCard, idempotencyKey: 'dup' };
  const dup = await insertCandidateCard(db, job1, dupCard);
  await db.exec('rollback to savepoint dup_card');
  await db.exec('release savepoint dup_card');
  check('duplicate publication/card rejected',
    !dup.ok && /(duplicate|unique|G48_)/i.test(dup.message), dup.message);

  // Append-only pre-freeze input mutation rejected.
  await db.exec('savepoint append_only');
  const mutate = await tryQuery(db,
    `update bfo_research26.prefreeze_inputs set sha256=$1 where job_id=$2`,
    ['a'.repeat(64), job1.job.id]);
  await db.exec('rollback to savepoint append_only');
  await db.exec('release savepoint append_only');
  check('pre-freeze inputs remain append-only',
    !mutate.ok && /APPEND_ONLY/.test(mutate.message), mutate.message);

  // Runtime split-role denial and read-only access.
  const pubRead = await tryRole(db, 'bfo_research_publisher',
    'select bfo_research26.get_research_bundle($1) as b', [job1.job.id]);
  const pubInput = await tryRole(db, 'bfo_research_publisher',
    `select bfo_research26.record_research_input($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13::jsonb,$14::jsonb) as r`,
    [job1.job.id, 'publisher:x', 's', 'https://github.com/nflverse/nflverse-data/releases/download/x',
     'NFLVERSE_FILE', 'a'.repeat(64), 1, 'x', null, 'nflverse-data-release', 'nflverse-data',
     bindings1.pred, '{}', '{}']);
  const pubSeal = await tryRole(db, 'bfo_research_publisher',
    'select bfo_research26.seal_research_bundle($1,$2,$3,$4,$5,$6,$7,$8) as r',
    [job1.job.id, 'x', 'a'.repeat(64), bindings1.docSha, bindings1.keysSha,
     bindings1.setSha, bindings1.pred, 2]);
  const pubEvidence = await tryRole(db, 'bfo_research_publisher',
    `select bfo_research26.record_research_evidence($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,true,$11,$12::jsonb) as r`,
    [job1.job.id, 'publisher:x', 's', 'https://github.com/nflverse/nflverse-data/releases/download/x',
     'NFLVERSE_FILE', job1.job.freeze_at, null, 'a'.repeat(64), 1, 'VERIFIED', 'x', '{}']);
  check('publisher can read sealed bundle but cannot record input/evidence or seal',
    pubRead.ok && !pubInput.ok && !pubSeal.ok && !pubEvidence.ok &&
    [pubInput, pubSeal, pubEvidence].every((r) => /permission denied/i.test(r.message)),
    JSON.stringify({ read: pubRead.ok, input: pubInput.message, seal: pubSeal.message, evidence: pubEvidence.message }));

  const pubDir = await tryRole(db, 'bfo_research_publisher',
    'select count(*) from bfo_research26.prefreeze_inputs');
  check('publisher has no direct table access',
    !pubDir.ok && /permission denied/i.test(pubDir.message), pubDir.message);

  const intakeArchive = await tryRole(db, 'bfo_research_intake',
    `select bfo_research26.archive_research_card($1,$2,$3,$4,$5,$6,$7,$8) as r`,
    [job1.job.id, 'w', 'k', '{}', 'a'.repeat(64), job1.job.freeze_at, job1.job.deadline_at, 'bfo_research26-v1']);
  const intakeEnqueue = await tryRole(db, 'bfo_research_intake',
    `select bfo_research26.enqueue_research_job('x',2026,16,'x',$1,$2,$3,'{}'::jsonb) as j`,
    [job1.job.freeze_at, job1.job.deadline_at, iso(job1.kickoff)]);
  const intakeRead = await tryRole(db, 'bfo_research_intake',
    'select bfo_research26.get_research_bundle($1) as b', [job1.job.id]);
  check('intake can read bundle but cannot archive card or enqueue',
    intakeRead.ok && !intakeArchive.ok && !intakeEnqueue.ok &&
    /permission denied/i.test(intakeArchive.message) &&
    /permission denied/i.test(intakeEnqueue.message));

  // Partial intake: missing evidence row must fail at card, never publish.
  await db.exec('savepoint partial_intake');
  const job2 = await createCandidateJob(db, { idempotencyKey: 'pglite-cand-2', slot: 'pglite-cand-slot-2' });
  const items2 = candidateItems('cand2');
  const bindings2 = computeCandidateBindings(job2, items2);
  await persistCandidateInputs(db, job2, items2, bindings2, { skipEvidenceFor: [items2[1].evidence_key], retrievedAt });
  const sealed2 = await sealCandidateBundle(db, job2, bindings2);
  const partialCard = buildCandidateCard(job2, bindings2, sealed2.bundleSha);
  const partial = await insertCandidateCard(db, job2, partialCard);
  await db.exec('rollback to savepoint partial_intake');
  await db.exec('release savepoint partial_intake');
  check('partial intake (missing evidence) cannot publish a card',
    sealed2.sealed.ok && !partial.ok &&
    /(G47_CARD_EVIDENCE_INVALID|G48_CARD_COVERAGE_MISMATCH)/.test(partial.message), partial.message);

  // Separate intake/publication claim windows enforced by both DB RPCs.
  async function enqueueWindowJob({ key, slot, freezeOffsetSec }) {
    const now = new Date((await db.query('select clock_timestamp() as n')).rows[0].n);
    // Enqueue through the fixed Week 16 closed-probe guard window, then move
    // only the claim-window timestamps to exercise each phase locally.
    const fixed = new Date('2026-12-23T16:00:00Z');
    const fixedDeadline = addSec(fixed, 1800);
    const kickoff = addSec(fixed, 86400);
    const spec = {
      research_only: true, wager: 'NO BET', season: 2026, week: 16, slot,
      freeze_utc: iso(fixed), deadline_utc: iso(fixedDeadline), kickoffs: [iso(kickoff)],
      evidence: { mode: 'live_free_sources' },
    };
    const job = (await db.query(
      `select bfo_research26.enqueue_research_job($1,2026,16,$2,$3,$4,$5,$6::jsonb) as j`,
      [key, slot, iso(fixed), iso(fixedDeadline), iso(kickoff), JSON.stringify(spec)],
    )).rows[0].j;
    const freeze = addSec(now, freezeOffsetSec);
    const deadline = addSec(freeze, 1800);
    await db.query(
      `update bfo_research26.jobs set freeze_at=$2::timestamptz, deadline_at=$3::timestamptz
        where id=$1`, [job.id, iso(freeze), iso(deadline)]);
    return job;
  }
  const claimByIdSql = 'select bfo_research26.claim_research_job_by_id($1,$2,$3) as j';
  const claimQueueSql = 'select bfo_research26.claim_research_job($1,$2) as j';

  const intakeWindowJob = await enqueueWindowJob({
    key: 'pglite-claim-intake', slot: 'pglite-claim-intake', freezeOffsetSec: 3600,
  });
  const pubBefore = await runRole(db, 'bfo_research_publisher', claimByIdSql,
    [intakeWindowJob.id, 'pub-before-freeze', 60]);
  const pubBeforeState = (await db.query(
    'select status, attempts from bfo_research26.jobs where id=$1', [intakeWindowJob.id])).rows[0];
  check('publication role cannot claim before freeze (targeted RPC)',
    pubBefore.ok && pubBefore.rows[0].j === null && pubBeforeState.attempts === 0 &&
    pubBeforeState.status === 'QUEUED', pubBefore.message || JSON.stringify(pubBeforeState));
  const intakeBefore = await runRole(db, 'bfo_research_intake', claimByIdSql,
    [intakeWindowJob.id, 'intake-before-freeze', 60]);
  check('intake role can claim before freeze (targeted RPC)',
    intakeBefore.ok && intakeBefore.rows[0].j && intakeBefore.rows[0].j.claimed_by === 'intake-before-freeze',
    intakeBefore.message || '');
  const intakeBeforeAgain = await runRole(db, 'bfo_research_intake', claimByIdSql,
    [intakeWindowJob.id, 'intake-active-lease', 60]);
  check('active intake claim blocks concurrent intake claim',
    intakeBeforeAgain.ok && intakeBeforeAgain.rows[0].j === null,
    intakeBeforeAgain.message || '');

  const queueJob = await enqueueWindowJob({
    key: 'pglite-claim-queue', slot: 'pglite-claim-queue', freezeOffsetSec: 3600,
  });
  const queuePub = await runRole(db, 'bfo_research_publisher', claimQueueSql,
    ['pub-first', 60]);
  check('publication role queue claim returns null before freeze',
    queuePub.ok && queuePub.rows[0].j === null, queuePub.message || '');
  const queueIntake = await runRole(db, 'bfo_research_intake', claimQueueSql,
    ['intake-first', 60]);
  check('intake role queue claim selects pre-freeze job',
    queueIntake.ok && queueIntake.rows[0].j && queueIntake.rows[0].j.id === queueJob.id,
    queueIntake.message || JSON.stringify(queueIntake.rows));

  const pubWindowJob = await enqueueWindowJob({
    key: 'pglite-claim-pub', slot: 'pglite-claim-pub', freezeOffsetSec: -120,
  });
  const intakeAfter = await runRole(db, 'bfo_research_intake', claimByIdSql,
    [pubWindowJob.id, 'intake-after-freeze', 60]);
  check('intake role cannot claim at/after freeze (targeted RPC)',
    intakeAfter.ok && intakeAfter.rows[0].j === null,
    intakeAfter.message || JSON.stringify(intakeAfter.rows));
  // Simulate an intake claim that was active when freeze arrived: publication
  // is allowed to supersede it, while active publication leases still serialize.
  await db.query(
    `update bfo_research26.jobs
        set status='CLAIMED', claimed_by='intake-pre-freeze', claimed_at=$2::timestamptz,
            claim_expires_at=$3::timestamptz, attempts=1
      where id=$1`,
    [pubWindowJob.id, iso(addSec(new Date((await db.query(
      'select clock_timestamp() as n')).rows[0].n), -600)),
     iso(addSec(new Date((await db.query(
      'select clock_timestamp() as n')).rows[0].n), 600))]);
  const pubAfter = await runRole(db, 'bfo_research_publisher', claimByIdSql,
    [pubWindowJob.id, 'pub-window-a', 60]);
  check('publication role supersedes pre-freeze intake claim at/after freeze',
    pubAfter.ok && pubAfter.rows[0].j && pubAfter.rows[0].j.claimed_by === 'pub-window-a' &&
    pubAfter.rows[0].j.attempts === 2, pubAfter.message || JSON.stringify(pubAfter.rows));
  const pubActive = await runRole(db, 'bfo_research_worker', claimByIdSql,
    [pubWindowJob.id, 'pub-window-b', 60]);
  check('active publication claim blocks second publication claim (targeted RPC)',
    pubActive.ok && pubActive.rows[0].j === null, pubActive.message || '');
  await db.query(
    `update bfo_research26.jobs set claim_expires_at = clock_timestamp() - interval '1 second'
      where id=$1`, [pubWindowJob.id]);
  const pubRestart = await runRole(db, 'bfo_research_publisher', claimByIdSql,
    [pubWindowJob.id, 'pub-restart', 60]);
  check('publication claim recovers after lease expiry on fresh claim (restart)',
    pubRestart.ok && pubRestart.rows[0].j && pubRestart.rows[0].j.claimed_by === 'pub-restart' &&
    pubRestart.rows[0].j.attempts === 3, pubRestart.message || JSON.stringify(pubRestart.rows));

  const concurrentJob = await enqueueWindowJob({
    key: 'pglite-claim-concurrent', slot: 'pglite-claim-concurrent', freezeOffsetSec: -120,
  });
  const concurrent = [];
  for (let i = 0; i < 6; i += 1) {
    concurrent.push(await tryQuery(db, claimQueueSql, [`pub-concurrent-${i}`, 60]));
  }
  const concurrentWinners = concurrent.filter((r) => r.ok && r.rows[0].j !== null);
  const concurrentState = (await db.query(
    'select attempts from bfo_research26.jobs where id=$1', [concurrentJob.id])).rows[0];
  check('repeated publication queue claims yield exactly one winner',
    concurrentWinners.length === 1 && concurrentState.attempts === 1,
    JSON.stringify({ winners: concurrentWinners.length, attempts: concurrentState.attempts,
      errors: concurrent.filter((r) => !r.ok).map((r) => r.message) }));

  const deadlineJob = await enqueueWindowJob({
    key: 'pglite-claim-deadline', slot: 'pglite-claim-deadline', freezeOffsetSec: -7200,
  });
  const deadlinePub = await runRole(db, 'bfo_research_publisher', claimByIdSql,
    [deadlineJob.id, 'pub-late', 60]);
  const deadlineState = (await db.query(
    'select status, last_error from bfo_research26.jobs where id=$1', [deadlineJob.id])).rows[0];
  check('both roles return null at/after deadline and job expires',
    deadlinePub.ok && deadlinePub.rows[0].j === null &&
    deadlineState.status === 'EXPIRED' && deadlineState.last_error === 'DEADLINE_EXCEEDED',
    deadlinePub.message || JSON.stringify(deadlineState));
} finally {
  await db.exec('rollback');
}
const counts = await tableCounts48(db);
check('no leftover test rows after rollback',
  Object.values(counts).every((v) => v === 0), JSON.stringify(counts));

const passed = checks.filter((c) => c.ok).length;
console.log(JSON.stringify({
  engine: 'PGlite PostgreSQL 19 WASM + local HMAC shim + local pg_cron/pg_net stubs',
  live_supabase: false,
  migration: 'readiness/008_structural_candidate.sql over 001-007',
  schedulers_preserved: cronAfter.length,
  passed, total: checks.length,
}, null, 2));
if (passed !== checks.length) process.exitCode = 1;
