# Isolated NFL backup authentication — Week 17

**Research only. NO BET. Not approved for production or autonomous activation.**
Parent: 022e658e85beff0e21484ac0dbf875d470c624d8. The original repaired
branch, all workflows/timers, historical records, Model B, KILLA B, and frozen
cards remain untouched. This branch intentionally supports only the Dec 30,
2026 freeze for 2026 season Week 17; it fails closed for other slates including
2027-season blind validation. Kickoff in calendar year 2027 does not change the
2026 season identifier.

## Gate and proof contract

The service no longer accepts a raw archive alone. Three separately managed,
distinct 32-byte-or-longer HMAC-SHA256 keys attest different roles. The HTTP
write/read bearer tokens are not evidence authority keys. No live keys, signer,
official-source adapter, routing or notification service are provisioned.
Trusted signers must independently obtain and verify source evidence; the
receiver cannot independently establish the truth of a dishonest signer. Keys
are symmetric and cannot protect against a privileged host compromise.

Each proof is JSON `{"claims": {...}, "mac": "<hex HMAC-SHA256>"}` where
the signed bytes are UTF-8, sorted object keys, compact separators, no NaN,
with JSON's non-ASCII characters unescaped (see canonical()). Every claims
object contains version=1, kind, day, source_ref, issued_at. A source_ref is
an audit locator supplied by the independent signer, not proof by itself.

1. PREPARED_SOURCES: before 11 AM ET and earlier kickoff, independent signer
   must check signed archive_sha256, season, week, complete sorted slate
   (id/date UTC ISO/home/away), complete sorted current-season prior-game
   rows (id/week/home/away/awayScore/homeScore) against independent evidence.
   Receiver checks exact sets and values against embedded schedule, history,
   completedScores, all four model rows, NO BET and manifest hashes. Dec 30
   requires 16 games, 32 teams, 240 prior finals, weeks 1–16, no duplicates,
   no future-season records. Claims must be issued after archive evaluation
   and before seal. Producer cannot self-attest using HTTP token.
2. OFFICIAL_FREEZE: actual Time >= 11:00 ET, strictly before 11:30 or earlier
   kickoff. Independent official-source signer attests exact original artifact
   bytes in card_b64 and card_sha256, frozen_at, archive_sha256, season/week,
   configured recipient, publication_route and exclusive_shared_route=true.
   The current narrow accepted artifact contract is JSON status
   OFFICIAL_FROZEN, bet NO BET, frozenAt, season, week, games with id/date/home/
   away and models A/B/C/C-QB containing winner and wagerStatus NO BET.
   An unsupported native artifact format or missing proof must block; do not
   reformat or backdate an artifact to satisfy this contract. Signer must
   attest actual official provenance and route exclusivity, not just matching
   strings. Every frozen winner must match the candidate review. Exact original
   artifact bytes are stored separately and retrieved at /frozen-card/{day}.
   The old review archive is supplementary only at /archive/{day}.
3. Both primary and backup must share one authenticated database and exclusive
   route for the configured recipient. The signed exclusive_shared_route must
   correspond to real deployed routing evidence. Unknown/external primary
   routes cannot be certified. The service makes only one availability receipt
   using a single SQLite transaction. Backup normally opens 11:07 ET, earlier
   if kickoff shortens the window, but never before official freeze. Any
   kickoff at or before freeze fails closed; unlike the inherited review-only
   behavior it cannot publish an alleged official 11 AM freeze early.
4. RECIPIENT_DELIVERY: independent receipt signer attests recipient, route,
   source primary/backup, card and archive SHA-256, status DELIVERED,
   delivered_at, receipt_id and issued_at. Actual delivery must be after
   publication and before exclusive deadline. Receipt verification can occur
   later for an authentic timely delivery. No receipt is inferred from HTTP
   availability or a successful write. /receipt returns
   ARCHIVE_VERIFIED_RECIPIENT_UNVERIFIED until acknowledgment is verified,
   then DELIVERY_VERIFIED. The implementation does not dispatch a notification
   or prove a phone displayed it.

## Isolated interface (not installed or run outside tests)

Existing CLI serve now requires a fresh isolated DB and separate
FORECASTEDGE_SLATE_AUTHORITY_HEX, FORECASTEDGE_FREEZE_AUTHORITY_HEX,
FORECASTEDGE_RECIPIENT_AUTHORITY_HEX, FORECASTEDGE_RECIPIENT_ID,
FORECASTEDGE_EXCLUSIVE_ROUTE_ID, and FORECASTEDGE_PUBLICATION_TOKEN;
distinct optional read token. Old databases are deliberately rejected.
The producer's seal operation requires --archive and --proof, and
authorize-freeze/acknowledge require --proof. No implicit proof generation;
existing unattended prepare.sh/workflow invocation lacks the proof argument
and therefore safely stops if someone attempts to run this branch as-is.
No changes to existing timers or workflows. No supersession of earlier
archive receipts; a different seal, freeze proof or acknowledgment is denied
rather than overwritten. Recovery across separate databases/alternative
external destinations is not supported and must not be certified.

## Tests / verified limits

Before change: inherited suite 28/28 PASS. After change: 42/42 PASS
(18 inherited Wednesday delivery cases still unchanged; 24 authenticated
backup cases). Supplemental seven selected cases passed against metadata
from the verified 240-game reconciliation and 16 Week 17 fixtures:
GitHub audit commit 11ceee060040c0390cd4bb4f265ac96200da86c6,
historical refresh 930904560cbc21bfa16944f8279c3afa6a0111b1,
nflverse schedule blob b6a06f52ad57609e251faf91d0942f7a2cc1d4c6.
All winner values, trusted proofs, clock inputs, recipients and receipts in
tests were synthetic; no live pick or frozen card was generated. No actual
recipient notification was sent, no real official artifact format certified,
and no signer, deployment, infrastructure, production schedule, or autonomous
activation was configured. Do not use this branch on Wednesday until genuine
source authority, official freeze artifact and exclusive recipient delivery
routing are independently established and separately approved.
