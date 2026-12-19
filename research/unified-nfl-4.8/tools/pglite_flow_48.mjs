// Local PGlite prospective Week 16 database flow for Research 4.8.
// Signs attestations with a synthetic test key and exercises the real SQL
// triggers and RPCs. No live call is made.
import crypto from 'node:crypto';
import { ATT_KEY, ATT_KEY_ID, tryQuery } from './pglite_common_48.mjs';

export const sha = (s) => crypto.createHash('sha256').update(s, 'utf8').digest('hex');
export const shaBytes = (buf) => crypto.createHash('sha256').update(buf).digest('hex');
export const b64 = (buf) => Buffer.from(buf).toString('base64');
export const iso = (d) => d.toISOString().replace(/\.(\d{3})Z$/, (_, ms) => '.' + ms.padEnd(6, '0') + 'Z');
export const addSec = (d, s) => new Date(d.getTime() + s * 1000);

export function attMessage({ jobId, key, kind, url, sha256, bytes, sourceId, publisher, pred }) {
  return ['bfo_research48.attestation.v1', jobId, key, kind, url, sha256,
    String(bytes), sourceId, publisher, pred].join('|');
}

export function signAtt({ jobId, key, kind, url, sha256, bytes, sourceId, publisher, pred }) {
  const message = attMessage({ jobId, key, kind, url, sha256, bytes, sourceId, publisher, pred });
  const signature = crypto.createHmac('sha256', ATT_KEY).update(message, 'utf8').digest('hex');
  return {
    version: 'bfo_research48.attestation.v1', key_id: ATT_KEY_ID, message, signature,
    job_id: jobId, evidence_key: key, kind, url, sha256, bytes,
    source_id: sourceId, publisher, prediction_input_sha256: pred,
  };
}

export async function seedAttestationKey(db) {
  await db.query(
    `insert into bfo_research26.research48_attestation_keys(key_id, secret)
     values ($1, $2)
     on conflict (key_id) do update set secret = excluded.secret, active = true`,
    [ATT_KEY_ID, ATT_KEY],
  );
}

export async function createWeek16Job(db, { idempotencyKey, slot }) {
  const freeze = new Date('2026-12-23T16:00:00Z');
  const deadline = addSec(freeze, 30 * 60);
  const kickoff = addSec(freeze, 86400);
  const spec = {
    research_only: true, wager: 'NO BET', season: 2026, week: 16, slot,
    freeze_utc: iso(freeze), deadline_utc: iso(deadline), kickoffs: [iso(kickoff)],
    evidence: { mode: 'live_free_sources' },
  };
  const job = (await db.query(
    `select bfo_research26.enqueue_research_job($1,2026,16,$2,$3,$4,$5,$6::jsonb) as j`,
    [idempotencyKey, slot, iso(freeze), iso(deadline), iso(kickoff), JSON.stringify(spec)],
  )).rows[0].j;
  await db.query('select bfo_research26.claim_research_job_by_id($1,$2,$3)',
    [job.id, 'pglite-48-worker', 300]);
  return { job, freeze, deadline, kickoff };
}

export function week16Items(prefix) {
  const raw = `${prefix} attested raw evidence`;
  const binary = Buffer.from(`${prefix} attested binary evidence`);
  return [
    {
      evidence_key: `${prefix}:raw`,
      source: 'nflverse-data GitHub releases',
      url: 'https://github.com/nflverse/nflverse-data/releases/download/schedules/week16_raw.csv',
      kind: 'NFLVERSE_FILE', source_id: 'nflverse-data-release', publisher: 'nflverse-data',
      sha256: sha(raw), bytes: Buffer.byteLength(raw, 'utf8'), raw_text: raw, binary: false,
      metadata: { fixture: 'pglite-48' },
    },
    {
      evidence_key: `${prefix}:binary`,
      source: 'nflverse-data GitHub releases',
      url: 'https://github.com/nflverse/nflverse-data/releases/download/schedules/week16_binary.dat',
      kind: 'NFLVERSE_FILE', source_id: 'nflverse-data-release', publisher: 'nflverse-data',
      sha256: shaBytes(binary), bytes: binary.length, content_bytes: binary, binary: true,
      metadata: { fixture: 'pglite-48', binary: true },
    },
  ];
}

export function computeBindings(jobId, items) {
  const snapshots = sha(`pglite snapshots for ${jobId}`);
  const ordered = [...items].sort((a, b) => a.evidence_key.localeCompare(b.evidence_key));
  const keysSha = sha(ordered.map((i) => i.evidence_key).join('\n'));
  const setSha = sha(ordered.map((i) => `${i.evidence_key}|${i.sha256}|${i.bytes}|${i.source_id}`).join('\n'));
  const pred = sha(`${snapshots}|${keysSha}|${setSha}`);
  const manifest = ordered.map((i) => ({
    evidence_key: i.evidence_key, sha256: i.sha256, bytes: i.bytes, source_id: i.source_id,
  }));
  return { snapshots, keysSha, setSha, pred, manifest };
}

export async function persistInputs(db, job, items, bindings, nowIso, { skipEvidenceFor = [] } = {}) {
  const stored = [];
  for (const item of items) {
    const att = signAtt({
      jobId: job.id, key: item.evidence_key, kind: item.kind, url: item.url,
      sha256: item.sha256, bytes: item.bytes, sourceId: item.source_id,
      publisher: item.publisher, pred: bindings.pred,
    });
    const meta = {
      source_auth: {
        verified: true, source_id: item.source_id, host: 'github.com',
        publisher: item.publisher, digest: item.sha256, bytes: item.bytes,
        raw_present: !item.binary, binary_verified: item.binary, signature_verified: false,
      },
      pre_freeze: true, prospective_intake: true,
      prefreeze_input_key: item.evidence_key,
      input_keys_sha256: bindings.keysSha, evidence_set_sha256: bindings.setSha,
      prediction_input_sha256: bindings.pred, attestation: att,
      content_sha256: item.sha256, content_bytes_length: item.bytes,
    };
    if (item.binary) meta.binary_verified = true;
    const inputResult = await tryQuery(db,
      `select bfo_research26.record_research_input($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13::jsonb,$14::jsonb) as r`,
      [job.id, item.evidence_key, item.source, item.url, item.kind, item.sha256, item.bytes,
       item.binary ? null : item.raw_text,
       item.binary ? b64(item.content_bytes) : null,
       item.source_id, item.publisher, bindings.pred, JSON.stringify(att), JSON.stringify(meta)]);
    if (!inputResult.ok) throw new Error(`record_research_input failed: ${inputResult.message}`);
    if (skipEvidenceFor.includes(item.evidence_key)) {
      stored.push({ item, att, meta, inputResult: inputResult.rows[0].r, evResult: null });
      continue;
    }
    const evResult = await tryQuery(db,
      `select bfo_research26.record_research_evidence($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,true,$11,$12::jsonb) as r`,
      [job.id, item.evidence_key, item.source, item.url, item.kind,
       nowIso, null, item.sha256, item.bytes, 'VERIFIED',
       item.binary ? null : item.raw_text, JSON.stringify(meta)]);
    if (!evResult.ok) throw new Error(`record_research_evidence failed: ${evResult.message}`);
    stored.push({ item, att, meta, inputResult: inputResult.rows[0].r, evResult: evResult.rows[0].r });
  }
  return stored;
}

export async function sealBundle(db, job, bindings) {
  const bundle = {
    research48: {
      version: 'bfo_research48.bundle.v1',
      snapshots_sha256: bindings.snapshots,
      input_keys_sha256: bindings.keysSha,
      evidence_set_sha256: bindings.setSha,
      prediction_input_sha256: bindings.pred,
      input_count: bindings.manifest.length,
      inputs: bindings.manifest,
    },
    marker: 'pglite-48-bundle',
    job_id: job.id,
  };
  const bundleText = JSON.stringify(bundle);
  const bundleSha = sha(bundleText);
  const sealed = await tryQuery(db,
    `select bfo_research26.seal_research_bundle($1,$2,$3,$4,$5,$6,$7,$8) as r`,
    [job.id, bundleText, bundleSha, bindings.snapshots, bindings.keysSha,
     bindings.setSha, bindings.pred, bindings.manifest.length]);
  if (!sealed.ok) throw new Error(`seal_research_bundle failed: ${sealed.message}`);
  return { bundleText, bundleSha, sealed: sealed.rows[0].r };
}

export function buildCard(job, bindings, overrides = {}) {
  const n = overrides.inputCount ?? bindings.manifest.length;
  const evidence = {
    official_verified: true, input_verified: true,
    source_authenticated: true, pre_freeze_verified: true,
    pre_freeze_verified_count: n, attestation_count: n, prefreeze_input_count: n,
    bundle_sha256: overrides.bundleSha,
    input_keys_sha256: bindings.keysSha,
    evidence_set_sha256: bindings.setSha,
    prediction_input_sha256: bindings.pred,
    ...(overrides.evidence || {}),
  };
  return {
    research_only: true, wager: 'NO BET', bet: 'NO BET', status: 'RESEARCH_ONLY',
    slot: job.slot, season: 2026, week: 16, production_changes: false,
    hypothetical_qb_applied: false,
    evidence,
    count: 1, selected_count: 1, blocked_count: 0,
    games: [{ game_id: 'pglite-w16-game', selected_status: 'RESEARCH_ONLY',
      selected_winner: 'HOME', wager: 'NO BET' }],
  };
}

export async function insertCard(db, job, jobRow, card, { savepoint = null } = {}) {
  if (savepoint) await db.exec(`savepoint ${savepoint}`);
  const cardText = JSON.stringify(card);
  const result = await tryQuery(db,
    `insert into bfo_research26.archive_cards(
        id, job_id, season, week, slot, idempotency_key, card_text, card, card_sha256,
        freeze_at, deadline_at, sealed_at, key_id)
      values (gen_random_uuid(), $1, 2026, 16, $2, $3, $4::text, $4::jsonb, $5,
        $6::timestamptz, $7::timestamptz, $6::timestamptz, 'bfo_research26-v1')`,
    [jobRow.id, jobRow.slot, jobRow.idempotency_key, cardText, sha(cardText),
     iso(job.freeze), iso(job.deadline)]);
  if (savepoint) await db.exec('rollback to savepoint ' + savepoint);
  return result;
}
