"""Deterministic synthetic research rehearsal for 2026 Weeks 17 and 18.

No real prediction is made and no model is trained. Synthetic frozen outputs,
synthetic market lines/prices, synthetic raw-stat extension rows and synthetic
final scores are clearly marked synthetic_only=true. The real 2026 Week 17-18
schedule topology comes from the isolated 28c007a schedule reference.
"""
import argparse
import csv
import gzip
import hashlib
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from .capture import verify_bundle
from .pins import load_manifest, sha256_file, verify_pin_manifest, choose_side
from .protocol import MODELS, MODES, PATH_MODEL, STATUS_NO_BET, parse_utc, zulu

PACKAGE = Path(__file__).resolve().parent
SPREADS = PACKAGE.parent
DATA = PACKAGE / "data"
INPUTS = PACKAGE / "rehearsal" / "inputs"
ARTIFACTS = PACKAGE / "rehearsal" / "artifacts"
SYNTHETIC_SOURCE_COMMIT = hashlib.sha256(b"ats39-synthetic-rehearsal-source-v1").hexdigest()[:40]
LINES = (2.5, -6.5, 1.5, 8.5, -2.5, 6.5, -1.5, -8.5)
PRICES = ((-110, -110), (-105, -115), (-112, -108), (-108, -112),
          (-115, -105), (-110, -110), (-106, -114), (-114, -106))
PATTERNS = (
    {"market_trenches"},
    {"path"},
    {"movement", "market_trenches", "market_disruption", "market_agreement_only", "path"},
    set(),
    {"movement", "market_trenches", "market_disruption"},
    {"market_agreement_only", "path"},
    {"movement", "market_trenches", "path"},
)
WEEKS = (17, 18)
CAPTURE_CLOCK = {
    17: "2026-12-29T18:00:00.000Z",
    18: "2027-01-05T18:00:00.000Z",
}
MARKET_CLOCK = {
    17: "2026-12-29T17:55:00.000Z",
    18: "2027-01-05T17:55:00.000Z",
}
FINALS_CLOCK = {
    17: "2027-01-05T12:00:00.000Z",
    18: "2027-01-11T12:00:00.000Z",
}
GRADE_CLOCK = "2027-01-11T13:00:00.000Z"
MISSING_WEEK18_PREDICTION_GAME = "2026_18_ATL_CAR"
MISSING_WEEK18_MODEL = "market_disruption"


def _write_json(path, doc):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _schedule_games():
    doc = json.loads((DATA / "schedule_2026_weeks17_18.json").read_text(encoding="utf-8"))
    out = {17: [], 18: []}
    for g in doc["games"]:
        out[g["week"]].append(g)
    for w in WEEKS:
        out[w].sort(key=lambda g: g["game_id"])
        assert len(out[w]) == 16, w
    return out


def _synthetic_stat_row(season, week, team, opponent, salt):
    h = int(hashlib.sha256(f"{season}-{week}-{team}-{opponent}-{salt}".encode()).hexdigest()[:8], 16)
    attempts = 26 + (h % 15)
    sacks_suffered = 1 + (h % 3)
    carries = 22 + ((h >> 4) % 15)
    def_sacks = 1 + ((h >> 8) % 4)
    def_qb_hits = 2 + ((h >> 12) % 6)
    return {
        "season": str(season), "week": str(week), "team": team,
        "season_type": "REG", "game_id": f"{season}_{week:02d}_{team}_{opponent}",
        "opponent_team": opponent,
        "completions": str(attempts - 8), "attempts": str(attempts),
        "passing_yards": str(attempts * 6), "passing_tds": str(h % 3),
        "passing_interceptions": str((h >> 2) % 2),
        "sacks_suffered": str(sacks_suffered), "sack_yards_lost": str(4 + sacks_suffered * 3),
        "passing_epa": str(round(((h >> 6) % 100) / 10.0 - 3.0, 3)),
        "carries": str(carries), "rushing_yards": str(carries * 4),
        "rushing_epa": str(round((((h >> 10) % 100) / 12.0) - 2.0, 3)),
        "rushing_fumbles_lost": str((h >> 3) % 2),
        "receiving_fumbles_lost": "0",
        "def_tackles_for_loss": str(2 + ((h >> 14) % 4)),
        "def_fumbles_forced": str((h >> 5) % 2),
        "def_sacks": str(def_sacks), "def_qb_hits": str(def_qb_hits),
        "def_interceptions": str((h >> 7) % 2),
    }


def _generate_raw_stats_synthetic():
    out_dir = INPUTS / "raw_stats_synthetic"
    out_dir.mkdir(parents=True, exist_ok=True)
    for y in (2022, 2023, 2024, 2025):
        shutil.copyfile(DATA / "raw_stats" / f"stats_team_week_{y}.csv.gz",
                        out_dir / f"stats_team_week_{y}.csv.gz")
    base_path = DATA / "raw_stats" / "stats_team_week_2026.csv.gz"
    with gzip.open(base_path, "rt", encoding="utf-8-sig", newline="") as f:
        base_rows = list(csv.DictReader(f))
    fieldnames = list(base_rows[0].keys())
    extra = []
    # Week 16 synthetic team stats use the verified Week 16 slate teams.
    lock = json.loads((DATA / "week16_reference" / "week16_lock.json").read_text(encoding="utf-8"))
    w16_games = sorted(lock["games"], key=lambda g: g["game_id"])
    for g in w16_games:
        home, away = g["home"], g["away"]
        extra.append(_synthetic_stat_row(2026, 16, home, away, "rehearsal"))
        extra.append(_synthetic_stat_row(2026, 16, away, home, "rehearsal"))
    sched = _schedule_games()[17]
    for g in sched:
        # Deliberate synthetic missing row: ARI week 17 is omitted so Week 18
        # pressure must be marked missing for affected games, never backfilled.
        for team, opp in ((g["home"], g["away"]), (g["away"], g["home"])):
            if team == "ARI":
                continue
            extra.append(_synthetic_stat_row(2026, 17, team, opp, "rehearsal"))
    # Rebuild CSV with base header plus all required extra fields.
    all_fields = list(fieldnames)
    for row in extra:
        for k in row:
            if k not in all_fields:
                all_fields.append(k)
    synthetic_path = out_dir / "stats_team_week_2026.csv.gz"
    with gzip.open(synthetic_path, "wt", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=all_fields, lineterminator="\n")
        w.writeheader()
        for row in base_rows:
            w.writerow(row)
        for row in extra:
            w.writerow(row)
    return out_dir, len(base_rows), len(extra)


def _synthetic_market_and_outputs():
    sched = _schedule_games()
    for week in WEEKS:
        games = sched[week]
        market_games = []
        preds = []
        ppreds = []
        for i, g in enumerate(games):
            line = LINES[i % len(LINES)]
            hp, ap = PRICES[i % len(PRICES)]
            market_games.append({
                "game_id": g["game_id"], "home": g["home"], "away": g["away"],
                "kickoff_utc": g["kickoff_utc"], "market_line": line,
                "home_price": hp, "away_price": ap,
            })
            winners = PATTERNS[i % len(PATTERNS)]
            select_pass_game = (i % 4 == 0)
            q = (line, hp, ap)
            for j, model in enumerate(MODELS):
                winner = model in winners
                for mode in MODES:
                    p = _synth_p(i, j, winner, select_pass_game)
                    side = choose_side(p, mode, q)
                    if (week == 18 and g["game_id"] == MISSING_WEEK18_PREDICTION_GAME
                            and model == MISSING_WEEK18_MODEL):
                        continue
                    preds.append({"game_id": g["game_id"], "model": model, "mode": mode,
                                  "p": p, "side": side, "status": STATUS_NO_BET})
            for mode in MODES:
                p = _synth_p(i, len(MODELS), "path" in winners, select_pass_game)
                ppreds.append({"game_id": g["game_id"], "model": PATH_MODEL, "mode": mode,
                               "p": p, "side": choose_side(p, mode, q), "status": STATUS_NO_BET})
        market = {
            "version": "ats39-rehearsal-market-1.0",
            "synthetic_only": True,
            "warning": "SYNTHETIC rehearsal market snapshot. NOT real market data.",
            "season": 2026, "week": week,
            "captured_at_utc": MARKET_CLOCK[week],
            "games": market_games,
        }
        input_doc = {
            "version": "ats39-frozen-model-outputs-input-1.0",
            "season": 2026, "week": week,
            "source_commit": SYNTHETIC_SOURCE_COMMIT,
            "models": list(MODELS), "path_model": PATH_MODEL,
            "path_research_only": True, "no_2027": True,
            "predictions": preds, "path_predictions": ppreds,
        }
        _write_json(INPUTS / f"week{week}_market_synthetic.json", market)
        _write_json(INPUTS / f"week{week}_frozen_outputs_synthetic.json", input_doc)
    finals = {
        "version": "ats39-final-scores-1.0",
        "season": 2026, "synthetic_only": True, "no_2027": True,
        "warning": "SYNTHETIC final scores for research rehearsal only. NOT real outcomes.",
        "weeks": {},
    }
    for week in WEEKS:
        fgames = []
        for i, g in enumerate(sched[week]):
            line = LINES[i % len(LINES)]
            margin = int(round(line + 7.0))  # home covers; half-point lines avoid pushes
            away_score = 24
            home_score = away_score + margin
            assert home_score >= 0 and away_score >= 0
            assert margin - line != 0
            fgames.append({"game_id": g["game_id"], "home_score": home_score,
                           "away_score": away_score, "status": "final"})
        finals["weeks"][str(week)] = {"captured_at_utc": FINALS_CLOCK[week], "games": fgames}
    _write_json(INPUTS / "finals_week17_18_synthetic.json", finals)


def _synth_p(game_index, model_index, winner, select_pass_game):
    if winner:
        if select_pass_game:
            return 0.52
        return round(0.58 + 0.01 * (model_index % 3), 2)
    if select_pass_game:
        return 0.48
    return round(0.42 - 0.01 * (model_index % 3), 2)


def generate_inputs(clean=True):
    if clean and INPUTS.exists():
        shutil.rmtree(INPUTS)
    INPUTS.mkdir(parents=True, exist_ok=True)
    raw_dir, base_n, extra_n = _generate_raw_stats_synthetic()
    _synthetic_market_and_outputs()
    manifest = {
        "version": "ats39-rehearsal-inputs-1.0",
        "synthetic_only": True,
        "warning": "All market lines, frozen outputs, final scores and Week 16-17 raw-stat extension rows are synthetic rehearsal data, not real observations or predictions.",
        "source_commit_is_git_commit": False,
        "synthetic_source_commit": SYNTHETIC_SOURCE_COMMIT,
        "schedule_reference": {
            "path": "data/schedule_2026_weeks17_18.json",
            "sha256": sha256_file(DATA / "schedule_2026_weeks17_18.json"),
            "note": "Real 2026 Weeks 17-18 teams/kickoffs from 28c007a raw nfldata snapshot; market lines and scores are synthetic.",
        },
        "raw_stats_synthetic_dir": "rehearsal/inputs/raw_stats_synthetic",
        "raw_stats_base_2026_rows": base_n,
        "raw_stats_synthetic_extra_rows": extra_n,
        "deliberate_missing": {
            "week18_prediction": {"game_id": MISSING_WEEK18_PREDICTION_GAME, "model": MISSING_WEEK18_MODEL, "modes": list(MODES)},
            "week18_pressure": "ARI Week 17 synthetic raw-stat row is omitted, so affected Week 18 games must mark pressure missing without backfill.",
        },
        "files": {
            p.name: {"sha256": sha256_file(p), "bytes": p.stat().st_size}
            for p in sorted(INPUTS.glob("*.json"))
        },
    }
    _write_json(INPUTS / "input_manifest.json", manifest)
    return manifest


def _run(command):
    proc = subprocess.run(command, cwd=SPREADS, text=True, capture_output=True)
    return {
        "command": command, "returncode": proc.returncode,
        "stdout": proc.stdout, "stderr": proc.stderr,
    }


def run_rehearsal():
    pin = verify_pin_manifest()
    if not pin["all_ok"]:
        raise RuntimeError("pin verification failed")
    for sub in ("week17_capture", "week18_capture", "grades"):
        target = ARTIFACTS / sub
        if target.exists():
            shutil.rmtree(target)
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    inputs_manifest = generate_inputs(clean=True)
    py = sys.executable
    runs = []
    for week in WEEKS:
        cmd = [
            py, "-m", "ats39.capture", "freeze",
            "--season", "2026", "--week", str(week),
            "--schedule", "ats39/data/schedule_2026_weeks17_18.json",
            "--market", f"ats39/rehearsal/inputs/week{week}_market_synthetic.json",
            "--frozen-output", f"ats39/rehearsal/inputs/week{week}_frozen_outputs_synthetic.json",
            "--raw-stats-dir", "ats39/rehearsal/inputs/raw_stats_synthetic",
            "--source-commit", SYNTHETIC_SOURCE_COMMIT,
            "--captured-at", CAPTURE_CLOCK[week],
            "--now", CAPTURE_CLOCK[week],
            "--synthetic",
            "--out-dir", f"ats39/rehearsal/artifacts/week{week}_capture",
        ]
        runs.append(_run(cmd))
    grade_doc = None
    if all(r["returncode"] == 0 for r in runs):
        cmd = [
            py, "-m", "ats39.grade",
            "--bundles",
            "ats39/rehearsal/artifacts/week17_capture/frozen_output.json",
            "ats39/rehearsal/artifacts/week18_capture/frozen_output.json",
            "--finals", "ats39/rehearsal/inputs/finals_week17_18_synthetic.json",
            "--graded-at", GRADE_CLOCK, "--now", GRADE_CLOCK, "--synthetic",
            "--out-dir", "ats39/rehearsal/artifacts/grades",
        ]
        grade_run = _run(cmd)
        runs.append(grade_run)
    else:
        grade_run = None
    bundles_ok = []
    for week in WEEKS:
        b = ARTIFACTS / f"week{week}_capture"
        if b.exists():
            bundles_ok.append(verify_bundle(b))
    report_path = ARTIFACTS / "grades" / "report.json"
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else None
    b17 = json.loads((ARTIFACTS / "week17_capture" / "frozen_output.json").read_text()) \
        if (ARTIFACTS / "week17_capture" / "frozen_output.json").exists() else None
    b18 = json.loads((ARTIFACTS / "week18_capture" / "frozen_output.json").read_text()) \
        if (ARTIFACTS / "week18_capture" / "frozen_output.json").exists() else None
    checks = {
        "pin_manifest_ok": pin["all_ok"],
        "capture_week17_ok": bool(runs and runs[0]["returncode"] == 0),
        "capture_week18_ok": bool(len(runs) > 1 and runs[1]["returncode"] == 0),
        "bundle_hashes_week17_ok": bool(bundles_ok and bundles_ok[0]["all_ok"]),
        "bundle_hashes_week18_ok": bool(len(bundles_ok) > 1 and bundles_ok[1]["all_ok"]),
        "grade_ok": bool(grade_run and grade_run["returncode"] == 0),
        "week17_all_pressure_ok": b17 is not None and all(
            g["pressure"]["status"] == "ok" for g in b17["games"]),
        "week18_missing_pressure_recorded": b18 is not None and b18["missing"]["counts"]["games_missing_pressure"] > 0,
        "week18_missing_prediction_recorded": b18 is not None and b18["missing"]["counts"]["missing_prediction_rows"] == 2,
        "all_synthetic_flags_true": all(
            x is not None and x["synthetic_only"] is True for x in (b17, b18)),
        "all_no_bet": all(
            x is not None and x["status"] == STATUS_NO_BET for x in (b17, b18)),
        "all_no_2027": all(
            x is not None and x["no_2027"] is True for x in (b17, b18)),
        "all_path_separate": all(
            x is not None and x["path_separate"] is True for x in (b17, b18)),
        "report_has_primary_observations": report is not None
            and report["combined"]["matched"]["primary_observations"]["no_confirmatory_claim"] is True,
        "path_not_in_locked_predictions": all(
            x is not None and all(r["model"] != PATH_MODEL for r in x["predictions"])
            for x in (b17, b18)),
    }
    summary = {
        "version": "ats39-rehearsal-summary-1.0",
        "status": "PASS" if all(checks.values()) else "FAIL",
        "research_only": True,
        "synthetic_only": True,
        "no_bet": "NO BET",
        "no_2027": True,
        "path_separate": True,
        "no_model_training_performed": True,
        "chain_of_custody": {
            "base_audit_commit": "dba4db99c1c19fc6b2156dbd0914697096928c11",
            "week16_component_commit": "28c007ac5ae9c0fb5e901fb0074e9e961581b441",
            "schedule_reference": inputs_manifest["schedule_reference"],
            "synthetic_source_commit": SYNTHETIC_SOURCE_COMMIT,
            "synthetic_source_commit_is_git_commit": False,
            "rehearsal_clock": {"capture_week17": CAPTURE_CLOCK[17], "capture_week18": CAPTURE_CLOCK[18], "graded_at": GRADE_CLOCK},
        },
        "inputs_manifest": inputs_manifest,
        "runs": runs,
        "bundle_verifications": bundles_ok,
        "checks": checks,
        "check_count": len(checks),
        "checks_passed": sum(1 for v in checks.values() if v),
        "week17_capture": {
            "sha256": sha256_file(ARTIFACTS / "week17_capture" / "frozen_output.json") if b17 else None,
            "missing_counts": b17["missing"]["counts"] if b17 else None,
            "pressure_status": {g["game_id"]: g["pressure"]["status"] for g in b17["games"]} if b17 else None,
        },
        "week18_capture": {
            "sha256": sha256_file(ARTIFACTS / "week18_capture" / "frozen_output.json") if b18 else None,
            "missing_counts": b18["missing"]["counts"] if b18 else None,
            "pressure_status": {g["game_id"]: g["pressure"]["status"] for g in b18["games"]} if b18 else None,
            "missing_games_pressure": b18["missing"]["games_missing_pressure"] if b18 else None,
            "missing_predictions": {
                "game_id": MISSING_WEEK18_PREDICTION_GAME, "model": MISSING_WEEK18_MODEL, "modes": list(MODES),
            } if b18 else None,
        },
        "report": report,
    }
    _write_json(ARTIFACTS / "rehearsal_summary.json", summary)
    return summary


def main(argv=None):
    p = argparse.ArgumentParser(description="ATS 3.9 synthetic research rehearsal for Weeks 17-18 (NO BET)")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    summary = run_rehearsal()
    if a.json:
        print(json.dumps(summary, indent=2, sort_keys=True))
    else:
        print(json.dumps({
            "status": summary["status"],
            "checks": f'{summary["checks_passed"]}/{summary["check_count"]}',
            "synthetic_only": summary["synthetic_only"],
            "week17_missing": summary["week17_capture"]["missing_counts"],
            "week18_missing": summary["week18_capture"]["missing_counts"],
            "no_bet": summary["no_bet"],
        }, indent=2, sort_keys=True))
    return 0 if summary["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
