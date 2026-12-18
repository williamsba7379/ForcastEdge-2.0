// Local PostgreSQL-engine verification for 4.4 migrations using PGlite (PostgreSQL 19 WASM).
// NOT live Supabase. PGlite has no pgcrypto build, so this test registers a real
// HMAC-SHA256 implementation as extensions.hmac using PostgreSQL sha256().
// Install in a scratch directory: npm install @electric-sql/pglite@0.6.3
// Run: PGLITE_SCRATCH=/path/to/scratch node verify_migrations_pglite.mjs
import fs from 'node:fs';
import crypto from 'node:crypto';
import { createRequire } from 'node:module';

const scratch = process.env.PGLITE_SCRATCH;
const { PGlite } = await import(scratch ? `${scratch}/node_modules/@electric-sql/pglite/dist/index.js` : '@electric-sql/pglite');
const ROOT = process.env.MIGRATIONS_DIR || '/workspace/chats/f08de51b29bcc5f0a44bc618/repo_unified44/research/unified-nfl-4.4/migrations';
const RECEIPT_KEY = 'pglite-shim-receipt-key-0123456789abcdef0123456789';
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

// Local engine prerequisites (roles + real HMAC-SHA256 shim because PGlite has no pgcrypto build).
await db.exec(`
  create role anon nologin;
  create role authenticated nologin;
  create role service_role nologin;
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
`);
const hmacProbe = await db.query("select encode(extensions.hmac('a'::bytea, 'b'::bytea, 'sha256'), 'hex') h");
check('local hmac shim matches Node HMAC-SHA256', hmacProbe.rows[0].h === crypto.createHmac('sha256', 'b').update('a').digest('hex'));

for (const f of ['001_bfo_research26_schema.sql', '002_bfo_research26_functions.sql']) {
  const sql = fs.readFileSync(`${ROOT}/${f}`, 'utf8');
  try {
    await db.exec(sql);
    check(`migration ${f.slice(0, 3)} applies on PostgreSQL engine`, true);
  } catch (e) {
    check(`migration ${f.slice(0, 3)} applies on PostgreSQL engine`, false, e.message);
  }
}

async function tryArchive(sql, params) {
  try { return { ok: true, row: (await db.query(sql, params)).rows[0] }; }
  catch (e) { return { ok: false, message: e.message, code: e.code }; }
}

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

// Missing key fail closed.
{
  const { job, freeze, deadline } = await enqueue('pglite-nokey-1', 'pglite-nokey-slot');
  await db.query('select bfo_research26.claim_research_job_by_id($1,$2,$3)', [job.id, 'pglite-worker', 300]);
  const c = cardFor('pglite-nokey-slot');
  const r = await tryArchive('select bfo_research26.archive_research_card($1,$2,$3,$4,$5,$6,$7,$8) as r',
    [job.id, 'pglite-worker', 'pglite-nokey-1', c.text, c.sha, iso(freeze), iso(deadline), 'bfo_research26-v1']);
  check('archive fails closed with RECEIPT_KEY_MISSING when no key exists', !r.ok && /RECEIPT_KEY_MISSING/.test(r.message), r.message || '');
}

// Vault path.
await db.exec(`
  create schema vault;
  create table vault.decrypted_secrets(name text primary key, decrypted_secret text);
  insert into vault.decrypted_secrets(name, decrypted_secret) values ('bfo_research26_receipt_key', '${RECEIPT_KEY}');
`);
const kvVault = await db.query('select bfo_research26.receipt_key_value() as k');
check('receipt key resolves from Vault when present', kvVault.rows[0].k === RECEIPT_KEY);
const vaultCheck = await db.query("select jsonb_extract_path_text(bfo_research26.staging_selfcheck(), 'vault_available') as v, jsonb_extract_path_text(bfo_research26.staging_selfcheck(), 'receipt_key_available') as k");
check('staging_selfcheck reports Vault and key availability', vaultCheck.rows[0].v === 'true' && vaultCheck.rows[0].k === 'true');

// Run fixed 003 smoke test (rolled back inside the file; targeted claim avoids other jobs).
try {
  await db.exec(fs.readFileSync(`${ROOT}/003_bfo_research26_smoke_test.sql`, 'utf8'));
  check('migration 003 smoke test executes and rolls back', true);
} catch (e) {
  check('migration 003 smoke test executes and rolls back', false, e.message);
}

// Selfcheck grants / RLS.
const sc = (await db.query('select bfo_research26.staging_selfcheck() as s')).rows[0].s;
check('selfcheck version 4.4', sc.migration_version === '4.4');
check('all tables have RLS enabled', Object.values(sc.tables).every((t) => t.rls_enabled));
check('no direct table access for anon/authenticated/service_role', Object.values(sc.tables).every((t) => !t.anon_select && !t.authenticated_select && !t.service_role_select));
check('RPC execute only for service_role', Object.values(sc.functions).every((f) => !f.anon_execute && !f.authenticated_execute && f.service_role_execute));

// Successful enqueue, duplicate, conflict.
const okJob = await enqueue('pglite-ok-1', 'pglite-ok-slot');
check('enqueue creates QUEUED job', okJob.job.status === 'QUEUED' && okJob.job.duplicate === false);
{
  const r = await db.query(
    `select bfo_research26.enqueue_research_job($1,$2,$3,$4,$5,$6,$7,$8::jsonb) as j`,
    ['pglite-ok-1', 2026, 15, 'pglite-ok-slot', iso(okJob.freeze), iso(okJob.deadline), iso(okJob.kickoff), JSON.stringify(okJob.spec)]
  );
  check('identical enqueue is idempotent (duplicate=true)', r.rows[0].j.duplicate === true && r.rows[0].j.id === okJob.job.id);
  const badSpec = { ...okJob.spec, changed: true };
  const conflict = await tryArchive(
    `select bfo_research26.enqueue_research_job($1,$2,$3,$4,$5,$6,$7,$8::jsonb) as j`,
    ['pglite-ok-1', 2026, 15, 'pglite-ok-slot', iso(okJob.freeze), iso(okJob.deadline), iso(okJob.kickoff), JSON.stringify(badSpec)]
  );
  check('conflicting enqueue fails with DUPLICATE_CONFLICT', !conflict.ok && /DUPLICATE_CONFLICT/.test(conflict.message), conflict.message || '');
}

// Claim + archive + HMAC verification.
{
  const claimed = (await db.query('select bfo_research26.claim_research_job_by_id($1,$2,$3) as j', [okJob.job.id, 'pglite-worker', 300])).rows[0].j;
  check('targeted claim succeeds', claimed && claimed.status === 'CLAIMED' && claimed.claimed_by === 'pglite-worker');
  const card = cardFor('pglite-ok-slot');
  const sealed = await tryArchive(
    'select bfo_research26.archive_research_card($1,$2,$3,$4,$5,$6,$7,$8) as r',
    [okJob.job.id, 'pglite-worker', 'pglite-ok-1', card.text, card.sha, iso(okJob.freeze), iso(okJob.deadline), 'bfo_research26-v1']
  );
  check('archive seals card before deadline', sealed.ok && sealed.row.r.verified === true && sealed.row.r.signature.length === 64, sealed.message || '');
  const receipt = sealed.row.r;
  const msg = [
    'bfo_research26.receipt.v1', receipt.receipt_id, receipt.slot, receipt.idempotency_key,
    receipt.card_sha256, receipt.sealed_at, receipt.deadline_at, receipt.key_id,
  ].join('\n');
  const expected = crypto.createHmac('sha256', RECEIPT_KEY).update(msg).digest('hex');
  check('database receipt HMAC verifies with Python-compatible message', receipt.signature === expected);
  check('sealed_at is inside [freeze, deadline)', receipt.sealed_at >= iso(okJob.freeze) && receipt.sealed_at < iso(okJob.deadline));

  const replay = await tryArchive(
    'select bfo_research26.archive_research_card($1,$2,$3,$4,$5,$6,$7,$8) as r',
    [okJob.job.id, 'pglite-worker', 'pglite-ok-1', card.text, card.sha, iso(okJob.freeze), iso(okJob.deadline), 'bfo_research26-v1']
  );
  check('identical replay returns same receipt with duplicate=true',
    replay.ok && replay.row.r.duplicate === true && replay.row.r.receipt_id === receipt.receipt_id && replay.row.r.signature === expected);

  const tampered = JSON.parse(card.text); tampered.conflict_probe = 'x';
  const tamperedText = JSON.stringify(tampered);
  const conflict = await tryArchive(
    'select bfo_research26.archive_research_card($1,$2,$3,$4,$5,$6,$7,$8) as r',
    [okJob.job.id, 'pglite-worker', 'pglite-ok-1', tamperedText, sha256hex(tamperedText), iso(okJob.freeze), iso(okJob.deadline), 'bfo_research26-v1']
  );
  check('conflicting card replay rejected DUPLICATE_CONFLICT', !conflict.ok && /DUPLICATE_CONFLICT/.test(conflict.message), conflict.message || '');

  const stored = (await db.query('select bfo_research26.get_research_receipt($1) as r', [okJob.job.id])).rows[0].r;
  check('stored receipt matches returned receipt', stored.receipt_id === receipt.receipt_id && stored.signature === expected);
}

// Append-only trigger.
{
  const append = await tryArchive("update bfo_research26.archive_cards set key_id='x'", []);
  check('archive_cards append-only trigger blocks update', !append.ok && /BFO_RESEARCH26_APPEND_ONLY/.test(append.message), append.message || '');
  const del = await tryArchive('delete from bfo_research26.jobs where id=$1', [okJob.job.id]);
  check('jobs delete trigger blocks delete', !del.ok && /BFO_RESEARCH26_APPEND_ONLY/.test(del.message), del.message || '');
}

// TOO_EARLY.
{
  const now = (await db.query('select clock_timestamp() as now')).rows[0].now;
  const freeze = addSec(now, 300), deadline = addSec(freeze, 300), kickoff = addSec(freeze, 86400);
  const spec = { research_only: true, wager: 'NO BET', season: 2026, week: 15, slot: 'pglite-early-slot', kickoffs: [iso(kickoff)] };
  const job = (await db.query(
    `select bfo_research26.enqueue_research_job($1,$2,$3,$4,$5,$6,$7,$8::jsonb) as j`,
    ['pglite-early-1', 2026, 15, 'pglite-early-slot', iso(freeze), iso(deadline), iso(kickoff), JSON.stringify(spec)]
  )).rows[0].j;
  await db.query('select bfo_research26.claim_research_job_by_id($1,$2,$3)', [job.id, 'pglite-worker', 300]);
  const card = cardFor('pglite-early-slot');
  const r = await tryArchive(
    'select bfo_research26.archive_research_card($1,$2,$3,$4,$5,$6,$7,$8) as r',
    [job.id, 'pglite-worker', 'pglite-early-1', card.text, card.sha, iso(freeze), iso(deadline), 'bfo_research26-v1']
  );
  check('archive before freeze rejected TOO_EARLY', !r.ok && /TOO_EARLY/.test(r.message), r.message || '');
}

// Exact deadline / late rejection with real server clock wait.
{
  const now = (await db.query('select clock_timestamp() as now')).rows[0].now;
  const freeze = now;
  const deadline = new Date(Math.ceil((now.getTime() + 2000) / 1000) * 1000);
  const kickoff = addSec(freeze, 86400);
  const spec = { research_only: true, wager: 'NO BET', season: 2026, week: 15, slot: 'pglite-deadline-slot', kickoffs: [iso(kickoff)] };
  const job = (await db.query(
    `select bfo_research26.enqueue_research_job($1,$2,$3,$4,$5,$6,$7,$8::jsonb) as j`,
    ['pglite-deadline-1', 2026, 15, 'pglite-deadline-slot', iso(freeze), iso(deadline), iso(kickoff), JSON.stringify(spec)]
  )).rows[0].j;
  const claimed = (await db.query('select bfo_research26.claim_research_job_by_id($1,$2,$3) as j', [job.id, 'pglite-worker', 300])).rows[0].j;
  check('short-deadline job claimed before deadline', claimed && claimed.status === 'CLAIMED');
  const waitMs = Math.max(0, deadline.getTime() - Date.now()) + 400;
  await new Promise((r) => setTimeout(r, waitMs));
  const serverNow = (await db.query('select clock_timestamp() as now')).rows[0].now;
  check('archive attempt happens at or after exact deadline', serverNow >= deadline);
  const card = cardFor('pglite-deadline-slot');
  const r = await tryArchive(
    'select bfo_research26.archive_research_card($1,$2,$3,$4,$5,$6,$7,$8) as r',
    [job.id, 'pglite-worker', 'pglite-deadline-1', card.text, card.sha, iso(freeze), iso(deadline), 'bfo_research26-v1']
  );
  check('archive at/after deadline rejected DEADLINE_EXCEEDED', !r.ok && /DEADLINE_EXCEEDED/.test(r.message), r.message || '');
}

// runtime_config fallback when Vault is unavailable.
{
  await db.exec(`drop schema vault cascade; insert into bfo_research26.runtime_config(name,value) values ('receipt_key','${RECEIPT_KEY}');`);
  const kv = await db.query('select bfo_research26.receipt_key_value() as k');
  check('receipt key falls back to restricted runtime_config', kv.rows[0].k === RECEIPT_KEY);
}

const passed = checks.filter((c) => c.ok).length;
console.log(JSON.stringify({ engine: 'PGlite PostgreSQL 19 WASM + local HMAC shim', live_supabase: false, passed, total: checks.length, checks }, null, 2));
