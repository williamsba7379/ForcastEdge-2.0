# Exact Week 16 execution commands (December 22–23, 2026)

Research only. **NO BET.** No ATS development, paid services, production merge, production deploy, or schedule change.
Window: `2026-12-22T16:00:00Z` (Tue 11:00 ET) through cutoff `2026-12-23T16:00:00Z` (Wed 11:00 ET).
All collection and the first lock must be **strictly before** cutoff. If any required item is missing, record the week missing and stop.

## 0. Roles and variables

Set these once. `REVIEWER` must be a different GitHub account from `williamsba7379`, and `RECEIPT_REPO` must be owned by `REVIEWER`.

```sh
cd /path/to/ForcastEdge-2.0
git fetch origin
git checkout --detach <PINNED_EXECUTION_COMMIT>
cd research/pareto3/readiness
export PYTHONDONTWRITEBYTECODE=1
export COLLECTOR=williamsba7379
export REVIEWER='<reviewer-github-login>'
export RECEIPT_REPO='<reviewer-github-login>/<reviewer-owned-repo>'
export RECEIPT_PATH='week16/receipt.json'
export EXECUTION_COMMIT="$(git rev-parse HEAD)"
export PILOT_DIR="$HOME/pareto3-pilot/week16"
export CACHE_DIR="$HOME/pareto3-cache/week16-$(date -u +%Y%m%dT%H%M%SZ)"
```

Before starting, confirm `PILOT_DIR` has no `slate.json`, `pilot-16.json`, `handoff.json`, `missing-week.json` or `grade-16.json`.
Do not put raw pilot inputs in the Git repository.

## 1. Pre-window checks (any time before Dec 22 16:00Z)

```sh
python3 network_audit.py --out "$HOME/pareto3-network-audit.json"
python3 archive_retrieval.py --branch main --schema four-model --out "$HOME/archive-precheck.json"
python3 -m unittest -v test_readiness
python3 rehearse.py --out "$HOME/rehearsal-synthetic.json"
```

Do not run the live adapter, lock, or real weather capture before the window. The adapter must reject early calls.

## 2. Window guard and fresh source capture (after Dec 22 16:00Z, before cutoff)

```sh
python3 - <<'PY'
from datetime import datetime, timezone
now = datetime.now(timezone.utc)
start = datetime(2026, 12, 22, 16, 0, tzinfo=timezone.utc)
cutoff = datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc)
assert start <= now < cutoff, f"outside window: {now.isoformat()}"
print("WINDOW_OK", now.isoformat())
PY

mkdir -p "$PILOT_DIR"
python3 ../../../scripts/model_b_research2_fetch.py --cache-dir "$CACHE_DIR" | tee "$PILOT_DIR/cache_fetch.log"
python3 capture_weather.py --cache-dir "$CACHE_DIR" --week 16 | tee "$PILOT_DIR/capture_weather.log"

python3 schedule_verify.py \
  --schedule ../../../data/nfl-schedule.json \
  --independent-schedule "$CACHE_DIR/games.csv.gz" \
  --out "$PILOT_DIR/schedule_verification.json"
```

Requirements: fetch succeeds inside the window; `capture_weather.py` returns `WEATHER_CAPTURED` with 16 games and all issue times before cutoff; schedule returns `VERIFIED` with 16 games, 32 teams and 0 mismatches. The production fetch's fixed 24-hour weather is replaced by `capture_weather.py`.
If nflverse has not yet published all Week 15 scores, wait and refetch into a new fresh cache directory; do not edit old cache files.

## 3. Retrieve original frozen Model B

Run after the Tuesday 04:30 ET production slot and again after the Wednesday 10:15 ET slot if Tuesday did not produce an archive.
Use only an original archive from the production GitHub Actions bot, with `frozenAt < 2026-12-23T16:00:00Z`. Never recompute, edit, backdate, or substitute Model B.

```sh
python3 archive_retrieval.py \
  --branch main --schema four-model \
  --save-archive "$PILOT_DIR/model_b_2026_week16.json" \
  --out "$PILOT_DIR/archive_retrieval_four_model.json"
```

- Exit 0 means `ELIGIBLE_ORIGINAL_ARCHIVE` and the original bytes were saved.
- Exit nonzero means missing or rejected. Do not create a lock. If the Wednesday archive is still missing/rejected, go to section 8 (record missing).

The prospective archive is not eligible because it freezes at 16:00Z, equal to cutoff. You can record its status for evidence:

```sh
python3 archive_retrieval.py \
  --branch main --schema prospective \
  --out "$PILOT_DIR/archive_retrieval_prospective.json" || true
```

After a successful four-model retrieval, get its provenance:

```sh
export MODEL_B_COMMIT="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["selected_commit"])' "$PILOT_DIR/archive_retrieval_four_model.json")"
export MODEL_B_REPO_PATH="data/four-model-head-to-head/2026-week-16.json"
echo "$MODEL_B_COMMIT"
```

## 4. Build slate, feed and adapter report

Only if section 3 returned exit 0 and section 2 passed. Omit `--evidence-file` when no verifiable reviewed QB/OL evidence exists; unknown stays `null`.

```sh
python3 live_adapter.py \
  --schedule ../../../data/nfl-schedule.json \
  --independent-schedule "$CACHE_DIR/games.csv.gz" \
  --frozen-b "$PILOT_DIR/model_b_2026_week16.json" \
  --cache-dir "$CACHE_DIR" \
  --weather-cache "$CACHE_DIR/weather_pregame.json" \
  --out-dir "$PILOT_DIR"
```

Expected: `INPUTS_VALIDATED`, 16 games. If you have an independently reviewed evidence file, add `--evidence-file "$PILOT_DIR/reviewed_evidence.json"` and rerun only while no adapter outputs exist.

## 5. Hash-bound source snapshots and manifest

```sh
python3 prepare_sources.py \
  --pilot-dir "$PILOT_DIR" \
  --cache-dir "$CACHE_DIR" \
  --model-b "$PILOT_DIR/model_b_2026_week16.json" \
  --schedule ../../../data/nfl-schedule.json \
  --reviewer "$REVIEWER" \
  --execution-commit "$EXECUTION_COMMIT" \
  --model-b-commit "$MODEL_B_COMMIT" \
  --model-b-repo-path "$MODEL_B_REPO_PATH" \
  | tee "$PILOT_DIR/source_bundle.log"
```

If `reviewed_evidence.json` exists, add `--evidence-file "$PILOT_DIR/reviewed_evidence.json"`.

Send the reviewer `slate.json`, `feed.json`, `adapter_report.json`, `source_snapshot_manifest.csv`, `source_snapshots/`, the original archive and the frozen Model B commit SHA. The reviewer must independently verify all 16 games, features, hashes, timestamps, weather issue times, and any claimed evidence before lock.

## 6. First lock and handoff (after reviewer confirms sources; before cutoff)

Recommended latest lock: `2026-12-23T15:30:00Z` (10:30 ET). Do not lock at or after cutoff.

```sh
python3 pilot_procedure.py lock \
  --dir "$PILOT_DIR" \
  --execution-commit "$EXECUTION_COMMIT" \
  --collector "$COLLECTOR" \
  --reviewer "$REVIEWER" \
  --week 16 \
  | tee "$PILOT_DIR/lock.log"
```

This writes `pilot-16.json` and `handoff.json` once. Never edit or replace them. Send `handoff.json`, `pilot-16.json`, the lock SHA-256 and canonical digest to the reviewer through the timestamped channel.

## 7. Independent reviewer receipt (reviewer-owned repo; before cutoff)

The receipt file has exactly these 8 keys:
`digest`, `lock_sha256`, `execution_commit`, `source_manifest_sha256`, `snapshot_bundle_sha256`, `week`, `reviewer`, `recorded`.
The file cannot contain its own commit SHA. After committing the file, the reviewer posts a commit comment with the **same 8 keys plus `source`**:
`github-receipt:<owner>/<repo>@<commit-sha>:<path>`.
The GitHub server timestamp of that comment must be after lock and strictly before cutoff, and within 300 seconds of `recorded`. The comment must be unedited. The reviewer must be the commit author/committer, the comment author, and the owner of the receipt repository.

Reviewer creates the receipt file inside their own checkout of this readiness code, using their actual pre-cutoff time:

```sh
python3 - <<'PY'
import json
from pathlib import Path
from custody import make_receipt_document
handoff = json.loads(Path("handoff.json").read_text(encoding="utf-8"))
recorded = "<ACTUAL_REVIEWER_UTC_TIME_AFTER_LOCK_BEFORE_CUTOFF>"
receipt = make_receipt_document(handoff, recorded)
Path("receipt.json").write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
PY
```

The reviewer commits `receipt.json` to their own repository at `week16/receipt.json`, then generates the exact comment body with the real commit SHA:

```sh
export R_COMMIT="$(git rev-parse HEAD)"   # in reviewer's receipt repository
python3 - "$R_COMMIT" "$REVIEWER" "$RECEIPT_REPO" "$RECEIPT_PATH" <<'PY'
import json, sys
from pathlib import Path
from custody import make_comment_receipt, receipt_comment_body
sha, reviewer, repo, path = sys.argv[1:5]
receipt = json.loads(Path("receipt.json").read_text(encoding="utf-8"))
print(receipt_comment_body(make_comment_receipt(receipt, repo, sha, path)))
PY
```

The reviewer posts that exact one-line JSON as a commit comment on that commit in their repository. Do not edit the comment.

Collector verifies the receipt (set `GH_RECEIPT_TOKEN` only if the reviewer repo is private):

```sh
export R_COMMIT='<reviewer-receipt-commit-40-hex>'
python3 pilot_procedure.py verify-receipt \
  --dir "$PILOT_DIR" --week 16 \
  --execution-commit "$EXECUTION_COMMIT" \
  --receipt-repo "$RECEIPT_REPO" \
  --receipt-commit "$R_COMMIT" \
  --receipt-path "$RECEIPT_PATH" \
  --reviewer "$REVIEWER" \
  | tee "$PILOT_DIR/verify_receipt.log"
```

Expected: `INDEPENDENT_RECEIPT_VERIFIED` before cutoff. If it is missing, late, forged, edited, collector-owned, or the reviewer channel is unavailable, do not grade; preserve the failure log.

## 8. Missing week (if any required condition fails before lock)

```sh
python3 pilot_procedure.py missing \
  --dir "$PILOT_DIR" --week 16 \
  --reason "<exact reason: missing/late original B, missing receipt, reviewer unavailable, etc.>"
```

No lock is created. No deadline extension and no backfill.

## 9. Official finals and grading (only after all Week 16 games finish)

Independently verify all 16 finals against official sources first. Then create `finals.json` from a fresh nflverse `games.csv.gz` fetch only when all 16 games have final scores and the latest kickoff plus 4 hours has passed:

```sh
curl -fsSL 'https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz' \
  -o "$PILOT_DIR/finals_games.csv.gz"
python3 - "$PILOT_DIR" <<'PY'
import csv, gzip, json, sys
from datetime import datetime, timezone
from pathlib import Path
from schedule_verify import parse_utc
out = Path(sys.argv[1])
lock = json.loads((out / "pilot-16.json").read_text())
kickoffs = lock["slate"]["games"]
with gzip.open(out / "finals_games.csv.gz", "rt", encoding="utf-8", newline="") as handle:
    rows = [r for r in csv.DictReader(handle) if str(r.get("season")) == "2026" and str(r.get("week")) == "16" and r.get("game_type") == "REG"]
by_id = {str(r["game_id"]): r for r in rows}
now = datetime.now(timezone.utc)
assert set(by_id) == set(kickoffs), (sorted(set(kickoffs) - set(by_id)), sorted(set(by_id) - set(kickoffs)))
assert max(parse_utc(v) for v in kickoffs.values()).timestamp() + 4 * 3600 < now.timestamp(), "wait until all games can be final"
finals = {}
for gid, kick in kickoffs.items():
    row = by_id[gid]
    assert str(row.get("home_score") or "").strip() != "" and str(row.get("away_score") or "").strip() != "", f"missing score {gid}"
    finals[gid] = {
        "home": int(float(row["home_score"])),
        "away": int(float(row["away_score"])),
        "final_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "nflverse schedules games.csv.gz 2026 Week 16 final scores; independently reviewed before grade",
    }
(out / "finals.json").write_text(json.dumps(finals, indent=2, sort_keys=True) + "\n", encoding="utf-8")
print("FINALS_READY", len(finals), now.isoformat())
PY
```

Have the reviewer independently check `finals.json` against official sources and record the review in `$PILOT_DIR/finals_review.txt`. Then grade once:

```sh
python3 pilot_procedure.py grade \
  --dir "$PILOT_DIR" --week 16 \
  --finals "$PILOT_DIR/finals.json" \
  --execution-commit "$EXECUTION_COMMIT" \
  --receipt-repo "$RECEIPT_REPO" \
  --receipt-commit "$R_COMMIT" \
  --receipt-path "$RECEIPT_PATH" \
  --reviewer "$REVIEWER" \
  | tee "$PILOT_DIR/grade.log"
```

Expected: `GRADED`. Report the primary endpoint Select wins minus B wins, pooled gains/losses, and results for B/FO/SO/Select/other challengers. Do not retune or promote a challenger.
