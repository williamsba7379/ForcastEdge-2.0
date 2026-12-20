# ATS 3.5 Protocol — Independent Evidence Custody and Week 16 Readiness

Status: research only. **NO BET.** No paid services. No production merge,
deployment or scheduling changes. ForecastEdge Pareto is separate and untouched.
No 2027 outcomes are created or accessed.

## 1. Preserved locked research

ATS 3.5 does not refit, retune or replace any locked ATS 3.1–3.4 component:

- ATS 3.1 Path, Movement, Disruption, Agreement Only, Trenches; historical
  benchmarks; 2027 protocol (`ats31/protocol_2027.md` unchanged).
- ATS 3.2 features and weather; ATS 3.3 features, preregistration, manifest and
  report summary; ATS 3.4 models, archive format, evidence manifest, grading,
  source manifest and benchmark results.
- Preserved secondary models and modes:
  `movement`, `ats33_market_disruption`, `ats33_market_agreement_only`,
  `ats32_market_trenches`; modes `full`, `select`.
- Model B, KILLA B and frozen predictions are untouched.
- The primary 2027 validation path is untouched and not evaluated.

ATS 3.5 adds a custody layer and Week 16 readiness tooling around the locked
payload and grading format.

## 2. Independent RFC 3161 timestamp custody

A prospective lock is accepted only if all of the following hold:

1. **Two independently operated TSAs.** At least two verified receipts from
   distinct pinned authorities and distinct operators. Duplicate authorities,
   duplicate response bytes and re-used operators are rejected. Four anchors
   are pinned: FreeTSA, DigiCert, Sectigo, GlobalSign.
2. **Pinned trust anchors.** Anchors are loaded from `anchors.json` and
   `anchors/*.pem`, with recorded SHA-256 of each root DER. Tampered anchors or
   receipts referencing unpinned roots, operators or endpoints fail closed.
3. **Cryptographic verification from raw bytes.** The CMS token signature,
   certificate chain to the pinned root, message imprint, nonce, `Granted`
   status, TSA policy, signer certificate and time are verified with OpenSSL
   `ts`/`cms`/`x509`. Receipt record hashes, query/response hashes and base64
   are checked first. Any byte change is rejected.
4. **Digest binding.** Each receipt signs an RFC 3161 query over the SHA-256 of
   a canonical binding that includes lock digest, evidence manifest digest,
   season, week, lock time and cutoff. Both TSAs bind the same digest.
5. **Strict cutoff.** For every receipt:
   - `requested_at_utc < cutoff`,
   - `retrieved_at_utc < cutoff` and `retrieved >= requested`,
   - TSA `genTime >= not_before` (lock creation time for lock receipts),
   - TSA `genTime < cutoff`,
   - supplied verification clock `now <= genTime + 300s`.
   For the lock: `locked_at_utc < cutoff`; manifest `as_of_utc < cutoff` and
   `as_of_utc <= locked_at_utc`; every evidence `retrieved_at_utc` is strictly
   before both the lock time and the cutoff. No deadline extension exists.
6. **Mandatory evidence manifest verification.** A custodied lock requires a
   validated evidence manifest whose digest matches the lock payload, whose
   evidence entries match the collector store, whose required market class is
   present, and for a real Week 16 preparation all six classes are present.
   Missing or tampered manifests reject the lock.
7. **First-lock protection.** A lock and its timestamp bundle are immutable.
   Duplicate lock writes and duplicate receipt bundles are rejected before
   writes; existing locks, bundles and grades are never replaced.
8. **Pending OTS is not completed certification.** OpenTimestamps calendar
   submissions are recorded as pending. A proof without a verified Bitcoin
   block-header attestation is classified `PENDING_CALENDAR_RECEIPT_NOT_COMPLETED`
   or `BITCOIN_ATTESTATION_UNVERIFIED_NOT_ACCEPTED` and never counts toward the
   two-TSA requirement. Bitcoin header verification is not implemented.
9. **Timestamp proof is not human review.** Custody summaries always state
   `independent_timestamp_proof=true` and
   `independent_human_evidence_review=false`,
   `human_evidence_review_status=NOT_PERFORMED`. TSA receipts prove a digest
   existed at a time; they do not prove a human independently checked source
   content, accuracy or suitability.

## 3. Week 16 readiness and windows

- Week 16 season 2026, week 16; only 2026 rows are prepared. No 2027 rows.
- The 16 Week 16 games and actual game IDs are verified against
  `data/nfl-schedule.json` and the captured nfldata games CSV by ESPN game ID,
  matchup, game ID and kickoff UTC. Missing, duplicate or mismatched games fail.
- Fixed locked freeze rule: Wednesday 11:00 America/New_York =
  **2026-12-23T16:00:00Z**. This cutoff is not extended.
- Week 15 completion gate: last Week 15 kickoff + 195 minutes =
  **2026-12-22T04:30:00Z** earliest evidence window start.
- Week 16 first kickoff **2026-12-25T01:15:00Z**; last kickoff
  **2026-12-29T01:15:00Z**; earliest final-score capture
  **2026-12-29T04:30:00Z**.
- Before the window opens, captures are pre-window and cannot support a lock.
  No retrospective locks are created for Week 15 or earlier weeks.
- Evidence classes: market (nfldata games raw and commit metadata),
  injury (nflverse injuries and weekly rosters), QB availability (rosters,
  depth charts, player weekly stats), offensive line and defensive disruption
  (team weekly stats), weather (Open-Meteo forecast).
- Isolated refresh appends only verified completed Week 15 games to an isolated
  copy; locked inputs and locked features files are unchanged.
- Market values are a single consensus snapshot. No verified executable
  multi-book odds and no true CLV are claimed.

## 4. Grading

Grading reuses the locked ATS 3.4 `grade.py` unchanged: 4 models × 2 modes = 8
metric rows, all status `NO BET`, with comparative challenger outputs. Scores
must be captured at or after the last kickoff plus 195 minutes, and grades are
immutable. `executable_odds_verified=false` and `clv=unavailable`.
