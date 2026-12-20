#!/usr/bin/env python3
"""Research-only live input adapter for the Pareto 3.0 manual pilot.

Outputs the exact slate.json and feed.json accepted by trial.py for Weeks 16-18.
It never writes production data, never creates a lock, and never generates a
substitute Model B pick. Model B must come from an immutable production frozen
archive. B-FO and B-SO are computed with the pinned calibrated research engine.
Every source timestamp and capture is checked fail closed.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import math
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[3]
P3 = REPO_ROOT / "research" / "pareto3"
for _path in (
    REPO_ROOT / "scripts",
    REPO_ROOT / "research" / "independent-audit",
    REPO_ROOT / "research" / "selective-cohort-2.1",
    REPO_ROOT / "research" / "bfo-engine-1.0",
    P3,
):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import analyze_selective_cohort as r21  # noqa: E402
import live_predict  # noqa: E402
import model_b_research2_prepare as prep  # noqa: E402
import study  # noqa: E402
import trial  # noqa: E402
from schedule_verify import TEAM_NAME_TO_ABBR, iso_z, parse_utc, sha256_file, verify_schedule  # noqa: E402


class AdapterError(ValueError):
    """Fail-closed adapter error."""


def write_json_once(path: Path, obj: Any) -> None:
    text = json.dumps(obj, sort_keys=True, indent=2, allow_nan=False) + "\n"
    with path.open("x", encoding="utf-8") as handle:
        handle.write(text)


def pilot_window(week: int) -> Tuple[datetime, datetime]:
    if type(week) is not int or not 16 <= week <= 18:
        raise AdapterError("pilot week must be an integer from 16 to 18")
    cutoff = datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc) + timedelta(weeks=week - 16)
    return cutoff - timedelta(hours=24), cutoff


def check_rfc3339(value: Any, field: str) -> datetime:
    try:
        return parse_utc(value)
    except ValueError as exc:
        raise AdapterError(f"{field}: {exc}") from exc


def required_cache_files(seasons: Sequence[str] = r21.SEASONS) -> List[str]:
    """Every source file the pinned engine loads must be hash-bound."""
    names = ["games.csv.gz"]
    for season in seasons:
        names.extend([
            f"stats_team_week_{season}.csv.gz",
            f"stats_player_week_{season}.csv.gz",
            f"snap_counts_{season}.csv.gz",
            f"injuries_{season}.csv.gz",
        ])
    return sorted(names)


def _valid_sha256(value: Any) -> bool:
    text = str(value or "").strip().lower()
    return len(text) == 64 and all(ch in "0123456789abcdef" for ch in text)


def load_json_unique(path: Path, label: str) -> Any:
    if not path.is_file():
        raise AdapterError(f"{label} is missing: {path}")
    def unique(items):
        out = {}
        for key, value in items:
            if key in out:
                raise AdapterError(f"{label} contains duplicate JSON key: {key!r}")
            out[key] = value
        return out
    try:
        return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    except AdapterError:
        raise
    except Exception as exc:
        raise AdapterError(f"{label} is not valid JSON: {exc}") from exc


def verify_cache_manifest(cache_dir: Path, now: datetime, window_start: datetime,
                          require_window: bool = True) -> Dict[str, Any]:
    """Hash-bind every source file, the weather file, and reject unlisted files."""
    cache_dir = Path(cache_dir)
    if not cache_dir.is_dir():
        raise AdapterError(f"cache directory is missing: {cache_dir}")
    manifest_path = cache_dir / "input_manifest.json"
    doc = load_json_unique(manifest_path, "cache input manifest")
    if not isinstance(doc, dict):
        raise AdapterError("cache input manifest must be an object")
    stamps = []
    for key in ("generated_at_utc", "retrieved_at_utc"):
        raw = doc.get(key)
        if raw is not None:
            stamp = check_rfc3339(raw, f"cache manifest {key}")
            if stamp > now:
                raise AdapterError(f"cache manifest {key} is in the future: {iso_z(stamp)}")
            if require_window and stamp < window_start:
                raise AdapterError(
                    f"cache manifest {key} is outside the 24-hour window: {iso_z(stamp)}"
                )
            stamps.append(stamp)
    if not stamps:
        raise AdapterError("cache manifest has no valid capture timestamp")
    stamp = max(stamps)
    files = doc.get("files")
    if not isinstance(files, list) or not files:
        raise AdapterError("cache manifest has no files list")
    checked = []
    listed = {}
    for entry in files:
        if not isinstance(entry, dict):
            raise AdapterError("cache manifest entry is not an object")
        name = entry.get("name")
        if (not isinstance(name, str) or not name or Path(name).name != name
                or name in ("input_manifest.json",)):
            raise AdapterError(f"unsafe cache manifest filename: {name!r}")
        if name in listed:
            raise AdapterError(f"duplicate cache manifest filename: {name}")
        path = cache_dir / name
        if not path.is_file() or path.is_symlink():
            raise AdapterError(f"cache file missing or unsafe: {name}")
        expected_hash = str(entry.get("sha256") or "").strip().lower()
        if not _valid_sha256(expected_hash):
            raise AdapterError(f"cache manifest has invalid sha256 for {name}")
        if "bytes" not in entry or type(entry["bytes"]) is not int or entry["bytes"] < 0:
            raise AdapterError(f"cache manifest has invalid bytes for {name}")
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if entry["bytes"] != len(data):
            raise AdapterError(f"cache file size mismatch: {name}")
        if expected_hash != digest:
            raise AdapterError(f"cache file hash mismatch: {name}")
        item = {"name": name, "sha256": digest, "bytes": len(data)}
        checked.append(item)
        listed[name] = item
    missing_required = sorted(set(required_cache_files()) - set(listed))
    if missing_required:
        raise AdapterError(
            "cache manifest does not hash-bind required source files: " + ", ".join(missing_required)
        )
    wf = doc.get("weather_file")
    if not isinstance(wf, str) or not wf or Path(wf).name != wf or wf == "input_manifest.json":
        raise AdapterError("cache manifest has no safe weather_file entry")
    wpath = cache_dir / wf
    if not wpath.is_file() or wpath.is_symlink():
        raise AdapterError(f"cache weather file listed in manifest is missing: {wf}")
    wdata = wpath.read_bytes()
    wdigest = hashlib.sha256(wdata).hexdigest()
    expected_weather_hash = str(doc.get("weather_file_sha256") or "").strip().lower()
    if not _valid_sha256(expected_weather_hash) or expected_weather_hash != wdigest:
        raise AdapterError("cache weather file hash mismatch or missing")
    if type(doc.get("weather_file_bytes")) is not int or doc["weather_file_bytes"] != len(wdata):
        raise AdapterError("cache weather file size mismatch or missing")
    assets_info = None
    af = doc.get("github_release_assets_file")
    if af is not None:
        if not isinstance(af, str) or not af or Path(af).name != af or af == "input_manifest.json":
            raise AdapterError("cache manifest has unsafe github_release_assets_file")
        apath = cache_dir / af
        if not apath.is_file() or apath.is_symlink():
            raise AdapterError(f"cache metadata file is missing: {af}")
        adata = apath.read_bytes()
        adigest = hashlib.sha256(adata).hexdigest()
        expected_asset_hash = str(doc.get("github_release_assets_sha256") or "").strip().lower()
        if not _valid_sha256(expected_asset_hash) or expected_asset_hash != adigest:
            raise AdapterError("cache github_release_assets file hash mismatch or missing")
        assets_info = {"name": af, "sha256": adigest, "bytes": len(adata)}
    allowed = set(listed) | {"input_manifest.json", wf}
    if af is not None:
        allowed.add(af)
    unexpected = []
    for path in cache_dir.iterdir():
        if path.is_symlink():
            raise AdapterError(f"cache directory contains unsafe symlink: {path.name}")
        if path.is_file() and path.name not in allowed:
            unexpected.append(path.name)
    if unexpected:
        raise AdapterError(f"unlisted cache files present: {sorted(unexpected)}")
    return {
        "path": str(manifest_path),
        "sha256": sha256_file(manifest_path),
        "captured": iso_z(stamp),
        "files": checked,
        "weather_file": wf,
        "weather_sha256": wdigest,
        "weather_bytes": len(wdata),
        "github_release_assets": assets_info,
    }


def validate_weather_document(doc: Any, schedule: Dict[str, Dict[str, Any]], cutoff: datetime,
                              window_start: Optional[datetime] = None,
                              now: Optional[datetime] = None) -> Dict[str, Any]:
    """Fail closed on missing fields, bad timestamps, wrong coverage or post-cutoff issue times."""
    if not isinstance(doc, dict):
        raise AdapterError("weather snapshot must be an object")
    games = doc.get("games")
    if not isinstance(games, dict):
        raise AdapterError("weather snapshot has no games mapping")
    generated = check_rfc3339(doc.get("generated_at_utc"), "weather.generated_at_utc")
    if generated >= cutoff:
        raise AdapterError("weather snapshot capture is at or after cutoff")
    if window_start is not None and generated < window_start:
        raise AdapterError("weather snapshot capture is before the capture window")
    if now is not None and generated > now:
        raise AdapterError("weather snapshot capture is in the future")
    extra = sorted(set(games) - set(schedule))
    if extra:
        raise AdapterError(f"weather snapshot has unexpected game IDs: {extra}")
    for gid, info in schedule.items():
        entry = games.get(gid)
        if not isinstance(entry, dict):
            raise AdapterError(f"weather snapshot is missing game {gid}")
        available = check_rfc3339(entry.get("available_at_utc"), f"{gid}.weather.available_at_utc")
        valid = check_rfc3339(entry.get("forecast_hour_utc"), f"{gid}.weather.forecast_hour_utc")
        if available >= cutoff:
            raise AdapterError(f"{gid}: weather issue time is not before cutoff")
        if available > generated:
            raise AdapterError(f"{gid}: weather issue time is after snapshot capture")
        if available > valid:
            raise AdapterError(f"{gid}: weather issue time is after valid time")
        if valid > info["kickoff"]:
            raise AdapterError(f"{gid}: weather valid time is after kickoff")
        if "lead_days" in entry:
            days = entry["lead_days"]
            if type(days) is not int or not (1 <= days <= 7):
                raise AdapterError(f"{gid}: weather lead_days must be an integer from 1 to 7")
            if "lead_time_hours" in entry and entry["lead_time_hours"] != days * 24:
                raise AdapterError(f"{gid}: weather lead_days and lead_time_hours disagree")
        if "lead_time_hours" in entry:
            hours = entry["lead_time_hours"]
            if type(hours) not in (int, float) or not math.isfinite(hours) or hours <= 0:
                raise AdapterError(f"{gid}: weather lead_time_hours is not finite and positive")
            if abs((valid - available).total_seconds() - float(hours) * 3600.0) > 1.0:
                raise AdapterError(f"{gid}: weather lead_time_hours disagrees with timestamps")
        for key in ("wind_mph", "temp_f", "precip_mm"):
            if key not in entry:
                raise AdapterError(f"{gid}: weather {key} is missing")
            value = entry[key]
            if type(value) not in (int, float) or not math.isfinite(value):
                raise AdapterError(f"{gid}: weather {key} is not finite")
            if key in ("wind_mph", "precip_mm") and value < 0:
                raise AdapterError(f"{gid}: weather {key} cannot be negative")
    return doc


def load_weather_document(path: Path, schedule: Dict[str, Dict[str, Any]],
                          cutoff: datetime, window_start: Optional[datetime] = None,
                          now: Optional[datetime] = None) -> Dict[str, Any]:
    doc = load_json_unique(path, "weather snapshot")
    return validate_weather_document(doc, schedule, cutoff, window_start=window_start, now=now)


def load_frozen_model_b(path: Path, schedule: Dict[str, Dict[str, Any]], week: int,
                        cutoff: datetime, now: datetime) -> Dict[str, Any]:
    """Load an immutable production frozen archive. Never compute or replace B."""
    doc = load_json_unique(path, "frozen Model B archive")
    if not isinstance(doc, dict):
        raise AdapterError("frozen Model B archive must be an object")
    status = doc.get("status")
    if not isinstance(status, str):
        raise AdapterError("frozen Model B archive has no status")
    if int(doc.get("season", -1)) != 2026:
        raise AdapterError("frozen Model B archive is not for season 2026")
    if status == "FROZEN_PREKICKOFF" and int(doc.get("week", -1)) != week:
        raise AdapterError("frozen Model B archive is not for 2026 Week " + str(week))
    if status == "frozen_pre_kickoff" and doc.get("week") is not None and int(doc.get("week")) != week:
        raise AdapterError("frozen Model B archive is not for 2026 Week " + str(week))
    if status not in ("FROZEN_PREKICKOFF", "frozen_pre_kickoff"):
        raise AdapterError(f"unsupported frozen archive status: {status!r}")
    try:
        frozen_at = parse_utc(str(doc.get("frozenAt")))
    except ValueError as exc:
        raise AdapterError("frozen Model B archive has no valid frozenAt timestamp") from exc
    if frozen_at > now:
        raise AdapterError("frozen Model B archive timestamp is in the future")
    if frozen_at >= cutoff:
        raise AdapterError("Model B archive is delayed: frozenAt is at or after cutoff")
    games = doc.get("games")
    if not isinstance(games, list) or len(games) != 16:
        raise AdapterError("frozen Model B archive must contain exactly 16 games")
    by_espn = {info["espn_id"]: gid for gid, info in schedule.items()}
    picks: Dict[str, int] = {}
    seen = set()
    kind = None
    if status == "FROZEN_PREKICKOFF":
        if doc.get("changesFromOriginal"):
            raise AdapterError("refresh card is not the original immutable frozen archive")
        kind = "four-model-head-to-head"
        for game in games:
            if not isinstance(game, dict):
                raise AdapterError("frozen game is not an object")
            eid = str(game.get("id", "")).strip()
            if eid not in by_espn or eid in seen:
                raise AdapterError(f"unexpected or duplicate frozen game ID: {eid!r}")
            gid = by_espn[eid]
            seen.add(eid)
            info = schedule[gid]
            if game.get("home") != info["home_name"] or game.get("away") != info["away_name"]:
                raise AdapterError(f"frozen matchup mismatch for {gid}")
            try:
                kick = parse_utc(str(game.get("date")))
            except ValueError as exc:
                raise AdapterError(f"frozen game {gid} has invalid kickoff") from exc
            if kick != info["kickoff"]:
                raise AdapterError(f"frozen kickoff mismatch for {gid}")
            pick_set = game.get("picks")
            if not isinstance(pick_set, dict) or "B" not in pick_set:
                raise AdapterError(f"frozen game {gid} has no Model B pick")
            if any(pick_set.get(m) not in (info["home_name"], info["away_name"])
                   for m in ("A", "B", "C", "C-QB") if m in pick_set):
                raise AdapterError(f"frozen game {gid} has an invalid pick")
            if game.get("winner") not in (None, "") or game.get("correct") not in (None, ""):
                raise AdapterError(f"frozen game {gid} contains outcome fields")
            picks[gid] = 1 if pick_set["B"] == info["home_name"] else 0
    elif status == "frozen_pre_kickoff":
        if "0%" not in str(doc.get("comparison", "")):
            raise AdapterError("prospective archive does not identify the 0% Model B comparator")
        kind = "prospective-head-to-head"
        for game in games:
            if not isinstance(game, dict):
                raise AdapterError("frozen game is not an object")
            eid = str(game.get("id", "")).strip()
            if eid not in by_espn or eid in seen:
                raise AdapterError(f"unexpected or duplicate frozen game ID: {eid!r}")
            gid = by_espn[eid]
            seen.add(eid)
            info = schedule[gid]
            if game.get("home") != info["home_name"] or game.get("away") != info["away_name"]:
                raise AdapterError(f"frozen matchup mismatch for {gid}")
            if int(game.get("week", -1)) != week:
                raise AdapterError(f"frozen game {gid} has wrong week")
            try:
                kick = parse_utc(str(game.get("date")))
            except ValueError as exc:
                raise AdapterError(f"frozen game {gid} has invalid kickoff") from exc
            if kick != info["kickoff"]:
                raise AdapterError(f"frozen kickoff mismatch for {gid}")
            if game.get("winner") not in (None, ""):
                raise AdapterError(f"frozen game {gid} contains outcome fields")
            pick = game.get("experimental0Pick")
            if pick not in (info["home_name"], info["away_name"]):
                raise AdapterError(f"frozen game {gid} has an invalid Model B pick")
            picks[gid] = 1 if pick == info["home_name"] else 0
    if seen != set(by_espn):
        raise AdapterError("frozen Model B archive does not cover the verified schedule")
    if set(picks) != set(schedule):
        raise AdapterError("frozen Model B picks do not cover all 16 game IDs")
    return {
        "kind": kind,
        "status": status,
        "frozen_at": iso_z(frozen_at),
        "sha256": sha256_file(path),
        "file": str(path),
        "picks": picks,
    }


def load_player_sack_totals(cache_dir: Path, seasons: Sequence[str] = r21.SEASONS) -> Dict[Tuple[str, str], Tuple[int, int]]:
    totals: Dict[Tuple[str, str], List[int]] = defaultdict(lambda: [0, 0])
    for season in seasons:
        path = cache_dir / f"stats_player_week_{season}.csv.gz"
        if not path.is_file():
            path = cache_dir / f"stats_player_week_{season}.csv"
        if not path.is_file():
            raise AdapterError(f"missing player stats cache file for {season}")
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rt", encoding="utf-8", errors="replace", newline="") as handle:
            for row in csv.DictReader(handle):
                if row.get("season_type") != "REG" or (row.get("position") or "").upper() != "QB":
                    continue
                gid = str(row.get("game_id") or "")
                team = str(row.get("team") or "")
                if not gid or not team:
                    continue
                sacks = int(float(row.get("sacks_suffered") or 0))
                attempts = int(float(row.get("attempts") or 0))
                totals[(gid, team)][0] += sacks
                totals[(gid, team)][1] += attempts + sacks
    return {key: (value[0], value[1]) for key, value in totals.items()}


def build_history(games: Sequence[Dict[str, Any]],
                  qb_totals: Dict[Tuple[str, str], Tuple[int, int]]) -> Dict[str, List[Tuple[Any, ...]]]:
    history: Dict[Tuple[str, str], List[Tuple[Any, ...]]] = defaultdict(list)
    for game in games:
        home_score = game.get("home_score")
        away_score = game.get("away_score")
        if home_score in (None, "") or away_score in (None, ""):
            continue
        gid = str(game["game_id"])
        season = str(game["season"])
        home, away = str(game["home"]), str(game["away"])
        kickoff = parse_utc(str(game["date"]))
        available = kickoff + timedelta(minutes=195)
        margin = float(home_score) - float(away_score)
        hs, hd = qb_totals.get((gid, home), (0, 0))
        as_, ad = qb_totals.get((gid, away), (0, 0))
        # (kickoff, available, signed_margin, own_sacks, own_dropbacks,
        #  opp_sacks, opp_dropbacks, opponent)
        history[season, home].append((kickoff, available, margin, hs, hd, as_, ad, away))
        history[season, away].append((kickoff, available, -margin, as_, ad, hs, hd, home))
    return history


def _prior(history: Dict[str, List[Tuple[Any, ...]]], season: str, team: str,
           freeze: datetime) -> List[Tuple[Any, ...]]:
    return sorted(v for v in history.get((season, team), []) if v[1] < freeze)


def static_features(history: Dict[str, List[Tuple[Any, ...]]], season: str,
                    home: str, away: str, freeze: datetime) -> Dict[str, float]:
    home_prior = _prior(history, season, home, freeze)
    away_prior = _prior(history, season, away, freeze)
    if len(home_prior) < 2 or len(away_prior) < 2:
        raise AdapterError("insufficient prior history for protection, disruption, schedule_delta or trend")

    def rates(rows: Sequence[Tuple[Any, ...]]) -> Tuple[float, float]:
        def rate(sack_idx: int, drop_idx: int) -> float:
            return (6.0 + sum(v[sack_idx] for v in rows)) / (100.0 + sum(v[drop_idx] for v in rows))
        return rate(3, 4), rate(5, 6)

    hp, hd = rates(home_prior)
    ap, ad = rates(away_prior)
    protection = round(ap - hp, 6)
    disruption = round(hd - ad, 6)

    def opponent_strength(team: str) -> float:
        values = []
        for game in _prior(history, season, team, freeze):
            opponent = game[7]
            others = [v[2] for v in _prior(history, season, opponent, freeze) if v[7] != team]
            values.append(sum(others) / (4.0 + len(others)))
        if not values:
            raise AdapterError("no prior games for opponent strength")
        return mean(values)

    schedule_delta = round(opponent_strength(home) - opponent_strength(away), 5)

    def recent(team: str) -> float:
        rows = sorted(_prior(history, season, team, freeze), key=lambda v: (v[0], v[1]))
        if not rows:
            raise AdapterError("no prior games for trend")
        return mean(v[2] for v in rows[-3:])

    trend = round(recent(home) - recent(away) + 1.5, 6)
    return {
        "protection": protection,
        "disruption": disruption,
        "schedule_delta": schedule_delta,
        "trend": trend,
    }


def _validate_evidence_times(evidence_map: Dict[str, Any], gids: Iterable[str],
                             schedule_games: Dict[str, Dict[str, Any]],
                             cutoff: datetime, window_start: datetime,
                             now: datetime) -> None:
    gids = list(gids)
    if set(evidence_map) != set(gids):
        raise AdapterError("evidence file must cover exactly the 16 game IDs")
    for gid in gids:
        row = evidence_map[gid]
        if not isinstance(row, dict):
            raise AdapterError(f"evidence row for {gid} must be an object")
        info = schedule_games[gid]
        expected = {info["away"], info["home"]}
        if set(row) != expected:
            raise AdapterError(f"evidence keys mismatch for {gid}")
        for team in expected:
            packet = row[team]
            trial.evidence(packet, gid, team, cutoff, window_start)
            if packet is None:
                continue
            def walk(value):
                if isinstance(value, dict):
                    for key, item in value.items():
                        if key in ("captured", "published", "stats_asof") and item is not None:
                            stamp = parse_utc(str(item))
                            if stamp > now:
                                raise AdapterError(f"{gid}/{team}: evidence timestamp is in the future")
                        walk(item)
                elif isinstance(value, list):
                    for item in value:
                        walk(item)
            walk(packet)


def compute_targets(targets: Sequence[Dict[str, Any]],
                    completed: Sequence[Dict[str, Any]],
                    weather_doc: Dict[str, Any],
                    team_stats: Dict[str, Any],
                    player_stats: Dict[Any, Any],
                    snap_counts: Dict[Any, Any],
                    injuries: Dict[Any, Any],
                    qb_totals: Dict[Tuple[str, str], Tuple[int, int]],
                    frozen_picks: Dict[str, int],
                    cutoff: datetime,
                    evidence_map: Optional[Dict[str, Any]] = None,
                    now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Compute all required Pareto features for the target games."""
    history = build_history(completed, qb_totals)
    window_start = cutoff - timedelta(hours=24)
    records: List[Dict[str, Any]] = []
    for target in targets:
        gid = str(target["game_id"])
        home, away = str(target["home"]), str(target["away"])
        freeze = parse_utc(str(target["wednesday_freeze_utc"]))
        if freeze != cutoff:
            raise AdapterError(f"{gid}: Wednesday freeze does not equal the pilot cutoff")
        snapshot = r21.build_wednesday_features(
            target, completed, weather_doc, team_stats, player_stats, snap_counts, injuries
        )
        if snapshot.get("weather_rejected_future"):
            raise AdapterError(f"{gid}: weather evidence is stale or future-dated")
        rec = live_predict.predict_snapshot(snapshot, cutoff_mode="wednesday_1100_et")
        if rec.get("status") != "RESEARCH_ONLY":
            raise AdapterError(f"{gid}: engine returned unexpected status {rec.get('status')!r}")
        ev = rec.get("evidence_timestamps") or {}
        if ev.get("all_evidence_before_cutoff") is not True:
            raise AdapterError(f"{gid}: evidence timestamp audit failed")
        if (rec.get("causal_audit") or {}).get("violations"):
            raise AdapterError(f"{gid}: causal audit violations present")
        if gid not in frozen_picks:
            raise AdapterError(f"{gid}: frozen Model B pick is missing")
        frozen_b = int(frozen_picks[gid])
        margin = round(float(rec["signed_margins"]["model_b"]), 2)
        reproduced_b = 1 if margin >= 0 else 0
        if reproduced_b != frozen_b:
            raise AdapterError(
                f"{gid}: frozen Model B pick disagrees with pregame Model B margin; refusing to substitute"
            )
        fo = 1 if rec["picks"]["b_fo"] == home else 0
        so = 1 if rec["picks"]["b_so"] == home else 0
        static = static_features(history, str(target["season"]), home, away, freeze)
        adj = (rec.get("adjustments") or {}).get("first_order") or {}
        if frozen_b == fo:
            matchup = 0.0
            rest = 0.0
        else:
            matchup = float(adj.get("matchup", 0.0))
            rest = float(adj.get("rest", 0.0))
        direction = 2 * fo - 1
        switch = direction * matchup >= 1.5 and direction * rest >= 0
        select = fo if switch else frozen_b
        selector_pick = (rec.get("research_selector") or {}).get("pick")
        if selector_pick not in (home, away):
            raise AdapterError(f"{gid}: pinned selector did not return a valid pick")
        selector_vote = 1 if selector_pick == home else 0
        if selector_vote != select:
            raise AdapterError(f"{gid}: Select rule disagrees with pinned selector")
        features = {
            "B": int(frozen_b),
            "FO": int(fo),
            "SO": int(so),
            "Select": int(select),
            "margin": float(margin),
            "protection": float(static["protection"]),
            "disruption": float(static["disruption"]),
            "schedule_delta": float(static["schedule_delta"]),
            "trend": float(static["trend"]),
        }
        study.choose(features)  # fail closed on malformed feature vector
        if evidence_map is None:
            evidence = {away: None, home: None}
        else:
            evidence = {away: evidence_map[gid][away], home: evidence_map[gid][home]}
            if now is not None:
                _validate_evidence_times({gid: evidence_map[gid]}, [gid], {gid: {
                    "away": away, "home": home}}, cutoff, window_start, now)
        records.append({
            "game_id": gid,
            "kickoff_utc": iso_z(parse_utc(str(target["date"]))),
            "home": home,
            "away": away,
            "features": features,
            "matchup": float(matchup),
            "rest": float(rest),
            "evidence": evidence,
            "engine_missing": rec.get("missing_flags") or [],
            "weather_missing": bool(rec.get("missing_flags") and
                                    any("weather" in str(f) for f in rec.get("missing_flags", []))),
            "evidence_timestamps": ev,
        })
    return records


def _target_games_from_cache(games: Sequence[Dict[str, Any]],
                             schedule: Dict[str, Dict[str, Any]], week: int,
                             cutoff: datetime) -> List[Dict[str, Any]]:
    by_id = {}
    for game in games:
        gid = str(game["game_id"])
        if int(game["season"]) == 2026 and int(game["week"]) == week:
            by_id[gid] = game
    targets = []
    for gid, info in sorted(schedule.items()):
        game = by_id.get(gid)
        if game is None:
            raise AdapterError(f"cache schedule is missing Week {week} game {gid}")
        kick = parse_utc(str(game["date"]))
        if kick != info["kickoff"]:
            raise AdapterError(f"cache kickoff mismatch for {gid}")
        if parse_utc(str(game["wednesday_freeze_utc"])) != cutoff:
            raise AdapterError(f"unexpected Wednesday freeze for {gid}")
        if game.get("home_score") not in (None, "") or game.get("away_score") not in (None, ""):
            raise AdapterError(f"{gid}: target game already has an outcome; adapter requires a pregame cache")
        targets.append(game)
    return targets


def verify_prior_week_complete(games: Sequence[Dict[str, Any]], week: int,
                               cutoff: datetime) -> Dict[str, Any]:
    """Require the full prior regular-season week with scores complete before cutoff."""
    prior_week = week - 1
    prior = [g for g in games if int(g["season"]) == 2026 and int(g["week"]) == prior_week]
    if len(prior) != 16:
        raise AdapterError(f"cache must contain exactly 16 games for 2026 Week {prior_week}")
    teams = set()
    for game in prior:
        gid = str(game["game_id"])
        home, away = str(game["home"]), str(game["away"])
        if game.get("home_score") in (None, "") or game.get("away_score") in (None, ""):
            raise AdapterError(f"{gid}: prior Week {prior_week} score is missing; fresh cache required")
        kickoff = parse_utc(str(game["date"]))
        if kickoff + timedelta(minutes=195) >= cutoff:
            raise AdapterError(f"{gid}: prior Week {prior_week} game is not complete before cutoff")
        if home == away or home in teams or away in teams:
            raise AdapterError(f"{gid}: duplicate team in prior Week {prior_week}")
        teams.update([home, away])
    if teams != set(TEAM_NAME_TO_ABBR.values()):
        raise AdapterError(f"prior Week {prior_week} does not cover all 32 teams exactly once")
    return {"week": prior_week, "games": 16, "all_scored": True, "teams": 32}


def build_live_inputs(schedule_path: Path, independent_schedule_path: Path,
                      frozen_b_path: Path, cache_dir: Path, weather_cache_path: Path,
                      now: datetime, week: int = 16, evidence_path: Optional[Path] = None,
                      require_cache_window: bool = True) -> Dict[str, Any]:
    """Build validated slate/feed objects and a provenance report without writing."""
    if now.tzinfo is None:
        raise AdapterError("now must be timezone-aware")
    window_start, cutoff = pilot_window(week)
    if not (window_start <= now < cutoff):
        raise AdapterError(
            f"lock window is not open: now={iso_z(now)} start={iso_z(window_start)} cutoff={iso_z(cutoff)}"
        )
    schedule_doc = verify_schedule(schedule_path, independent_schedule_path, 2026, week)
    if schedule_doc["status"] != "VERIFIED":
        raise AdapterError("independent schedule verification failed")
    schedule = {g["game_id"]: dict(g) for g in schedule_doc["games"]}
    # make sure the schedule dict carries parsed kickoffs and names
    for gid, info in schedule.items():
        info["kickoff"] = parse_utc(info["kickoff_utc"])
    cache_info = verify_cache_manifest(cache_dir, now, window_start, require_window=require_cache_window)
    frozen = load_frozen_model_b(frozen_b_path, schedule, week, cutoff, now)
    weather_path = Path(weather_cache_path)
    expected_weather = (Path(cache_dir) / cache_info["weather_file"]).resolve()
    if weather_path.resolve() != expected_weather:
        raise AdapterError(
            "weather snapshot must be the hash-verified cache weather file: " + str(expected_weather)
        )
    weather_doc = load_weather_document(
        weather_path, schedule, cutoff, window_start=window_start, now=now,
    )
    weather_sha = sha256_file(weather_path)
    games = r21.load_research_games(cache_dir)
    prior_week_info = verify_prior_week_complete(games, week, cutoff)
    targets = _target_games_from_cache(games, schedule, week, cutoff)
    completed = [
        g for g in games
        if g.get("home_score") not in (None, "") and g.get("away_score") not in (None, "")
    ]
    team_stats = prep.load_team_stats(cache_dir, r21.SEASONS)
    player_stats = prep.load_player_stats(cache_dir, r21.SEASONS)
    snap_counts = prep.load_snap_counts(cache_dir, r21.SEASONS)
    injuries = prep.load_injuries(cache_dir, r21.SEASONS)
    qb_totals = load_player_sack_totals(cache_dir, r21.SEASONS)
    evidence_map = None
    if evidence_path is not None:
        evidence_map = load_json_unique(evidence_path, "reviewed evidence file")
        if not isinstance(evidence_map, dict):
            raise AdapterError("evidence file must contain a game mapping")
        _validate_evidence_times(evidence_map, schedule.keys(), schedule, cutoff, window_start, now)
    records = compute_targets(
        targets, completed, weather_doc, team_stats, player_stats, snap_counts, injuries,
        qb_totals, frozen["picks"], cutoff, evidence_map=evidence_map, now=now,
    )
    captured = iso_z(now)
    slate = {
        "week": week,
        "games": {rec["game_id"]: rec["kickoff_utc"] for rec in records},
        "source": "approved ESPN schedule snapshot sha256:" + schedule_doc["espn_schedule_sha256"],
        "captured": captured,
    }
    feed = {}
    for rec in records:
        feed[rec["game_id"]] = {
            "features": rec["features"],
            "matchup": rec["matchup"],
            "rest": rec["rest"],
            "captured": captured,
            "evidence": rec["evidence"],
        }
    # Dry-validate the exact trial.build contract without creating a lock.
    trial.build(slate, feed, now)
    report = {
        "adapter": "research-only Pareto 3.0 live input adapter",
        "status": "INPUTS_VALIDATED",
        "warning": "Research only. NO BET. Synthetic or retrospective inputs are never real pilot inputs.",
        "week": week,
        "window_start": iso_z(window_start),
        "cutoff": iso_z(cutoff),
        "captured": captured,
        "schedule": {
            "status": schedule_doc["status"],
            "espn_schedule_sha256": schedule_doc["espn_schedule_sha256"],
            "nflverse_schedule_sha256": schedule_doc["nflverse_schedule_sha256"],
            "game_count": schedule_doc["game_count"],
            "team_count": schedule_doc["team_count"],
            "games": schedule_doc["games"],
        },
        "frozen_model_b": {
            "kind": frozen["kind"],
            "status": frozen["status"],
            "frozen_at": frozen["frozen_at"],
            "sha256": frozen["sha256"],
            "file": frozen["file"],
            "picks": frozen["picks"],
        },
        "cache_manifest": cache_info,
        "prior_week": prior_week_info,
        "weather": {
            "file": str(weather_path),
            "sha256": weather_sha,
            "generated_at_utc": weather_doc.get("generated_at_utc"),
            "lead_days_by_game": {
                gid: weather_doc["games"][gid].get("lead_days") for gid in sorted(schedule)
            },
        },
        "games": [
            {
                "game_id": rec["game_id"],
                "home": rec["home"],
                "away": rec["away"],
                "kickoff_utc": rec["kickoff_utc"],
                "features": rec["features"],
                "matchup": rec["matchup"],
                "rest": rec["rest"],
                "engine_missing": rec["engine_missing"],
                "weather_missing": rec["weather_missing"],
                "evidence_timestamps": rec["evidence_timestamps"],
            }
            for rec in records
        ],
    }
    return {"slate": slate, "feed": feed, "report": report}


def write_live_inputs(out_dir: Path, result: Dict[str, Any]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    targets = [out_dir / "slate.json", out_dir / "feed.json", out_dir / "adapter_report.json"]
    if any(path.exists() for path in targets):
        raise AdapterError("refusing to overwrite existing adapter output")
    write_json_once(targets[0], result["slate"])
    write_json_once(targets[1], result["feed"])
    write_json_once(targets[2], result["report"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schedule", type=Path, required=True)
    parser.add_argument("--independent-schedule", type=Path, required=True)
    parser.add_argument("--frozen-b", type=Path, required=True)
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--weather-cache", type=Path, required=True)
    parser.add_argument("--evidence-file", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--week", type=int, default=16)
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    try:
        result = build_live_inputs(
            args.schedule, args.independent_schedule, args.frozen_b,
            args.cache_dir, args.weather_cache, now, args.week, args.evidence_file,
        )
        write_live_inputs(args.out_dir, result)
    except Exception as exc:
        print(json.dumps({"status": "REJECTED", "reason": str(exc)}, sort_keys=True))
        return 1
    print(json.dumps({
        "status": "INPUTS_VALIDATED",
        "week": args.week,
        "games": len(result["slate"]["games"]),
        "schedule_sha256": result["report"]["schedule"]["espn_schedule_sha256"],
        "frozen_model_b_sha256": result["report"]["frozen_model_b"]["sha256"],
        "out_dir": str(args.out_dir),
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
