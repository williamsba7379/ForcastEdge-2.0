# ATS 4.0 Operational Hardening Protocol

Research only. **NO BET.** Prospective only. No production deployment. No real
Week 17 or Week 18 lock, grade, bet or 2027 outcome is created by this package.

## 1. Scope and isolation

- Branch: `research/forecastedge-spreads-ats-4-0`.
- Base commit: `5623603588e1f9df8193d997f6c4c2d002f5bbf6` (verified ATS 3.9).
- All new code is isolated under `research/spreads/ats40/`.
- Week 16 frozen predictions, the immutable Week 16 live package at
  `28c007ac5ae9c0fb5e901fb0074e9e961581b441`, all five preserved schedules,
  NO BET, 2027 blind validation, Model B, KILLA B, Pareto and Agent Bridge are
  unchanged.
- Approved policy remains the exact prior approval:
  > "I approve Option B (DISCLOSED_ABSENCE_ALLOWED) for prospective ATS protocol versions only."
- This policy is prospective only. It is **not** human evidence review and must
  never be described as human review.

## 2. ATS39 finding repairs

| Finding | Defect in ATS 3.9 | ATS 4.0 repair |
|---|---|---|
| ATS39-01 | Optional publication timing/season parameters bypassed mandatory gates | `runtime.publication_preflight_gate`, `validate_evidence_in_window`, `publication_gate` and `operational.publish_strict` / `publish_path_strict` require complete season, week, now, locked_at, window_open and cutoff. Missing, before-window, at/after-cutoff and caller-overridden official windows fail closed before reservation, network or write. |
| ATS39-02 | Boolean timestamp proof was insufficient | `runtime.publication_gate` and `verification_gate` require actual receipts, binding digest, purpose and pinned anchors. `crypto.verify_receipt_set` runs actual OpenSSL RFC 3161 verification with strict time checks for at least two independent authorities and operators; tampered or unsupported receipts fail closed before any immutable write. `operational.publish_strict` invokes the gate after issuance and before `_write_ats40_lock`. |
| ATS39-03 | Grading deadline hardcoded to Week 16 | `protocol.WEEK_CONFIGS` defines fixed Week 16, 17 and 18 windows and deadlines from the verified raw 2026 schedule. `runtime.grade_gate` and `operational.grade_strict` require the week-specific deadline, verified 16/16 final scores, the 195-minute completion buffer, score retrieval at/after the deadline and grading at/after retrieval. Official windows, last kickoff and deadlines cannot be overridden. |
| ATS39-04 | Path `graded=true` not explicitly rejected in every case | `runtime.reject_unauthorized_grading` recursively rejects `graded=true`, `included_in_grading=true`, `included_in_locked_ats34_archive_rows=true` and related unauthorized claims at publication, Path publication, verification and grading. `archive.verify_path_archive_root` explicitly requires all Path grading flags false. |
| ATS39-05 | Timezone-naive timestamps accepted | `timeparse.parse_utc` rejects naive datetime strings and datetimes; `validate_utc_fields` recursively scans all `*_utc` fields. Publication, Path, verification, grading, archive and generalized package verification use strict parsing. |
| ATS39-06 | Verifier hardcoded to Week 16 | `verify_package.py` accepts explicit `--season` and `--week`, computes `YYYY/week-WW` archive, Path and work paths, validates the selected week, and uses generalized archive verification for Weeks 16-18. Wrong-week packages are rejected. No ATS 4.0 module contains a hardcoded Week 16 archive path. |

## 3. Fixed week configuration

Publication freeze rule is unchanged: Wednesday 11:00 America/New_York
(16:00 UTC), same 35h30m window and 30 minute target completion rule.

| Week | Window open UTC | Cutoff UTC | Last kickoff UTC | Earliest score capture UTC |
|---|---|---|---|---|
| 16 (fixed ATS 3.6) | 2026-12-22T04:30:00.000Z | 2026-12-23T16:00:00.000Z | 2026-12-29T01:15:00.000Z | 2026-12-29T04:30:00.000Z |
| 17 | 2026-12-29T04:30:00.000Z | 2026-12-30T16:00:00.000Z | 2027-01-05T01:15:00.000Z | 2027-01-05T04:30:00.000Z |
| 18 | 2027-01-05T04:30:00.000Z | 2027-01-06T16:00:00.000Z | 2027-01-10T18:00:00.000Z | 2027-01-10T21:15:00.000Z |

Calendar dates in 2027 are still 2026 season games. No 2027 season outcomes exist.

## 4. Actual execution path

`operational.py` is the actual publication, Path publication, verification and
grading entry point:

- `publish_strict`: validate payload -> complete publication preflight and
  in-window evidence gate -> reject unauthorized grading -> duplicate lock
  check -> prepare binding -> atomic reservation -> issue receipts -> actual
  cryptographic publication gate -> immutable write -> full archive verify.
- `publish_path_strict`: complete preflight/evidence gates -> reject
  unauthorized Path grading -> separate Path archive -> atomic Path reservation
  -> receipts -> cryptographic gate -> immutable Path write -> separate Path
  verify.
- `grade_strict`: archive verification before grading -> reject Path grading
  files -> validate lock/week -> verify 16/16 final scores -> week-specific
  deadline and verified final-game completion gate -> grade without Path rows.
- `verify_strict`: generalized archive verification through `ats40.archive`.

## 5. Synthetic rehearsals and test limits

Synthetic Week 17 and Week 18 rehearsals use ephemeral offline TSAs and
synthetic evidence clearly marked `synthetic_only` / `synthetic_rehearsal`.
Because ephemeral TSAs sign the real current time, synthetic publication
windows are near the current clock while official Week 17/18 boundaries,
deadlines and completion floors are tested separately with fixed protocol
configs. No real lock, receipt, grade, prediction or bet is created.

## 6. Verification commands

See `RUNBOOK.md`, `README.md` and `evidence/REPRODUCE.md`.
