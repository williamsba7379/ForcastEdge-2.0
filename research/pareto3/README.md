# ForecastEdge NFL Pareto 3.0

19 December 2026 · Straight-up winners · Research only · NO BET

## Independent review for Buffy

Use the supplied ZIP in a fresh directory with standard Python 3.11+ and sha256sum. From the ZIP root run the following commands.

    sha256sum -c SHA256SUMS
    sh research/pareto3/replay.sh
    sha256sum -c SHA256SUMS

The raw extracts are ZIP-only. The branch supports study.py from the stored ledger. COMMITS.txt identifies the GitHub revisions. Compare against d10e5c0 with GitHub's compare view and inspect every changed path. Review code and rerun the checks independently. Challenge the timing assumptions, outcome leakage, selection bias, completeness, altered receipts and evidence coverage. Return any failing fixture, corrected results and separate software, predictive and production verdicts. No production writes or schedule changes.

The original ZIP's 42 entries were file hashes. Buffy's separate 42-check audit was reported externally. This package contains our own tests. The 20 legacy/maintenance tests include the new chronology regression. The 30 synthetic pilot tests exercise the shadow workflow. Five independent ZIP regressions in audit.py rebuild kickoff and sack totals, recompute loss membership and candidate flips from history and archived votes, inspect timestamp coverage and compare four original outputs byte for byte. The replay shares raw inputs with the models and does not independently validate their source providers.

## What happened to the shared losses

B, B-FO and B-SO agreed in 833 of 894 games and lost 295. Of those losses, 102 finished within three points, 84 by four through eight and 109 by nine or more. The table uses absolute B model margin and only unanimous games. No market lines are used.

| B margin | Misses / unanimous | Rate |
|---|---:|---:|
| Under 1 | 19/47 | 40.4% |
| 1 to under 3 | 56/123 | 45.5% |
| 3 to under 7 | 83/233 | 35.6% |
| 7 or more | 137/430 | 31.9% |

The largest group has the lowest miss rate. Reversing all 430 would sacrifice 293 wins to recover 137. On the evaluation subset it would sacrifice 217 for 97. No rule gets to see whether a game was a miss.

## Exploratory results

2023 is historical context. Evaluation spans 2024, 2025 and 2026 through Week 14, excluding early insufficient history and ties. These seasons were examined previously. The thresholds below are exploratory. There is no untouched historical holdout.

| Method | Wins / 654 | Gains vs Select | Losses vs Select | Net |
|---|---:|---:|---:|---:|
| Select | 432 | 0 | 0 | 0 |
| B | 424 | 11 | 19 | -8 |
| Weighted E | 428 | 3 | 7 | -4 |
| Rest | 430 | 1 | 3 | -2 |
| Trend | 417 | 23 | 38 | -15 |
| Trench | 424 | 12 | 20 | -8 |
| TwoSignals | 426 | 4 | 10 | -6 |

Each candidate starts from Select. Only unanimous B/FO/SO games below seven points qualify. Trend opposes consensus when the last three available scoring margins, home average minus away plus 1.5, favor the other team by at least three. Trench requires a combined prior protection and defensive sack-rate advantage of at least three percentage points for the other side. TwoSignals requires two of those indicators and a third possible indicator, prior opponent strength favoring the other side by at least two points. Any two suffice. Rates and opponent strength follow the 2.0 definitions. Availability assumes kickoff plus 195 minutes. It is a proxy. No conclusion about actual player injuries follows from sack counts.

results.json groups each model as [wins, gains, losses, net, two-sided exact paired p against Select]. Band pairs are [misses, unanimous games]. changes.csv lists all games changed by any new rule. The p-values are exploratory, unadjusted for multiple comparisons or clustered outcomes. Select gained four wins in 2024, zero in 2025 and four in 2026 over B. Overall p=0.200488. No reliable edge established.

## Evidence controls

The schedule correction uses kickoff_utc in raw/qb.csv for BAL–KC, DAL–PIT and ARI–LA in 2024. The rebuilt form and all raw sources remain traceable via the manifest. No retrospective starter substitution is allowed. All 237 injury report rows in 2025 and 174 in 2026 lack a timestamp. No verified OL lineup or reviewed QB change cleared historical validation. No imputation of healthy status.

The trial records game/team-specific QB changes and complete LT/LG/C/RG/RT evidence separately. Each needs official review, a syntactically valid https source URL with a host, publication and capture before lock. OL needs five distinct nonblank player_id values, one per position (player names are also checked). QB statistics must predate or equal publication, and both passers need 80 same-team attempts each. Unknown evidence stays unknown. The trial records the bounded QB delta and line statuses for analysis only. Human review of the source, starter baseline and official designation remains necessary. No live data service is connected.

## Prospective protocol locked before Week 16

Manual pilot for 2026 regular-season Weeks 16–18. The primary endpoint is Select wins minus B wins across all eligible games, excluding ties. Report total paired gains and losses and calculate study.paired on the pooled counts. All other rules are secondary. No retuning, early stopping, backfilling or promotion based on this small pilot. Record a missed week as missing and the pilot as incomplete. No production trigger is installed.

For each week use the 24 hours before Wednesday 11 a.m. Eastern (Dec 23, Dec 30 and Jan 6). The slate, feed and evidence capture timestamps must fall inside that window; publication and statistics times may be earlier. A separate reviewer must verify the full NFL slate and source snapshots, then attest to the first lock digest before cutoff. Use one dedicated pilot directory. From it run these commands with the actual script path.

    python3 /path/to/trial.py lock slate.json feed.json
    python3 /path/to/trial.py grade pilot-16.json receipt.json finals.json

Use test_pilot.py for a fully synthetic example. The slate has week, source, captured and games mapping 16 unique season_week_away_home IDs to scheduled kickoff. Feed maps exactly those IDs to features (study.FIELDS, home=1), matchup and rest in home direction, captured and evidence keyed by team. Use zero matchup/rest on FO agreement. Each team value is null or an object with qb and ol, either nullable. Use current approved research snapshots. Do not include outcomes. The reviewer verifies B/FO/SO, matchup, rest and features against archived sources. The program checks Select and computes all three challengers.

Keep the original lock with the external reviewer. Receipt fields are digest (printed canonical JSON SHA-256), recorded (independent pre-cutoff timestamp) and source (receipt reference). Verify the external receipt independently. Local files and self-reported times alone do not prove contemporaneous capture. Finals map the identical game IDs to official home and away scores, final_at and source after all games conclude. Use timezone-aware ISO timestamps throughout. A revised slate or missing final requires review and must not silently change a lock. Files are exclusive-create in the working directory. No live locks or independent receipts are claimed in this release.
