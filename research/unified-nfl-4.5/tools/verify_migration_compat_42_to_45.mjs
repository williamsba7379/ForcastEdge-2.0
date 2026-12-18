// Local PostgreSQL-engine compatibility test: old 4.2 archive schema with
// historical rows -> apply 4.5 migrations 001-005 -> prove rows are unchanged.
// PGlite PostgreSQL 19 WASM. NOT live Supabase. Local HMAC shim because PGlite
// has no pgcrypto build; local pg_cron/pg_net stubs for migration 005.
//
// Run: PGLITE_SCRATCH=/path/to/scratch \
//      OLD_MIGRATIONS_DIR=.../research/unified-nfl-4.2/migrations \
//      MIGRATIONS_DIR=.../research/unified-nfl-4.5/migrations \
//      node verify_migration_compat_42_to_45.mjs
import fs from 'node:fs';
import crypto from 'node:crypto';

const scratch = process.env.PGLITE_SCRATCH;
const { PGlite } = await import(scratch ? `${scratch}/node_modules/@electric-sql/pglite/dist/index.js` : '@electric-sql/pglite');
const OLD = process.env.OLD_MIGRATIONS_DIR || '/workspace/chats/f08de51b29bcc5f0a44bc618/repo_unified44/research/unified-nfl-4.2/migrations';
const NEW = process.env.MIGRATIONS_DIR || '/workspace/chats/f08de51b29bcc5f0a44bc618/repo_unified44/research/unified-nfl-4.5/migrations';
const RECEIPT_KEY = 'compat-shim-receipt-key-0123456789abcdef0123456789';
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
  begin delete from cron.job where jobid = p_jobid; return found; end $$;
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

// 1) Build the old 4.2 archive schema (exactly the 4.2 files on this branch).
for (const f of ['001_bfo_research26_schema.sql', '002_bfo_research26_functions.sql']) {
  await db.exec(fs.readFileSync(`${OLD}/${f}`, 'utf8'));
}
check('old 4.2 schema and functions applied', true);

// 2) Insert realistic historical records through the old 4.2 RPCs.
{
  const now = (await db.query('select clock_timestamp() as now')).rows[0].now;
  const freeze = addSec(now, -5), deadline = addSec(freeze, 900), kickoff = addSec(freeze, 86400);
  const slot = 'hist-42-w15';
  const spec = {
    research_only: true, wager: 'NO BET', season: 2026, week: 15, slot,
    freeze_utc: iso(freeze), deadline_utc: iso(deadline), kickoffs: [iso(kickoff)],
    note: 'historical 4.2 archive row',
  };
  const job = (await db.query(
    `select bfo_research26.enqueue_research_job($1,$2,$3,$4,$5,$6,$7,$8::jsonb) as j`,
    ['hist-42-job-1', 2026, 15, slot, iso(freeze), iso(deadline), iso(kickoff), JSON.stringify(spec)]
  )).rows[0].j;
  await db.query('select bfo_research26.claim_research_job($1,$2)', ['hist-42-worker', 300]);
  // Old 4.2 functions include evidence, supplement, and archive card paths.
  const evidence = await db.query(
    `select bfo_research26.record_research_evidence($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13) as r`,
    [job.id, 'hist:evidence:1', 'archive fixture', 'https://example.org/hist-fixture', 'MANIFEST',
      iso(freeze), null, sha256hex('hist-fixture'), 12, 'VERIFIED', true, 'hist raw text', '{"week":15}']
  );
  check('historical 4.2 evidence row inserted', evidence.rows[0].r.duplicate === false);
  const supp = await db.query(
    `select bfo_research26.record_research_supplement($1,$2,$3::jsonb) as r`,
    [job.id, 'INJURY_TRIAGE', JSON.stringify({ research_only: true, wager: 'NO BET', historical: true })]
  );
  check('historical 4.2 supplement row inserted', supp.rows[0].r.duplicate === false);
  const card = {
    analysis: 'historical 4.2 archived card', research_only: true, wager: 'NO BET', bet: 'NO BET',
    status: 'RESEARCH_ONLY', slot, count: 1, selected_count: 1, blocked_count: 0,
    games: [{ game_id: 'hist-game-1', selected_status: 'RESEARCH_ONLY', selected_winner: 'HOME',
      research_only: true, wager: 'NO BET' }],
  };
  const cardText = JSON.stringify(card);
  const receipt = (await db.query(
    `select bfo_research26.archive_research_card($1,$2,$3,$4,$5,$6,$7,$8) as r`,
    [job.id, 'hist-42-worker', 'hist-42-job-1', cardText, sha256hex(cardText), iso(freeze), iso(deadline), 'bfo_research26-v1']
  )).rows[0].r;
  check('historical 4.2 archived card and receipt sealed', receipt.verified === true && receipt.signature.length === 64);
  const msg = ['bfo_research26.receipt.v1', receipt.receipt_id, receipt.slot, receipt.idempotency_key,
    receipt.card_sha256, receipt.sealed_at, receipt.deadline_at, receipt.key_id].join('\n');
  const oldReceiptSignature = crypto.createHmac('sha256', RECEIPT_KEY).update(msg).digest('hex');
  check('historical 4.2 receipt signature is valid before migration', receipt.signature === oldReceiptSignature);
  globalThis.__oldReceipt = { jobId: job.id, receiptId: receipt.receipt_id, signature: receipt.signature };
}

async function snapshot() {
  const tables = [
    ['jobs', 'id'], ['evidence', 'id'], ['archive_cards', 'id'],
    ['archive_receipts', 'receipt_id'], ['supplements', 'id'], ['audit_events', 'id'],
  ];
  const out = {};
  for (const [table, order] of tables) {
    const rows = (await db.query(`select to_jsonb(t) as r from bfo_research26.${table} t order by ${order}`)).rows.map((x) => x.r);
    out[table] = { count: rows.length, rows };
  }
  return out;
}

const before = await snapshot();
check('historical snapshot has all six archive tables populated',
  Object.values(before).every((t) => t.count >= 1),
  JSON.stringify(Object.fromEntries(Object.entries(before).map(([k, v]) => [k, v.count]))));
const beforeText = JSON.stringify(before);

// 3) Apply the 4.5 migrations in order on top of the existing 4.2 archive.
const NEW_FILES = [
  '001_bfo_research26_schema.sql',
  '002_bfo_research26_functions.sql',
  '003_bfo_research26_smoke_test.sql',
  '004_bfo_research26_restricted_roles.sql',
  '005_bfo_research26_scheduler_pg_cron.sql',
];
for (const f of NEW_FILES) {
  try {
    await db.exec(fs.readFileSync(`${NEW}/${f}`, 'utf8'));
    check(`4.5 migration ${f.slice(0, 3)} applies to existing 4.2 archive`, true);
  } catch (e) {
    check(`4.5 migration ${f.slice(0, 3)} applies to existing 4.2 archive`, false, e.message);
  }
}

const after = await snapshot();
check('all historical rows are byte-for-byte unchanged after 4.5 migrations', JSON.stringify(after) === beforeText,
  `${beforeText.length} vs ${JSON.stringify(after).length} chars`);
check('row counts unchanged in every table',
  Object.keys(before).every((t) => before[t].count === after[t].count));

// 4) Apply additive migrations a second time (idempotent re-run).
for (const f of ['001_bfo_research26_schema.sql', '004_bfo_research26_restricted_roles.sql', '005_bfo_research26_scheduler_pg_cron.sql']) {
  try {
    await db.exec(fs.readFileSync(`${NEW}/${f}`, 'utf8'));
    check(`4.5 migration ${f.slice(0, 3)} second apply keeps rows unchanged`, JSON.stringify(await snapshot()) === beforeText);
  } catch (e) {
    check(`4.5 migration ${f.slice(0, 3)} second apply keeps rows unchanged`, false, e.message);
  }
}

// 5) Historical records remain readable, append-only, and verifiable.
{
  const stored = (await db.query('select bfo_research26.get_research_receipt($1) as r', [globalThis.__oldReceipt.jobId])).rows[0].r;
  check('historical 4.2 receipt is readable through the new 4.5 RPC',
    stored && stored.receipt_id === globalThis.__oldReceipt.receiptId && stored.signature === globalThis.__oldReceipt.signature);
  let updateErr = '';
  try { await db.query("update bfo_research26.archive_cards set key_id = 'tampered'"); } catch (e) { updateErr = e.message; }
  check('append-only trigger still blocks updates on historical cards', /BFO_RESEARCH26_APPEND_ONLY/.test(updateErr), updateErr);
  let deleteErr = '';
  try { await db.query('delete from bfo_research26.jobs where id = $1', [globalThis.__oldReceipt.jobId]); } catch (e) { deleteErr = e.message; }
  check('historical 4.2 job cannot be deleted after migration', /BFO_RESEARCH26_APPEND_ONLY/.test(deleteErr), deleteErr);
  let evDelErr = '';
  try { await db.query('delete from bfo_research26.evidence'); } catch (e) { evDelErr = e.message; }
  check('historical 4.2 evidence cannot be deleted after migration', /BFO_RESEARCH26_APPEND_ONLY/.test(evDelErr), evDelErr);
  const sc = (await db.query('select bfo_research26.staging_selfcheck() as s')).rows[0].s;
  check('migrated existing archive reports migration_version 4.5 and service_role revoked',
    sc.migration_version === '4.5' && sc.service_role_schema_usage === false);
}

const passed = checks.filter((c) => c.ok).length;
console.log(JSON.stringify({ engine: 'PGlite PostgreSQL 19 WASM + local HMAC shim + local pg_cron/pg_net stubs', live_supabase: false, old_schema: 'research/unified-nfl-4.2/migrations', passed, total: checks.length, checks }, null, 2));
