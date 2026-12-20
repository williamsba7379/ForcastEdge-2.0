#!/usr/bin/env node
// Local PGlite test of a free Custom Access Token Hook design that keeps the
// existing Supabase signing keys (no key import or rotation).
//
// This tests a proposed hook function and the actual Pareto 3.2 migration in
// local PGlite 0.6.3. It does NOT call live Supabase Auth, does NOT configure
// any live hook, and does NOT create a real reservation.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PKG = path.resolve(HERE, '..');
const MODULES = process.env.P32_NODE_MODULES || '/tmp/pglite-p32/node_modules';
const argv = process.argv.slice(2);
let outPath = path.join(PKG, 'audit_be57678', 'hook_sql_audit.json');
for (let i = 0; i < argv.length; i++) if (argv[i] === '--out') outPath = argv[i + 1];

const { PGlite } = await import(pathToFileURL(path.join(MODULES, '@electric-sql/pglite/dist/index.js')).href);
const MIGRATION = fs.readFileSync(path.join(PKG, 'migrations/001_pareto32_custody.sql'), 'utf8');

const DEDICATED = '8ccaa7af-909f-44e7-84cb-67cdccb56be6';
const OTHER = '11111111-2222-4333-8444-555555555555';
const checks = [];
function check(name, pass, detail = '') {
  checks.push({ name, pass: !!pass, detail: String(detail).slice(0, 400) });
  console.log(`${pass ? 'PASS' : 'FAIL'} ${name}${detail ? ' :: ' + String(detail).slice(0, 220) : ''}`);
}
async function expectError(promise, prefix, name) {
  try {
    await promise;
    check(name, false, 'no error was raised');
  } catch (err) {
    const msg = String(err && err.message ? err.message : err);
    check(name, msg.includes(prefix), msg);
  }
}
function eventFor(userId, overrides = {}) {
  const claims = {
    iss: 'https://lsedvcyicbsjtehtnqox.supabase.co/auth/v1',
    aud: 'authenticated',
    exp: 4102444800,
    iat: 1797760000,
    sub: userId,
    role: 'authenticated',
    aal: 'aal1',
    session_id: '4b938a09-5372-4177-a314-cfa292099ea2',
    email: 'runner@example.invalid',
    phone: '',
    is_anonymous: false,
    app_metadata: { provider: 'email', providers: ['email'] },
    user_metadata: {},
    amr: [{ method: 'password', timestamp: 1797760000 }],
    ...overrides,
  };
  return { user_id: userId, claims, authentication_method: 'password' };
}

const HOOK_SQL = `
create or replace function public.pareto32_runner_access_token_hook(event jsonb)
returns jsonb
language plpgsql
stable
set search_path = ''
as $$
declare
  claims jsonb;
begin
  claims := event->'claims';
  -- Replace this fixed UUID with the dedicated runner Auth user UUID.
  if event->>'user_id' = '${DEDICATED}'
     and claims->>'sub' = '${DEDICATED}'
     and claims->>'role' = 'authenticated'
     and claims->>'is_anonymous' = 'false'
  then
    claims := jsonb_set(claims, '{role}', to_jsonb('pareto32_custody_runner'::text), true);
  end if;
  return jsonb_build_object('claims', claims);
end;
$$;
grant usage on schema public to supabase_auth_admin;
grant execute on function public.pareto32_runner_access_token_hook(jsonb) to supabase_auth_admin;
revoke execute on function public.pareto32_runner_access_token_hook(jsonb)
  from public, anon, authenticated, service_role, pareto32_custody_runner;
`;

let db = null;
try {
  db = await PGlite.create();
  for (const role of ['anon', 'authenticated', 'service_role', 'authenticator', 'supabase_auth_admin']) {
    try { await db.exec(`create role ${role} nologin`); } catch (e) { /* exists */ }
  }
  await db.exec(MIGRATION);
  await db.exec(MIGRATION);
  await db.exec(HOOK_SQL);

  async function hookAs(role, event) {
    // Run as one connection through PGlite's query API; role is set within a transaction.
    try {
      await db.exec('begin');
      if (role) await db.exec(`set local role ${role}`);
      const r = await db.query('select public.pareto32_runner_access_token_hook($1::jsonb) as out', [JSON.stringify(event)]);
      await db.exec('rollback');
      return { ok: true, out: r.rows[0].out };
    } catch (err) {
      try { await db.exec('rollback'); } catch (e) { /* ignore */ }
      return { ok: false, error: String(err && err.message ? err.message : err) };
    }
  }

  const dedicated = await hookAs('supabase_auth_admin', eventFor(DEDICATED));
  check('hook_callable_by_supabase_auth_admin', dedicated.ok, dedicated.error || '');
  const claims = dedicated.ok ? dedicated.out.claims : {};
  check('dedicated_user_role_replaced_with_runner', claims.role === 'pareto32_custody_runner', JSON.stringify(claims.role));
  const required = ['iss', 'aud', 'exp', 'iat', 'sub', 'role', 'aal', 'session_id', 'email', 'phone', 'is_anonymous'];
  check('required_claims_preserved', required.every(k => Object.prototype.hasOwnProperty.call(claims, k)), Object.keys(claims).join(','));
  check('exp_claim_unchanged', claims.exp === 4102444800, String(claims.exp));
  check('dedicated_user_sub_unchanged', claims.sub === DEDICATED, String(claims.sub));
  check('all_optional_input_claims_preserved', JSON.stringify(claims.app_metadata) === JSON.stringify({ provider: 'email', providers: ['email'] }) && Array.isArray(claims.amr) && Object.prototype.hasOwnProperty.call(claims, 'user_metadata'));

  const other = await hookAs('supabase_auth_admin', eventFor(OTHER));
  check('other_user_role_unchanged', other.ok && other.out.claims.role === 'authenticated', other.ok ? JSON.stringify(other.out.claims.role) : other.error);

  const anon = await hookAs('supabase_auth_admin', eventFor(DEDICATED, { is_anonymous: true, role: 'authenticated' }));
  check('anonymous_event_not_given_runner_role', anon.ok && anon.out.claims.role === 'authenticated', anon.ok ? JSON.stringify(anon.out.claims.role) : anon.error);

  const elevated = await hookAs('supabase_auth_admin', eventFor(DEDICATED, { role: 'service_role' }));
  check('non_authenticated_role_not_changed', elevated.ok && elevated.out.claims.role === 'service_role', elevated.ok ? JSON.stringify(elevated.out.claims.role) : elevated.error);

  for (const role of ['anon', 'authenticated', 'service_role', 'pareto32_custody_runner']) {
    const denied = await hookAs(role, eventFor(DEDICATED));
    check(`hook_execute_denied_for_${role}`, !denied.ok && /permission denied/i.test(denied.error), denied.error || 'call succeeded');
    const priv = await db.query(`select has_function_privilege($1, 'public.pareto32_runner_access_token_hook(jsonb)', 'EXECUTE') as allowed`, [role]);
    check(`hook_privilege_false_for_${role}`, priv.rows[0].allowed === false, JSON.stringify(priv.rows[0]));
  }

  const member = await db.query(`select pg_has_role('authenticator', 'pareto32_custody_runner', 'MEMBER') as member`);
  check('authenticator_is_member_of_runner_role', member.rows[0].member === true, JSON.stringify(member.rows[0]));

  // Simulate PostgREST switching role from authenticator to the role in the hook claims.
  try {
    await db.exec('begin');
    await db.exec('set local role authenticator');
    await db.exec('set local role pareto32_custody_runner');
    const t = await db.query('select pareto32_custody.pareto32_server_time() as r');
    check('authenticator_can_switch_to_runner_and_call_server_time', t.rows[0].r && t.rows[0].r.protocol === 'pareto32-custody-v1', JSON.stringify(t.rows[0].r).slice(0, 180));
    await expectError(db.query('select * from pareto32_custody.reservations'), 'permission denied', 'runner_table_select_still_denied');
    await db.exec('rollback');
  } catch (err) {
    try { await db.exec('rollback'); } catch (e) { /* ignore */ }
    check('authenticator_can_switch_to_runner_and_call_server_time', false, String(err && err.message ? err.message : err));
  }

  const failed = checks.filter(c => !c.pass);
  const report = {
    checked_utc: new Date().toISOString(),
    purpose: 'Local PGlite test of proposed Custom Access Token Hook and actual Pareto 3.2 migration, without rotating project signing keys',
    engine: 'PGlite 0.6.3 local PostgreSQL-compatible WASM',
    migration_sha256: (await import('node:crypto')).createHash('sha256').update(MIGRATION).digest('hex'),
    hook_function: 'public.pareto32_runner_access_token_hook(jsonb)',
    dedicated_user_uuid_placeholder: DEDICATED,
    live_project_touched: false,
    live_reservations_created: 0,
    limitations: [
      'Local PGlite only; no live Supabase Auth, PostgREST or API gateway was called.',
      'Does not prove Supabase Auth accepts the modified role claim. Supabase docs list required claims and show role rewriting examples; live staging smoke test is still required.',
      'The hook UUID is a placeholder; owner must replace it with the real dedicated runner Auth user UUID.',
      'No project signing key was imported, changed or rotated.'
    ],
    warning: 'Research only. NO BET. No real reservation, key rotation, paid service or production change.',
    summary: { status: failed.length ? 'FAIL' : 'PASS', total: checks.length, passed: checks.length - failed.length, failed: failed.length },
    checks,
    dedicated_claims: claims,
    dedicated_exp: claims.exp,
  };
  fs.mkdirSync(path.dirname(outPath), { recursive: true });
  fs.writeFileSync(outPath, JSON.stringify(report, null, 2) + '\n');
  console.log(JSON.stringify(report.summary));
  process.exitCode = failed.length ? 1 : 0;
} finally {
  if (db) await db.close().catch(() => {});
}
