# Pareto 3.2 Week 16 Operations (manual, research only, NO BET)

All commands run from `research/pareto32` unless noted. Never put tokens in
files or logs. Window: `2026-12-22T16:00:00Z` .. strictly before
`2026-12-23T16:00:00Z` (11:00 America/New_York). No deadline extension, no
backfill, no production schedule changes.

## 0. One-time staging setup (owner action, not yet done)

1. Apply `migrations/001_pareto32_custody.sql` to Supabase project
   `lsedvcyicbsjtehtnqox` (SQL editor or `psql` with owner connection).
   Confirm `schema pareto32_custody`, table `reservations`, trigger, RLS and
   role `pareto32_custody_runner` exist.
2. In Supabase Dashboard -> Project Settings -> API -> Exposed schemas, add
   `pareto32_custody` (PostgREST must expose its RPCs).
3. Create/obtain a JWT whose role claim is `pareto32_custody_runner` and is not
   expired; do not use service_role or secret keys in the collector client.
4. Set project secrets: `SUPABASE_URL=https://lsedvcyicbsjtehtnqox.supabase.co`,
   `SUPABASE_PUBLISHABLE_KEY` (publishable or legacy anon key),
   `PARETO32_CUSTODY_JWT` (runner JWT).
5. Verify read-only:

```sh
python3 pareto32_cli.py store-status
# require status STORE_OK, project_ref lsedvcyicbsjtehtnqox, server_now,
# window_open/after_cutoff, reservation_present (false before first lock)
```

Local SQL regression (optional repeat): `P32_NODE_MODULES=/tmp/pglite-p32/node_modules node tools/verify_p32_sql.mjs --out results/sql_verify_rerun.json`.

## 1. Readiness gate (before any lock)

```sh
python3 readiness.py --out-dir results
# require live pilot GO (currently NO-GO until blockers clear)
cd ../pareto3/readiness
python3 archive_retrieval.py --branch main --schema four-model --out "$PILOT_DIR/archive_retrieval_four_model.json"
# require ELIGIBLE_ORIGINAL_ARCHIVE; save only through archive_retrieval --save-archive
```

Collect real Week 16 inputs in the window and build `slate.json`, `feed.json`,
`source_snapshot_manifest.csv`, `source_snapshots/`, frozen Model B archive,
and `adapter_report.json` per `research/pareto3/readiness/COMMANDS_WEEK16.md`.
Confirm reviewer GitHub login (distinct from `williamsba7379`) and
reviewer-owned repo are ready.

## 2. Lock (atomic cross-host first lock)

```sh
export COLLECTOR=williamsba7379
export REVIEWER='<independent-reviewer-github-login>'
export EXECUTION_COMMIT="$(git rev-parse HEAD)"
export PILOT_DIR="/path/outside/repo/week16"   # contains slate.json, feed.json, source manifest + snapshots
export MODEL_B="$PILOT_DIR/model_b_2026_week16.json"
export MODEL_B_COMMIT='<40-hex original Model B archive commit>'
python3 pareto32_cli.py lock \
  --dir "$PILOT_DIR" --execution-commit "$EXECUTION_COMMIT" \
  --collector "$COLLECTOR" --reviewer "$REVIEWER" \
  --model-b "$MODEL_B" --model-b-commit "$MODEL_B_COMMIT" --week 16
# require status LOCKED; writes pilot-16.json, handoff.json, binding.json only after Supabase reservation
```

If reservation or window check fails, no lock/handoff/binding is written. A
lost race returns `RESERVATION_EXISTS`; do not retry with edited inputs.
Record missing with `cd ../pareto3/readiness && python3 pilot_procedure.py missing --dir "$PILOT_DIR" --reason "<exact reason>"` when applicable.

## 3. Dual RFC 3161 timestamps (at/after lock, strictly before cutoff)

```sh
python3 pareto32_cli.py request-timestamps \
  --dir "$PILOT_DIR" --authority freetsa --authority open-tsa --authority sigstore \
  --out-dir "$PILOT_DIR/timestamps" --timeout 30
# require RFC3161_OK with at least two distinct authorities; original .tsq/.tsr retained
```

## 4. Independent reviewer receipt (before cutoff)

Reviewer commits `week16/receipt.json` with exactly eight keys per
`research/pareto3/readiness/REVIEWER_HANDOFF.md` in a repository owned by the
reviewer's own GitHub account, then posts the exact receipt comment on that
commit (same eight keys plus `source`). Public repo needs no token; for private
set `GH_RECEIPT_TOKEN` as a project secret only when verifying.

## 5. Verify before cutoff (and again inside grade after cutoff)

```sh
export RECEIPT_SPEC='freetsa:/path/freetsa.tsr:/path/freetsa.tsq'
export RECEIPT_SPEC2='open-tsa:/path/open-tsa.tsr:/path/open-tsa.tsq'
python3 pareto32_cli.py verify \
  --dir "$PILOT_DIR" --execution-commit "$EXECUTION_COMMIT" \
  --model-b "$MODEL_B" --receipt "$RECEIPT_SPEC" --receipt "$RECEIPT_SPEC2" \
  --reviewer-repo "$REVIEWER/<reviewer-repo>" --reviewer-commit '<receipt-commit-40-hex>' \
  --reviewer-path 'week16/receipt.json' --reviewer "$REVIEWER" --week 16
# require INTEGRATED_VERIFIED
```

## 6. Grade once after cutoff

Only after all games are final, official finals are independently reviewed into
`$PILOT_DIR/finals.json` and `$PILOT_DIR/finals_review.txt`, and DB server time
is at/after cutoff:

```sh
python3 pareto32_cli.py grade \
  --dir "$PILOT_DIR" --execution-commit "$EXECUTION_COMMIT" \
  --model-b "$MODEL_B" --receipt "$RECEIPT_SPEC" --receipt "$RECEIPT_SPEC2" \
  --reviewer-repo "$REVIEWER/<reviewer-repo>" --reviewer-commit '<receipt-commit-40-hex>' \
  --reviewer-path 'week16/receipt.json' --reviewer "$REVIEWER" --week 16 \
  --finals "$PILOT_DIR/finals.json"
# require status GRADED; writes grade-16.json exclusively
```

`grade` re-verifies reservation, binding, lock, Model B, source manifest and
snapshot bundle immediately before `trial.grade`; any mismatch writes no grade.
