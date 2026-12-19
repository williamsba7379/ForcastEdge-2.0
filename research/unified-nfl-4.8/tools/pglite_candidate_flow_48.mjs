// Local PGlite prospective flow helpers for the 4.8 structural candidate (v2).
// Research only. Not live Supabase.
import crypto from 'node:crypto';
import { ATT_KEY, ATT_KEY_ID, tryQuery } from './pglite_common_48.mjs';

export const sha = (s) => crypto.createHash('sha256').update(s, 'utf8').digest('hex');
export const shaBytes = (buf) => crypto.createHash('sha256').update(buf).digest('hex');
export const b64 = (buf) => Buffer.from(buf).toString('base64');
export const iso = (d) => d.toISOString().replace(/\.(\d{3})Z$/, (_, ms) => '.' + ms.padEnd(6, '0') + 'Z');
export const addSec = (d, s) => new Date(d.getTime() + s * 1000);
export const DOC_HASH_VERSION = 'bfo_research48.document.v1';

export function canonicalFields(version, fields) {
  const keys = Object.keys(fields).sort();
  const lines = [version];
  for (const key of keys) {
    const value = String(fields[key]);
    lines.push(`${key}:${Buffer.byteLength(value, 'utf8')}:${value}`);
  }
  return lines.join('\n');
}

export function attMessageV2({ jobId, key, kind, url, sha256, bytes, sourceId, publisher, pred, docSha, docVersion, slateSha, engine, manifest }) {
  return canonicalFields('bfo_research48.attestation.v2', {
    job_id: jobId, evidence_key: key, kind, url, sha256, bytes,
    source_id: sourceId, publisher, prediction_input_sha256: pred,
    document_sha256: docSha, document_hash_version: docVersion,
    slate_sha256: slateSha, engine_revision: engine,
    source_manifest_sha256: manifest,
  });
}

export function signAttV2(args) {
  const message = attMessageV2(args);
  const signature = crypto.createHmac('sha256', ATT_KEY).update(message, 'utf8').digest('hex');
  return {
    version: 'bfo_research48.attestation.v2', key_id: ATT_KEY_ID, message, signature,
    job_id: args.jobId, evidence_key: args.key, kind: args.kind, url: args.url,
    sha256: args.sha256, bytes: args.bytes, source_id: args.sourceId,
    publisher: args.publisher, prediction_input_sha256: args.pred,
    document_sha256: args.docSha, document_hash_version: args.docVersion,
    slate_sha256: args.slateSha, engine_revision: args.engine,
    source_manifest_sha256: args.manifest,
  };
}

export function docAttMessage({ jobId, docSha, docVersion, slateSha, gameCount, freezeUtc, deadlineUtc, engine, manifest }) {
  return canonicalFields('bfo_research48.document_attestation.v1', {
    job_id: jobId, document_sha256: docSha, document_hash_version: docVersion,
    slate_sha256: slateSha, game_count: gameCount, freeze_utc: freezeUtc,
    deadline_utc: deadlineUtc, engine_revision: engine,
    source_manifest_sha256: manifest,
  });
}

export function signDocAtt(args) {
  const message = docAttMessage(args);
  const signature = crypto.createHmac('sha256', ATT_KEY).update(message, 'utf8').digest('hex');
  return {
    version: 'bfo_research48.document_attestation.v1', key_id: ATT_KEY_ID,
    message, signature, job_id: args.jobId, document_sha256: args.docSha,
    document_hash_version: args.docVersion, slate_sha256: args.slateSha,
    game_count: args.gameCount, freeze_utc: args.freezeUtc,
    deadline_utc: args.deadlineUtc, engine_revision: args.engine,
    source_manifest_sha256: args.manifest,
  };
}

export function predV2({ docSha, slateSha, engine, manifest, keysSha, setSha }) {
  return sha(canonicalFields('bfo_research48.prediction_input.v2', {
    document_sha256: docSha, engine_revision: engine,
    evidence_set_sha256: setSha, input_keys_sha256: keysSha,
    slate_sha256: slateSha, source_manifest_sha256: manifest,
  }));
}

export async function seedAttestationKey(db) {
  await db.query(
    `insert into bfo_research26.research48_attestation_keys(key_id, secret)
     values ($1, $2)
     on conflict (key_id) do update set secret = excluded.secret, active = true`,
    [ATT_KEY_ID, ATT_KEY],
  );
}

export async function createCandidateJob(db, { idempotencyKey, slot, gameIds = ['pglite-w16-game'] }) {
  const freeze = new Date('2026-12-23T16:00:00Z');
  const deadline = addSec(freeze, 30 * 60);
  const kickoff = addSec(freeze, 86400);
  const gameId = gameIds[0];
  const slate = gameIds.map((gid, index) => ({
    game_id: gid, home: 'HOME', away: 'AWAY',
    kickoff: iso(addSec(freeze, 86400 + index * 3600)),
  }));
  const spec = {
    research_only: true, wager: 'NO BET', season: 2026, week: 16, slot,
    freeze_utc: iso(freeze), deadline_utc: iso(deadline),
    kickoffs: slate.map((g) => g.kickoff),
    slate,
    evidence: { mode: 'live_free_sources' },
  };
  const job = (await db.query(
    `select bfo_research26.enqueue_research_job($1,2026,16,$2,$3,$4,$5,$6::jsonb) as j`,
    [idempotencyKey, slot, iso(freeze), iso(deadline), iso(kickoff), JSON.stringify(spec)],
  )).rows[0].j;
  await db.query('select bfo_research26.claim_research_job_by_id($1,$2,$3)',
    [job.id, 'pglite-candidate-intake', 300]);
  return { job, freeze, deadline, kickoff, gameId, gameIds, slate, spec };
}

export function candidateItems(prefix) {
  const raw = `${prefix} attested raw evidence`;
  const binary = Buffer.from(`${prefix} attested binary evidence`);
  return [
    {
      evidence_key: `${prefix}:raw`,
      source: 'nflverse-data GitHub releases',
      url: 'https://github.com/nflverse/nflverse-data/releases/download/schedules/week16_raw.csv',
      kind: 'NFLVERSE_FILE', source_id: 'nflverse-data-release', publisher: 'nflverse-data',
      sha256: sha(raw), bytes: Buffer.byteLength(raw, 'utf8'), raw_text: raw, binary: false,
      metadata: { fixture: 'pglite-candidate' },
    },
    {
      evidence_key: `${prefix}:binary`,
      source: 'nflverse-data GitHub releases',
      url: 'https://github.com/nflverse/nflverse-data/releases/download/schedules/week16_binary.dat',
      kind: 'NFLVERSE_FILE', source_id: 'nflverse-data-release', publisher: 'nflverse-data',
      sha256: shaBytes(binary), bytes: binary.length, content_bytes: binary, binary: true,
      metadata: { fixture: 'pglite-candidate', binary: true },
    },
  ];
}

export function buildDocument(jobInfo) {
  const slate = jobInfo.slate || [{ game_id: jobInfo.gameId, kickoff: iso(jobInfo.kickoff) }];
  return {
    games: slate.map((entry) => ({
      game_id: entry.game_id, season: jobInfo.job?.season ?? 2026, week: 16,
      date: entry.kickoff || iso(jobInfo.kickoff),
      home: 'HOME', away: 'AWAY',
    })),
  };
}

export function computeCandidateBindings(jobInfo, items, document = buildDocument(jobInfo)) {
  const docText = JSON.stringify(document);
  const docSha = sha(`${DOC_HASH_VERSION}\n${docText}`);
  const slateIds = document.games.map((g) => String(g.game_id)).sort();
  const slateSha = sha(`bfo_research48.slate.v1\n${slateIds.join('\n')}`);
  const engine = 'research48-candidate-engine-v1';
  const manifest = sha('research48 candidate source manifest');
  const ordered = [...items].sort((a, b) => a.evidence_key.localeCompare(b.evidence_key));
  const keysSha = sha(ordered.map((i) => i.evidence_key).join('\n'));
  const setSha = sha(ordered.map((i) => `${i.evidence_key}|${i.sha256}|${i.bytes}|${i.source_id}`).join('\n'));
  const pred = predV2({ docSha, slateSha, engine, manifest, keysSha, setSha });
  const inputManifest = ordered.map((i) => ({
    evidence_key: i.evidence_key, sha256: i.sha256, bytes: i.bytes, source_id: i.source_id,
  }));
  const docAtt = signDocAtt({
    jobId: jobInfo.job.id, docSha, docVersion: DOC_HASH_VERSION, slateSha,
    gameCount: slateIds.length, freezeUtc: iso(jobInfo.freeze),
    deadlineUtc: iso(jobInfo.deadline), engine, manifest,
  });
  return {
    docText, document, docSha, docVersion: DOC_HASH_VERSION, slateSha, slateIds,
    engine, manifest, keysSha, setSha, pred, inputManifest, docAtt,
  };
}

export async function persistCandidateInputs(db, jobInfo, items, bindings, { skipEvidenceFor = [], retrievedAt = null } = {}) {
  const stored = [];
  const retrieved = retrievedAt || iso(addSec(new Date(jobInfo.job.freeze_at), -3600));
  for (const item of items) {
    const att = signAttV2({
      jobId: jobInfo.job.id, key: item.evidence_key, kind: item.kind, url: item.url,
      sha256: item.sha256, bytes: item.bytes, sourceId: item.source_id,
      publisher: item.publisher, pred: bindings.pred, docSha: bindings.docSha,
      docVersion: bindings.docVersion, slateSha: bindings.slateSha,
      engine: bindings.engine, manifest: bindings.manifest,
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
      document_sha256: bindings.docSha, document_hash_version: bindings.docVersion,
      slate_sha256: bindings.slateSha, engine_revision: bindings.engine,
      source_manifest_sha256: bindings.manifest,
    };
    if (item.binary) meta.binary_verified = true;
    const inputResult = await tryQuery(db,
      `select bfo_research26.record_research_input($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13::jsonb,$14::jsonb) as r`,
      [jobInfo.job.id, item.evidence_key, item.source, item.url, item.kind, item.sha256, item.bytes,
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
      [jobInfo.job.id, item.evidence_key, item.source, item.url, item.kind,
       retrieved, null, item.sha256, item.bytes, 'VERIFIED',
       item.binary ? null : item.raw_text, JSON.stringify(meta)]);
    if (!evResult.ok) throw new Error(`record_research_evidence failed: ${evResult.message}`);
    stored.push({ item, att, meta, inputResult: inputResult.rows[0].r, evResult: evResult.rows[0].r });
  }
  return stored;
}

export function buildCandidateBundle(jobInfo, bindings, { document = bindings.document, official = { records: [], verified_events: [], errors: [] }, overrides = {} } = {}) {
  const docText = JSON.stringify(document);
  const meta = {
    version: 'bfo_research48.bundle.v2',
    document_canonical_text: docText,
    document_sha256: bindings.docSha,
    document_hash_version: bindings.docVersion,
    snapshots_sha256: bindings.docSha,
    slate_sha256: bindings.slateSha,
    slate_game_ids: bindings.slateIds,
    slate_count: bindings.slateIds.length,
    engine_revision: bindings.engine,
    source_manifest_sha256: bindings.manifest,
    season: jobInfo.job?.season ?? 2026,
    week: 16,
    freeze_utc: iso(jobInfo.freeze),
    deadline_utc: iso(jobInfo.deadline),
    document_attestation: bindings.docAtt,
    input_keys_sha256: bindings.keysSha,
    evidence_set_sha256: bindings.setSha,
    prediction_input_sha256: bindings.pred,
    input_count: bindings.inputManifest.length,
    inputs: bindings.inputManifest,
    ...(overrides.meta || {}),
  };
  const bundle = {
    mode: 'live_free_sources',
    document,
    meta: { season: jobInfo.job?.season ?? 2026, week: 16, freeze_utc: iso(jobInfo.freeze), acquired_at_utc: iso(addSec(jobInfo.freeze, -3600)) },
    snapshots_sha256: bindings.docSha,
    document_sha256: bindings.docSha,
    document_hash_version: bindings.docVersion,
    document_canonical_text: docText,
    slate_sha256: bindings.slateSha,
    slate_game_ids: bindings.slateIds,
    engine_revision: bindings.engine,
    source_manifest_sha256: bindings.manifest,
    official,
    research48: meta,
    ...(overrides.bundle || {}),
  };
  if (overrides.removeResearch48Inputs) delete bundle.research48.inputs;
  return { bundle, bundleText: JSON.stringify(bundle), bundleSha: sha(JSON.stringify(bundle)) };
}

export async function sealCandidateBundle(db, jobInfo, bindings, opts = {}) {
  const built = buildCandidateBundle(jobInfo, bindings, opts);
  const sealed = await tryQuery(db,
    `select bfo_research26.seal_research_bundle($1,$2,$3,$4,$5,$6,$7,$8) as r`,
    [jobInfo.job.id, built.bundleText, built.bundleSha, bindings.docSha,
     bindings.keysSha, bindings.setSha, bindings.pred, bindings.inputManifest.length]);
  return { ...built, sealed };
}

export function buildCandidateCard(jobInfo, bindings, bundleSha, overrides = {}) {
  const n = overrides.inputCount ?? bindings.inputManifest.length;
  const slateIds = jobInfo.gameIds || [jobInfo.gameId];
  const games = overrides.games || slateIds.map((gid) => ({
    game_id: gid, selected_status: 'RESEARCH_ONLY', selected_winner: 'HOME', wager: 'NO BET',
  }));
  const evidence = {
    binding_version: 'bfo_research48.binding.v2',
    source_authenticated: true, pre_freeze_verified: true,
    official_verified: true, input_verified: true,
    pre_freeze_verified_count: n, attestation_count: n, prefreeze_input_count: n,
    bundle_sha256: bundleSha,
    input_keys_sha256: bindings.keysSha,
    evidence_set_sha256: bindings.setSha,
    prediction_input_sha256: bindings.pred,
    document_sha256: bindings.docSha,
    document_hash_version: bindings.docVersion,
    slate_sha256: bindings.slateSha,
    engine_revision: bindings.engine,
    source_manifest_sha256: bindings.manifest,
    ...(overrides.evidence || {}),
  };
  return {
    research_only: true, wager: 'NO BET', bet: 'NO BET', status: 'RESEARCH_ONLY',
    slot: jobInfo.job.slot, season: 2026, week: 16, production_changes: false,
    hypothetical_qb_applied: false,
    evidence,
    count: games.length, selected_count: games.length, blocked_count: 0,
    games,
  };
}

export async function insertCandidateCard(db, jobInfo, card) {
  const cardText = JSON.stringify(card);
  return tryQuery(db,
    `insert into bfo_research26.archive_cards(
        id, job_id, season, week, slot, idempotency_key, card_text, card, card_sha256,
        freeze_at, deadline_at, sealed_at, key_id)
      values (gen_random_uuid(), $1, 2026, 16, $2, $3, $4::text, $4::jsonb, $5,
        $6::timestamptz, $7::timestamptz, $6::timestamptz, 'bfo_research26-v1')`,
    [jobInfo.job.id, jobInfo.job.slot, jobInfo.job.idempotency_key, cardText, sha(cardText),
     jobInfo.job.freeze_at, jobInfo.job.deadline_at]);
}
