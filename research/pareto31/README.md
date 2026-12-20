# ForecastEdge Pareto 3.1 — Independent Timestamp Custody

Research only. **NO BET.** No ATS work, paid services, production deployment,
production merges or production schedule changes.

This branch adds cryptographic timestamp custody for the Pareto 3.0 pilot lock.
It binds one prediction lock and its exact source hashes to free external
timestamps:

- **RFC 3161** timestamps from three independent free timestamp authorities:
  FreeTSA, open-tsa.eu and the Sigstore public TSA.
- **OpenTimestamps** proofs anchored in Bitcoin, submitted to the public
  OpenTimestamps calendars.

It does **not** replace an independent evidence reviewer. A timestamp authority
or a Bitcoin block proves that a binding existed at a time. It does not review
sources, injury evidence, schedule inputs or predictions. Do not call a
timestamp service an independent evidence reviewer.

## Trust anchors

Root certificates are pinned by SHA-256 in `timestamp_custody.py` and in
`trust/manifest.json`. Any change to a root file is rejected.

| Authority | Endpoint | Root file | Root SHA-256 |
| --- | --- | --- | --- |
| FreeTSA | `https://freetsa.org/tsr` | `trust/freetsa-root.pem` | `2151b61137ffa86bf664691ba67e7da0b19f98c758e3d228d5d8ebf27e044438` |
| open-tsa.eu | `https://tsr.open-tsa.eu` | `trust/open-tsa-root.pem` | `0edd16f56d0dcbdc18742dbaecadbe48a28973cb8b522290a26be40fd99bfff8` |
| Sigstore | `https://timestamp.sigstore.dev/api/v1/timestamp` | `trust/sigstore-root.pem` | `bf6960b216d500905b7f71129be406a60a38a3dd34eea82fad5b36cc22dbb03f` |

`trust/open-tsa-chain.pem` is the published intermediate chain for open-tsa.eu
(SHA-256 `a7a3f5b520805bc243c6955ebd7ff5e1041f11d77c0fdf6ee213a22df27268e1`).

## Binding

`binding.json` is canonical JSON (sorted keys, compact separators). Its file
SHA-256 is the value timestamped by RFC 3161 and OpenTimestamps. It contains
exactly these keys:

`protocol`, `season`, `week`, `rehearsal`, `locked`, `cutoff`,
`canonical_digest`, `lock_sha256`, `execution_commit`,
`source_manifest_sha256`, `snapshot_bundle_sha256`, `model_b_commit`,
`model_b_sha256`, `collector`.

- `canonical_digest` and `lock_sha256` bind the exact prediction lock.
- `model_b_sha256` binds the exact original frozen Model B archive.
- `source_manifest_sha256` and `snapshot_bundle_sha256` bind the exact source
  snapshots. If `--source-manifest` and `--snapshot-dir` are supplied to
  `verify`, the verifier also recomputes every listed snapshot hash, rejects
  unlisted files, and requires the actual manifest SHA-256 and snapshot bundle
  SHA-256 to equal the binding values.
- For a real binding (`rehearsal = false`), `cutoff` must be the official
  2026-12-23T16:00:00Z cutoff (or the same Wednesday cutoff in later weeks) and
  `locked` must be inside the 24-hour capture window before cutoff.
- A synthetic rehearsal binding has `rehearsal = true`. The verifier rejects it
  unless the caller explicitly passes `--allow-rehearsal`.

## What the verifier enforces

RFC 3161 receipts (`verify_rfc3161_receipt`):

- response status is `Granted` and hash algorithm is SHA-256;
- message imprint equals SHA-256 of `binding.json`;
- signature, certificate chain and certificate time verify with OpenSSL against
  the pinned root only;
- signer certificate has critical `Time Stamping` extended key usage and
  `Digital Signature` key usage, and is not a CA;
- if the request is supplied, request digest and nonce match and OpenSSL query
  verification passes;
- TSA time is at or after `locked`, strictly before `cutoff`, and not in the
  future.

OpenTimestamps receipts (`verify_ots_receipt`):

- proof is a v1 SHA-256 detached proof whose file digest equals SHA-256 of
  `binding.json`;
- only the supported proof operations are accepted;
- proof must have a confirmed Bitcoin block header attestation; pending proofs
  are rejected as unconfirmed;
- block height and header are fetched from two independent explorers and must
  agree; header hash, merkle root commitment and proof-of-work target are
  checked;
- block header time is at or after `locked`, strictly before `cutoff`, and within
  the Bitcoin future bound;
- pending calendar URIs must be HTTPS hosts on the approved calendar list.

Bundle policy (`verify_timestamp_bundle`):

- binding file must be canonical and can be re-checked against the retained
  handoff, lock file and Model B archive;
- duplicate RFC 3161 authorities are rejected;
- at least `require_rfc3161` distinct valid RFC 3161 receipts are required
  (default 1; recommend 2 of 3 for live use);
- if an OTS proof is supplied it must be confirmed; `require_ots` makes a
  confirmed proof mandatory;
- a synthetic rehearsal binding is rejected unless rehearsal is explicitly
  allowed.

Every failure is fail-closed with a stable code (for example `LATE_RECEIPT`,
`RECEIPT_BEFORE_LOCK`, `TSA_CERT_INVALID`, `TSA_IMPRINT_MISMATCH`,
`OTS_UNCONFIRMED`, `OTS_LATE`, `OTS_MERKLE_MISMATCH`, `OTS_POW_INVALID`).

## Files

- `timestamp_custody.py` — binding, RFC 3161 client/verifier, OpenTimestamps
  parser/client/verifier, block header checks, bundle policy.
- `timestamp_procedure.py` — CLI: `bind`, `request-rfc3161`, `stamp-ots`,
  `upgrade-ots`, `verify`.
- `live_synthetic_test.py` — live synthetic rehearsal against real free
  authorities and calendars. Writes audit artifacts under the chosen directory.
- `reviewer_resources_check.py` — read-only check of existing reviewer
  identities; creates no account or receipt.
- `test_timestamp_custody.py` — focused fail-closed unit tests.
- `trust/` — pinned roots and manifest.
- `results/` — logs and artifacts from the actual runs.
- `REPORT.md` — findings, actual results, commit SHAs and remaining blockers.

## Tests and live rehearsal

```sh
cd research/pareto31
export PYTHONDONTWRITEBYTECODE=1
python3 -m unittest -v test_timestamp_custody
python3 live_synthetic_test.py --out-dir results/live_20261220
python3 reviewer_resources_check.py --out results/reviewer_resources_check.json
```

Existing regressions from the repository:

```sh
cd research/pareto3 && sh replay.sh
cd research/pareto3/readiness && python3 -m unittest -v test_readiness
python3 rehearse.py --out /tmp/rehearsal-synthetic.json
```

## Real Week 16 execution (December 22–23, 2026)

Use these commands only after the Pareto 3.0 lock and handoff exist inside the
window and before the cutoff `2026-12-23T16:00:00Z`. All timestamps must be
issued at or after `locked` and strictly before cutoff. If anything is missing,
late, untrusted or unconfirmed, do not claim timestamp custody; record the
reason and preserve the failure logs.

```sh
cd research/pareto31
export PYTHONDONTWRITEBYTECODE=1
export PILOT_DIR="<existing Pareto 3.0 pilot directory>"
export MODEL_B_COMMIT="<original Model B archive commit SHA>"

python3 timestamp_procedure.py bind \
  --handoff "$PILOT_DIR/handoff.json" \
  --lock "$PILOT_DIR/pilot-16.json" \
  --model-b "$PILOT_DIR/model_b_2026_week16.json" \
  --model-b-commit "$MODEL_B_COMMIT" \
  --out "$PILOT_DIR/timestamp_binding.json"

python3 timestamp_procedure.py request-rfc3161 \
  --binding "$PILOT_DIR/timestamp_binding.json" \
  --authority all \
  --out-dir "$PILOT_DIR/timestamps"

# Optional long-horizon backup. Pending OTS is rejected; submit early and only
# rely on a proof confirmed by a Bitcoin block before cutoff.
python3 timestamp_procedure.py stamp-ots \
  --binding "$PILOT_DIR/timestamp_binding.json" \
  --out "$PILOT_DIR/timestamps/binding.ots"

# Later, after a calendar upgrade:
python3 timestamp_procedure.py upgrade-ots \
  --proof "$PILOT_DIR/timestamps/binding.ots" \
  --out "$PILOT_DIR/timestamps/binding.upgraded.ots"

python3 timestamp_procedure.py verify \
  --binding "$PILOT_DIR/timestamp_binding.json" \
  --rfc3161 "freetsa:$PILOT_DIR/timestamps/rfc3161_freetsa.tsr:$PILOT_DIR/timestamps/rfc3161_freetsa.tsq" \
  --rfc3161 "open-tsa:$PILOT_DIR/timestamps/rfc3161_open-tsa.tsr:$PILOT_DIR/timestamps/rfc3161_open-tsa.tsq" \
  --rfc3161 "sigstore:$PILOT_DIR/timestamps/rfc3161_sigstore.tsr:$PILOT_DIR/timestamps/rfc3161_sigstore.tsq" \
  --require-rfc3161 2 \
  --handoff "$PILOT_DIR/handoff.json" \
  --lock "$PILOT_DIR/pilot-16.json" \
  --model-b "$PILOT_DIR/model_b_2026_week16.json" \
  --source-manifest "$PILOT_DIR/source_snapshot_manifest.csv" \
  --snapshot-dir "$PILOT_DIR/source_snapshots" \
  --out "$PILOT_DIR/timestamp_custody_verification.json"
```

Do not run `bind` with `--rehearsal` for official evidence. Do not edit,
backdate or replace any timestamp, binding, lock or source file. Keep every
request, response, proof and log.

## Limitations

- OpenTimestamps block headers come from two public explorers, not a local
  Bitcoin node. The verifier checks header hash, merkle root, proof of work and
  cross-source agreement, but does not independently validate the whole chain.
- Bitcoin block time is miner-reported within protocol limits and confirmation
  usually takes minutes to hours. OTS therefore cannot give an instant receipt
  close to the cutoff.
- RFC 3161 trust is pinned to the published roots of FreeTSA, open-tsa.eu and
  Sigstore. If their roots or policies change, verification fails closed until
  the pins are deliberately reviewed.
- Timestamp custody proves existence and timing of the bound hashes. It does
  not replace an independent evidence reviewer.
