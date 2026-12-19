// Local PGlite verification for Research 4.8 readiness/009 signer wake candidate.
// Applies 001-007, readiness/008_structural_candidate.sql, then 009 candidate.
// Proves seven existing schedulers plus existing research tick remain exact,
// only one new bounded wake job is added, Vault-only dedicated wake HMAC signs
// the fixed body, no signer/intake credentials enter pg_net, API/research roles
// cannot execute the new helper/wrapper, and re-apply is safe.
// NOT live Supabase. Research only. NO BET.
// Run: PGLITE_SCRATCH=/tmp/pglite-test node verify_signer_wake_candidate_48.mjs
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { PRELUDE, tryQuery } from './pglite_common_48.mjs';

const scratch = process.env.PGLITE_SCRATCH;
const { PGlite } = await import(scratch ? `${scratch}/node_modules/@electric-sql/pglite/dist/index.js` : '@electric-sql/pglite');
const HERE = path.dirname(fileURLToPath(import.meta.url));
const PKG = process.env.PKG_DIR || path.resolve(HERE, '..');
const ROOT45 = process.env.MIGRATIONS_45_DIR || path.resolve(PKG, '..', 'unified-nfl-4.5', 'migrations');
const ROOT46 = process.env.MIGRATIONS_46_DIR || path.resolve(PKG, '..', 'unified-nfl-4.6');
const ROOT47 = process.env.MIGRATIONS_47_DIR || path.resolve(PKG, '..', 'unified-nfl-4.7', 'migrations');
const CANDIDATE8 = process.env.CANDIDATE_SQL || path.resolve(PKG, 'readiness', '008_structural_candidate.sql');
const CANDIDATE9 = process.env.CANDIDATE9_SQL || path.resolve(PKG, 'readiness', '009_research48_signer_wake_candidate.sql');
const WAKE_HMAC = 'pglite-signer-wake-hmac-0123456789abcdef0123456789abcdef';
const WAKE_URL = 'https://signer.example.invalid/wake';
const checks = [];
function check(name, ok, detail = '') {
  checks.push({ name, ok: !!ok, detail });
  console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${detail ? ' :: ' + detail : ''}`);
  if (!ok) process.exitCode = 1;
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
async function functionPrivs(db, name) {
  const roles = ['anon', 'authenticated', 'service_role', 'bfo_research_worker',
    'bfo_research_enqueuer', 'bfo_research_intake', 'bfo_research_publisher'];
  const row = (await db.query(`
    select p.pronargs as nargs, p.prosecdef as definer,
           pg_get_userbyid(p.proowner) as owner,
           (select count(*) from aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a
             where a.grantee = 0 and a.privilege_type = 'EXECUTE') as public_exec,
           (select jsonb_object_agg(r, has_function_privilege(r, p.oid, 'EXECUTE'))
              from unnest($2::text[]) r) as roles
      from pg_proc p join pg_namespace n on n.oid=p.pronamespace
     where n.nspname='bfo_research26' and p.proname=$1
     limit 1`, [name, roles])).rows[0];
  return row;
}

const db = new PGlite();
await db.waitReady;
await db.exec(PRELUDE);
for (let i = 1; i <= 7; i += 1) {
  await db.query(
    `insert into cron.job(jobname, schedule, command, active) values ($1,$2,$3,true)`,
    [`existing-job-${i}`, `${i} * * * *`, `select app.existing_${i}()`],
  );
}
for (const [dir, file] of [
  [ROOT45, '001_bfo_research26_schema.sql'],
  [ROOT45, '002_bfo_research26_functions.sql'],
  [ROOT45, '003_bfo_research26_smoke_test.sql'],
  [ROOT45, '004_bfo_research26_restricted_roles.sql'],
  [ROOT45, '005_bfo_research26_scheduler_pg_cron.sql'],
  [path.join(ROOT46, 'migrations'), '006_fail_closed_guards.sql'],
  [ROOT47, '007_research47_source_auth.sql'],
]) {
  await db.exec(fs.readFileSync(path.join(dir, file), 'utf8'));
}
await db.exec(fs.readFileSync(CANDIDATE8, 'utf8'));
const cronBefore = await snapshotCron(db);
const netBefore = await snapshotNet(db);
check('001-008 candidate establishes seven existing schedulers plus research tick',
  cronBefore.length === 8 && cronBefore.filter((j) => j.jobname.startsWith('existing-job-')).length === 7,
  JSON.stringify(cronBefore.map((j) => j.jobname)));

await db.query(
  `insert into vault.decrypted_secrets(name, decrypted_secret)
   values ('bfo_research48_signer_wake_url', $1), ('bfo_research48_signer_wake_hmac', $2)`,
  [WAKE_URL, WAKE_HMAC],
);
const sql9 = fs.readFileSync(CANDIDATE9, 'utf8');
check('candidate 009 adds only the one bounded signer wake job',
  (sql9.match(/cron\.schedule\(/g) || []).length === 1 &&
  sql9.includes("'bfo_research48-signer-wake'") &&
  /0 13,14,15 23 12 \*/.test(sql9) &&
  /select bfo_research26\.scheduler_wake_signer\(\)/.test(sql9) &&
  !/cron\.schedule\(\s*'bfo_research26-worker-tick'/.test(sql9) &&
  !/revoke\s+all\s+on\s+schema\s+net/i.test(sql9) &&
  !/alter\s+schema\s+net/i.test(sql9));
check('candidate 009 source carries no signing/intake credential names or values',
  !/RESEARCH45_INTAKE_KEY|RESEARCH48_SIGNER_KEY|RESEARCH48_ATTESTATION_KEY|SUPABASE_SERVICE_ROLE_KEY|bfo_research26_worker_hmac|bfo_research26_worker_tick_url/.test(sql9));
check('candidate 009 production wrapper uses database clock only',
  /scheduler_wake_signer\(\)[\s\S]*?return bfo_research26\.scheduler48_wake_signer_at\(clock_timestamp\(\)\)/.test(sql9));

try {
  await db.exec(sql9);
  check('candidate 009 applies over 001-008 candidate', true);
} catch (e) { check('candidate 009 applies over 001-008 candidate', false, e.message); }
const cronAfter = await snapshotCron(db);
const netAfter = await snapshotNet(db);
const newJobs = cronAfter.filter((j) => j.jobname === 'bfo_research48-signer-wake');
const existingAfter = cronAfter.filter((j) => j.jobname !== 'bfo_research48-signer-wake');
check('all seven existing schedulers and existing research tick remain exact',
  JSON.stringify(existingAfter) === JSON.stringify(cronBefore),
  JSON.stringify({ before: cronBefore.map((j) => j.jobname), after: existingAfter.map((j) => j.jobname) }));
check('exactly one new bounded signer wake job exists',
  cronAfter.length === 9 && newJobs.length === 1 &&
  newJobs[0].schedule === '0 13,14,15 23 12 *' &&
  newJobs[0].command === 'select bfo_research26.scheduler_wake_signer()' &&
  newJobs[0].active === true,
  JSON.stringify(newJobs));
check('candidate 009 makes no net schema/function/owner ACL changes',
  JSON.stringify(netAfter) === JSON.stringify(netBefore), JSON.stringify(netAfter));
try {
  await db.exec(sql9);
  check('candidate 009 re-applies safely', true);
} catch (e) { check('candidate 009 re-applies safely', false, e.message); }
const cronReapply = await snapshotCron(db);
check('existing schedulers remain exact after 009 re-apply',
  JSON.stringify(cronReapply.filter((j) => j.jobname !== 'bfo_research48-signer-wake')) === JSON.stringify(cronBefore) &&
  cronReapply.filter((j) => j.jobname === 'bfo_research48-signer-wake').length === 1);

const wrapper = await functionPrivs(db, 'scheduler_wake_signer');
const helper = await functionPrivs(db, 'scheduler48_wake_signer_at');
const valueFn = await functionPrivs(db, 'scheduler48_wake_value');
check('signer wake wrapper is no-arg SECURITY DEFINER owned by postgres',
  wrapper && Number(wrapper.nargs) === 0 && wrapper.definer === true && wrapper.owner === 'postgres',
  JSON.stringify(wrapper));
check('signer wake helper and Vault lookup are locked down',
  helper && Number(helper.nargs) === 1 && helper.definer === true && helper.owner === 'postgres' &&
  valueFn && Number(valueFn.nargs) === 1 && valueFn.definer === true && valueFn.owner === 'postgres' &&
  [wrapper, helper, valueFn].every((f) => Number(f.public_exec) === 0 &&
    Object.values(f.roles).every((v) => v === false)),
  JSON.stringify({ wrapper, helper, valueFn }));

const sentBefore = Number((await db.query('select count(*)::int as c from net._sent')).rows[0].c);
const outside = await tryQuery(db, 'select bfo_research26.scheduler_wake_signer() as r');
const sentAfterOutside = Number((await db.query('select count(*)::int as c from net._sent')).rows[0].c);
check('real wrapper returns no-op outside approved window and queues nothing',
  outside.ok && outside.rows[0].r.requested === false &&
  outside.rows[0].r.reason === 'OUTSIDE_APPROVED_WINDOW' &&
  sentBefore === sentAfterOutside,
  JSON.stringify({ result: outside.rows?.[0]?.r, error: outside.message, sent: sentAfterOutside }));

const inWindow = new Date('2026-12-23T13:00:00Z');
const fixed = await tryQuery(db, 'select bfo_research26.scheduler48_wake_signer_at($1::timestamptz) as r', [inWindow]);
const sentRow = (await db.query(
  `select url, body::text as body_text, headers, timeout_ms
     from net._sent order by id desc limit 1`
)).rows[0];
const bodyObj = sentRow ? JSON.parse(sentRow.body_text) : {};
const expectedSig = sentRow
  ? crypto.createHmac('sha256', WAKE_HMAC).update(sentRow.body_text, 'utf8').digest('hex')
  : '';
check('in-window helper queues exactly one fixed signed wake body',
  fixed.ok && fixed.rows[0].r.requested === true &&
  Number((await db.query('select count(*)::int as c from net._sent')).rows[0].c) === sentBefore + 1 &&
  sentRow.url === WAKE_URL && Number(sentRow.timeout_ms) === 30000 &&
  JSON.stringify(Object.keys(bodyObj).sort()) === JSON.stringify(['action', 'issued', 'nonce']) &&
  bodyObj.action === 'signer_wake' &&
  bodyObj.issued === Math.floor(inWindow.getTime() / 1000) &&
  /^[0-9a-f-]{36}$/.test(bodyObj.nonce || '') &&
  sentRow.headers['X-Research48-Signature'] === expectedSig &&
  /^[0-9a-f]{64}$/.test(expectedSig),
  JSON.stringify({ result: fixed.rows?.[0]?.r, body: bodyObj, headers: sentRow?.headers, error: fixed.message }));
check('pg_net request carries only wake signature headers and no signing/intake secret',
  sentRow && Object.keys(sentRow.headers).sort().join(',') ===
    ['Content-Type', 'User-Agent', 'X-Research48-Signature'].sort().join(',') &&
  !sentRow.body_text.includes(WAKE_HMAC) &&
  !JSON.stringify(sentRow.headers).includes(WAKE_HMAC) &&
  /Bearer|intake|signer_key|service_role/i.test(JSON.stringify(sentRow.headers)) === false,
  JSON.stringify(sentRow && { headers: sentRow.headers }));

for (const [name, stamp] of [['before window', '2026-12-23T12:59:59Z'],
  ['at freeze boundary', '2026-12-23T16:00:00Z'],
  ['at hard deadline', '2026-12-23T16:30:00Z']]) {
  const countBefore = Number((await db.query('select count(*)::int as c from net._sent')).rows[0].c);
  const r = await tryQuery(db, 'select bfo_research26.scheduler48_wake_signer_at($1::timestamptz) as r',
    [new Date(stamp)]);
  const countAfter = Number((await db.query('select count(*)::int as c from net._sent')).rows[0].c);
  check(`helper rejects ${name} without queueing a request`,
    r.ok && r.rows[0].r.requested === false &&
    r.rows[0].r.reason === 'OUTSIDE_APPROVED_WINDOW' && countBefore === countAfter,
    JSON.stringify(r.rows?.[0]?.r || r.message));
}

await db.exec("delete from vault.decrypted_secrets where name = 'bfo_research48_signer_wake_hmac'");
const missingHmac = await tryQuery(db, 'select bfo_research26.scheduler48_wake_signer_at($1::timestamptz) as r', [inWindow]);
await db.query("insert into vault.decrypted_secrets(name, decrypted_secret) values ('bfo_research48_signer_wake_hmac', $1)", [WAKE_HMAC]);
check('missing Vault wake HMAC fails closed without queueing',
  missingHmac.ok && missingHmac.rows[0].r.requested === false &&
  missingHmac.rows[0].r.reason === 'SIGNER_WAKE_HMAC_MISSING',
  JSON.stringify(missingHmac.rows?.[0]?.r || missingHmac.message));

const passed = checks.filter((c) => c.ok).length;
console.log(JSON.stringify({
  engine: 'PGlite PostgreSQL 19 WASM + local HMAC shim + local pg_cron/pg_net stubs',
  live_supabase: false,
  migration: 'readiness/009_research48_signer_wake_candidate.sql over 008 candidate',
  schedulers_preserved: existingAfter.length,
  signer_wake_jobs_added: newJobs.length,
  passed, total: checks.length,
}, null, 2));
if (passed !== checks.length) process.exitCode = 1;
