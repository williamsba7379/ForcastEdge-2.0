# ATS 3.6 Protocol — Research Only, NO BET

ATS 3.6 extends ATS 3.5 without changing the locked ATS 3.1–3.5 algorithms,
historical benchmarks, archive format, grading or the original 2027 validation
protocol. It does not access 2027 outcomes and creates no 2027 rows.

## Fixed Season and Window

- Season 2026, Week 16, status `NO BET`, `research_only=true`.
- Window opens: 2026-12-21 11:30 PM Eastern = 2026-12-22T04:30:00.000Z.
- Target completion: 2026-12-23 10:30 AM Eastern = 2026-12-23T15:30:00.000Z.
- Hard cutoff: 2026-12-23 11:00 AM Eastern = 2026-12-23T16:00:00.000Z.
- Earliest final score capture: 2026-12-29T04:30:00.000Z.
- Deadlines cannot be extended. No retrospective lock is allowed.

## Models and Separate Path Shadow

- Locked ATS 3.4 secondary archive model set is fixed to 4 models:
  `movement`, `ats33_market_disruption`, `ats33_market_agreement_only`,
  `ats32_market_trenches`; modes `full` and `select`; 4 × 2 × 16 = 128 rows.
- `path` is required in the Week 16 research execution package as a separate
  research shadow file (`ats36-path-shadow-1.0`). It has 2 × 16 = 32 rows.
- Path is bound by digest into the custody bundle but is **not** added to
  `archive.validate_payload` or locked ATS 3.4 grading. Total research rows are
  128 + 32 = 160.
- The original 2027 validation protocol is preserved and not evaluated.

## Complete Archive Binding (`ats36-tsa-binding-1.0`)

The RFC 3161 query digest binds the SHA-256 of a canonical binding object. The
binding includes:

- lock SHA-256 of the complete prediction payload (including all 128 archive
  predictions, game rows and market fields);
- mandatory evidence manifest digest, manifest summary (classes, entries,
  store head, timestamps) and manifest SHA-256;
- model versions, specs, required feature blocks, roles and source file hashes
  for all 5 research models (4 locked archive models plus Path shadow);
- game IDs, game count and game ID digest;
- complete market snapshot (line, home/away prices) and its digest;
- feature snapshot digest, schedule digest and Path shadow digest;
- flags preserving the 2027 protocol, excluding 2027 and research-only NO BET.

Any change to any bound component changes the binding digest and invalidates
existing receipts.

## Independent Timestamp Fallback

- Pinned authorities: FreeTSA, DigiCert, Sectigo, GlobalSign; all 4 distinct
  operators.
- Preferred order: `freetsa,digicert,sectigo,globalsign`.
- Each authority is retried; on failure the process falls back to the next
  distinct operator until at least 2 verified receipts from 2 distinct operators
  exist. Minimal distinct operators cannot be satisfied by two authorities that
  share an operator. Total failure fails closed.
- Receipts must be strictly before cutoff, match binding digest, validate
  against pinned roots, and have valid CMS signature, message imprint and
  genTime. Pending OTS proofs are not completed proof.
- Timestamp proof is independent cryptographic proof of time and content
  binding only. Independent human evidence review is **not** claimed.

## Atomic First-Lock Reservation

- `LocalFileRegistry`: atomic create-only hard link on a shared POSIX
  filesystem. Coordinates processes and worktrees on one host; not cross-host.
- `GitRefReservationRegistry`: atomic create-only Git ref push
  (`refs/ats36-reservations/2026/week-16`) to an existing free bare/remote
  repository with no force. Designed for cross-host coordination using free
  existing infrastructure; tested against a local bare Git remote only, not a
  physical second host.
- Same holder + same lock digest may retry (idempotent resume). Different
  holder or different digest is a conflict. Duplicate archive/lock, replacement
  attempts and tampered bundles are rejected. No paid infrastructure and no
  production refs or branches are changed.

## Immutable Publication and Verification

- Write order: exclusive Path shadow create, then locked archive lock, then
  exclusive timestamp custody bundle. Any interruption leaves a detectable
  partial state. Missing/orphan shadow or missing bundle fails verification.
- Existing lock/timestamp/shadow files are never replaced. Duplicate and
  conflicting submissions are refused.
- Verification checks archive manifest chain, complete binding, Path shadow
  validity, evidence manifest against collector store, reservation record,
  receipts and pinned roots, cutoff/time rules and custody flags.

## Schedule Coverage and Week 15 Refresh

- Week 16: all 16 game IDs, ESPN IDs and kickoffs verified against the frozen
  schedule snapshot and nfldata; 32 teams, unique IDs.
- Weeks 17–18: isolated coverage prepared from verified nfldata rows only;
  16 games and 32 teams each; 48 unique game/ESPN IDs across weeks 16–18.
  Production schedule snapshot is not modified (it has weeks 15–16 only).
- Week 15 refresh: only verified completed games are appended to isolated
  copies; locked inputs/features stop at Week 14 and remain byte-identical.
  Locked historical benchmarks are not modified.

## Grading

Grading reuses locked ATS 3.4 `grade.grade_archive` on the 128 locked archive
predictions only. Output is 8 rows (4 models × 2 modes), all `NO BET`,
`executable_odds_verified=false`, `clv=unavailable`. Path shadow is not graded.
Final scores must not be captured before 2026-12-29T04:30:00Z and must not be
fabricated or backdated.
