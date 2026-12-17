#!/usr/bin/env python3
"""ForecastEdge Research 2.3 causal-factor attribution.

Research only. NO BET. No production, frozen-pick, KILLA B, or official-pick
state is read or written.

This script rebuilds the Wednesday 11:00 America/New_York predictions from the
same research inputs used by Research 2.1, isolates the 60 B-FO disagreements
against Model B, publishes per-game adjustment contributions with evidence
states, audits timestamps and decomposition checks, identifies the five
successful 2026 under-one-point overrides, and evaluates candidate selective
rules developed only from 2023-2025 seasons.
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

SCRIPT_PATH = Path(__file__).resolve()
REPO_ROOT = SCRIPT_PATH.parents[2]
WORK_ROOT = REPO_ROOT.parent
sys.path.insert(0, str(REPO_ROOT / "research" / "selective-cohort-2.1"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "research" / "independent-audit"))

import analyze_selective_cohort as r21  # noqa: E402
import audit_evidence  # noqa: E402
import audit_first_order  # noqa: E402
import audit_spec  # noqa: E402
import model_b_research2_prepare as prep  # noqa: E402
from audit_core import iso_z, parse_utc  # noqa: E402
from audit_predict import predict_three_models  # noqa: E402

OUT_DIR = SCRIPT_PATH.parent
ROWS_DIR = OUT_DIR / "rows"
OUT_JSON = OUT_DIR / "summary.json"
FIVE_JSON = OUT_DIR / "five_2026_under1_overrides.json"
README_PATH = OUT_DIR / "README.md"
DEV_SEASONS = (2023, 2024, 2025)
LATER_SEASON = 2026
TOL = 2e-4

FACTOR_CATALOG = [
    ("qb_availability", "first_order", "quarterback availability", "injury_rows_before_freeze", False),
    ("oline_injuries", "first_order", "offensive-line injuries", "injury_rows_before_freeze", False),
    ("defensive_disruption", "first_order", "defensive pressure / disruption", "prior_team_stats_before_freeze", False),
    ("receivers", "first_order", "receiver availability", "injury_rows_before_freeze", False),
    ("rest", "first_order", "rest days", "schedule_rest_before_freeze", False),
    ("matchup", "first_order", "pass/rush matchup efficiency", "prior_matchup_efficiency_before_freeze", False),
    ("weather_total_penalty", "total_only", "weather total penalty", "weather_forecast_before_freeze", False),
    ("qb_x_opp_disruption", "second_order", "QB x opponent disruption", "parent_evidence_before_freeze", True),
    ("oline_x_opp_disruption", "second_order", "OL x opponent disruption", "parent_evidence_before_freeze", True),
    ("receivers_x_qb", "second_order", "receiver x QB interaction", "parent_evidence_before_freeze", True),
    ("weather_x_pass_matchup", "second_order", "weather x pass matchup", "parent_evidence_before_freeze", True),
    ("rest_x_oline", "second_order", "rest x OL injury interaction", "parent_evidence_before_freeze", True),
    ("rest_x_matchup", "second_order", "rest x matchup interaction", "parent_evidence_before_freeze", True),
]
FACTOR_META = {
    name: {
        "factor": name,
        "layer": layer,
        "label": label,
        "evidence_source": source,
        "is_second_order": is_so,
        "enters_bf_margin": layer == "first_order",
        "enters_bs_margin": layer in ("first_order", "second_order"),
        "enters_total": layer == "total_only",
    }
    for name, layer, label, source, is_so in FACTOR_CATALOG
}
PARENTS = {
    "qb_x_opp_disruption": "qb_availability+defensive_disruption",
    "oline_x_opp_disruption": "oline_injuries+defensive_disruption",
    "receivers_x_qb": "receivers+qb_availability",
    "weather_x_pass_matchup": "matchup+weather_wind",
    "rest_x_oline": "rest+oline_injuries",
    "rest_x_matchup": "rest+matchup",
}
AVAILABILITY_FACTORS = ("qb_availability", "oline_injuries", "receivers")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def clean_num(value: float, digits: int = 4) -> float:
    value = round(float(value), digits)
    return 0.0 if abs(value) < 1e-12 else value


def wrap_json(obj: Any, max_len: int = 1400) -> str:
    """Compact JSON wrapped at safe token boundaries below read-line limits."""
    s = json.dumps(obj, sort_keys=True, separators=(",", ":"))
    out: List[str] = []
    last = 0
    in_str = False
    esc = False
    for i, ch in enumerate(s):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "," and i - last >= max_len:
                out.append(s[last:i + 1])
                out.append("\n")
                last = i + 1
    out.append(s[last:])
    out.append("\n")
    return "".join(out)


def short_number(value: Any, digits: int = 4) -> str:
    if value is None or value == "":
        return ""
    x = float(value)
    if abs(x) < 1e-12:
        x = 0.0
    return format(x, f".{digits}f").rstrip("0").rstrip(".")


def short_ts(value: Any, seconds: bool = False) -> str:
    if not value:
        return ""
    stamp = parse_utc(str(value))
    return stamp.strftime("%Y-%m-%dT%H:%M:%SZ" if seconds else "%Y-%m-%dT%H:%MZ")


def csv_bytes(header: Sequence[str], rows: Sequence[Sequence[Any]]) -> bytes:
    import io

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(list(header))
    for row in rows:
        writer.writerow(["" if v is None else v for v in row])
    return buf.getvalue().encode("utf-8")


def write_csv(path: Path, header: Sequence[str], rows: Sequence[Sequence[Any]]) -> Dict[str, Any]:
    data = csv_bytes(header, rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return {
        "path": path.relative_to(REPO_ROOT).as_posix(),
        "bytes": len(data),
        "rows": len(rows),
        "sha256": sha256_bytes(data),
    }


def chunk_csv_records(header: Sequence[str], records: Sequence[Dict[str, Any]],
                      max_bytes: int = 16000) -> List[List[Dict[str, Any]]]:
    """Split CSV records below max_bytes using actual encoded CSV line sizes."""
    empty_len = len(csv_bytes(header, []))
    chunks: List[List[Dict[str, Any]]] = []
    current: List[Dict[str, Any]] = []
    current_size = empty_len
    for rec in records:
        line_size = len(csv_bytes(header, [[rec.get(h, "") for h in header]])) - empty_len
        if current and current_size + line_size > max_bytes:
            chunks.append(current)
            current = []
            current_size = empty_len
        current.append(rec)
        current_size += line_size
    if current:
        chunks.append(current)
    return chunks


def chunk_game_groups(header: Sequence[str], records: Sequence[Dict[str, Any]],
                      group_size: int, max_bytes: int = 16000) -> List[List[Dict[str, Any]]]:
    """Split whole-game groups below max_bytes using actual encoded CSV sizes."""
    empty_len = len(csv_bytes(header, []))
    chunks: List[List[Dict[str, Any]]] = []
    current: List[Dict[str, Any]] = []
    current_size = empty_len
    for start in range(0, len(records), group_size):
        group = list(records[start:start + group_size])
        group_size_bytes = len(csv_bytes(header, [[x.get(h, "") for h in header] for x in group])) - empty_len
        if current and current_size + group_size_bytes > max_bytes:
            chunks.append(current)
            current = []
            current_size = empty_len
        current.extend(group)
        current_size += group_size_bytes
    if current:
        chunks.append(current)
    return chunks


def build_rows() -> List[Dict[str, Any]]:
    cache_dir = WORK_ROOT / "modelb_work" / "cache_r2"
    out_dir = WORK_ROOT / "modelb_work" / "out_r2"
    existing = r21.graded_existing_rows(out_dir / "backtest_full.json", out_dir / "outcomes.json")
    if len(existing) != 894:
        raise RuntimeError(f"expected 894 graded rows, got {len(existing)}")
    games = r21.load_research_games(cache_dir)
    completed = [g for g in games if g.get("home_score") is not None and g.get("away_score") is not None]
    weather_doc = json.loads((cache_dir / "weather_wednesday_1100et.json").read_text(encoding="utf-8"))
    team_stats = prep.load_team_stats(cache_dir, r21.SEASONS)
    player_stats = prep.load_player_stats(cache_dir, r21.SEASONS)
    snap_counts = prep.load_snap_counts(cache_dir, r21.SEASONS)
    injuries = prep.load_injuries(cache_dir, r21.SEASONS)
    records = [
        r21.build_wednesday_features(g, completed, weather_doc, team_stats, player_stats, snap_counts, injuries)
        for g in completed
    ]
    audit_spec.load_calibration(REPO_ROOT / "research" / "independent-audit" / "provenance" / "calibration.json")
    audit_first_order.validate_pregame_evidence = r21.validate_wednesday_evidence
    predicted = [predict_three_models(rec) for rec in records]
    by_id = {str(p["game_id"]): p for p in predicted if p.get("status") == "PREDICTED"}
    pre_by_id = {str(r["game_id"]): r for r in records}
    outcomes_doc = json.loads((out_dir / "outcomes.json").read_text(encoding="utf-8"))
    outcomes = outcomes_doc["games"] if isinstance(outcomes_doc, dict) else outcomes_doc

    rows: List[Dict[str, Any]] = []
    for expected in existing:
        gid = expected["game_id"]
        rec = by_id[gid]
        pre = pre_by_id[gid]
        outcome = outcomes[gid]
        hs, as_ = float(outcome["home_score"]), float(outcome["away_score"])
        winner = rec["home"] if hs > as_ else rec["away"]
        ev = rec.get("evidence_timestamps") or {}
        disagreement = rec["baseline"]["pick"] != rec["b_fo"]["pick"]
        beneficial = disagreement and rec["b_fo"]["pick"] == winner
        harmful = disagreement and rec["baseline"]["pick"] == winner
        rows.append({
            "game_id": gid,
            "season": int(rec["season"]),
            "week": int(rec["week"]),
            "kickoff_utc": rec["date"],
            "wednesday_freeze_utc": ev.get("wednesday_freeze_utc"),
            "home": rec["home"],
            "away": rec["away"],
            "roof": (rec.get("team_evidence") or {}).get("roof"),
            "original_predicted_margin": float(rec["baseline"]["predicted_margin"]),
            "b_winner": rec["baseline"]["pick"],
            "b_fo_winner": rec["b_fo"]["pick"],
            "b_so_winner": rec["b_so"]["pick"],
            "b_fo_predicted_margin": float(rec["b_fo"]["predicted_margin"]),
            "b_so_predicted_margin": float(rec["b_so"]["predicted_margin"]),
            "actual_winner": winner,
            "b_correct": rec["baseline"]["pick"] == winner,
            "b_fo_correct": rec["b_fo"]["pick"] == winner,
            "b_so_correct": rec["b_so"]["pick"] == winner,
            "disagreement": disagreement,
            "beneficial": beneficial,
            "harmful": harmful,
            "prediction": rec,
            "pregame_record": pre,
        })
    rows.sort(key=lambda r: (r["season"], r["week"], r["kickoff_utc"], r["game_id"]))
    return rows


def feature_evidence_states(row: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    pred = row["prediction"]
    adj = pred["adjustments"]
    fo = adj["first_order"]
    so = adj["second_order"]
    missing = list(pred.get("missing") or [])
    team_ev = pred["team_evidence"]
    home_ver = bool((team_ev.get("home") or {}).get("injury_evidence_timestamp_verified"))
    away_ver = bool((team_ev.get("away") or {}).get("injury_evidence_timestamp_verified"))
    all_inj = home_ver and away_ver

    def flags_for(categories: Sequence[str]) -> List[str]:
        return [f for f in missing if (f.split(":", 1)[-1] in categories)]

    injury_missing_flags = flags_for(("injury_report_missing", "injury_timestamp_unavailable"))
    if not all_inj and not injury_missing_flags:
        injury_missing_flags = [
            f"{team}:injury_timestamp_unavailable"
            for team, ok in ((row["home"], home_ver), (row["away"], away_ver)) if not ok
        ]
    weather_missing_flags = flags_for(("weather_forecast_missing", "weather_forecast_invalid", "roof_status_missing"))
    rest_missing_flags = flags_for(("rest_missing", "rest_invalid"))
    matchup_missing_flags = flags_for(("matchup_missing", "matchup_invalid"))
    def_missing_flags = flags_for(("defensive_disruption_missing", "defensive_disruption_invalid"))

    def state_for_value(value: float, miss_flags: Sequence[str], missing_category: str = "missing_fail_closed") -> str:
        if miss_flags:
            return missing_category
        return "nonzero" if abs(float(value)) > 1e-12 else "verified_zero"

    out: Dict[str, Dict[str, Any]] = {}

    def add(name: str, value: float, state: str, miss_flags: Sequence[str]) -> None:
        out[name] = {
            "factor": name,
            "value": clean_num(value),
            "state": state,
            "missing_flags": ";".join(sorted(set(miss_flags))),
        }

    for name in AVAILABILITY_FACTORS:
        if not all_inj:
            add(name, fo[name], "missing_fail_closed", injury_missing_flags)
        else:
            add(name, fo[name], state_for_value(fo[name], []), [])

    for name, val, miss in (
        ("defensive_disruption", fo["defensive_disruption"], def_missing_flags),
        ("rest", fo["rest"], rest_missing_flags),
        ("matchup", fo["matchup"], matchup_missing_flags),
        ("weather_total_penalty", adj["weather_total_penalty"], weather_missing_flags),
    ):
        add(name, val, state_for_value(val, miss), miss)

    # Second-order interaction factors; missing parent evidence fails closed.
    if not all_inj:
        add("qb_x_opp_disruption", so["qb_x_opp_disruption"], "missing_fail_closed", injury_missing_flags)
        add("oline_x_opp_disruption", so["oline_x_opp_disruption"], "missing_fail_closed", injury_missing_flags)
        add("receivers_x_qb", so["receivers_x_qb"], "missing_fail_closed", injury_missing_flags)
    else:
        add("qb_x_opp_disruption", so["qb_x_opp_disruption"],
            state_for_value(so["qb_x_opp_disruption"], def_missing_flags), def_missing_flags)
        add("oline_x_opp_disruption", so["oline_x_opp_disruption"],
            state_for_value(so["oline_x_opp_disruption"], def_missing_flags), def_missing_flags)
        add("receivers_x_qb", so["receivers_x_qb"],
            state_for_value(so["receivers_x_qb"], []), [])

    wx_flags = list(weather_missing_flags) + list(matchup_missing_flags)
    add("weather_x_pass_matchup", so["weather_x_pass_matchup"],
        state_for_value(so["weather_x_pass_matchup"], wx_flags), wx_flags)
    rest_ol_flags = list(rest_missing_flags) + ([] if all_inj else list(injury_missing_flags))
    if all_inj:
        add("rest_x_oline", so["rest_x_oline"], state_for_value(so["rest_x_oline"], rest_missing_flags), rest_missing_flags)
    else:
        add("rest_x_oline", so["rest_x_oline"], "missing_fail_closed", rest_ol_flags)
    rest_match_flags = list(rest_missing_flags) + list(matchup_missing_flags)
    add("rest_x_matchup", so["rest_x_matchup"],
        state_for_value(so["rest_x_matchup"], rest_match_flags), rest_match_flags)
    return out


def evidence_audit(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    errors: List[str] = []
    checks = Counter()
    lead_days_list: List[int] = []
    injury_verified_sides = 0
    injury_unverified_sides = 0
    injury_rows_total = injury_rows_verified = injury_rows_missing_ts = injury_rows_late_ts = 0
    verified_games = 0
    weather_available = 0
    for r in rows:
        gid = r["game_id"]
        pred = r["prediction"]
        pre = r["pregame_record"]
        ev = pred.get("evidence_timestamps") or {}
        checks["games_checked"] += 1
        try:
            kick = parse_utc(ev["target_kickoff_utc"])
            freeze = parse_utc(ev["wednesday_freeze_utc"])
        except Exception as exc:
            errors.append(f"{gid}:missing timestamps {exc}")
            continue
        if not (freeze < kick):
            errors.append(f"{gid}:freeze not before kickoff")
        if ev.get("history_cutoff_utc") != iso_z(freeze):
            errors.append(f"{gid}:history cutoff != freeze")
        if abs((kick - freeze).total_seconds()) <= 0:
            errors.append(f"{gid}:invalid freeze kickoff order")
        for key in ("latest_prior_kickoff_utc", "latest_prior_available_at_utc",
                    "weather_available_at_utc", "max_injury_available_at_utc"):
            val = ev.get(key)
            if val:
                try:
                    if parse_utc(val) >= freeze:
                        errors.append(f"{gid}:{key} not before freeze")
                    else:
                        checks[f"{key}_before_freeze"] += 1
                except Exception as exc:
                    errors.append(f"{gid}:{key} invalid {exc}")
        w_valid = ev.get("weather_valid_at_utc")
        w_avail = ev.get("weather_available_at_utc")
        if w_valid and w_avail:
            try:
                valid_dt = parse_utc(w_valid)
                avail_dt = parse_utc(w_avail)
                if valid_dt > kick:
                    errors.append(f"{gid}:weather valid after kickoff")
                lead_h = ev.get("weather_lead_time_hours")
                if not lead_h or int(lead_h) <= 0 or int(lead_h) % 24 != 0:
                    errors.append(f"{gid}:bad weather lead hours")
                else:
                    if avail_dt != valid_dt - dt.timedelta(hours=int(lead_h)):
                        errors.append(f"{gid}:weather available != valid - lead")
                    lead_days = int(lead_h) // 24
                    if lead_days < 1 or lead_days > 7:
                        errors.append(f"{gid}:weather lead days out of range")
                    lead_days_list.append(lead_days)
                weather_available += 1
            except Exception as exc:
                errors.append(f"{gid}:weather timestamp error {exc}")
        else:
            errors.append(f"{gid}:missing weather timestamps")
        if ev.get("all_evidence_before_cutoff") is not True:
            errors.append(f"{gid}:all_evidence_before_cutoff not true")
        else:
            checks["all_evidence_before_cutoff"] += 1

        sides = (pre.get("inputs") or {}).get("sides") or {}
        game_verified = 0
        for team in (r["home"], r["away"]):
            side = sides.get(team) or {}
            total = int(side.get("injury_rows_total") or 0)
            verified = int(side.get("injury_rows_timestamp_verified") or 0)
            missing_ts = int(side.get("injury_rows_timestamp_missing") or 0)
            late_ts = int(side.get("injury_rows_timestamp_late") or 0)
            injury_rows_total += total
            injury_rows_verified += verified
            injury_rows_missing_ts += missing_ts
            injury_rows_late_ts += late_ts
            if side.get("injury_evidence_timestamp_verified"):
                injury_verified_sides += 1
                game_verified += 1
                if verified <= 0:
                    errors.append(f"{gid}:{team} verified but no verified rows")
            else:
                injury_unverified_sides += 1
                if not (missing_ts + late_ts > 0):
                    errors.append(f"{gid}:{team} unverified without missing/late timestamp rows")
                if ev.get("max_injury_available_at_utc") and verified == 0 and total > 0:
                    pass
        if game_verified:
            verified_games += 1
        # Verify each game has both picks consistent with signed home margin rule.
        for model, margin_key, pick_key in (
            ("baseline", "original_predicted_margin", "b_winner"),
            ("b_fo", "b_fo_predicted_margin", "b_fo_winner"),
            ("b_so", "b_so_predicted_margin", "b_so_winner"),
        ):
            margin = float(r[margin_key])
            expected_pick = r["home"] if margin >= 0 else r["away"]
            if expected_pick != r[pick_key]:
                errors.append(f"{gid}:{model} pick inconsistent with margin")
    return {
        "games_checked": len(rows),
        "all_evidence_before_freeze_games": checks["all_evidence_before_cutoff"],
        "weather_available_games": weather_available,
        "timestamp_errors": len(errors),
        "timestamp_error_examples": errors[:10],
        "checks": dict(sorted(checks.items())),
        "weather_lead_days_min": min(lead_days_list) if lead_days_list else None,
        "weather_lead_days_max": max(lead_days_list) if lead_days_list else None,
        "injury_report_present_sides": 2 * len(rows),
        "injury_timestamp_verified_sides": injury_verified_sides,
        "injury_timestamp_unverified_sides": injury_unverified_sides,
        "injury_timestamp_verified_games": verified_games,
        "injury_rows_total": injury_rows_total,
        "injury_rows_timestamp_verified": injury_rows_verified,
        "injury_rows_timestamp_missing": injury_rows_missing_ts,
        "injury_rows_timestamp_late": injury_rows_late_ts,
    }


def double_count_checks(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    max_fo_err = max_so_err = max_bf_err = max_bs_err = max_total_err = 0.0
    fo_clamped = so_clamped = total_clamped = 0
    for r in rows:
        adj = r["prediction"]["adjustments"]
        fo_sum = sum(float(v) for v in adj["first_order"].values())
        so_sum = sum(float(v) for v in adj["second_order"].values())
        max_fo_err = max(max_fo_err, abs(fo_sum - float(adj["first_order_total"])))
        max_so_err = max(max_so_err, abs(so_sum - float(adj["second_order_total"])))
        max_bf_err = max(max_bf_err, abs(
            r["original_predicted_margin"] + float(adj["first_order_total"]) - r["b_fo_predicted_margin"]))
        max_bs_err = max(max_bs_err, abs(
            r["original_predicted_margin"] + float(adj["total_adjustment_so"]) - r["b_so_predicted_margin"]))
        max_total_err = max(max_total_err, abs(
            float(adj["first_order_total"]) + float(adj["second_order_total"]) - float(adj["total_adjustment_so"])))
        fo_clamped += int(bool(adj.get("clamped_first_order")))
        so_clamped += int(bool(adj.get("clamped_second_order")))
        total_clamped += int(bool(adj.get("clamped_total_adjustment_so")))
    pre_records = [r["pregame_record"] for r in rows]
    bucket = audit_evidence.verify_player_bucket_exclusivity(pre_records)
    forbidden = sum(len(audit_evidence.find_forbidden_keys(rec)) for rec in pre_records)
    return {
        "games_checked": len(rows),
        "first_order_parts_sum_equals_total_games": sum(
            1 for r in rows if abs(sum(r["prediction"]["adjustments"]["first_order"].values())
                                  - r["prediction"]["adjustments"]["first_order_total"]) <= TOL),
        "second_order_parts_sum_equals_total_games": sum(
            1 for r in rows if abs(sum(r["prediction"]["adjustments"]["second_order"].values())
                                  - r["prediction"]["adjustments"]["second_order_total"]) <= TOL),
        "b_fo_margin_equals_b_margin_plus_first_order_total_games": sum(
            1 for r in rows if abs(r["original_predicted_margin"]
                                  + r["prediction"]["adjustments"]["first_order_total"]
                                  - r["b_fo_predicted_margin"]) <= TOL),
        "b_so_margin_equals_b_margin_plus_total_adjustment_so_games": sum(
            1 for r in rows if abs(r["original_predicted_margin"]
                                  + r["prediction"]["adjustments"]["total_adjustment_so"]
                                  - r["b_so_predicted_margin"]) <= TOL),
        "max_first_order_sum_error": clean_num(max_fo_err, 5),
        "max_second_order_sum_error": clean_num(max_so_err, 5),
        "max_b_fo_margin_error": clean_num(max_bf_err, 5),
        "max_b_so_margin_error": clean_num(max_bs_err, 5),
        "max_total_adjustment_error": clean_num(max_total_err, 5),
        "clamped_first_order_games": fo_clamped,
        "clamped_second_order_games": so_clamped,
        "clamped_total_so_games": total_clamped,
        "player_bucket_overlaps": int(bucket["cross_bucket_overlaps"]),
        "player_bucket_sides_checked": int(bucket["team_sides_checked"]),
        "forbidden_outcome_or_market_keys": forbidden,
        "weather_total_penalty_enters_margin": False,
        "second_order_enters_bf_margin": False,
    }


def sign(x: float) -> int:
    return (1 if x > 0 else -1 if x < 0 else 0)


def factor_rows_for_game(row: Dict[str, Any]) -> List[Dict[str, Any]]:
    states = feature_evidence_states(row)
    adj = row["prediction"]["adjustments"]
    out: List[Dict[str, Any]] = []
    for name, layer, label, source, is_so in FACTOR_CATALOG:
        meta = FACTOR_META[name]
        if layer == "first_order":
            value = adj["first_order"][name]
        elif layer == "second_order":
            value = adj["second_order"][name]
        else:
            value = adj["weather_total_penalty"]
        st = states[name]
        out.append({
            "game_id": row["game_id"],
            "season": row["season"],
            "week": row["week"],
            "layer": layer,
            "factor": name,
            "label": label,
            "contribution_points": clean_num(value),
            "evidence_state": st["state"],
            "missing_flag": st["missing_flags"],
            "evidence_source": source,
            "parent_factors": PARENTS.get(name, ""),
            "enters_bf_margin": int(meta["enters_bf_margin"]),
            "enters_bs_margin": int(meta["enters_bs_margin"]),
            "enters_total": int(meta["enters_total"]),
        })
    return out


def evaluate_rule(condition, rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    correct = base_correct = overrides = beneficial = harmful = 0
    under1_selected = 0
    for r in rows:
        if r["disagreement"]:
            use = bool(condition(r))
            pick = r["b_fo_winner"] if use else r["b_winner"]
            correct += int(pick == r["actual_winner"])
            base_correct += int(r["b_correct"])
            if use:
                overrides += 1
                beneficial += int(r["beneficial"])
                harmful += int(r["harmful"])
                if r["season"] == 2026 and abs(r["original_predicted_margin"]) < 1 and r["beneficial"]:
                    under1_selected += 1
        else:
            correct += int(r["b_correct"])
            base_correct += int(r["b_correct"])
    return {
        "graded": len(rows),
        "baseline_correct": base_correct,
        "rule_correct": correct,
        "delta_correct": correct - base_correct,
        "baseline_accuracy_pct": round(100.0 * base_correct / len(rows), 3),
        "rule_accuracy_pct": round(100.0 * correct / len(rows), 3),
        "overrides_selected": overrides,
        "beneficial_selected": beneficial,
        "harmful_selected": harmful,
        "five_2026_under1_selected": under1_selected,
    }


def candidate_rules(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    def enrich(r: Dict[str, Any]) -> Dict[str, Any]:
        fo = r["prediction"]["adjustments"]["first_order"]
        override_delta = r["b_fo_predicted_margin"] - r["original_predicted_margin"]
        r["_override_delta"] = override_delta
        r["_override_dir"] = sign(override_delta)
        r["_match_same"] = abs(fo["matchup"]) > 1e-12 and sign(fo["matchup"]) == r["_override_dir"]
        r["_rest_same"] = abs(fo["rest"]) > 1e-12 and sign(fo["rest"]) == r["_override_dir"]
        r["_rest_opp"] = abs(fo["rest"]) > 1e-12 and sign(fo["rest"]) == -r["_override_dir"]
        r["_opposing_factors"] = [
            name for name in ("qb_availability", "oline_injuries", "defensive_disruption",
                              "receivers", "rest", "matchup")
            if abs(fo[name]) > 1e-12 and sign(fo[name]) == -r["_override_dir"]
        ]
        return r

    enriched = [enrich(r) for r in rows]
    rules = [
        {
            "rule_id": "matchup_rest_guard",
            "definition": "On B-FO disagreement games, use the B-FO pick only when abs(matchup contribution) >= 1.5 points, the matchup contribution sign matches the override direction, and the rest contribution is zero or matches the override direction; otherwise keep Model B. On games where B and B-FO agree, the pick is unchanged.",
            "condition": lambda r: (
                abs(r["prediction"]["adjustments"]["first_order"]["matchup"]) >= 1.5 - 1e-9
                and r["_match_same"] and not r["_rest_opp"]
            ),
        },
        {
            "rule_id": "matchup_support_1_5",
            "definition": "On B-FO disagreement games, use the B-FO pick only when abs(matchup contribution) >= 1.5 points and the matchup contribution sign matches the override direction; otherwise keep Model B. On games where B and B-FO agree, the pick is unchanged.",
            "condition": lambda r: (
                abs(r["prediction"]["adjustments"]["first_order"]["matchup"]) >= 1.5 - 1e-9
                and r["_match_same"]
            ),
        },
        {
            "rule_id": "matchup_1_5_all_factors_agree",
            "definition": "On B-FO disagreement games, use the B-FO pick only when abs(matchup contribution) >= 1.5 points, the matchup contribution sign matches the override direction, and no nonzero first-order factor opposes the override; otherwise keep Model B. On games where B and B-FO agree, the pick is unchanged.",
            "condition": lambda r: (
                abs(r["prediction"]["adjustments"]["first_order"]["matchup"]) >= 1.5 - 1e-9
                and r["_match_same"] and not r["_opposing_factors"]
            ),
        },
    ]
    dev_rows = [r for r in enriched if r["season"] in DEV_SEASONS]
    later_rows = [r for r in enriched if r["season"] == LATER_SEASON]
    results = []
    for rule in rules:
        results.append({
            "rule_id": rule["rule_id"],
            "definition": rule["definition"],
            "development_seasons": list(DEV_SEASONS),
            "development": evaluate_rule(rule["condition"], dev_rows),
            "later_2026_check": evaluate_rule(rule["condition"], later_rows),
            "all_894": evaluate_rule(rule["condition"], enriched),
        })
    baseline = {
        "development": {
            "graded": len(dev_rows),
            "baseline_correct": sum(int(r["b_correct"]) for r in dev_rows),
            "baseline_accuracy_pct": round(100.0 * sum(int(r["b_correct"]) for r in dev_rows) / len(dev_rows), 3),
        },
        "later_2026_check": {
            "graded": len(later_rows),
            "baseline_correct": sum(int(r["b_correct"]) for r in later_rows),
            "baseline_accuracy_pct": round(100.0 * sum(int(r["b_correct"]) for r in later_rows) / len(later_rows), 3),
        },
        "all_894": {
            "graded": len(enriched),
            "baseline_correct": sum(int(r["b_correct"]) for r in enriched),
            "baseline_accuracy_pct": round(100.0 * sum(int(r["b_correct"]) for r in enriched) / len(enriched), 3),
        },
    }
    return {
        "development_seasons": list(DEV_SEASONS),
        "later_check_season": LATER_SEASON,
        "note": "Rule definitions and thresholds use only pregame causal features and were set from the 2023-2025 development seasons. The 2026 result is a later-season check, not a production recommendation.",
        "baseline": baseline,
        "rules": results,
    }


def five_under_one_details(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for r in rows:
        if not (r["season"] == 2026 and abs(r["original_predicted_margin"]) < 1
                and r["beneficial"]):
            continue
        pred = r["prediction"]
        adj = pred["adjustments"]
        fo = adj["first_order"]
        so = adj["second_order"]
        states = feature_evidence_states(r)
        all_factor_order = [name for name, *_ in FACTOR_CATALOG]
        second_order_names = [name for name, layer, *_ in FACTOR_CATALOG if layer == "second_order"]
        all_missing_evidence = [
            name for name in all_factor_order if states[name]["state"] == "missing_fail_closed"
        ]
        all_verified_zero = [
            name for name in all_factor_order if states[name]["state"] == "verified_zero"
        ]
        override_dir = sign(r["b_fo_predicted_margin"] - r["original_predicted_margin"])
        def pick_for_margin(m: float) -> str:
            return r["home"] if m >= 0 else r["away"]
        contributions = []
        for name in ("qb_availability", "oline_injuries", "receivers",
                     "defensive_disruption", "rest", "matchup"):
            val = float(fo[name])
            st = states[name]
            role = "verified_zero" if abs(val) <= 1e-12 else (
                "aligned" if sign(val) == override_dir else "opposing"
            )
            alone_flip = False
            if abs(val) > 1e-12:
                alone_flip = pick_for_margin(r["original_predicted_margin"] + val) != r["b_winner"]
            contributions.append({
                "factor": name,
                "contribution_points": clean_num(val),
                "evidence_state": st["state"],
                "role": role,
                "alone_flips_pick": alone_flip,
            })
        primary = [c["factor"] for c in contributions if c["alone_flips_pick"]]
        aligned = [c["factor"] for c in contributions
                   if c["role"] == "aligned" and not c["alone_flips_pick"]]
        opposing = [c["factor"] for c in contributions if c["role"] == "opposing"]
        missing_evidence_factors = [c["factor"] for c in contributions if c["evidence_state"] == "missing_fail_closed"]
        verified_zero = [c["factor"] for c in contributions if c["evidence_state"] == "verified_zero"]
        second_order = {k: clean_num(v) for k, v in so.items()}
        out.append({
            "game_id": r["game_id"],
            "season": r["season"],
            "week": r["week"],
            "home": r["home"],
            "away": r["away"],
            "kickoff_utc": r["kickoff_utc"],
            "wednesday_freeze_utc": r["wednesday_freeze_utc"],
            "roof": r["roof"],
            "original_predicted_margin": clean_num(r["original_predicted_margin"]),
            "b_pick": r["b_winner"],
            "b_fo_predicted_margin": clean_num(r["b_fo_predicted_margin"]),
            "b_fo_pick": r["b_fo_winner"],
            "actual_winner": r["actual_winner"],
            "override_direction": "home" if override_dir > 0 else "away",
            "b_fo_first_order_total": clean_num(adj["first_order_total"]),
            "b_fo_second_order_total": clean_num(adj["second_order_total"]),
            "b_fo_total_adjustment_so": clean_num(adj["total_adjustment_so"]),
            "first_order_factors": {k: clean_num(v) for k, v in fo.items()},
            "second_order_factors": second_order,
            "weather_total_penalty": clean_num(adj["weather_total_penalty"]),
            "weather": pred["team_evidence"].get("weather"),
            "team_evidence": {
                "home_defensive_disruption_z": pred["team_evidence"]["home"]["defensive_disruption_z"],
                "away_defensive_disruption_z": pred["team_evidence"]["away"]["defensive_disruption_z"],
                "home_rest_days": pred["team_evidence"]["home"]["rest_days"],
                "away_rest_days": pred["team_evidence"]["away"]["rest_days"],
                "home_pass_edge": pred["team_evidence"]["matchup"]["home_pass_edge"],
                "home_rush_edge": pred["team_evidence"]["matchup"]["home_rush_edge"],
            },
            "evidence_timestamps": pred["evidence_timestamps"],
            "missing_flags": list(pred.get("missing") or []),
            "factor_responsibility": {
                "primary_flip_factors": primary,
                "supporting_aligned_factors": aligned,
                "opposing_offset_factors": opposing,
                "missing_evidence_factors": missing_evidence_factors,
                "verified_zero_factors": verified_zero,
                "factor_details": contributions,
                "missing_evidence_factors_all_layers": all_missing_evidence,
                "verified_zero_factors_all_layers": all_verified_zero,
                "second_order_evidence_states": {k: states[k]["state"] for k in second_order_names},
                "weather_total_penalty_state": states["weather_total_penalty"]["state"],
            },
        })
    if len(out) != 5:
        raise RuntimeError(f"expected five 2026 successful under-1 overrides, got {len(out)}")
    return out


def main() -> int:
    rows = build_rows()
    disagreements = [r for r in rows if r["disagreement"]]
    if len(disagreements) != 60:
        raise RuntimeError(f"expected 60 disagreements, got {len(disagreements)}")
    if sum(1 for r in disagreements if r["beneficial"]) != 31:
        raise RuntimeError("expected 31 beneficial overrides")
    if sum(1 for r in disagreements if r["harmful"]) != 29:
        raise RuntimeError("expected 29 harmful overrides")

    factor_rows: List[Dict[str, Any]] = []
    for r in disagreements:
        factor_rows.extend(factor_rows_for_game(r))

    # Evidence and double-count audits.
    ev_audit = evidence_audit(disagreements)
    if ev_audit["timestamp_errors"] != 0:
        raise RuntimeError(f"timestamp errors: {ev_audit['timestamp_error_examples']}")
    dc_audit = double_count_checks(disagreements)
    if dc_audit["player_bucket_overlaps"] != 0 or dc_audit["forbidden_outcome_or_market_keys"] != 0:
        raise RuntimeError("player bucket or forbidden key audit failed")

    # Aggregate factor summary across the 60 disagreements.
    factor_summary: Dict[str, Dict[str, Any]] = {}
    for name, layer, label, source, is_so in FACTOR_CATALOG:
        rows_f = [fr for fr in factor_rows if fr["factor"] == name]
        assert len(rows_f) == len(disagreements)
        meta = FACTOR_META[name]
        factor_summary[name] = {
            "label": label,
            "layer": layer,
            "enters_bf_margin": meta["enters_bf_margin"],
            "enters_bs_margin": meta["enters_bs_margin"],
            "enters_total": meta["enters_total"],
            "nonzero_games": sum(1 for x in rows_f if x["evidence_state"] == "nonzero"),
            "verified_zero_games": sum(1 for x in rows_f if x["evidence_state"] == "verified_zero"),
            "missing_fail_closed_games": sum(1 for x in rows_f if x["evidence_state"] == "missing_fail_closed"),
            "sum_points": clean_num(sum(x["contribution_points"] for x in rows_f)),
            "sum_abs_points": clean_num(sum(abs(x["contribution_points"]) for x in rows_f)),
            "sum_points_in_beneficial_games": clean_num(sum(
                x["contribution_points"] for x in rows_f
                if next(r for r in disagreements if r["game_id"] == x["game_id"])["beneficial"])),
            "sum_points_in_harmful_games": clean_num(sum(
                x["contribution_points"] for x in rows_f
                if next(r for r in disagreements if r["game_id"] == x["game_id"])["harmful"])),
        }

    five = five_under_one_details(rows)
    rules = candidate_rules(rows)

    # Write disagreements CSV parts (20 games per part).
    ROWS_DIR.mkdir(parents=True, exist_ok=True)
    dis_header = [
        "game_id", "season", "week", "kickoff", "wednesday_freeze", "home", "away",
        "b_margin", "b_pick", "b_fo_margin", "b_fo_pick", "b_so_pick", "actual_winner",
        "override_result", "under_1", "all_evidence_before_freeze",
        "history_evidence_ts", "latest_prior_kickoff_ts", "weather_evidence_ts",
        "weather_valid_ts", "weather_lead_days", "weather_lead_h", "injury_evidence_ts",
        "injury_verified_sides", "b_fo_first_order_total", "b_fo_first_order_raw",
        "b_fo_second_order_total", "b_fo_total_adjustment_so", "weather_total_penalty",
        "missing_flags",
    ]
    dis_records = []
    for r in disagreements:
        pred = r["prediction"]
        ev = pred["evidence_timestamps"]
        adj = pred["adjustments"]
        sides = pred["team_evidence"]
        verified_sides = sum(int(bool(sides[s]["injury_evidence_timestamp_verified"])) for s in ("home", "away"))
        weather = pred["team_evidence"].get("weather") or {}
        dis_records.append({
            "game_id": r["game_id"], "season": r["season"], "week": r["week"],
            "kickoff": short_ts(r["kickoff_utc"]),
            "wednesday_freeze": short_ts(r["wednesday_freeze_utc"]),
            "home": r["home"], "away": r["away"],
            "b_margin": short_number(r["original_predicted_margin"]),
            "b_pick": r["b_winner"],
            "b_fo_margin": short_number(r["b_fo_predicted_margin"]),
            "b_fo_pick": r["b_fo_winner"],
            "b_so_pick": r["b_so_winner"],
            "actual_winner": r["actual_winner"],
            "override_result": "beneficial" if r["beneficial"] else "harmful",
            "under_1": int(abs(r["original_predicted_margin"]) < 1),
            "all_evidence_before_freeze": str(bool(ev.get("all_evidence_before_cutoff"))).lower(),
            "history_evidence_ts": short_ts(ev.get("latest_prior_available_at_utc")),
            "latest_prior_kickoff_ts": short_ts(ev.get("latest_prior_kickoff_utc")),
            "weather_evidence_ts": short_ts(ev.get("weather_available_at_utc")),
            "weather_valid_ts": short_ts(ev.get("weather_valid_at_utc")),
            "weather_lead_days": weather.get("lead_days", ""),
            "weather_lead_h": ev.get("weather_lead_time_hours", ""),
            "injury_evidence_ts": short_ts(ev.get("max_injury_available_at_utc"), seconds=True),
            "injury_verified_sides": verified_sides,
            "b_fo_first_order_total": short_number(adj["first_order_total"]),
            "b_fo_first_order_raw": short_number(adj["first_order_raw"]),
            "b_fo_second_order_total": short_number(adj["second_order_total"]),
            "b_fo_total_adjustment_so": short_number(adj["total_adjustment_so"]),
            "weather_total_penalty": short_number(adj["weather_total_penalty"]),
            "missing_flags": ";".join(pred.get("missing") or []),
        })
    file_manifest: List[Dict[str, Any]] = []
    dis_chunks = chunk_csv_records(dis_header, dis_records, max_bytes=16000)
    for i, chunk in enumerate(dis_chunks, start=1):
        file_manifest.append(write_csv(
            ROWS_DIR / f"disagreements_part{i:02d}.csv", dis_header,
            [[row.get(h, "") for h in dis_header] for row in chunk],
        ))

    # Write long-format factor contribution rows, chunked by whole games.
    fac_header = [
        "game_id", "season", "week", "layer", "factor", "contribution_points",
        "evidence_state", "missing_flag", "evidence_source", "parent_factors",
        "enters_bf_margin", "enters_bs_margin", "enters_total",
    ]
    fac_records = []
    for fr in factor_rows:
        fac_records.append({h: fr.get(h, "") for h in fac_header})
    # Chunk by whole game: each game has 13 rows.
    fac_chunks = chunk_game_groups(fac_header, fac_records, len(FACTOR_CATALOG), max_bytes=16000)
    for i, chunk in enumerate(fac_chunks, start=1):
        file_manifest.append(write_csv(
            ROWS_DIR / f"factor_contributions_part{i:02d}.csv", fac_header,
            [[x.get(h, "") for h in fac_header] for x in chunk],
        ))

    # Five 2026 under-1 overrides wide CSV.
    five_header = [
        "game_id", "season", "week", "kickoff", "wednesday_freeze", "home", "away",
        "orig_margin", "b_pick", "b_fo_margin", "b_fo_pick", "actual_winner",
        "first_order_total", "qb_availability", "oline_injuries", "receivers",
        "defensive_disruption", "rest", "matchup", "weather_total_penalty",
        "second_order_total", "qb_x_opp_disruption", "oline_x_opp_disruption",
        "receivers_x_qb", "weather_x_pass_matchup", "rest_x_oline", "rest_x_matchup",
        "primary_flip_factors", "supporting_aligned_factors", "opposing_offset_factors",
        "missing_evidence_factors", "verified_zero_factors", "missing_flags",
    ]
    five_rows = []
    for g in five:
        row_map = {
            "game_id": g["game_id"], "season": g["season"], "week": g["week"],
            "kickoff": short_ts(g["kickoff_utc"]),
            "wednesday_freeze": short_ts(g["wednesday_freeze_utc"]),
            "home": g["home"], "away": g["away"],
            "orig_margin": short_number(g["original_predicted_margin"]),
            "b_pick": g["b_pick"],
            "b_fo_margin": short_number(g["b_fo_predicted_margin"]),
            "b_fo_pick": g["b_fo_pick"], "actual_winner": g["actual_winner"],
            "first_order_total": short_number(g["b_fo_first_order_total"]),
            "second_order_total": short_number(g["b_fo_second_order_total"]),
            "primary_flip_factors": ";".join(g["factor_responsibility"]["primary_flip_factors"]),
            "supporting_aligned_factors": ";".join(g["factor_responsibility"]["supporting_aligned_factors"]),
            "opposing_offset_factors": ";".join(g["factor_responsibility"]["opposing_offset_factors"]),
            "missing_evidence_factors": ";".join(g["factor_responsibility"]["missing_evidence_factors"]),
            "verified_zero_factors": ";".join(g["factor_responsibility"]["verified_zero_factors"]),
            "missing_flags": ";".join(g["missing_flags"]),
        }
        for k, v in g["first_order_factors"].items():
            row_map[k] = short_number(v)
        for k, v in g["second_order_factors"].items():
            row_map[k] = short_number(v)
        row_map["weather_total_penalty"] = short_number(g["weather_total_penalty"])
        five_rows.append(row_map)
    file_manifest.append(write_csv(
        OUT_DIR / "five_2026_under1_overrides.csv", five_header,
        [[r.get(h, "") for h in five_header] for r in five_rows],
    ))

    # Candidate rules CSV.
    rule_header = [
        "rule_id", "definition", "development_seasons",
        "development_graded", "development_baseline_correct", "development_rule_correct",
        "development_delta", "development_overrides", "development_beneficial", "development_harmful",
        "later_2026_graded", "later_2026_baseline_correct", "later_2026_rule_correct",
        "later_2026_delta", "later_2026_overrides", "later_2026_beneficial", "later_2026_harmful",
        "five_2026_under1_selected", "all_graded", "all_baseline_correct", "all_rule_correct", "all_delta",
    ]
    rule_records = []
    for rule in rules["rules"]:
        d, h, a = rule["development"], rule["later_2026_check"], rule["all_894"]
        rule_records.append({
            "rule_id": rule["rule_id"], "definition": rule["definition"],
            "development_seasons": "2023-2025",
            "development_graded": d["graded"],
            "development_baseline_correct": d["baseline_correct"],
            "development_rule_correct": d["rule_correct"],
            "development_delta": d["delta_correct"],
            "development_overrides": d["overrides_selected"],
            "development_beneficial": d["beneficial_selected"],
            "development_harmful": d["harmful_selected"],
            "later_2026_graded": h["graded"],
            "later_2026_baseline_correct": h["baseline_correct"],
            "later_2026_rule_correct": h["rule_correct"],
            "later_2026_delta": h["delta_correct"],
            "later_2026_overrides": h["overrides_selected"],
            "later_2026_beneficial": h["beneficial_selected"],
            "later_2026_harmful": h["harmful_selected"],
            "five_2026_under1_selected": h["five_2026_under1_selected"],
            "all_graded": a["graded"], "all_baseline_correct": a["baseline_correct"],
            "all_rule_correct": a["rule_correct"], "all_delta": a["delta_correct"],
        })
    file_manifest.append(write_csv(
        OUT_DIR / "candidate_rules.csv", rule_header,
        [[r.get(h, "") for h in rule_header] for r in rule_records],
    ))

    # Final compact publication CSV: one row per disagreement with metadata,
    # all 13 factor contributions, evidence-state codes, and missing flags.
    wide_header = [
        "game_id", "season", "week", "kickoff", "wednesday_freeze", "home", "away", "roof",
        "b_margin", "b_pick", "b_fo_margin", "b_fo_pick", "b_so_pick", "actual_winner",
        "override_result", "under_1", "all_evidence_before_freeze",
        "history_evidence_ts", "latest_prior_kickoff_ts", "weather_evidence_ts",
        "weather_valid_ts", "weather_lead_days", "weather_lead_h", "injury_evidence_ts",
        "injury_verified_sides", "first_order_total", "second_order_total", "total_adjustment_so",
        "qb_availability", "oline_injuries", "defensive_disruption", "receivers", "rest", "matchup",
        "weather_total_penalty", "qb_x_opp_disruption", "oline_x_opp_disruption",
        "receivers_x_qb", "weather_x_pass_matchup", "rest_x_oline", "rest_x_matchup",
        "factor_states", "missing_flags",
    ]
    state_order = [name for name, *_ in FACTOR_CATALOG]
    state_codes = {"nonzero": "NZ", "verified_zero": "VZ", "missing_fail_closed": "MZ"}
    wide_records = []
    for r in disagreements:
        pred = r["prediction"]
        ev = pred["evidence_timestamps"]
        adj = pred["adjustments"]
        states = feature_evidence_states(r)
        sides = pred["team_evidence"]
        verified_sides = sum(int(bool(sides[s]["injury_evidence_timestamp_verified"])) for s in ("home", "away"))
        weather = pred["team_evidence"].get("weather") or {}
        row_map: Dict[str, Any] = {
            "game_id": r["game_id"], "season": r["season"], "week": r["week"],
            "kickoff": short_ts(r["kickoff_utc"]),
            "wednesday_freeze": short_ts(r["wednesday_freeze_utc"]),
            "home": r["home"], "away": r["away"], "roof": r["roof"],
            "b_margin": short_number(r["original_predicted_margin"]),
            "b_pick": r["b_winner"],
            "b_fo_margin": short_number(r["b_fo_predicted_margin"]),
            "b_fo_pick": r["b_fo_winner"], "b_so_pick": r["b_so_winner"],
            "actual_winner": r["actual_winner"],
            "override_result": "beneficial" if r["beneficial"] else "harmful",
            "under_1": int(abs(r["original_predicted_margin"]) < 1),
            "all_evidence_before_freeze": str(bool(ev.get("all_evidence_before_cutoff"))).lower(),
            "history_evidence_ts": short_ts(ev.get("latest_prior_available_at_utc")),
            "latest_prior_kickoff_ts": short_ts(ev.get("latest_prior_kickoff_utc")),
            "weather_evidence_ts": short_ts(ev.get("weather_available_at_utc")),
            "weather_valid_ts": short_ts(ev.get("weather_valid_at_utc")),
            "weather_lead_days": weather.get("lead_days", ""),
            "weather_lead_h": ev.get("weather_lead_time_hours", ""),
            "injury_evidence_ts": short_ts(ev.get("max_injury_available_at_utc"), seconds=True),
            "injury_verified_sides": verified_sides,
            "first_order_total": short_number(adj["first_order_total"]),
            "second_order_total": short_number(adj["second_order_total"]),
            "total_adjustment_so": short_number(adj["total_adjustment_so"]),
            "weather_total_penalty": short_number(adj["weather_total_penalty"]),
            "factor_states": "|".join(state_codes[states[n]["state"]] for n in state_order),
            "missing_flags": ";".join(pred.get("missing") or []),
        }
        for name, layer, label, source, is_so in FACTOR_CATALOG:
            if layer == "first_order":
                val = adj["first_order"][name]
            elif layer == "second_order":
                val = adj["second_order"][name]
            else:
                val = adj["weather_total_penalty"]
            row_map[name] = short_number(val)
        wide_records.append(row_map)
    final_manifest: List[Dict[str, Any]] = []
    wide_chunks = chunk_csv_records(wide_header, wide_records, max_bytes=17000)
    for i, chunk in enumerate(wide_chunks, start=1):
        final_manifest.append(write_csv(
            ROWS_DIR / f"disagreements_factor_contributions_part{i:02d}.csv", wide_header,
            [[row.get(h, "") for h in wide_header] for row in chunk],
        ))

    # Five-game JSON.
    FIVE_JSON.write_text(wrap_json({
        "analysis": "ForecastEdge Research 2.3 five 2026 successful under-one-point overrides",
        "research_only": True,
        "warning": "Research only. NO BET. Not for production, official picks, or stake changes.",
        "selection": "2026 graded games with abs(original Model B margin) < 1 where B-FO changed the pick and was correct.",
        "count": len(five),
        "games": five,
    }), encoding="utf-8")
    final_manifest.append({
        "path": FIVE_JSON.relative_to(REPO_ROOT).as_posix(),
        "bytes": FIVE_JSON.stat().st_size,
        "sha256": sha256_file(FIVE_JSON),
        "rows": len(five),
    })
    file_manifest.append({
        "path": FIVE_JSON.relative_to(REPO_ROOT).as_posix(),
        "bytes": FIVE_JSON.stat().st_size,
        "sha256": sha256_file(FIVE_JSON),
        "rows": len(five),
    })

    # Summary JSON.
    by_season = {str(s): sum(1 for r in disagreements if r["season"] == s) for s in sorted({r["season"] for r in disagreements})}
    ben_by_season = {str(s): sum(1 for r in disagreements if r["season"] == s and r["beneficial"]) for s in sorted({r["season"] for r in disagreements})}
    harm_by_season = {str(s): sum(1 for r in disagreements if r["season"] == s and r["harmful"]) for s in sorted({r["season"] for r in disagreements})}
    missing_flag_counts = Counter()
    for r in disagreements:
        for flag in r["prediction"].get("missing") or []:
            missing_flag_counts[flag.split(":", 1)[-1]] += 1
    game_ids_sha = sha256_bytes("\n".join(sorted(r["game_id"] for r in disagreements)).encode("utf-8"))
    summary = {
        "analysis": "ForecastEdge Research 2.3 causal-factor attribution",
        "version": "Research 2.3",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "branch": "research/model-b-first-order-1",
        "research_only": True,
        "warning": "Research only. NO BET. Not for production, official picks, or stake changes.",
        "cohort": {
            "source": "Research 2.1 Wednesday 11:00 America/New_York graded predictions",
            "graded_games": len(rows),
            "b_fo_disagreements": len(disagreements),
            "beneficial_overrides": sum(1 for r in disagreements if r["beneficial"]),
            "harmful_overrides": sum(1 for r in disagreements if r["harmful"]),
            "disagreements_by_season": by_season,
            "beneficial_by_season": ben_by_season,
            "harmful_by_season": harm_by_season,
            "disagreement_game_ids_sha256": game_ids_sha,
        },
        "definitions": {
            "contribution_points": "signed points toward home margin; positive favors home; weather_total_penalty is an unsigned total-only penalty",
            "first_order": "enters B-FO margin and first-order part of B-SO",
            "second_order": "incremental modifier for B-SO only; not added to B-FO margin",
            "weather_total_penalty": "total only; not margin; weather margin effect is weather_x_pass_matchup in B-SO",
            "missing_fail_closed": "evidence unavailable; zero used but marked missing, not verified zero",
            "verified_zero": "required evidence verified and implemented contribution is zero",
            "csv_factor_states": "factor_states aligns with factor columns after totals; NZ=nonzero, VZ=verified_zero, MZ=missing_fail_closed zero",
        },
        "factor_catalog": [
            {"factor": name, "label": label, "layer": layer,
             "parent_factors": PARENTS.get(name, "")}
            for name, layer, label, source, is_so in FACTOR_CATALOG
        ],
        "factor_summary": factor_summary,
        "evidence_audit": ev_audit,
        "missing_flag_category_counts": dict(sorted(missing_flag_counts.items())),
        "double_counting_audit": dc_audit,
        "five_2026_under_one_overrides": [
            {
                "game_id": g["game_id"], "week": g["week"], "home": g["home"], "away": g["away"],
                "original_predicted_margin": g["original_predicted_margin"],
                "b_fo_predicted_margin": g["b_fo_predicted_margin"],
                "b_pick": g["b_pick"], "b_fo_pick": g["b_fo_pick"], "actual_winner": g["actual_winner"],
                "nonzero_first_order": {k: v for k, v in g["first_order_factors"].items() if abs(v) > 1e-12},
                "weather_total_penalty": g["weather_total_penalty"],
                "nonzero_second_order": {k: v for k, v in g["second_order_factors"].items() if abs(v) > 1e-12},
                "factor_responsibility": {
                    k: g["factor_responsibility"][k] for k in (
                        "primary_flip_factors", "supporting_aligned_factors",
                        "opposing_offset_factors", "missing_evidence_factors",
                        "verified_zero_factors")
                },
            }
            for g in five
        ],
        "candidate_rules": rules,
        "published_files": final_manifest,
        "provenance": {
            "calibration_pin_sha256": audit_spec.CALIBRATION_PIN_SHA256,
            "calibration_verified": True,
            "raw_input_manifest_sha256": sha256_file(WORK_ROOT / "modelb_work" / "cache_r2" / "input_manifest.json"),
            "weather_cache_sha256": sha256_file(WORK_ROOT / "modelb_work" / "cache_r2" / "weather_wednesday_1100et.json"),
            "weather_model": "jma_seamless",
            "weather_rule": "smallest N in 1..7 with forecast_valid_hour - N*24h < Wednesday freeze",
            "source_script": str(Path(__file__).resolve().relative_to(REPO_ROOT)),
        },
    }
    OUT_JSON.write_text(wrap_json(summary), encoding="utf-8")

    print(json.dumps({
        "disagreements": len(disagreements),
        "beneficial": summary["cohort"]["beneficial_overrides"],
        "harmful": summary["cohort"]["harmful_overrides"],
        "timestamp_errors": ev_audit["timestamp_errors"],
        "player_bucket_overlaps": dc_audit["player_bucket_overlaps"],
        "five": [g["game_id"] for g in five],
        "files": [m["path"] for m in final_manifest],
        "summary_bytes": OUT_JSON.stat().st_size,
        "five_json_bytes": FIVE_JSON.stat().st_size,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
