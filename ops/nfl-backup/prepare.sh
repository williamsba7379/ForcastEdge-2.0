#!/usr/bin/env bash
# Run the existing model entry points in a disposable copy of the pinned checkout.
set -euo pipefail
cd "$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
read -r weekday eastern_clock < <(TZ=America/New_York date '+%u %H%M')
if [[ "$weekday" != 3 || "$eastern_clock" != 10?? ]]; then
    exit 0
fi
check=0
python3 scripts/nfl_backup_publication.py needs-preparation || check=$?
if [[ "$check" == 3 ]]; then
    exit 0
fi
if [[ "$check" != 0 ]]; then
    exit "$check"
fi
revision=$(git rev-parse HEAD)
started=$(date -u +%Y-%m-%dT%H:%M:%S.%6NZ)
workdir=$(mktemp -d)
trap 'rm -rf -- "$workdir"' EXIT
git archive "$revision" | tar -xf - -C "$workdir"
cd "$workdir"
export FORECASTEDGE_PREPARE=1
export FORECASTEDGE_RUN_SUMMARIES="$workdir/summary-cache"
export GITHUB_OUTPUT="$workdir/schedule-output"
export GITHUB_STEP_SUMMARY="$workdir/schedule-summary"
python3 scripts/nfl_review_current_schedule.py --output data/nfl-schedule.json \
    --github-output "$GITHUB_OUTPUT" --github-summary "$GITHUB_STEP_SUMMARY"
if ! grep -qx 'has_slate=true' "$GITHUB_OUTPUT"; then
    exit 0
fi
optional() {
    "$@" || {
        printf '%s\n' "$2" >> "$FORECASTEDGE_DEGRADATIONS"
        case " $* " in
            *" --output market.json "*) rm -f market.json ;;
        esac
    }
}
export FORECASTEDGE_DEGRADATIONS="$workdir/degradations.txt"
rm -f data/model-c-injury-snapshot.json data/model-c-qb-depthcharts.json data/model-c-qb-performance.json data/model-c-qb-candidates.json
optional python3 scripts/model_c_injuries.py
optional python3 scripts/model_c_qb_stats.py
python3 scripts/model_c_historical_qb_games.py
python3 scripts/model_c_historical_score_reconcile.py
python3 scripts/nfl_review_current_schedule.py --verify-history data/nfl-schedule.json data/nfl-historical-results.json
python3 scripts/model_c_historical_qb_audit.py
optional python3 scripts/model_c_qb_depthcharts.py
python3 scripts/model_c_qb_verified_intake.py
rm -f data/model-c-automated-draft.json data/model-c-qb-shadow.json
python3 scripts/model_c_engine.py --wednesday-review
python3 scripts/model_c_qb_shadow.py
python3 scripts/model_c_qb_shadow_validate.py
optional python3 scripts/nfl_market_totals_feed.py --draft data/model-c-automated-draft.json --output market.json
python3 scripts/nfl_four_model_refresh.py --output refresh.json
python3 scripts/nfl_four_model_totals_research.py --comparison refresh.json \
    --history data/nfl-historical-results.json --draft data/model-c-automated-draft.json --output projections.json
python3 scripts/nfl_current_week_review_handoff.py --schedule data/nfl-schedule.json \
    --draft data/model-c-automated-draft.json --shadow data/model-c-qb-shadow.json \
    --history data/nfl-historical-results.json --projections projections.json --market market.json \
    --as-of "$(date -u +%Y-%m-%dT%H:%M:%S.%6NZ)" \
    --external-started-at "$started" --external-revision "$revision" --archive four-model-review.tar.gz
python3 scripts/nfl_current_week_review_handoff.py --verify-complete four-model-review.tar.gz
python3 scripts/nfl_backup_publication.py seal --archive four-model-review.tar.gz
