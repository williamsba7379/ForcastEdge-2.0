# ForecastEdge Spreads ATS 3.0

Offline research only. NO BET. No changes to forecasts, pool or delivery.
Parent f2539aa45cb2b73c663282a1764ddcbf4efb0c51.
Candidate lock 2ef11d7f8524d191c9aee57dc549741b4d2d744e.

## Reproduce from research/spreads

Use Python 3.12, NumPy 2.3.5 and SciPy 1.17.0. Run without -O.

    python -m unittest -v
    python -m ats3.report
    python -m ats3.audit
    python -m ats3.compare

Report regenerates metrics.csv and local decisions.csv (16,544 rows). Compare
regenerates legacy_sensitivity.csv. Audit independently refits movement using
BFGS and regrades all decisions. It checks calculations, not external provenance.
Optional verification using a complete Git clone of nflverse/nfldata or the
audit ZIP's raw directory of cached ranges with a common CSV header:

    python -m ats3.verify_sources /path/to/nfldata

## Data boundaries

sources.csv contains early and later GitHub SHAs, UTC commit times and inclusive
line ranges for data/games.csv in https://github.com/nflverse/nfldata.
GitHub commit times evidence archived values before the deadline. They cannot
prove sportsbook availability, first posting, executable price or capture time.
Use the source SHA in https://github.com/nflverse/nfldata/blob/SHA/data/games.csv.
Search targeted automated updates through 14:59:59 UTC on Tue and Wed, not the
last tick at 11 Eastern. Week 17 in 2023 and 2024 used available Tuesday updates.
2024 Week 2 also ended Tuesday Eastern. The early sample is not a verified opener.
The later quote must precede or equal Wednesday 11 Eastern and precede kickoff.
No verified close, latest pregame price or CLV. No line shopping.

Inputs are scheduled Eastern times, location, away/home rest (ar/hr), home
margin required (line, positive = home favorite), away/home American prices
(ap/hp), division, listed roof, surface (turf), listed QB IDs (aq/hq), and early
line/prices. Blank is missing. No current scores in inputs. Final scores from
51cb580ea7888f020599b8ff0b3d197c524e7e7d, only for grading and prior-week history.
Prior-week scores matched each later pre-deadline archive within season. Inputs
are pinned, not a general importer. Verify dates and scores again on any refresh.

1,024 regular games including both outright ties. 270 of 272 seed games and
749 of 752 evaluation games have both quotes. Missing pairs in 2023 NO-GB,
CIN-KC and 2024 DAL-PIT, NYG-SEA, HOU-TEN. Those games can contribute prior
scores but no training quotes. Held-out missing pairs are PASS for all models.
Same-week outcomes never enter features. Only prior seasons fit coefficients.
2026 ends with Week 14. See protocol.md for prospective validation.

## Interpretation

Ridge logistic direct uses spread, normalized relative price and key number.
Each single-block model adds its named features. Offense and defense use
shrunk prior scoring and points allowed. Form adds four-game net scoring and
opponent strength. Situation includes designated venue performance, neutral
site, favorite/dog, divisional, rest, short week, long rest and prior road trip.
QB flags changes from prior listed IDs and missingness, not injury confirmation.
Venue uses roof listing and grass. Movement adds line change, relative price
change and signed touches/crossings of 3 and 7. Joint combines all blocks.
Margin is a ridge regression on margin minus line with a fixed logistic scale
of eight points. Ensemble averages direct, joint and margin probabilities.
No post-fit calibration or threshold search. Full picks the more probable side.
Select uses ATS 2's strict thresholds and price rule. All are NO BET.

No audited pressure, sacks, hits, takeaways, possession efficiency, explosive
plays, third downs, red zone, OL availability/blocking, QB injury/quality,
travel miles, actual roof state or archived weather forecasts. Disruption
has a separate rate transform and fit tested only on synthetic data, excluded
from all results. No realized weather, final QB labels or legacy A/B margins
in candidate fitting. No zero-filled missing movement.

Metrics use one hypothetical unit at risk per pick including refunded pushes.
Average price is arithmetic American odds. ROI is net per stake in percent.
Wilson 95% intervals and Brier exclude pushes and passes. Expected is mean
selected-side probability, compare to pct/100 within each confidence band.
Drawdown and consecutive losses use scheduled kickoff then game ID. Pushes
and passes leave streaks unchanged. Side/spread/confidence splits condition
on picks. Overall coverage uses all games. Brier on different selective
subsets is not directly comparable. Intervals ignore shared teams, multiple
comparisons and prior exposure to outcomes.

## Findings

All full models lost units. Primary ensemble Brier .253529 vs .250788 direct
and .250000 constant. Only the movement addition improved direct Brier
(.248995). Selective movement went 70-52-1 on 123/752, +10.88468 units.
Direct on these same games went 65-57-1. Of 17 disagreements movement won 11.
Positive in each season, yet the 48.51–65.80% interval includes break-even
at -110. No promoted model. Away 22-18-1, home 48-34, dogs 9-5, favorites
61-47-1, key 22-13-1. No new exclusion rules.

Legacy research reproduced separately. Of 654 original IDs, 651 are eligible
and 416 of 654 have a different spread. Legacy sensitivity regrades archived
directions at new prices only as a what-if. Those directions depend on
unverified inputs and potentially later lines. Never use them for as-of
claims. ATS 1 selective and ATS 2 price were identical. Only 37 IDs overlap
their selections and movement's selections. No evidence of superiority to ATS 2.
