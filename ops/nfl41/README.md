# NFL 4.1 · Week 15, 2026 · research only

Run from the repository root with Python 3.11+, Eastern zone data and internet access. Use a fresh private destination before Wednesday December 16 at 11 AM Eastern. ReportLab is needed for PDF and CSV export. Keep outputs outside git.

    python ops/nfl41/run_live.py ../private41
    python ops/nfl41/report.py ../private41/result.json ../print41
    python -m unittest discover -s tests -v

The first command executes the 4.0 ESPN collector and preview engine, retrieves additional public feeds, checks the slate and runs a separate scoring pass. No schedule, delivery, pool or grading writes. This is a single-slate command. Do not use for a different week. The capture must finish before cutoff. An offline replay uses the recorded timestamps and needs the original inputs.

    python ops/nfl41/compare.py ../private41/sources ../private41/baseline.json BASELINE_SHA256 ../replay.json

Replace BASELINE_SHA256 with the trusted hash of the preview bytes. Hashes identify downloaded bytes and do not authenticate providers. Feeds and locations are in feeds.py. Required feed failure, schedule, venue or score disagreement aborts comparison. A missing forecast gives zero weather effect. Check issue times and watch flags manually. Retrieval time alone cannot prove freshness or official starter status.

## Experimental rules

* Preserve the exact four preview scores as inputs. Adjust both teams separately, then use existing score rounding. All outputs are NO BET.
* Open-Meteo at the stadium uses three hourly timestamps after kickoff. Wind over 10 mph, gusts over 23 mph, temperatures below 32 F and precipitation can reduce the total by up to five points. A canopy uses a quarter of wind and temperature effects. Fixed roofs and unconfirmed retractable roofs receive zero. Roof type uses a venue lookup. No live roof opening signal. Precipitation includes snow water equivalent, so the additional snow term is a severity penalty.
* Compare prior sacks, hits, tackles for loss, interceptions and opponent fumble recoveries with league average. Shrink by six team games and cap at 1.5 points per defense.
* Require ESPN IR in the recent feed and a December NFL reserve transaction. Use average participation across four prior games with a 15% floor. At full usage subtract 0.85 per lineman and 0.65 per skill player, add 0.55 per absent opposing defender. Cap each group at two. Matching by normalized name may miss aliases. This estimates lost usage, without replacement grades. Other designations never earn a penalty.
* C and C-QB move 22% toward a scoring matchup estimate. Only C-QB applies a conditional adjusted-yards-per-attempt change when the leading passer is verified on IR and the projected alternative also started the last game and both meet the existing sample floor. This can overlap recent team form. Verify late changes separately.
* E averages enhanced scores using inverse prior team-score MAE with eight pseudo-games at 10 points MAE. Components are correlated. No wagering or calibration inference.

## Historical limits

Weeks 5–14 use earlier weeks only. Update weights after the full week. Reconstruct scores from current historical data, which may include corrections. Exclude weather, injuries and QB switches without timestamped pre-freeze evidence. This is a chronological replay of disruption and matchup terms with an experimental blend. It cannot validate the full adjustment set or replace official grades. Report ties separately from winner decisions. Errors are mean absolute points per team or per game total.
