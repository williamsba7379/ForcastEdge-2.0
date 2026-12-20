#!/usr/bin/env node
// Local feasibility test for a static Custom OIDC issuer without rotating
// existing Supabase project signing keys. Generates an ephemeral EC P-256 key
// in memory, builds discovery/JWKS documents, signs a runner-role JWT and
// verifies it against the local JWKS. Does NOT publish anything or call
// Supabase. This only proves the local cryptographic/provider format; the
// staging owner must still add the Custom OIDC integration in Supabase.
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PKG = path.resolve(HERE, '..');
const argv = process.argv.slice(2);
let outPath = path.join(PKG, 'audit_be57678', 'oidc_local_audit.json');
for (let i = 0; i < argv.length; i++) if (argv[i] === '--out') outPath = argv[i + 1];

const b64u = (b) => Buffer.from(b).toString('base64url');
const checks = [];
function check(name, pass, detail = '') {
  checks.push({ name, pass: !!pass, detail: String(detail).slice(0, 300) });
  console.log(`${pass ? 'PASS' : 'FAIL'} ${name}${detail ? ' :: ' + String(detail).slice(0, 180) : ''}`);
}

const { publicKey, privateKey } = crypto.generateKeyPairSync('ec', { namedCurve: 'P-256' });
const jwk = publicKey.export({ format: 'jwk' });
const kid = crypto.randomUUID();
const publicJwk = { ...jwk, kid, alg: 'ES256', use: 'sig', key_ops: ['verify'] };
const issuer = 'https://runner-issuer.example.invalid';
const discovery = {
  issuer,
  jwks_uri: issuer + '/.well-known/jwks.json',
  id_token_signing_alg_values_supported: ['ES256'],
  subject_types_supported: ['public'],
  response_types_supported: ['id_token'],
};
check('local_oidc_discovery_has_https_issuer_and_jwks_uri', discovery.issuer === issuer && discovery.jwks_uri.startsWith('https://'));
check('local_jwks_has_ec_p256_signing_key_with_kid', publicJwk.kty === 'EC' && publicJwk.crv === 'P-256' && publicJwk.alg === 'ES256' && publicJwk.kid === kid && typeof publicJwk.x === 'string' && typeof publicJwk.y === 'string');

const now = Math.floor(Date.now() / 1000);
const claims = {
  iss: issuer,
  sub: 'pareto32-custody-runner',
  aud: 'authenticated',
  role: 'pareto32_custody_runner',
  iat: now,
  exp: now + 1800,
};
const header = { alg: 'ES256', kid, typ: 'JWT' };
const signingInput = b64u(JSON.stringify(header)) + '.' + b64u(JSON.stringify(claims));
const signature = crypto.sign('sha256', Buffer.from(signingInput), { key: privateKey, dsaEncoding: 'ieee-p1363' });
const token = signingInput + '.' + b64u(signature);
check('local_runner_jwt_header_has_alg_and_kid', header.alg === 'ES256' && header.kid === kid);
check('local_runner_jwt_payload_has_runner_role_and_finite_future_exp', claims.role === 'pareto32_custody_runner' && Number.isInteger(claims.exp) && claims.exp > now);
check('local_es256_signature_verifies_against_public_jwk', crypto.verify('sha256', Buffer.from(signingInput), { key: publicKey, dsaEncoding: 'ieee-p1363' }, signature));
const importsKey = crypto.createPublicKey({ key: publicJwk, format: 'jwk' });
check('local_es256_signature_verifies_from_exported_jwks', crypto.verify('sha256', Buffer.from(signingInput), { key: importsKey, dsaEncoding: 'ieee-p1363' }, signature));
const tamperedClaims = { ...claims, role: 'service_role' };
const tamperedInput = b64u(JSON.stringify(header)) + '.' + b64u(JSON.stringify(tamperedClaims));
check('local_tampered_payload_fails_signature', !crypto.verify('sha256', Buffer.from(tamperedInput), { key: publicKey, dsaEncoding: 'ieee-p1363' }, signature));

const failed = checks.filter(c => !c.pass);
const report = {
  checked_utc: new Date().toISOString(),
  purpose: 'Local cryptographic feasibility test of a static Custom OIDC issuer for runner authentication without Supabase signing-key rotation',
  live_project_touched: false,
  live_reservations_created: 0,
  public_issuer_created: false,
  private_key_logged: false,
  limitations: [
    'Ephemeral key exists only in this Node process and was not written to disk or published.',
    'No public HTTPS issuer was deployed. No Supabase Third-Party Auth integration was added.',
    'Does not prove live Supabase Custom OIDC acceptance. Owner must configure the provider and run read-only store-status.'
  ],
  warning: 'Research only. NO BET. No real reservation, key rotation, new account, paid service or production change.',
  summary: { status: failed.length ? 'FAIL' : 'PASS', total: checks.length, passed: checks.length - failed.length, failed: failed.length, live_integration_tested: false },
  checks,
  sample_public_discovery: { issuer: discovery.issuer, jwks_uri_shape: 'https://<host>/.well-known/jwks.json', alg: 'ES256', kid_present: true },
  sample_claims: claims,
};
fs.mkdirSync(path.dirname(outPath), { recursive: true });
fs.writeFileSync(outPath, JSON.stringify(report, null, 2) + '\n');
console.log(JSON.stringify(report.summary));
process.exitCode = failed.length ? 1 : 0;
