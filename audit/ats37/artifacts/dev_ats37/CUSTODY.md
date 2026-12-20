# ATS 3.7 Custody and Fail-Closed Model

Research only. **NO BET.**

## Secondary locked archive

`operational.publish_strict` performs, in order:

1. strict fixed-window and in-window evidence validation;
2. ATS 3.4 payload validation;
3. deterministic preparation of lock SHA-256, Path shadow SHA-256 and complete
   timestamp binding (models, game IDs, market snapshot, evidence manifest,
   feature snapshot, schedule, Path shadow digest);
4. duplicate-lock rejection before reservation;
5. atomic create-only reservation (local registry or Git ref registry). The
   reservation record binds the precomputed lock SHA-256 to holder and time;
6. RFC 3161 fallback across pinned anchors, requiring two distinct authorities
   and two distinct operators, with retries and per-authority outage handling;
7. immutable write of Path shadow, lock, then timestamp bundle using exclusive
   create. Any interruption leaves a detectable partial state; no file is
   replaced;
8. independent verification of the written archive, expected lock digest and
   timestamp bundle.

If custody is unavailable, publication fails closed. The reservation remains.
A same-holder retry with the same digest is idempotent; a different holder or
different digest conflicts. A failed publication leaves no lock or shadow that
could pass verification.

## Reserved real refs vs synthetic test refs

- Real research reservation prefix is `refs/ats37-reservations`.
- Live executable commands default to a local research registry under
  `scratch/`; the CLI also supports `--git-remote` with the isolated research
  registry.
- The remote audit uses only `refs/ats37-synthetic-tests/<run-id>/...` and
  verifies production branches and real reservation refs are unchanged.
- No force push is used.

## Path research archive custody

The Path archive has a separate binding, reservation record, archive file,
timestamp bundle and on-disk verifier. Its receipts use the purpose
`PATH_RESEARCH_ARCHIVE_TIMESTAMP_PROOF_NOT_A_LOCK` and its own verifier
(`path_archive.verify_path_receipt`) which accepts only that purpose. The
separate registry binds the Path binding SHA-256, not the ATS 3.4 lock digest.
Path custody flags explicitly forbid grading and inclusion in locked archive
rows.

## Live timestamp audit

`timestamp_audit.py` contacts four pinned TSA endpoints over HTTPS, records the
HTTP `Date` header and local request/response times, and compares the RFC 3161
`genTime` with the server time and local request window. Receipts are verified
with pinned roots and OpenSSL. All four operators passed on 2026-12-20. The
live synthetic Path archive was independently timestamped by DigiCert and
Sectigo; it is synthetic-only and not graded.

These proofs establish independent timestamp integrity. They do **not** claim
independent human evidence review.

## Interrupted publication, duplicate and tamper checks

The synthetic rehearsal verifies rejection of:

- missing timestamp bundle after partial copy;
- orphan Path shadow without matching lock;
- partial separate Path archive;
- tampered Path archive prediction;
- duplicate lock and duplicate Path archive;
- replacement attempt (lock bytes unchanged);
- missing evidence class, pre-window evidence and evidence at cutoff;
- lock/reservation before window, at cutoff, and retrospective `locked_at_utc`;
- total TSA outage and reservation preservation/retry;
- incomplete final scores, early scores and duplicate grade.

No locked file, historical benchmark, original 2027 protocol or Pareto asset is
modified by ATS 3.7.
