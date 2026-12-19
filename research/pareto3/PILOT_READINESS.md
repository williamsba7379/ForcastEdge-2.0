# Prospective pilot readiness — research only

Execution baseline: 799af2de76dc7a92d5927c5e602af8405423c688. NO BET. No production changes.

## Acceptance gates

- Before the window, demonstrate a synthetic rehearsal of the live input adapter; do not create an actual pilot lock.
- Obtain the actual immutable Model B prediction archive before cutoff, and verify all 16 game IDs against an independent schedule. Never substitute a newly computed B for the frozen B.
- Identify and reproduce the exact FO and SO research formulas with current pregame inputs. Record code commit, source snapshot hashes and actual collection timestamps. No historical ledger substitution. If unavailable, mark the pilot missing.
- Derive Select with the existing rule; independently reproduce all feature values. Do not change thresholds.
- Collect source snapshots from Dec 22 16:00 UTC; independently verify every source and its content. Unknown QB/OL stays null.
- Before Dec 23 16:00 UTC, the reviewer must receive the first canonical lock digest, exact execution commit, lock file hash and source manifest hash in an independently timestamped channel outside collector control. Reviewer retains original files. No local self-attestation.
- If B is only available at or after cutoff, or any required input or external receipt is missing, record missing week; do not extend cutoff or backfill.
- Grade only after official finals and independent comparison to the retained first digest. No production promotion or retuning.

## Status

Live adapter, real snapshots and independent receipt are not yet demonstrated. Historical software GO does not certify live readiness. Full execution and independent custody rehearsal remain required.
