# ForecastEdge Spreads ATS 3.4 prospective validation infrastructure

**Research only. NO BET. No production merge, deploy or scheduling change.**

Base development commit: `434cf2fbcebd22519654e0af0555f331185dc9c4` (verified
ATS 3.3 development). Base audit commit:
`939f42496aa2c3bef4476bf1111b139c9a097902` (verified ATS 3.3 audit).

ATS 3.4 builds reliable prospective validation infrastructure instead of
re-optimizing models on known historical outcomes. The locked ATS 3.1 Path
model, Movement model, 104-63-2 / +30.993 Path benchmark, all earlier
benchmarks and `ats31/protocol_2027.md` are unchanged. No 2027 outcome is
accessed.

## What is fixed

- Primary 2027 validation remains `ats31/protocol_2027.md`.
- Secondary research comparisons are fixed and inherited unchanged:
  - `movement` (locked baseline)
  - `ats33_market_disruption` (ATS 3.3 T1, movement + disruption)
  - `ats33_market_agreement_only` (ATS 3.3 T2, movement + agreement)
  - `ats32_market_trenches` (ATS 3.2, movement + trenches)
- No new coefficients, thresholds, calibration or price rule are selected.
- All outputs are `NO BET`. These secondary comparisons cannot promote a model.

## Files

- `PROTOCOL.md`: fixed ATS 3.4 rules, evidence classes, deadline, custody and
  grading policy.
- `protocol.py`: fixed constants and freeze-time helpers.
- `collector.py`: extended manual prospective collector for QB, injury,
  offensive-line, defensive-disruption, weather and market evidence.
- `evidence.py`: digest-bound evidence manifest and provenance verification.
- `custody.py`: verifier for free external GitHub server-timestamped anchors;
  rejects collector-owned anchors as independent proof.
- `archive.py`: immutable season-week lock archive with exclusive creation,
  duplicate protection, deadline checks, schedule/game-ID validation and
  local tamper-evident manifest.
- `models.py`: fixed secondary research model specifications and fitting.
- `grade.py`: isolated automatic grading from verified final-score capture and
  secondary comparative reporting.
- `rehearse.py`: complete synthetic end-to-end rehearsal. Everything it writes
  is clearly synthetic; no real 2026 prediction or lock.
- `remaining.py`: feasibility assessment for a real remaining-2026 prospective
  rehearsal.
- `PROSPECTIVE_DATA.md`: live free-source findings and timestamp limits.
- `CUSTODY.md`: independent timestamp/digest custody findings.
- `rehearsal_synthetic.json`: recorded synthetic end-to-end result.
- `remaining_2026_feasibility.json`: recorded feasibility blockers.
- `source_manifest.json`: source and locked-hash manifest.

## Commands

From `forecastedge-ats34/research/spreads` with the workspace Python 3.12 / NumPy 2.3.5 / SciPy 1.17.0:

```text
../../../venv/bin/python -m unittest discover -v
../../../venv/bin/python -m ats34.rehearse
../../../venv/bin/python -m ats34.remaining
../../../venv/bin/python -m ats34.collector list
../../../venv/bin/python -m ats34.collector capture-all --store /tmp/ats34_store --cutoff 2026-12-23T16:00:00Z
../../../venv/bin/python -m ats34.collector verify --store /tmp/ats34_store
```

## Actual state on 2026-12-20

- Synthetic end-to-end rehearsal: PASS. Nine isolated test groups passed with
  all 72 existing tests in the full run (see audit log).
- Live manual collector smoke: all 8 free sources captured and chain verified;
  head SHA256 `2908488b40796a66ef63c017047641359ac8978739faa26ec6fe5a71bc5e34c1`.
  The capture is pre-window and is not used for a lock.
- Real remaining-2026 prospective rehearsal: NOT FEASIBLE NOW. Week 15 freeze
  passed; Week 16 window has not opened; locked inputs/features end at Week 14;
  schedule snapshot lacks Weeks 17-18; no pre-freeze 2026 market snapshot. No
  real lock was created.
- Independent reviewer custody: no separate reviewer account/repo exists in
  this session. Only collector account `williamsba7379` is available; collector
  anchors are rejected as independent proof. No real receipt exists.
- No executable multi-book opening/closing odds or true CLV are claimed. CLV is
  `NA` / unavailable.
