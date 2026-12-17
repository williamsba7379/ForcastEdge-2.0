"""Verified calibration artifact and deterministic prediction primitives."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from audit_core import COMPLETION_BUFFER_MINUTES, parse_utc

CALIBRATION_ID = "forecastedge-model-b-research2-prespecified-v1"
CALIBRATION_PIN_SHA256 = "e29c296c8073b8ed20264070b249a3cb2f8f7b82449589844ce46a38bb38ca11"
DEFAULT_CALIBRATION_PATH = Path(__file__).resolve().parent / "provenance" / "calibration.json"


def canonical_calibration_hash(payload: Dict[str, Any]) -> str:
    canonical = {
        "calibration_id": payload.get("calibration_id"),
        "config": payload.get("config"),
        "evidence_policy": payload.get("evidence_policy"),
        "causal_graph": payload.get("causal_graph"),
    }
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def load_calibration(path: Path = DEFAULT_CALIBRATION_PATH) -> Dict[str, Any]:
    artifact = json.loads(path.read_text(encoding="utf-8"))
    if artifact.get("calibration_id") != CALIBRATION_ID:
        raise ValueError("calibration id mismatch")
    if canonical_calibration_hash(artifact) != CALIBRATION_PIN_SHA256:
        raise ValueError("calibration canonical hash mismatch")
    if artifact.get("calibration_sha256") != CALIBRATION_PIN_SHA256:
        raise ValueError("calibration artifact hash field mismatch")
    return artifact


ARTIFACT = load_calibration()
CONFIG: Dict[str, Any] = ARTIFACT["config"]
EVIDENCE_POLICY: Dict[str, Any] = ARTIFACT["evidence_policy"]
CAUSAL_GRAPH: Dict[str, Any] = ARTIFACT["causal_graph"]


def validate_causal_graph(graph: Optional[Dict[str, Any]] = None) -> List[str]:
    graph = graph or CAUSAL_GRAPH
    errors: List[str] = []
    first = set(graph.get("first_order") or {})
    for name, spec in (graph.get("second_order") or {}).items():
        parents = spec.get("parents") or []
        if not (1 <= len(parents) <= 2) or any(p not in first for p in parents):
            errors.append(f"{name}: invalid parent set")
        if len(set(parents)) != len(parents):
            errors.append(f"{name}: duplicate parents")
    owners: Dict[str, str] = {}
    for name, spec in (graph.get("first_order") or {}).items():
        for ev in spec.get("evidence") or []:
            if ev in owners:
                errors.append(f"evidence {ev} reused by {owners[ev]} and {name}")
            owners[ev] = name
    return errors


def game_kickoff(pregame: Dict[str, Any]) -> dt.datetime:
    return parse_utc(str(pregame["date"]))


def validate_pregame_evidence(pregame: Dict[str, Any]) -> None:
    ev = pregame.get("evidence_timestamps") or {}
    gid = pregame.get("game_id")
    if not ev:
        raise ValueError(f"{gid}: missing evidence_timestamps")
    kick = game_kickoff(pregame)
    cutoff = kick - dt.timedelta(minutes=COMPLETION_BUFFER_MINUTES)
    if parse_utc(ev.get("target_kickoff_utc", "")) != kick:
        raise ValueError(f"{gid}: target kickoff mismatch")
    if parse_utc(ev.get("history_cutoff_utc", "")) != cutoff:
        raise ValueError(f"{gid}: cutoff mismatch")
    if ev.get("latest_prior_kickoff_utc") and parse_utc(ev["latest_prior_kickoff_utc"]) >= cutoff:
        raise ValueError(f"{gid}: prior kickoff not before cutoff")
    if ev.get("latest_prior_available_at_utc") and parse_utc(ev["latest_prior_available_at_utc"]) >= kick:
        raise ValueError(f"{gid}: prior evidence not pregame")
    if ev.get("weather_available_at_utc") and parse_utc(ev["weather_available_at_utc"]) >= kick:
        raise ValueError(f"{gid}: weather not pregame")
    if ev.get("max_injury_available_at_utc") and parse_utc(ev["max_injury_available_at_utc"]) >= kick:
        raise ValueError(f"{gid}: injury evidence not pregame")
    if ev.get("all_evidence_before_cutoff") is not True:
        raise ValueError(f"{gid}: evidence timestamp audit failed")


def availability_weight(status: Optional[str], source: Optional[str]) -> float:
    if not status or not source:
        return 0.0
    if source == "final_game_status":
        return 1.0 if status in ("Out", "Doubtful") else 0.0
    if source == "practice_report_provisional":
        return float(CONFIG["provisional_practice_weight"]) if status == "Did Not Participate In Practice" else 0.0
    return 0.0


def weather_penalty(weather: Optional[Dict[str, Any]], roof: Optional[str]) -> Tuple[Optional[float], float, List[str]]:
    flags: List[str] = []
    roof_norm = (roof or "").strip().lower()
    if roof_norm in ("dome", "closed"):
        return 0.0, 0.0, flags
    if roof_norm not in ("outdoors", "open"):
        flags.append("roof_status_missing")
    if not weather:
        flags.append("weather_forecast_missing")
        return None, 0.0, flags
    try:
        wind = float(weather["wind_mph"])
        temp = float(weather["temp_f"])
        precip = float(weather.get("precip_mm", 0.0) or 0.0)
    except (KeyError, TypeError, ValueError):
        flags.append("weather_forecast_invalid")
        return None, 0.0, flags
    if not all(math.isfinite(x) for x in (wind, temp, precip)):
        flags.append("weather_forecast_invalid")
        return None, 0.0, flags
    penalty = (
        CONFIG["weather_wind_per_mph_over_10"] * max(0.0, wind - 10.0)
        + CONFIG["weather_cold_per_degree_under_32"] * max(0.0, 32.0 - temp)
        + CONFIG["weather_precip_per_mm_over_0_5"] * max(0.0, precip - 0.5)
    )
    return round(min(CONFIG["weather_total_cap"], penalty), 4), wind, flags


def side_penalty(side: Dict[str, Any]) -> Dict[str, Any]:
    def identity(player: Dict[str, Any]) -> str:
        pid = str(player.get("player_id") or "").strip().lower()
        name = " ".join(str(player.get("name") or "").strip().lower().split())
        return pid if pid else name

    used: set = set()
    verified = bool(side.get("injury_evidence_timestamp_verified"))
    qb = side.get("qb") or {}
    qb_weight = availability_weight(qb.get("status"), qb.get("status_source")) if verified else 0.0
    qb_pen = CONFIG["qb_out_points"] * -1.0 * qb_weight
    qb_id = identity(qb) if qb_weight > 0 else ""
    if qb_id:
        used.add(qb_id)
    ol_players = []
    for p in (side.get("oline") or []) if verified else []:
        pid = identity(p)
        w = availability_weight(p.get("status"), p.get("status_source"))
        if w > 0 and pid not in used:
            ol_players.append({**p, "weight": w})
            used.add(pid)
    ol_used = sorted(ol_players, key=lambda p: (-p["weight"], p.get("name", "")))[: int(CONFIG["ol_out_max_players"])]
    ol_weight = sum(p["weight"] for p in ol_used)
    ol_pen = CONFIG["ol_out_points_each"] * -1.0 * ol_weight
    rec_players = []
    for p in (side.get("receivers") or []) if verified else []:
        pid = identity(p)
        w = availability_weight(p.get("status"), p.get("status_source"))
        if w > 0 and pid not in used:
            rec_players.append({**p, "weight": w})
            used.add(pid)
    rec_used = sorted(rec_players, key=lambda p: (-p["weight"], p.get("name", "")))[: int(CONFIG["receiver_out_max_players"])]
    rec_weight = sum(p["weight"] for p in rec_used)
    rec_pen = CONFIG["receiver_out_points_each"] * -1.0 * rec_weight
    return {
        "qb_weight": round(qb_weight, 4), "qb_penalty": round(qb_pen, 4),
        "oline_injured": [p.get("name") for p in ol_used],
        "oline_weight": round(ol_weight, 4), "oline_penalty": round(ol_pen, 4),
        "receivers_out": [p.get("name") for p in rec_used],
        "receiver_weight": round(rec_weight, 4), "receiver_penalty": round(rec_pen, 4),
    }


def scores_from_margin(total: float, margin: float) -> Tuple[float, float, float]:
    total_out = max(0.0, total)
    total_out = max(total_out, abs(margin))
    return total_out, total_out / 2.0 + margin / 2.0, total_out / 2.0 - margin / 2.0
