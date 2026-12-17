#!/usr/bin/env python3
"""Research-only prospective delivery rehearsal using authentic available inputs.

Research only. NO BET. No production, frozen-pick, KILLA B, or official-pick
state is read or written.

The rehearsal selects a future, unplayed regular-season week, builds Wednesday
11:00 America/New_York snapshots from authentic cached nflverse inputs and the
free Open-Meteo Previous Runs archived forecast, validates every timestamp, and
runs the complete live prediction interface. Outcomes are never read: target
games must have empty scores in the raw schedule cache.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

SCRIPT_PATH = Path(__file__).resolve()
REPO_ROOT = SCRIPT_PATH.parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "research" / "independent-audit"))
sys.path.insert(0, str(REPO_ROOT / "research" / "selective-cohort-2.1"))
sys.path.insert(0, str(REPO_ROOT / "research" / "bfo-engine-1.0"))

import analyze_selective_cohort as r21  # noqa: E402
import audit_spec  # noqa: E402
import live_predict  # noqa: E402
import model_b_research2_prepare as prep  # noqa: E402
from audit_core import parse_utc  # noqa: E402
from audit_evidence import find_forbidden_keys  # noqa: E402

FACTOR_COLUMNS = [name for name, *_ in live_predict.r23.FACTOR_CATALOG]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def chunk_json_games(games: Sequence[Dict[str, Any]], max_bytes: int = 16000) -> List[List[Dict[str, Any]]]:
    chunks: List[List[Dict[str, Any]]] = []
    current: List[Dict[str, Any]] = []
    for game in games:
        candidate = current + [game]
        size = len(json.dumps({"games": candidate}, separators=(",", ":"), sort_keys=True).encode("utf-8"))
        if current and size > max_bytes:
            chunks.append(current)
            current = [game]
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def write_csv(path: Path, header: Sequence[str], rows: Sequence[Sequence[Any]]) -> Dict[str, Any]:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(list(header))
    for row in rows:
        writer.writerow(["" if v is None else v for v in row])
    data = buf.getvalue().encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return {"path": path.name, "bytes": len(data), "rows": len(rows), "sha256": sha256_bytes(data)}


def short_num(value: Any) -> str:
    if value is None or value == "":
        return ""
    x = float(value)
    if abs(x) < 1e-12:
        x = 0.0
    return format(x, ".4f").rstrip("0").rstrip(".")


def compact_record(rec: Dict[str, Any]) -> Dict[str, Any]:
    """Projection of the live interface record with all required delivery fields."""
    return {
        "interface": rec.get("interface"),
        "status": rec.get("status"),
        "wager": rec.get("wager"),
        "research_only": rec.get("research_only"),
        "cutoff_mode": rec.get("cutoff_mode"),
        "game_id": rec.get("game_id"),
        "season": rec.get("season"),
        "week": rec.get("week"),
        "kickoff_utc": rec.get("kickoff_utc"),
        "freeze_utc": rec.get("freeze_utc"),
        "home": rec.get("home"),
        "away": rec.get("away"),
        "roof": rec.get("roof"),
        "signed_margins": rec.get("signed_margins"),
        "picks": rec.get("picks"),
        "factor_contributions": rec.get("factor_contributions"),
        "factor_evidence_states": rec.get("factor_evidence_states"),
        "evidence_timestamps": rec.get("evidence_timestamps"),
        "missing_flags": rec.get("missing_flags"),
        "research_selector": rec.get("research_selector"),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, default=REPO_ROOT.parent / "modelb_work" / "cache_r2")
    parser.add_argument("--season", type=int, default=2026)
    parser.add_argument("--week", type=int, default=15)
    parser.add_argument("--weather-cache", type=Path, default=None, help="Existing Wednesday weather cache; fetch when absent")
    parser.add_argument("--out-dir", type=Path, default=SCRIPT_PATH.parent / "rehearsal")
    args = parser.parse_args(argv)

    cache_dir = args.cache_dir.resolve()
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    audit_spec.load_calibration(REPO_ROOT / "research" / "independent-audit" / "provenance" / "calibration.json")

    games = r21.load_research_games(cache_dir)
    completed = [
        g for g in games
        if g.get("home_score") not in (None, "") and g.get("away_score") not in (None, "")
    ]
    targets = [
        g for g in games
        if int(g["season"]) == args.season and int(g["week"]) == args.week
        and g.get("home_score") in (None, "") and g.get("away_score") in (None, "")
    ]
    targets.sort(key=lambda g: (g["date"], str(g["game_id"])))
    if not targets:
        raise RuntimeError(f"no unplayed regular-season games found for {args.season} week {args.week}")
    for game in targets:
        kick = parse_utc(str(game["date"]))
        freeze = parse_utc(str(game["wednesday_freeze_utc"]))
        if freeze >= kick:
            raise RuntimeError(f"{game['game_id']}: Wednesday freeze is not before kickoff")
        if game.get("home_score") not in (None, "") or game.get("away_score") not in (None, ""):
            raise RuntimeError(f"{game['game_id']}: outcome present; rehearsal requires unplayed games")

    weather_fetched = False
    weather_path = args.weather_cache.resolve() if args.weather_cache else None
    weather_doc: Optional[Dict[str, Any]] = None
    if weather_path and weather_path.exists():
        weather_doc = json.loads(weather_path.read_text(encoding="utf-8"))
        if not all(str(g["game_id"]) in (weather_doc.get("games") or {}) for g in targets):
            weather_doc = None
    if weather_doc is None:
        weather_doc = r21.fetch_wednesday_weather(targets)
        weather_fetched = True
    weather_out = out_dir / f"weather_{args.season}_week{args.week:02d}.json"
    weather_text = json.dumps(weather_doc, indent=1, sort_keys=True) + "\n"
    weather_out.write_text(weather_text, encoding="utf-8")
    weather_sha = sha256_bytes(weather_text.encode("utf-8"))

    team_stats = prep.load_team_stats(cache_dir, r21.SEASONS)
    player_stats = prep.load_player_stats(cache_dir, r21.SEASONS)
    snap_counts = prep.load_snap_counts(cache_dir, r21.SEASONS)
    injuries = prep.load_injuries(cache_dir, r21.SEASONS)

    snapshots: List[Dict[str, Any]] = []
    records: List[Dict[str, Any]] = []
    timestamp_errors: List[str] = []
    forbidden_keys = 0
    weather_available = 0
    injury_verified_sides = 0
    all_evidence_before_freeze = 0
    for game in targets:
        snapshot = r21.build_wednesday_features(
            game, completed, weather_doc, team_stats, player_stats, snap_counts, injuries
        )
        forbidden_keys += len(find_forbidden_keys(snapshot))
        try:
            r21.validate_wednesday_evidence(snapshot)
        except Exception as exc:
            timestamp_errors.append(str(exc))
        ev = snapshot.get("evidence_timestamps") or {}
        if ev.get("all_evidence_before_cutoff") is True:
            all_evidence_before_freeze += 1
        if ev.get("weather_available_at_utc"):
            weather_available += 1
        sides = (snapshot.get("inputs") or {}).get("sides") or {}
        injury_verified_sides += sum(
            int(bool((sides.get(team) or {}).get("injury_evidence_timestamp_verified")))
            for team in (snapshot["home"], snapshot["away"])
        )
        snapshots.append(snapshot)
        records.append(live_predict.predict_snapshot(snapshot, cutoff_mode="wednesday_1100_et"))

    causal_violations = sum(
        len((rec.get("causal_audit") or {}).get("violations") or [])
        for rec in records if rec.get("status") == "RESEARCH_ONLY"
    )
    statuses_ok = all(
        rec.get("status") == "RESEARCH_ONLY" and rec.get("wager") == "NO BET" for rec in records
    )
    outcomes_read = False

    # Compact wide CSV with margins, picks, all 13 factor contributions, states, and timestamps.
    header = [
        "game_id", "season", "week", "kickoff_utc", "wednesday_freeze_utc", "home", "away", "roof",
        "model_b_margin", "model_b_pick", "b_fo_margin", "b_fo_pick", "b_so_margin", "b_so_pick",
        "research_selector_pick", "research_selector_uses_b_fo",
        "first_order_total", "second_order_total", "total_adjustment_so", "weather_total_penalty",
        *FACTOR_COLUMNS,
        "factor_states",
        "history_evidence_ts", "weather_available_ts", "weather_valid_ts", "injury_evidence_ts",
        "all_evidence_before_freeze", "missing_flags",
    ]
    state_codes = {"nonzero": "NZ", "verified_zero": "VZ", "missing_fail_closed": "MZ"}
    csv_rows = []
    for rec in records:
        ev = rec["evidence_timestamps"]
        adj = rec["adjustments"]
        states = rec["factor_evidence_states"]
        row = {
            "game_id": rec["game_id"], "season": rec["season"], "week": rec["week"],
            "kickoff_utc": rec["kickoff_utc"], "wednesday_freeze_utc": rec["freeze_utc"],
            "home": rec["home"], "away": rec["away"], "roof": rec.get("roof") or "",
            "model_b_margin": short_num(rec["signed_margins"]["model_b"]),
            "model_b_pick": rec["picks"]["model_b"],
            "b_fo_margin": short_num(rec["signed_margins"]["b_fo"]),
            "b_fo_pick": rec["picks"]["b_fo"],
            "b_so_margin": short_num(rec["signed_margins"]["b_so"]),
            "b_so_pick": rec["picks"]["b_so"],
            "research_selector_pick": rec["research_selector"]["pick"],
            "research_selector_uses_b_fo": str(bool(rec["research_selector"]["uses_b_fo"])).lower(),
            "first_order_total": short_num(adj["first_order_total"]),
            "second_order_total": short_num(adj["second_order_total"]),
            "total_adjustment_so": short_num(adj["total_adjustment_so"]),
            "weather_total_penalty": short_num(adj["weather_total_penalty"]),
            "factor_states": "|".join(state_codes[states[name]["state"]] for name in FACTOR_COLUMNS),
            "history_evidence_ts": ev.get("latest_prior_available_at_utc") or "",
            "weather_available_ts": ev.get("weather_available_at_utc") or "",
            "weather_valid_ts": ev.get("weather_valid_at_utc") or "",
            "injury_evidence_ts": ev.get("max_injury_available_at_utc") or "",
            "all_evidence_before_freeze": str(bool(ev.get("all_evidence_before_cutoff"))).lower(),
            "missing_flags": ";".join(rec.get("missing_flags") or []),
        }
        for name in FACTOR_COLUMNS:
            value = next(f["contribution_points"] for f in rec["factor_contributions"] if f["factor"] == name)
            row[name] = short_num(value)
        csv_rows.append(row)
    csv_manifest = write_csv(
        out_dir / f"week{args.week:02d}_predictions.csv", header,
        [[row.get(h, "") for h in header] for row in csv_rows],
    )

    checks = {
        "target_games_found": len(targets) > 0,
        "all_target_games_unplayed_no_outcomes_read": all(
            g.get("home_score") in (None, "") and g.get("away_score") in (None, "") for g in targets
        ) and not outcomes_read,
        "all_evidence_before_wednesday_freeze": all_evidence_before_freeze == len(targets),
        "timestamp_errors_0": len(timestamp_errors) == 0,
        "forbidden_outcome_or_market_keys_0": forbidden_keys == 0,
        "causal_violations_0": causal_violations == 0,
        "all_records_research_only_no_bet": statuses_ok,
        "all_records_have_13_factors": all(len(rec.get("factor_contributions") or []) == 13 for rec in records),
        "all_records_have_13_factor_states": all(len(rec.get("factor_evidence_states") or {}) == 13 for rec in records),
        "all_records_have_source_timestamps": all(bool(rec.get("evidence_timestamps")) for rec in records),
        "all_records_have_signed_margins": all(
            set((rec.get("signed_margins") or {}).keys()) == {"model_b", "b_fo", "b_so"} for rec in records
        ),
        "calibration_pin_verified": True,
    }
    summary = {
        "analysis": "Research-only prospective delivery rehearsal",
        "research_only": True,
        "warning": "Research only. NO BET. Not for production, official picks, or stake changes.",
        "executed_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "season": args.season,
        "week": args.week,
        "cutoff_rule": "Wednesday 11:00 America/New_York of the game week, converted to UTC",
        "wednesday_freeze_utc": targets[0]["wednesday_freeze_utc"],
        "wednesday_freeze_local": parse_utc(str(targets[0]["wednesday_freeze_utc"])).astimezone(r21.ET).isoformat(),
        "earliest_kickoff_utc": min(g["date"] for g in targets),
        "latest_kickoff_utc": max(g["date"] for g in targets),
        "game_count": len(targets),
        "games": [
            {
                "game_id": rec["game_id"], "kickoff_utc": rec["kickoff_utc"],
                "home": rec["home"], "away": rec["away"], "roof": rec.get("roof"),
                "signed_margins": rec["signed_margins"], "picks": rec["picks"],
                "research_selector_pick": rec["research_selector"]["pick"],
                "research_selector_uses_b_fo": rec["research_selector"]["uses_b_fo"],
                "missing_flags": rec["missing_flags"],
            }
            for rec in records
        ],
        "factor_state_counts": {
            name: {
                state: sum(1 for rec in records if rec["factor_evidence_states"][name]["state"] == state)
                for state in ("nonzero", "verified_zero", "missing_fail_closed")
            }
            for name in FACTOR_COLUMNS
        },
        "audits": {
            "games": len(targets),
            "all_evidence_before_freeze_games": all_evidence_before_freeze,
            "weather_available_games": weather_available,
            "injury_timestamp_verified_sides": injury_verified_sides,
            "total_team_sides": 2 * len(targets),
            "timestamp_errors": len(timestamp_errors),
            "timestamp_error_examples": timestamp_errors[:5],
            "forbidden_outcome_or_market_keys": forbidden_keys,
            "causal_violations": causal_violations,
            "outcomes_read": outcomes_read,
            "all_games_unplayed_in_source_cache": all(
                g.get("home_score") in (None, "") and g.get("away_score") in (None, "") for g in targets
            ),
        },
        "checks": checks,
        "all_checks_passed": all(checks.values()),
        "provenance": {
            "calibration_pin_sha256": audit_spec.CALIBRATION_PIN_SHA256,
            "calibration_verified": True,
            "input_manifest_sha256": sha256_file(cache_dir / "input_manifest.json"),
            "weather_source": weather_doc.get("source"),
            "weather_model": weather_doc.get("model"),
            "weather_fetched_during_rehearsal": weather_fetched,
            "weather_file": weather_out.name,
            "weather_file_sha256": weather_sha,
            "weather_games_available": len(weather_doc.get("games") or {}),
            "source_script": str(Path(__file__).resolve().relative_to(REPO_ROOT)),
            "outcomes_used": False,
        },
        "outputs": {
            "weather_file": {"path": weather_out.name, "bytes": weather_out.stat().st_size, "sha256": weather_sha},
            "predictions_csv": csv_manifest,
        },
    }
    summary_path = out_dir / f"summary_week{args.week:02d}.json"
    summary_text = json.dumps(summary, indent=2, sort_keys=True) + "\n"
    summary_path.write_text(summary_text, encoding="utf-8")
    print(json.dumps({
        "season": args.season,
        "week": args.week,
        "game_count": len(targets),
        "wednesday_freeze_utc": summary["wednesday_freeze_utc"],
        "wednesday_freeze_local": summary["wednesday_freeze_local"],
        "audits": summary["audits"],
        "all_checks_passed": summary["all_checks_passed"],
        "failed_checks": [k for k, v in checks.items() if not v],
        "weather_fetched": weather_fetched,
        "weather_file_sha256": weather_sha,
        "summary_file": summary_path.name,
        "summary_bytes": summary_path.stat().st_size,
        "csv_file": csv_manifest["path"],
        "csv_bytes": csv_manifest["bytes"],
        "games": [
            {
                "game_id": rec["game_id"],
                "signed_margins": rec["signed_margins"],
                "picks": rec["picks"],
                "research_selector_pick": rec["research_selector"]["pick"],
            }
            for rec in records
        ],
    }, indent=2, sort_keys=True))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
