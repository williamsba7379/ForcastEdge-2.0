// Research 4.8 compatibility check for unchanged 4.5/4.6/4.7 guards and the
// 4.6 rollback regression. NOT live Supabase. PGlite PostgreSQL 19 WASM.
// Run: PGLITE_SCRATCH=/tmp/pglite-test node verify_46_compat_48.mjs
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  PRELUDE, roleState48, snapshotArchive, tableCounts48, tryQuery,
} from './pglite_common_48.mjs';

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
async function apply45(db) {
  for (const f of ['001_bfo_research26_schema.sql', '002_bfo_research26_functions.sql',
                   '003_bfo_research26_smoke_test.sql', '004_bfo_research26_restricted_roles.sql',
                   '005_bfo_research26_scheduler_pg_cron.sql']) {
    await db.exec(fs.readFileSync(path.join(ROOT45, f), 'utf8'));
  }
}

const db = new PGlite();
await db.waitReady;
await db.exec(PRELUDE);
await apply45(db);
await db.exec(fs.readFileSync(path.join(ROOT46, 'migrations', '006_fail_closed_guards.sql'), 'utf8'));
check('001-006 apply before 4.6 rollback regression', true);
let err = '';
try {
  await db.exec(fs.readFileSync(path.join(ROOT46, 'tests', 'rollback_regression.sql'), 'utf8'));
} catch (e) { err = e.message; }
check('4.6 rollback regression passes 19 assertions (001-006)', err === '', err.slice(0, 200));
const c46 = await tableCounts48(db);
check('4.6 rollback regression leaves zero test rows',
  Object.values(c46).every((n) => n === 0), JSON.stringify(c46));

const before = JSON.stringify(await snapshotArchive(db));
await db.exec(fs.readFileSync(path.join(ROOT47, '007_research47_source_auth.sql'), 'utf8'));
check('007 applies and keeps 4.6 rollback archive empty/unchanged',
  JSON.stringify(await snapshotArchive(db)) === before);
await db.exec(fs.readFileSync(path.join(ROOT48, '008_research48_bindings_pgnet.sql'), 'utf8'));
check('008 applies and keeps 4.6 rollback archive empty/unchanged',
  JSON.stringify(await snapshotArchive(db)) === before);
const rs = await roleState48(db);
check('guard46/47/48 functions preserved together',
  rs.guard46_present === 3 && rs.guard47_present === 3 && rs.guard48_present === 8,
  JSON.stringify({ g46: rs.guard46_present, g47: rs.guard47_present, g48: rs.guard48_present }));
check('least-privilege grants and pg_net lockdown remain after 001-008',
  rs.worker_rpcs.length === 15 && rs.enqueuer_rpcs.length === 2 &&
  rs.anon_rpcs === 0 && rs.authenticated_rpcs === 0 && rs.service_role_rpcs === 0 &&
  Object.values(rs.pgnet_schema_usage).every((v) => v === false) &&
  Object.values(rs.pgnet_function_execute).every((v) => v === false));
const bad = await tryQuery(db,
  "select bfo_research26.record_research_evidence('00000000-0000-4000-8000-000000000009','bad','t','https://example.invalid/x','MANIFEST',clock_timestamp() - interval '1 hour',null,repeat('a',64),1,'VERIFIED',true,'x','{}'::jsonb) as r");
check('001-008 still rejects unauthenticated evidence fail-closed',
  !bad.ok && /JOB_NOT_FOUND|G47_EVIDENCE|permission/i.test(bad.message || ''), bad.message || '');
const finalCounts = await tableCounts48(db);
check('zero test rows remain after 4.6 compatibility checks',
  Object.values(finalCounts).every((n) => n === 0), JSON.stringify(finalCounts));
await db.close();
const passed = checks.filter((c) => c.ok).length;
console.log(JSON.stringify({
  engine: 'PGlite PostgreSQL 19 WASM + local HMAC shim + local pg_cron/pg_net stubs',
  live_supabase: false,
  passed, total: checks.length, checks,
}, null, 2));
if (passed !== checks.length) process.exitCode = 1;
