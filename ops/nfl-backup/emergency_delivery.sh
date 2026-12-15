#!/usr/bin/env bash
# Safe manual/independent emergency delivery for the current Wednesday slate.
# It runs the same preparation contract as prepare.sh, reaches delivery in the
# same run, and labels late archives EMERGENCY_DELIVERY with honest timing.
set -euo pipefail
umask 077
root="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
cd "$root"
read -r weekday local_date eastern_clock < <(TZ=America/New_York date '+%u %Y-%m-%d %H%M')
if [[ "$weekday" != 3 ]]; then
    echo "::error::Emergency delivery is allowed only on Wednesday Eastern time."
    exit 1
fi
if [[ "$eastern_clock" < 1000 ]]; then
    echo "::error::Emergency delivery opens at 10:00 AM Eastern."
    exit 1
fi
if (( 10#$eastern_clock >= 1130 )) && [[ "${FORECASTEDGE_ALLOW_AFTER_DEADLINE:-0}" != "1" ]]; then
    echo "::error::Emergency delivery deadline is 11:30 AM Eastern. Set FORECASTEDGE_ALLOW_AFTER_DEADLINE=1 only for an explicitly labelled late review."
    exit 1
fi
day="${FORECASTEDGE_EMERGENCY_DAY:-$local_date}"
if [[ "$day" != "$local_date" ]]; then
    echo "::error::Emergency delivery date $day does not match today ($local_date Eastern)."
    exit 1
fi
revision="$(git rev-parse HEAD)"
started="$(date -u +%Y-%m-%dT%H:%M:%S.%6NZ)"
out_root="${FORECASTEDGE_EMERGENCY_OUT:-$root/emergency-out}"
summary_original="${GITHUB_STEP_SUMMARY:-}"
workdir="$(mktemp -d)"
cleanup() { rm -rf -- "$workdir"; }
trap cleanup EXIT
git archive "$revision" | tar -xf - -C "$workdir"
cd "$workdir"
export FORECASTEDGE_EMERGENCY_DAY="$day"
export FORECASTEDGE_PREPARE=1
export FORECASTEDGE_RUN_SUMMARIES="$workdir/summary-cache"
export GITHUB_OUTPUT="$workdir/schedule-output"
export GITHUB_STEP_SUMMARY="$workdir/schedule-summary"
python3 scripts/nfl_review_current_schedule.py --output data/nfl-schedule.json \
    --github-output "$GITHUB_OUTPUT" --github-summary "$GITHUB_STEP_SUMMARY"
if ! grep -qx 'has_slate=true' "$GITHUB_OUTPUT"; then
    echo "NO_SLATE: emergency delivery not needed."
    exit 0
fi
export FORECASTEDGE_DEGRADATIONS="$workdir/degradations.txt"
optional() {
    "$@" || {
        printf '%s\n' "$2" >> "$FORECASTEDGE_DEGRADATIONS"
        case " $* " in
            *" --output market.json "*) rm -f market.json ;;
        esac
    }
}
rm -f data/model-c-injury-snapshot.json data/model-c-qb-depthcharts.json \
      data/model-c-qb-performance.json data/model-c-qb-candidates.json \
      data/model-c-automated-draft.json data/model-c-qb-shadow.json
optional python3 scripts/model_c_injuries.py
optional python3 scripts/model_c_qb_stats.py
python3 scripts/model_c_historical_qb_games.py
python3 scripts/model_c_historical_score_reconcile.py
python3 scripts/nfl_review_current_schedule.py --verify-history data/nfl-schedule.json data/nfl-historical-results.json
python3 scripts/model_c_historical_qb_audit.py
optional python3 scripts/model_c_qb_depthcharts.py
optional python3 scripts/model_c_depthchart_diagnostic.py
python3 scripts/model_c_qb_verified_intake.py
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
    --as-of "$(date -u +%Y-%m-%dT%H:%M:%S.%6NZ)" --external-started-at "$started" \
    --external-revision "$revision" --delivery-mode emergency --archive four-model-review.tar.gz
python3 scripts/nfl_current_week_review_handoff.py --verify-complete four-model-review.tar.gz
mkdir -p "$out_root"
allow_late=()
if [[ "${FORECASTEDGE_ALLOW_AFTER_DEADLINE:-0}" == "1" ]]; then
    allow_late=(--allow-after-deadline)
fi
python3 scripts/nfl_emergency_delivery.py deliver --archive four-model-review.tar.gz \
    --day "$day" --out "$out_root" "${allow_late[@]}"
if [[ -n "$summary_original" && -f "$GITHUB_STEP_SUMMARY" ]]; then
    cat "$GITHUB_STEP_SUMMARY" >> "$summary_original" 2>/dev/null || true
fi
