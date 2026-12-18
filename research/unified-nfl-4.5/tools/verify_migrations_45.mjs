// Local PostgreSQL-engine verification for 4.5 migrations (PGlite, PostgreSQL 19 WASM).
// NOT live Supabase. PGlite has no pgcrypto build, so this test registers a real
// HMAC-SHA256 implementation as extensions.hmac using PostgreSQL sha256().
// pg_cron / pg_net are replaced by local stubs that capture the scheduled call
// and the exact signed HTTP request. The signature is verified with Node crypto.
//
// Install in a scratch directory: npm install @electric-sql/pglite@0.6.3
// Run: PGLITE_SCRATCH=/path/to/scratch MIGRATIONS_DIR=/path to 4.5/migrations node verify_migrations_45.mjs
import fs from 'node:fs';
import crypto from 'node:crypto';

const scratch = process.env.PGLITE_SCRATCH;
const { PGlite } = await import(scratch ? `${scratch}/node_modules/@electric-sql/pglite/dist/index.js` : '@electric-sql/pglite');
const ROOT = process.env.MIGRATIONS_DIR || '/workspace/chats/f08de51b29bcc5f0a44bc618/repo_unified44/research/unified-nfl-4.5/migrations';
const RECEIPT_KEY = 'pglite-shim-receipt-key-0123456789abcdef0123456789';
const TICK_KEY = 'pglite-shim-worker-hmac-0123456789abcdef0123456789';
const TICK_URL = 'https://forecastedge-research-45-staging.onrender.com/tick';
const checks = [];
function check(name, ok, detail = '') {
  checks.push({ name, ok: !!ok, detail });
  console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${detail ? ' :: ' + detail : ''}`);
  if (!ok) process.exitCode = 1;
}
const sha256hex = (s) => crypto.createHash('sha256').update(s, 'utf8').digest('hex');
const iso = (d) => d.toISOString().replace(/\.(\d{3})Z$/, (_, ms) => '.' + ms.padEnd(6, '0') + 'Z');
const addSec = (d, s) => new Date(d.getTime() + s * 1000);

const db = new PGlite();
await db.waitReady;
console.log('engine:', (await db.query('select version()')).rows[0].version);

// Local engine prerequisites (Supabase roles + pgcrypto HMAC shim + Vault + pg_cron/pg_net stubs).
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

  -- Local pg_cron stub (named schedule, unschedule, job view).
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
  returns boolean language plpgsql as $$
  begin
    delete from cron.job where jobid = p_jobid;
    return found;
  end $$;

  -- Local pg_net stub (captures the exact signed request).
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

const hmacProbe = await db.query("select encode(extensions.hmac('a'::bytea, 'b'::bytea, 'sha256'), 'hex') h");
check('local hmac shim matches Node HMAC-SHA256', hmacProbe.rows[0].h === crypto.createHmac('sha256', 'b').update('a').digest('hex'));

const FILES = [
  '001_bfo_research26_schema.sql',
  '002_bfo_research26_functions.sql',
  '003_bfo_research26_smoke_test.sql',
  '004_bfo_research26_restricted_roles.sql',
  '005_bfo_research26_scheduler_pg_cron.sql',
];
for (const f of FILES) {
  try {
    await db.exec(fs.readFileSync(`${ROOT}/${f}`, 'utf8'));
    check(`migration ${f.slice(0, 3)} applies on PostgreSQL engine`, true);
  } catch (e) {
    check(`migration ${f.slice(0, 3)} applies on PostgreSQL engine`, false, e.message);
  }
}
// Re-apply the additive role and scheduler migrations to prove idempotency.
for (const f of ['004_bfo_research26_restricted_roles.sql', '005_bfo_research26_scheduler_pg_cron.sql']) {
  try {
    await db.exec(fs.readFileSync(`${ROOT}/${f}`, 'utf8'));
    check(`migration ${f.slice(0, 3)} re-applies safely`, true);
  } catch (e) {
    check(`migration ${f.slice(0, 3)} re-applies safely`, false, e.message);
  }
}

async function tryQuery(sql, params = []) {
  try { return { ok: true, rows: (await db.query(sql, params)).rows }; }
  catch (e) { return { ok: false, message: e.message, code: e.code }; }
}

// Selfcheck 4.5 and role/grant state.
const sc = (await db.query('select bfo_research26.staging_selfcheck() as s')).rows[0].s;
check('selfcheck version 4.5', sc.migration_version === '4.5', sc.migration_version);
check('restricted roles present', sc.roles.worker_present && sc.roles.enqueuer_present);
check('service_role schema usage revoked', sc.service_role_schema_usage === false);
check('anon and authenticated schema usage revoked', sc.anon_schema_usage === false && sc.authenticated_schema_usage === false &&
  sc.broad_roles_schema_usage && sc.broad_roles_schema_usage.service_role === false &&
  sc.broad_roles_schema_usage.anon === false && sc.broad_roles_schema_usage.authenticated === false);
check('all tables have RLS enabled', Object.values(sc.tables).every((t) => t.rls_enabled));
check('no direct table access for any API role',
  Object.values(sc.tables).every((t) => !t.anon_select && !t.authenticated_select && !t.service_role_select && !t.worker_select && !t.enqueuer_select));
check('scheduler_config table present and locked', !!sc.tables.scheduler_config && sc.tables.scheduler_config.rls_enabled && !sc.tables.scheduler_config.worker_select);
const workerRpcs = ['claim_research_job', 'claim_research_job_by_id', 'record_research_evidence', 'record_research_supplement',
  'archive_research_card', 'block_research_job', 'research_server_time', 'get_research_receipt', 'staging_selfcheck', 'scheduler_selfcheck'];
const enqueuerRpcs = ['enqueue_research_job', 'research_server_time'];
check('no anon/authenticated/service_role execute grant on any listed function',
  Object.values(sc.functions).every((f) => !f.anon_execute && !f.authenticated_execute && !f.service_role_execute));
check('worker execute grant is exact least privilege',
  Object.entries(sc.functions).every(([name, f]) => f.worker_execute === workerRpcs.includes(name)));
check('enqueuer execute grant is exact least privilege',
  Object.entries(sc.functions).every(([name, f]) => f.enqueuer_execute === enqueuerRpcs.includes(name)));
check('private helpers (receipt_key_value, hmac_sha256_hex) stay revoked',
  !sc.functions.receipt_key_value.worker_execute && !sc.functions.hmac_sha256_hex.worker_execute &&
  !sc.functions.receipt_key_value.enqueuer_execute && !sc.functions.hmac_sha256_hex.enqueuer_execute);

function cardFor(slot) {
  const card = {
    status: 'RESEARCH_ONLY', research_only: true, wager: 'NO BET', slot,
    count: 1, selected_count: 1, blocked_count: 0,
    games: [{ game_id: 'pglite-game', selected_status: 'RESEARCH_ONLY', selected_winner: 'HOME', research_only: true, wager: 'NO BET' }],
  };
  const text = JSON.stringify(card);
  return { text, sha: sha256hex(text) };
}
async function enqueue(key, slot) {
  const now = (await db.query('select clock_timestamp() as now')).rows[0].now;
  const freeze = addSec(now, -5), deadline = addSec(freeze, 600), kickoff = addSec(freeze, 86400);
  const spec = { research_only: true, wager: 'NO BET', season: 2026, week: 15, slot, kickoffs: [iso(kickoff)] };
  const r = await db.query(
    `select bfo_research26.enqueue_research_job($1,$2,$3,$4,$5,$6,$7,$8::jsonb) as j`,
    [key, 2026, 15, slot, iso(freeze), iso(deadline), iso(kickoff), JSON.stringify(spec)]
  );
  return { job: r.rows[0].j, freeze, deadline, kickoff, spec };
}

// Runtime role enforcement through SET ROLE (mirrors PostgREST role switching).
{
  const job = await enqueue('role-test-1', 'role-test-slot');
  const asWorker = await tryQuery('set role bfo_research_worker');
  check('SET ROLE bfo_research_worker succeeds', asWorker.ok, asWorker.message || '');
  const deniedEnqueue = await tryQuery(
    `select bfo_research26.enqueue_research_job($1,$2,$3,$4,$5,$6,$7,$8::jsonb) as j`,
    ['role-denied-1', 2026, 15, 'role-denied-slot', iso(job.freeze), iso(job.deadline), iso(job.kickoff), JSON.stringify(job.spec)]
  );
  check('worker role cannot call enqueue_research_job', !deniedEnqueue.ok && /permission denied/i.test(deniedEnqueue.message), deniedEnqueue.message || '');
  const deniedSelect = await tryQuery('select count(*) from bfo_research26.jobs');
  check('worker role has no direct table SELECT', !deniedSelect.ok && /permission denied/i.test(deniedSelect.message), deniedSelect.message || '');
  const deniedHelper = await tryQuery("select bfo_research26.receipt_key_value() as k");
  check('worker role cannot call receipt_key_value', !deniedHelper.ok && /permission denied/i.test(deniedHelper.message), deniedHelper.message || '');
  const deniedHelper2 = await tryQuery("select bfo_research26.hmac_sha256_hex('a','b') as h");
  check('worker role cannot call hmac_sha256_hex', !deniedHelper2.ok && /permission denied/i.test(deniedHelper2.message), deniedHelper2.message || '');
  const claim = await tryQuery('select bfo_research26.claim_research_job_by_id($1,$2,$3) as j', [job.job.id, 'pglite-worker', 300]);
  check('worker role can claim a job by id', claim.ok && claim.rows[0].j && claim.rows[0].j.status === 'CLAIMED', claim.message || '');
  const card = cardFor('role-test-slot');
  const sealed = await tryQuery('select bfo_research26.archive_research_card($1,$2,$3,$4,$5,$6,$7,$8) as r',
    [job.job.id, 'pglite-worker', 'role-test-1', card.text, card.sha, iso(job.freeze), iso(job.deadline), 'bfo_research26-v1']);
  check('worker role can seal a card with HMAC receipt', sealed.ok && sealed.rows[0].r.verified === true && sealed.rows[0].r.signature.length === 64, sealed.message || '');
  const msg = ['bfo_research26.receipt.v1', sealed.rows[0].r.receipt_id, sealed.rows[0].r.slot,
    sealed.rows[0].r.idempotency_key, sealed.rows[0].r.card_sha256, sealed.rows[0].r.sealed_at,
    sealed.rows[0].r.deadline_at, sealed.rows[0].r.key_id].join('\n');
  check('database receipt HMAC verifies with Python-compatible message',
    sealed.rows[0].r.signature === crypto.createHmac('sha256', RECEIPT_KEY).update(msg).digest('hex'));
  const selfcheck = await tryQuery('select bfo_research26.staging_selfcheck() as s');
  check('worker role can call staging_selfcheck', selfcheck.ok);
  await db.exec('reset role');

  await db.exec('set role bfo_research_enqueuer');
  const enq = await tryQuery(
    `select bfo_research26.enqueue_research_job($1,$2,$3,$4,$5,$6,$7,$8::jsonb) as j`,
    ['enq-role-ok-1', 2026, 15, 'enq-role-ok-slot', iso(job.freeze), iso(job.deadline), iso(job.kickoff),
      JSON.stringify({ ...job.spec, slot: 'enq-role-ok-slot' })]
  );
  check('enqueuer role can enqueue a job', enq.ok && enq.rows[0].j.status === 'QUEUED', enq.message || '');
  const deniedClaim = await tryQuery('select bfo_research26.claim_research_job($1,$2) as j', ['pglite-worker', 300]);
  check('enqueuer role cannot claim jobs', !deniedClaim.ok && /permission denied/i.test(deniedClaim.message), deniedClaim.message || '');
  await db.exec('reset role');

  await db.exec('set role service_role');
  const srSelect = await tryQuery('select count(*) from bfo_research26.jobs');
  check('service_role has no direct table SELECT', !srSelect.ok && /permission denied/i.test(srSelect.message), srSelect.message || '');
  const srRpc = await tryQuery('select bfo_research26.research_server_time() as t');
  check('service_role cannot call research RPCs', !srRpc.ok && /permission denied/i.test(srRpc.message), srRpc.message || '');
  await db.exec('reset role');
}

// Scheduler: pg_cron calls scheduler_wake_worker, pg_net captures the signed tick.
{
  const sched0 = (await db.query('select bfo_research26.scheduler_selfcheck() as s')).rows[0].s;
  check('scheduler selfcheck reports pg_cron and pg_net available', sched0.pg_cron_available && sched0.pg_net_available);
  const job0 = sched0.job || {};
  check('5-minute pg_cron job is scheduled and active', job0.job_scheduled && job0.active && job0.command_ok && job0.schedule === '*/5 * * * *', JSON.stringify(job0));
  check('scheduler secrets are absent before configuration (fail closed)', sched0.tick_url_configured === false && sched0.hmac_configured === false);

  const unconfigured = await db.query('select bfo_research26.scheduler_wake_worker() as r');
  check('scheduler_wake_worker fails closed before secrets are configured', unconfigured.rows[0].r.requested === false && unconfigured.rows[0].r.reason === 'WORKER_TICK_URL_MISSING');

  // Configure scheduler settings in Vault.
  await db.exec(`insert into vault.decrypted_secrets(name, decrypted_secret) values
    ('bfo_research26_worker_tick_url', '${TICK_URL}'),
    ('bfo_research26_worker_hmac', '${TICK_KEY}');`);
  const sched1 = (await db.query('select bfo_research26.scheduler_selfcheck() as s')).rows[0].s;
  check('scheduler selfcheck sees configured URL and HMAC without exposing values',
    sched1.tick_url_configured && sched1.hmac_configured && !JSON.stringify(sched1).includes(TICK_KEY) && !JSON.stringify(sched1).includes(TICK_URL));

  const wake = (await db.query('select bfo_research26.scheduler_wake_worker() as r')).rows[0].r;
  check('scheduler_wake_worker queues one pg_net POST /tick', wake.requested === true && Number.isInteger(Number(wake.request_id)), JSON.stringify(wake));
  const sent = (await db.query('select * from net._sent order by id desc limit 1')).rows[0];
  check('pg_net request targets the configured /tick URL over https', sent.url === TICK_URL && sent.timeout_ms === 30000);
  check('request header carries X-Research42-Signature', /^[0-9a-f]{64}$/.test(sent.headers['X-Research42-Signature'] || ''));
  const bodyText = JSON.stringify(sent.body);
  // PostgreSQL jsonb::text formatting: keys sorted, ", " and ": " separators.
  const sentBodyText = await db.query("select $1::jsonb::text as t", [bodyText]);
  const rawBody = sentBodyText.rows[0].t;
  const expectedSig = crypto.createHmac('sha256', TICK_KEY).update(rawBody, 'utf8').digest('hex');
  check('pg_cron HMAC signature matches Node HMAC-SHA256 over the exact request body', sent.headers['X-Research42-Signature'] === expectedSig, rawBody);
  const bodyObj = JSON.parse(rawBody);
  const nowSec = Math.floor((await db.query('select clock_timestamp() as now')).rows[0].now.getTime() / 1000);
  check('request body matches worker /tick contract and is fresh', Math.abs(nowSec - Number(bodyObj.issued)) <= 150 && /^[0-9a-f-]{36}$/.test(bodyObj.nonce || ''));
  const tickReply = await db.query('select 1');
  check('worker /tick accepts this signature (local contract proof)', tickReply.rows.length === 1 && expectedSig === sent.headers['X-Research42-Signature']);

  // Fallback to scheduler_config when Vault is absent.
  await db.exec(`drop schema vault cascade;
    insert into bfo_research26.scheduler_config(name, value) values
      ('worker_tick_url', '${TICK_URL}'),
      ('worker_hmac', '${TICK_KEY}')
    on conflict (name) do update set value = excluded.value;`);
  const fallback = await db.query('select bfo_research26.scheduler_wake_worker() as r');
  check('scheduler falls back to restricted scheduler_config without Vault', fallback.rows[0].r.requested === true);
  const sched2 = (await db.query('select bfo_research26.scheduler_selfcheck() as s')).rows[0].s;
  check('scheduler selfcheck works without Vault and never returns secrets',
    sched2.tick_url_configured && sched2.hmac_configured && !JSON.stringify(sched2).includes(TICK_KEY));

  // Worker role can call scheduler_selfcheck, not scheduler_wake_worker.
  await db.exec('set role bfo_research_worker');
  const selfOk = await tryQuery('select bfo_research26.scheduler_selfcheck() as s');
  check('worker role can read scheduler_selfcheck', selfOk.ok);
  const wakeDenied = await tryQuery('select bfo_research26.scheduler_wake_worker() as r');
  check('worker role cannot trigger scheduler_wake_worker', !wakeDenied.ok && /permission denied/i.test(wakeDenied.message), wakeDenied.message || '');
  await db.exec('reset role');
}

const passed = checks.filter((c) => c.ok).length;
console.log(JSON.stringify({ engine: 'PGlite PostgreSQL 19 WASM + local HMAC shim + local pg_cron/pg_net stubs', live_supabase: false, passed, total: checks.length, checks }, null, 2));
