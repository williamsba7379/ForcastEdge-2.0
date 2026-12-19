# Attestation signing-key custody (Research 4.8)

Research only. **NO BET.** No live signing key was created, read, rotated or
stored by this branch. Local tests use synthetic test-only keys.

## Trust boundary

The 4.8 source attestation key is a dedicated HMAC-SHA256 key owned only by
the independent intake signer process. It signs canonical v2 per-input
attestations and the canonical document attestation. It must be **independent**
of every other secret: `RESEARCH42_RECEIPT_KEY`, `RESEARCH42_WORKER_HMAC`,
`RESEARCH45_WORKER_KEY` / `RESEARCH45_PUBLISHER_KEY`,
`RESEARCH45_INTAKE_KEY`, `RESEARCH45_ENQUEUER_KEY` and
`SUPABASE_PUBLISHABLE_KEY`. Startup rejects an equal value.

Roles:

- **Independent signer / intake (`bfo_research_intake`)**: owns
  `RESEARCH48_SIGNER_KEY_FILE` or `RESEARCH48_SIGNER_KEY`. It independently
  fetches approved HTTPS sources with redirect/timestamp/slate validation,
  derives the exact canonical prediction document, signs v2 inputs and the
  document attestation, persists immutable inputs/evidence and seals the
  bundle. It exposes no API that accepts a caller-supplied document or digest.
- **Publication worker (`bfo_research_publisher`, legacy
  `bfo_research_worker` publication-only)**: has **no** signing key, **no**
  intake/enqueuer credential and **no** intake RPC access. It reads the sealed
  bundle and persisted evidence, runs the unchanged engine and archives the
  bound card at/after freeze.
- **DB verifier**: the structural candidate SQL (`readiness/008_structural_candidate.sql`)
  checks canonical messages and HMAC inside the trigger functions using pinned
  key rows in locked `bfo_research26.research48_attestation_keys` (RLS locked,
  zero API/worker table grants).
- **API callers / browser**: never receive the signing key and have zero
  archive RPC grants in 4.8.

## Key source and startup checks

`attestation.SigningKeyCustody` resolves the signer key in this order:

1. `RESEARCH48_SIGNER_KEY_FILE`: path to an **owner-only regular file** (mode
   `0600` or stricter, owned by the effective user, not a symlink). Loose
   permissions fail with `SIGNER_KEY_FILE_PERMISSIONS`; a symlink fails with
   `SIGNER_KEY_FILE_INSECURE`; a missing file fails with
   `SIGNER_KEY_FILE_MISSING`.
2. `RESEARCH48_SIGNER_KEY`: environment-variable fallback when no file path is
   set. Must be at least 32 characters. The file form is preferred because it
   avoids the key appearing in process environment dumps.

`RESEARCH48_SIGNER_KEY_ID` sets the attestation `key_id`
(default `research48-verifier-v1`).

Publication worker startup calls `assert_publication_env_safe()` and refuses
to start if any of these names are present: `RESEARCH48_ATTESTATION_KEY`,
`RESEARCH48_ATTESTATION_KEY_FILE`, `RESEARCH48_SIGNER_KEY`,
`RESEARCH48_SIGNER_KEY_FILE`, `RESEARCH45_ENQUEUER_KEY`,
`RESEARCH45_INTAKE_KEY`. It also refuses a publication-only archive constructed
with an intake role or a signing key.

## Recommended production custody

- Generate at least 256 bits of random key material from a CSPRNG.
- Store the signer copy only in the independent signer secret store (for
  example an owner-only `0600` mounted file). Do not put it in the repository,
  logs, frontend bundles, Supabase API settings or the publication worker.
- Store the verifier copy in the locked DB table through an approved
  migration/admin step. Rotate with a new `key_id` / `active` row before
  switching the signer's `RESEARCH48_SIGNER_KEY_ID`.
- The publication blueprint (`render.yaml`) contains no signer key and no live
  acquisition setting. The intake signer is a separate service/process.
