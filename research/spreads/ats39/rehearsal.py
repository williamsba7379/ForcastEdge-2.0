"""Deterministic synthetic research rehearsal for 2026 Weeks 17 and 18.

Rehearses the complete chain: synthetic raw team/player stats and documented
synthetic market snapshots -> original six-block feature builder -> locked
frozen model implementations in an isolated subprocess (no new outcomes, no
algorithm/threshold changes) -> ATS 3.9 capture -> grading. Synthetic rows are
clearly marked synthetic_only=true. The real 2026 Weeks 17-18 schedule and
teams come from the isolated schedule reference. Missing synthetic ARI Week 17
stats cause explicit missing pressure/feature blocks/predictions without
backfill. Research only. NO BET.
"""
import argparse
import csv
import gzip
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

from .capture import verify_bundle
from .pins import sha256_file, verify_pin_manifest
from .protocol import (
    FEATURE_VERSION,
    MARKET_VERSION,
    MODELS,
    MODES,
    PATH_MODEL,
    STATUS_NO_BET,
    cutoff_utc,
    parse_utc,
    zulu,
)

PACKAGE = Path(__file__).resolve().parent
SPREADS = PACKAGE.parent
DATA = PACKAGE / "data"
INPUTS = PACKAGE / "rehearsal" / "inputs"
ARTIFACTS = PACKAGE / "rehearsal" / "artifacts"
SYNTHETIC_SOURCE_COMMIT = hashlib.sha256(b"ats39-synthetic-rehearsal-source-v1").hexdigest()[:40]
LINES = (2.5, -6.5, 1.5, 8.5, -2.5, 6.5, -1.5, -8.5)
PRICES = ((-110, -110), (-105, -115), (-112, -108), (-108, -112),
          (-115, -105), (-110, -110), (-106, -114), (-114, -106))
WEEKS = (17, 18)
CAPTURE_CLOCK = {
    17: "2026-12-29T18:00:00.000Z",
    18: "2027-01-05T18:00:00.000Z",
}
MARKET_CLOCK = {
    17: {
        "monday": "2026-12-28T15:45:00.000Z",
        "early": "2026-12-29T14:45:00.000Z",
        "late": "2026-12-29T17:55:00.000Z",
    },
    18: {
        "monday": "2027-01-04T15:45:00.000Z",
        "early": "2027-01-05T14:45:00.000Z",
        "late": "2027-01-05T17:55:00.000Z",
    },
}
FINALS_CLOCK = {
    17: "2027-01-05T12:00:00.000Z",
    18: "2027-01-11T12:00:00.000Z",
}
GRADE_CLOCK = "2027-01-11T13:00:00.000Z"
SYNTHETIC_QB_PREFIX = "00-SYN-"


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


def _all_teams():
    sched = _schedule_games()
    teams = set()
    for w in WEEKS:
        for g in sched[w]:
            teams.add(g["home"])
            teams.add(g["away"])
    return sorted(teams)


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


def _synthetic_qb_row(season, week, team, salt):
    h = int(hashlib.sha256(f"qb-{season}-{week}-{team}-{salt}".encode()).hexdigest()[:8], 16)
    attempts = 27 + (h % 13)
    sacks = 1 + (h % 3)
    carries = 2 + ((h >> 4) % 5)
    return {
        "season": str(season), "week": str(week), "team": team,
        "season_type": "REG",
        "game_id": f"{season}_{week:02d}_SYN_{team}",
        "player_id": SYNTHETIC_QB_PREFIX + team,
        "position": "QB", "position_group": "QB",
        "completions": str(attempts - 7), "attempts": str(attempts),
        "passing_yards": str(attempts * 6), "passing_tds": str(h % 3),
        "passing_interceptions": str((h >> 2) % 2),
        "sacks_suffered": str(sacks), "sack_yards_lost": str(sacks * 4),
        "passing_epa": str(round(((h >> 6) % 100) / 10.0 - 2.0, 3)),
        "carries": str(carries), "rushing_yards": str(carries * 4),
        "rushing_epa": str(round((((h >> 10) % 100) / 10.0) - 1.0, 3)),
    }


def _append_rows_to_gz(source_path, dest_path, extra_rows):
    with gzip.open(source_path, "rt", encoding="utf-8-sig", newline="") as f:
        base_rows = list(csv.DictReader(f))
    fields = list(base_rows[0].keys()) if base_rows else []
    for row in extra_rows:
        for k in row:
            if k not in fields:
                fields.append(k)
    with gzip.open(dest_path, "wt", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        for row in base_rows:
            w.writerow(row)
        for row in extra_rows:
            w.writerow(row)
    return len(base_rows), len(extra_rows)


def _generate_raw_stats_synthetic():
    out_dir = INPUTS / "raw_stats_synthetic"
    out_dir.mkdir(parents=True, exist_ok=True)
    for y in (2022, 2023, 2024, 2025):
        for kind in ("team", "player"):
            shutil.copyfile(DATA / "raw_stats" / f"stats_{kind}_week_{y}.csv.gz",
                            out_dir / f"stats_{kind}_week_{y}.csv.gz")
    lock = json.loads((DATA / "week16_reference" / "week16_lock.json").read_text(encoding="utf-8"))
    w16_games = sorted(lock["games"], key=lambda g: g["game_id"])
    team_extra = []
    for g in w16_games:
        home, away = g["home"], g["away"]
        team_extra.append(_synthetic_stat_row(2026, 16, home, away, "rehearsal"))
        team_extra.append(_synthetic_stat_row(2026, 16, away, home, "rehearsal"))
    sched17 = _schedule_games()[17]
    for g in sched17:
        # Deliberate synthetic missing row: ARI Week 17 is omitted so Week 18
        # pressure and feature blocks must be marked missing, never backfilled.
        for team, opp in ((g["home"], g["away"]), (g["away"], g["home"])):
            if team == "ARI":
                continue
            team_extra.append(_synthetic_stat_row(2026, 17, team, opp, "rehearsal"))
    base_team_n, extra_team_n = _append_rows_to_gz(
        DATA / "raw_stats" / "stats_team_week_2026.csv.gz",
        out_dir / "stats_team_week_2026.csv.gz", team_extra)
    all_teams = _all_teams()
    qb_extra = []
    for w in range(1, 17):
        for team in all_teams:
            qb_extra.append(_synthetic_qb_row(2026, w, team, "rehearsal"))
    for g in sched17:
        for team in (g["home"], g["away"]):
            if team == "ARI":
                continue
            qb_extra.append(_synthetic_qb_row(2026, 17, team, "rehearsal"))
    base_qb_n, extra_qb_n = _append_rows_to_gz(
        DATA / "raw_stats" / "stats_player_week_2026.csv.gz",
        out_dir / "stats_player_week_2026.csv.gz", qb_extra)
    return out_dir, {
        "team_base_2026_rows": base_team_n, "team_synthetic_extra_rows": extra_team_n,
        "player_base_2026_rows": base_qb_n, "player_synthetic_extra_rows": extra_qb_n,
        "deliberate_missing": "ARI Week 17 team and QB rows omitted",
    }


def _schedule_history_synthetic():
    fixture = json.loads(
        (DATA / "week16_reference" / "week16_feature_inputs.json").read_text(encoding="utf-8"))
    games = [dict(g) for g in fixture["schedule_history"]["games"]]
    late16 = {g["game_id"]: g for g in fixture["markets"]["late"]["games"]}
    for g in fixture["schedule"]:
        games.append({
            "game_id": g["game_id"], "season": 2026, "week": 16,
            "gameday": late16[g["game_id"]]["gameday"],
            "home": g["home"], "away": g["away"],
        })
    sched = _schedule_games()
    for g in sched[17]:
        games.append({
            "game_id": g["game_id"], "season": 2026, "week": 17,
            "gameday": g["gameday"], "home": g["home"], "away": g["away"],
        })
    games.sort(key=lambda x: (int(x["week"]), x["game_id"]))
    doc = {
        "version": "ats391-schedule-history-1.0",
        "season": 2026,
        "source": "real Week 16/17/18 schedule reference dates",
        "note": "Dates are real schedule reference dates; market quotes and stats are synthetic.",
        "games": games,
    }
    _write_json(INPUTS / "schedule_history_synthetic.json", doc)
    return games


def _market_docs_for_week(week, games):
    docs = {}
    cutoff = cutoff_utc(2026, week)
    for role in ("monday", "early", "late"):
        ts = MARKET_CLOCK[week][role]
        rows = []
        for i, g in enumerate(games):
            base = LINES[i % len(LINES)]
            if role == "late":
                line = base
                hp, ap = PRICES[i % len(PRICES)]
            elif role == "early":
                line = base + (0.5 if i % 2 == 0 else -0.5)
                hp, ap = PRICES[(i + 1) % len(PRICES)]
            else:
                line = base + ((0.5 if i % 2 == 0 else -0.5) + (1.0 if i % 3 == 0 else -0.5))
                hp, ap = PRICES[(i + 2) % len(PRICES)]
            rows.append({
                "game_id": g["game_id"], "home": g["home"], "away": g["away"],
                "kickoff_utc": g["kickoff_utc"], "gameday": g["gameday"],
                "captured_at_utc": ts,
                "home_qb_id": SYNTHETIC_QB_PREFIX + g["home"],
                "away_qb_id": SYNTHETIC_QB_PREFIX + g["away"],
                "market_line": float(line), "home_price": int(hp), "away_price": int(ap),
                "market_status": "ok",
            })
        docs[role] = {
            "version": MARKET_VERSION,
            "status": STATUS_NO_BET,
            "research_only": True,
            "synthetic_only": True,
            "season": 2026,
            "week": week,
            "role": role,
            "captured_at_utc": ts,
            "cutoff_utc": zulu(cutoff),
            "source": "SYNTHETIC rehearsal market snapshot; NOT real market data",
            "source_commit": None,
            "games": rows,
        }
    return docs


def generate_inputs(clean=True):
    if clean and INPUTS.exists():
        shutil.rmtree(INPUTS)
    INPUTS.mkdir(parents=True, exist_ok=True)
    raw_dir, raw_summary = _generate_raw_stats_synthetic()
    history = _schedule_history_synthetic()
    sched = _schedule_games()
    market_paths = {}
    for week in WEEKS:
        docs = _market_docs_for_week(week, sched[week])
        market_paths[str(week)] = {}
        for role, doc in docs.items():
            p = INPUTS / f"week{week}_market_{role}_synthetic.json"
            _write_json(p, doc)
            market_paths[str(week)][role] = p.name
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
            margin = int(round(line + 7.0))
            away_score = 24
            home_score = away_score + margin
            assert home_score >= 0 and away_score >= 0
            assert margin - line != 0
            fgames.append({"game_id": g["game_id"], "home_score": home_score,
                           "away_score": away_score, "status": "final"})
        finals["weeks"][str(week)] = {"captured_at_utc": FINALS_CLOCK[week], "games": fgames}
    _write_json(INPUTS / "finals_week17_18_synthetic.json", finals)
    manifest = {
        "version": "ats391-rehearsal-inputs-1.1",
        "synthetic_only": True,
        "warning": ("All market lines, raw team/player extension rows and final scores are "
                    "synthetic rehearsal data, not real observations or predictions. Real schedule "
                    "teams/kickoffs and historical 2022-2025/2026 Week 1-15 stats are frozen references."),
        "source_commit_is_git_commit": False,
        "synthetic_source_commit": SYNTHETIC_SOURCE_COMMIT,
        "schedule_reference": {
            "path": "data/schedule_2026_weeks17_18.json",
            "sha256": sha256_file(DATA / "schedule_2026_weeks17_18.json"),
            "note": "Real 2026 Weeks 17-18 teams/kickoffs from frozen schedule reference; market lines and scores are synthetic.",
        },
        "raw_stats_synthetic_dir": "rehearsal/inputs/raw_stats_synthetic",
        "raw_stats_summary": raw_summary,
        "deliberate_missing": {
            "week18_pressure_and_feature_blocks": (
                "ARI Week 17 synthetic team and QB rows are omitted, so affected Week 18 games "
                "must mark pressure, trenches, disruption and agreement missing without backfill."),
        },
        "market_paths": market_paths,
        "schedule_history_games": len(history),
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


def _finalize_input_manifest(manifest):
    manifest = dict(manifest)
    manifest["files"] = {
        p.name: {"sha256": sha256_file(p), "bytes": p.stat().st_size}
        for p in sorted(INPUTS.glob("*.json"))
    }
    manifest["raw_stats_files"] = {
        p.name: {"sha256": sha256_file(p), "bytes": p.stat().st_size}
        for p in sorted((INPUTS / "raw_stats_synthetic").glob("*.csv.gz"))
    }
    _write_json(INPUTS / "input_manifest.json", manifest)
    return manifest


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
        market_base = f"ats39/rehearsal/inputs/week{week}_market"
        runs.append(_run([
            py, "-m", "ats39.features",
            "--season", "2026", "--week", str(week),
            "--schedule", "ats39/data/schedule_2026_weeks17_18.json",
            "--monday", market_base + "_monday_synthetic.json",
            "--early", market_base + "_early_synthetic.json",
            "--late", market_base + "_late_synthetic.json",
            "--schedule-history", "ats39/rehearsal/inputs/schedule_history_synthetic.json",
            "--raw-stats-dir", "ats39/rehearsal/inputs/raw_stats_synthetic",
            "--source-commit", SYNTHETIC_SOURCE_COMMIT,
            "--synthetic",
            "--out", f"ats39/rehearsal/inputs/week{week}_features_synthetic.json",
        ]))
        runs.append(_run([
            py, "-m", "ats39.model_runner", "predict",
            "--features", f"ats39/rehearsal/inputs/week{week}_features_synthetic.json",
            "--source-commit", SYNTHETIC_SOURCE_COMMIT,
            "--out", f"ats39/rehearsal/inputs/week{week}_frozen_outputs_synthetic.json",
        ]))
        runs.append(_run([
            py, "-m", "ats39.capture", "freeze",
            "--season", "2026", "--week", str(week),
            "--schedule", "ats39/data/schedule_2026_weeks17_18.json",
            "--monday", market_base + "_monday_synthetic.json",
            "--early", market_base + "_early_synthetic.json",
            "--market", market_base + "_late_synthetic.json",
            "--frozen-output", f"ats39/rehearsal/inputs/week{week}_frozen_outputs_synthetic.json",
            "--raw-stats-dir", "ats39/rehearsal/inputs/raw_stats_synthetic",
            "--source-commit", SYNTHETIC_SOURCE_COMMIT,
            "--captured-at", CAPTURE_CLOCK[week],
            "--now", CAPTURE_CLOCK[week],
            "--synthetic",
            "--out-dir", f"ats39/rehearsal/artifacts/week{week}_capture",
        ]))
    if all(r["returncode"] == 0 for r in runs):
        runs.append(_run([
            py, "-m", "ats39.grade",
            "--bundles",
            "ats39/rehearsal/artifacts/week17_capture/frozen_output.json",
            "ats39/rehearsal/artifacts/week18_capture/frozen_output.json",
            "--finals", "ats39/rehearsal/inputs/finals_week17_18_synthetic.json",
            "--graded-at", GRADE_CLOCK, "--now", GRADE_CLOCK, "--synthetic",
            "--out-dir", "ats39/rehearsal/artifacts/grades",
        ]))
    inputs_manifest = _finalize_input_manifest(inputs_manifest)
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
    f17 = json.loads((INPUTS / "week17_features_synthetic.json").read_text()) \
        if (INPUTS / "week17_features_synthetic.json").exists() else None
    f18 = json.loads((INPUTS / "week18_features_synthetic.json").read_text()) \
        if (INPUTS / "week18_features_synthetic.json").exists() else None
    i17 = json.loads((INPUTS / "week17_frozen_outputs_synthetic.json").read_text()) \
        if (INPUTS / "week17_frozen_outputs_synthetic.json").exists() else None
    i18 = json.loads((INPUTS / "week18_frozen_outputs_synthetic.json").read_text()) \
        if (INPUTS / "week18_frozen_outputs_synthetic.json").exists() else None

    def rc(index):
        return len(runs) > index and runs[index]["returncode"] == 0

    def policy_ok(doc):
        if not doc:
            return False
        p = doc.get("training_policy", {})
        return (
            doc.get("version") == "ats391-frozen-model-outputs-input-1.1"
            and p.get("frozen_historical_rows_through") == "2026 Week 14"
            and p.get("new_outcomes_used") is False
            and p.get("new_training_rows_added") is False
            and p.get("coefficients_or_algorithms_changed") is False
            and p.get("thresholds_changed") is False
            and p.get("retrained_from_scratch") is False
        )

    missing_preds = [] if not b18 else [
        r for r in b18["predictions"] + b18["path_predictions"] if r["p"] is None]
    checks = {
        "pin_manifest_ok": pin["all_ok"],
        "features_week17_ok": rc(0) and f17 is not None and f17.get("version") == FEATURE_VERSION,
        "features_week18_ok": rc(3) and f18 is not None and f18.get("version") == FEATURE_VERSION,
        "model_runner_week17_ok": rc(1) and i17 is not None,
        "model_runner_week18_ok": rc(4) and i18 is not None,
        "capture_week17_ok": rc(2),
        "capture_week18_ok": rc(5),
        "bundle_hashes_week17_ok": bool(bundles_ok and bundles_ok[0]["all_ok"]),
        "bundle_hashes_week18_ok": bool(len(bundles_ok) > 1 and bundles_ok[1]["all_ok"]),
        "grade_ok": bool(len(runs) > 6 and runs[6]["returncode"] == 0),
        "model_runner_training_policy_no_retrain": policy_ok(i17) and policy_ok(i18),
        "week17_all_feature_blocks_present": bool(
            f17 and all(not r.get("missing_blocks") for r in f17.get("rows", []))),
        "week18_missing_pressure_blocks_recorded": bool(
            f18 and all(
                any(b in r["missing_blocks"] for b in ("trenches", "disruption", "agreement"))
                for r in f18["rows"]
                if any(b in r["missing_blocks"] for b in ("trenches", "disruption", "agreement")))
            and sum(1 for r in f18.get("rows", []) if r.get("missing_blocks")) >= 2),
        "week17_all_pressure_ok": b17 is not None and all(
            g["pressure"]["status"] == "ok" for g in b17["games"]),
        "week18_missing_pressure_recorded": b18 is not None
            and b18["missing"]["counts"]["games_missing_pressure"] == 2,
        "week18_missing_prediction_recorded": b18 is not None
            and b18["missing"]["counts"]["missing_prediction_rows"] == 12,
        "week18_missing_predictions_have_reasons": bool(
            missing_preds and all(
                r["p"] is None and r["side"] == "MISSING"
                and isinstance(r.get("missing_reason"), str)
                and r["missing_reason"].startswith("feature_blocks_missing:")
                for r in missing_preds)),
        "all_synthetic_flags_true": all(
            x is not None and x["synthetic_only"] is True for x in (b17, b18, f17, f18)),
        "all_no_bet": all(
            x is not None and x["status"] == STATUS_NO_BET for x in (b17, b18, f17, f18)),
        "all_no_2027": all(
            x is not None and x["no_2027"] is True for x in (b17, b18, f17, f18)),
        "all_path_separate": all(
            x is not None and x["path_separate"] is True for x in (b17, b18)),
        "report_has_primary_observations": report is not None
            and report["combined"]["matched"]["primary_observations"]["no_confirmatory_claim"] is True,
        "path_not_in_locked_predictions": all(
            x is not None and all(r["model"] != PATH_MODEL for r in x["predictions"])
            for x in (b17, b18)),
    }
    summary = {
        "version": "ats391-rehearsal-summary-1.1",
        "status": "PASS" if all(checks.values()) else "FAIL",
        "research_only": True,
        "synthetic_only": True,
        "no_bet": "NO BET",
        "no_2027": True,
        "path_separate": True,
        "no_new_model_training_performed": True,
        "no_retraining_or_threshold_change": True,
        "locked_implementation_executed_unchanged": True,
        "chain_of_custody": {
            "base_audit_commit": "dba4db99c1c19fc6b2156dbd0914697096928c11",
            "week16_component_commit": "28c007ac5ae9c0fb5e901fb0074e9e961581b441",
            "locked_model_development_commit": "56172bc365918d6ad22f077d93dd3721d8e86c8e",
            "schedule_reference": inputs_manifest["schedule_reference"],
            "synthetic_source_commit": SYNTHETIC_SOURCE_COMMIT,
            "synthetic_source_commit_is_git_commit": False,
            "rehearsal_clock": {
                "capture_week17": CAPTURE_CLOCK[17], "capture_week18": CAPTURE_CLOCK[18],
                "graded_at": GRADE_CLOCK,
            },
        },
        "inputs_manifest": inputs_manifest,
        "runs": runs,
        "bundle_verifications": bundles_ok,
        "checks": checks,
        "check_count": len(checks),
        "checks_passed": sum(1 for v in checks.values() if v),
        "features_summary": {
            "week17": {
                "sha256": sha256_file(INPUTS / "week17_features_synthetic.json") if f17 else None,
                "rows": len(f17["rows"]) if f17 else None,
                "missing_blocks": sum(len(r["missing_blocks"]) for r in f17["rows"]) if f17 else None,
            },
            "week18": {
                "sha256": sha256_file(INPUTS / "week18_features_synthetic.json") if f18 else None,
                "rows": len(f18["rows"]) if f18 else None,
                "missing_blocks": sum(len(r["missing_blocks"]) for r in f18["rows"]) if f18 else None,
                "missing_games": {
                    r["game"]: r["missing_blocks"] for r in f18["rows"] if r["missing_blocks"]
                } if f18 else None,
            },
        },
        "model_runner_summary": {
            "week17": {
                "sha256": sha256_file(INPUTS / "week17_frozen_outputs_synthetic.json") if i17 else None,
                "missing_core_rows": sum(1 for r in i17["predictions"] if r["p"] is None) if i17 else None,
                "missing_path_rows": sum(1 for r in i17["path_predictions"] if r["p"] is None) if i17 else None,
                "training_policy": i17.get("training_policy") if i17 else None,
            },
            "week18": {
                "sha256": sha256_file(INPUTS / "week18_frozen_outputs_synthetic.json") if i18 else None,
                "missing_core_rows": sum(1 for r in i18["predictions"] if r["p"] is None) if i18 else None,
                "missing_path_rows": sum(1 for r in i18["path_predictions"] if r["p"] is None) if i18 else None,
                "training_policy": i18.get("training_policy") if i18 else None,
            },
        },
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
            "missing_predictions": [
                {"game_id": r["game_id"], "model": r["model"], "mode": r["mode"],
                 "p": r["p"], "side": r["side"], "missing_reason": r["missing_reason"]}
                for r in missing_preds
            ] if b18 else None,
        },
        "report": report,
    }
    _write_json(ARTIFACTS / "rehearsal_summary.json", summary)
    return summary


def main(argv=None):
    p = argparse.ArgumentParser(description="ATS 3.9.1 synthetic research rehearsal for Weeks 17-18 (NO BET)")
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
