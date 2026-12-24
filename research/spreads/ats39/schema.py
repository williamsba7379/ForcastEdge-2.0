"""Fail-closed validators for ATS 3.9 frozen-output files and input files.

No third-party dependency is used. The same rules are documented as JSON Schema
files under schemas/ for independent review.
"""
import json
import math
import re
from pathlib import Path

from .pins import choose_side, load_manifest, sha256_file
from .protocol import (
    ALL_MODELS,
    CUTOFFS_UTC,
    FROZEN_INPUT_VERSION,
    FROZEN_OUTPUT_VERSION,
    MARKET_ROLES,
    MODELS,
    MODES,
    PATH_MODEL,
    ProtocolError,
    SEASON,
    WEEKS,
    cutoff_utc,
    parse_utc,
    validate_scope,
    zulu,
)

PACKAGE = Path(__file__).resolve().parent
OUTPUT_SCHEMA_PATH = PACKAGE / "schemas" / "frozen_output.schema.json"
INPUT_SCHEMA_PATH = PACKAGE / "schemas" / "frozen_model_outputs_input.schema.json"
MARKET_SCHEMA_PATH = PACKAGE / "schemas" / "market_snapshot.schema.json"
FEATURE_SCHEMA_PATH = PACKAGE / "schemas" / "feature_rows.schema.json"
GAME_ID_RE = re.compile(r"^2026_(17|18)_([A-Z]{2,3})_([A-Z]{2,3})$")
HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


class SchemaError(ValueError):
    """Raised when a frozen output or frozen input fails validation."""


def _require(cond, message):
    if not cond:
        raise SchemaError(message)


def _is_number(value):
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(float(value))
    )


def _is_int(value):
    return not isinstance(value, bool) and isinstance(value, int)


def _require_timestamp(value, label):
    _require(isinstance(value, str) and "T" in value, label + " must be an ISO timestamp string")
    try:
        return parse_utc(value)
    except ProtocolError as exc:
        raise SchemaError(label + ": " + str(exc)) from exc


def _validate_game(game, season, week):
    _require(isinstance(game, dict), "game must be an object")
    gid = game.get("game_id")
    _require(isinstance(gid, str), "game_id must be a string")
    m = GAME_ID_RE.fullmatch(gid)
    _require(m is not None, "invalid or out-of-scope game_id: " + str(gid))
    _require(int(m.group(1)) == week, "game_id week mismatch: " + gid)
    _require(not gid.startswith("2027_"), "2027 season IDs are forbidden")
    away, home = m.group(2), m.group(3)
    _require(away != home, "away and home must differ: " + gid)
    _require(game.get("away") == away and game.get("home") == home,
             "away/home differ from game_id: " + gid)
    kick = _require_timestamp(game.get("kickoff_utc"), gid + " kickoff_utc")
    _require(kick.year in (2026, 2027), "kickoff outside allowed calendar: " + gid)
    if week == 17:
        _require(kick.year == 2026 or (kick.year == 2027 and kick.month == 1),
                 "Week 17 kickoff outside allowed calendar: " + gid)
    market_status = game.get("market_status")
    _require(market_status in ("ok", "missing"), gid + " market_status must be ok or missing")
    if market_status == "ok":
        line = game.get("market_line")
        _require(_is_number(line) and (2.0 * float(line)).is_integer(),
                 gid + " market_line must be a half-point or integer number")
        for key in ("home_price", "away_price"):
            val = game.get(key)
            _require(_is_int(val) and abs(val) >= 100,
                     gid + " " + key + " must be an American price integer with abs >= 100")
    else:
        _require(game.get("market_line") is None, gid + " missing market line must be null")
        _require(game.get("home_price") is None and game.get("away_price") is None,
                 gid + " missing market prices must be null")
    _require_timestamp(game.get("market_captured_at_utc"), gid + " market_captured_at_utc")
    _require(game["market_captured_at_utc"] != "", gid + " market_captured_at_utc required")
    pressure = game.get("pressure")
    _require(isinstance(pressure, dict), gid + " pressure must be an object")
    status = pressure.get("status")
    _require(status in ("ok", "missing"), gid + " pressure.status must be ok or missing")
    for key in ("games_used_home", "games_used_away"):
        val = pressure.get(key)
        _require(_is_int(val) and 0 <= val <= 16, gid + " pressure." + key + " must be 0..16")
    _require(isinstance(pressure.get("window_complete"), bool), gid + " pressure.window_complete bool")
    _require(pressure.get("window") == 16, gid + " pressure.window must be 16")
    if status == "ok":
        _require(_is_number(pressure.get("signed_pressure")), gid + " signed_pressure required")
        _require(_is_number(pressure.get("abs_pressure")), gid + " abs_pressure required")
        _require(abs(float(pressure["abs_pressure"]) - abs(float(pressure["signed_pressure"]))) <= 1e-12,
                 gid + " abs_pressure must equal abs(signed_pressure)")
        _require(pressure.get("window_complete") is True and pressure["games_used_home"] == 16
                 and pressure["games_used_away"] == 16,
                 gid + " ok pressure must have complete 16-game windows")
        _require(pressure.get("missing_reason") is None, gid + " ok pressure has no missing_reason")
    else:
        _require(pressure.get("signed_pressure") is None and pressure.get("abs_pressure") is None,
                 gid + " missing pressure values must be null")
        _require(isinstance(pressure.get("missing_reason"), str) and pressure["missing_reason"],
                 gid + " missing pressure requires missing_reason")
    return gid


def summarize_missing(games, predictions, path_predictions):
    core_by_game = {}
    path_by_game = {}
    for row in predictions:
        core_by_game.setdefault(row["game_id"], []).append(row)
    for row in path_predictions:
        path_by_game.setdefault(row["game_id"], []).append(row)
    missing_pressure = sorted(g["game_id"] for g in games if g["pressure"]["status"] == "missing")
    missing_market = sorted(g["game_id"] for g in games if g["market_status"] == "missing")
    any_missing = []
    for g in games:
        gid = g["game_id"]
        rows = core_by_game.get(gid, []) + path_by_game.get(gid, [])
        if any(r.get("p") is None for r in rows):
            any_missing.append(gid)
    missing_core = sum(1 for r in predictions if r.get("p") is None)
    missing_path = sum(1 for r in path_predictions if r.get("p") is None)
    return {
        "games_missing_pressure": missing_pressure,
        "games_missing_market": missing_market,
        "games_missing_any_prediction": sorted(any_missing),
        "missing_core_rows": missing_core,
        "missing_path_rows": missing_path,
        "missing_prediction_rows": missing_core + missing_path,
        "counts": {
            "captured_games": len(games),
            "core_prediction_rows": len(predictions),
            "path_prediction_rows": len(path_predictions),
            "missing_prediction_rows": missing_core + missing_path,
            "games_missing_pressure": len(missing_pressure),
            "games_missing_market": len(missing_market),
            "games_missing_any_prediction": len(any_missing),
        },
    }


def _validate_prediction_rows(rows, games_by_id, models, label):
    _require(isinstance(rows, list), label + " must be a list")
    expected = {(gid, model, mode) for gid in games_by_id for model in models for mode in MODES}
    seen = set()
    for row in rows:
        _require(isinstance(row, dict), label + " row must be an object")
        gid, model, mode = row.get("game_id"), row.get("model"), row.get("mode")
        _require(gid in games_by_id, label + " unknown game_id: " + str(gid))
        _require(model in models, label + " unknown model: " + str(model))
        _require(mode in MODES, label + " unknown mode: " + str(mode))
        key = (gid, model, mode)
        _require(key not in seen, label + " duplicate row: " + str(key))
        seen.add(key)
        _require(row.get("status") == "NO BET", label + " row status must be NO BET: " + str(key))
        p = row.get("p")
        side = row.get("side")
        _require(side in ("HOME", "AWAY", "PASS", "MISSING"),
                 label + " invalid side for " + str(key))
        if p is None:
            _require(side == "MISSING", label + " missing p requires side MISSING: " + str(key))
            _require(isinstance(row.get("missing_reason"), str) and row["missing_reason"],
                     label + " missing p requires missing_reason: " + str(key))
        else:
            _require(_is_number(p) and 0.0 <= float(p) <= 1.0,
                     label + " p must be in [0,1]: " + str(key))
            _require(side != "MISSING", label + " present p cannot have side MISSING: " + str(key))
            _require(row.get("missing_reason") in (None, ""),
                     label + " present p cannot have missing_reason: " + str(key))
            game = games_by_id[gid]
            if game["market_status"] == "ok":
                q = (float(game["market_line"]), game["home_price"], game["away_price"])
                expected_side = choose_side(float(p), mode, q)
                _require(side == expected_side,
                         f"{label} side {side!r} fails locked threshold/price rule for {key}; "
                         f"expected {expected_side!r} (p={p}, q={q})")
    _require(seen == expected,
             f"{label} incomplete grid: expected {len(expected)} rows, found {len(seen)}")
    return seen


def validate_frozen_output(doc, require_missing_summary=True):
    """Validate a captured frozen-output document and return game map."""
    _require(isinstance(doc, dict), "frozen output must be an object")
    _require(doc.get("version") == FROZEN_OUTPUT_VERSION, "wrong frozen output version")
    season, week = doc.get("season"), doc.get("week")
    validate_scope(season, week)
    _require(doc.get("status") == "NO BET", "frozen output status must be NO BET")
    for key in (
        "research_only",
        "primary_validation_untouched",
        "original_2027_protocol_preserved",
        "no_2027",
        "path_separate",
    ):
        _require(doc.get(key) is True, key + " must be true")
    _require(isinstance(doc.get("synthetic_only"), bool), "synthetic_only must be boolean")
    _require(doc.get("models") == list(MODELS), "models must be the exact four locked models")
    _require(doc.get("path_model") == PATH_MODEL, "path_model must be path")
    cutoff = _require_timestamp(doc.get("cutoff_utc"), "cutoff_utc")
    _require(cutoff == cutoff_utc(season, week), "cutoff_utc does not match fixed protocol cutoff")
    captured = _require_timestamp(doc.get("captured_at_utc"), "captured_at_utc")
    now = _require_timestamp(doc.get("now_utc"), "now_utc")
    _require(captured <= now, "captured_at_utc must not be after now_utc")
    _require(captured < cutoff and now < cutoff, "capture must finish strictly before cutoff")
    _require(isinstance(doc.get("source_commit"), str)
             and HEX40_RE.fullmatch(doc["source_commit"]) is not None,
             "source_commit must be a 40-char lowercase hex SHA")
    _require(isinstance(doc.get("implementation_manifest_sha256"), str)
             and HEX64_RE.fullmatch(doc["implementation_manifest_sha256"]) is not None,
             "implementation_manifest_sha256 must be a 64-char lowercase hex SHA")
    games = doc.get("games")
    _require(isinstance(games, list) and len(games) == 16,
             "games must contain exactly 16 games for the week")
    games_by_id = {}
    for g in games:
        gid = _validate_game(g, season, week)
        _require(gid not in games_by_id, "duplicate game_id: " + gid)
        games_by_id[gid] = g
    first_kickoff = min(parse_utc(g["kickoff_utc"]) for g in games)
    _require(captured < first_kickoff, "capture time must be before the first kickoff")
    market = doc.get("market")
    _require(isinstance(market, dict), "market provenance block required")
    _require(isinstance(market.get("source"), str) and market["source"].strip(),
             "market.source documentation required")
    _require(market.get("role") in MARKET_ROLES, "market.role must be monday, early or late")
    market_doc_ts = _require_timestamp(
        market.get("document_timestamp_utc"), "market.document_timestamp_utc")
    _require(market_doc_ts <= captured,
             "market document timestamp must not be after capture time")
    _require(market_doc_ts < cutoff,
             "market document timestamp must be before cutoff")
    for g in games:
        row_ts = parse_utc(g["market_captured_at_utc"])
        _require(row_ts <= market_doc_ts,
                 "market row timestamp is after market document timestamp: " + g["game_id"])
        _require(row_ts <= captured,
                 "market row timestamp is after capture time: " + g["game_id"])
        _require(row_ts < cutoff,
                 "market row timestamp must be before cutoff: " + g["game_id"])
        _require(row_ts < parse_utc(g["kickoff_utc"]),
                 "market row timestamp must be before kickoff: " + g["game_id"])
    predictions = doc.get("predictions")
    path_predictions = doc.get("path_predictions")
    _validate_prediction_rows(predictions, games_by_id, MODELS, "predictions")
    _validate_prediction_rows(path_predictions, games_by_id, (PATH_MODEL,), "path_predictions")
    computed_missing = summarize_missing(games, predictions, path_predictions)
    if require_missing_summary:
        _require(doc.get("missing") == computed_missing,
                 "missing summary does not match captured rows")
    capture = doc.get("capture")
    _require(isinstance(capture, dict), "capture metadata required")
    _require(isinstance(capture.get("command"), list) and capture["command"],
             "capture.command must be a non-empty list")
    _require(capture.get("captured_at_utc") == doc["captured_at_utc"],
             "capture.captured_at_utc mismatch")
    _require(capture.get("cutoff_utc") == doc["cutoff_utc"], "capture.cutoff_utc mismatch")
    _require(isinstance(capture.get("input_sources"), list) and capture["input_sources"],
             "capture.input_sources required")
    for src in capture["input_sources"]:
        _require(isinstance(src, dict) and isinstance(src.get("role"), str)
                 and isinstance(src.get("filename"), str)
                 and isinstance(src.get("sha256"), str)
                 and HEX64_RE.fullmatch(src["sha256"]) is not None
                 and _is_int(src.get("bytes")) and src["bytes"] >= 0,
                 "invalid capture.input_sources entry")
    return games_by_id


def validate_frozen_input(doc, expected_season, expected_week):
    """Validate an external frozen model-output input file (gaps allowed)."""
    _require(isinstance(doc, dict), "frozen input must be an object")
    _require(doc.get("version") == FROZEN_INPUT_VERSION,
             "frozen input version must be " + FROZEN_INPUT_VERSION)
    validate_scope(doc.get("season"), doc.get("week"))
    _require(doc.get("season") == expected_season and doc.get("week") == expected_week,
             "frozen input season/week mismatch")
    _require(isinstance(doc.get("source_commit"), str)
             and HEX40_RE.fullmatch(doc["source_commit"]) is not None,
             "frozen input source_commit must be 40-char lowercase hex")
    _require(doc.get("models") == list(MODELS), "frozen input models must be the exact four locked models")
    _require(doc.get("path_model") == PATH_MODEL, "frozen input path_model must be path")
    if "models" in doc and "path_model" in doc:
        _require(doc.get("path_research_only") is True,
                 "frozen input path_research_only must be true")
    if "no_2027" in doc:
        _require(doc["no_2027"] is True, "frozen input no_2027 must be true")
    for key, models in (("predictions", MODELS), ("path_predictions", (PATH_MODEL,))):
        rows = doc.get(key)
        _require(isinstance(rows, list), key + " must be a list")
        seen = set()
        for row in rows:
            _require(isinstance(row, dict), key + " row must be an object")
            gid, model, mode = row.get("game_id"), row.get("model"), row.get("mode")
            _require(isinstance(gid, str) and GAME_ID_RE.fullmatch(gid) is not None,
                     key + " invalid game_id: " + str(gid))
            _require(not gid.startswith("2027_"), "frozen input must not contain 2027 IDs")
            _require(int(gid[5:7]) == expected_week, key + " game_id week mismatch: " + gid)
            _require(model in models, key + " unknown model: " + str(model))
            _require(mode in MODES, key + " unknown mode: " + str(mode))
            key_tuple = (gid, model, mode)
            _require(key_tuple not in seen, key + " duplicate row: " + str(key_tuple))
            seen.add(key_tuple)
            _require(row.get("status", "NO BET") == "NO BET", key + " status must be NO BET")
            p, side = row.get("p"), row.get("side")
            _require(side in ("HOME", "AWAY", "PASS", "MISSING"),
                     key + " invalid side for " + str(key_tuple))
            if p is None:
                _require(side in ("MISSING", "PASS"),
                         key + " null p must have side MISSING or PASS: " + str(key_tuple))
            else:
                _require(_is_number(p) and 0.0 <= float(p) <= 1.0,
                         key + " p must be in [0,1]: " + str(key_tuple))
                _require(side != "MISSING", key + " present p cannot have side MISSING")
    return True


def schema_hashes():
    return {
        "frozen_output_schema_sha256": sha256_file(OUTPUT_SCHEMA_PATH),
        "frozen_input_schema_sha256": sha256_file(INPUT_SCHEMA_PATH),
        "market_snapshot_schema_sha256": sha256_file(MARKET_SCHEMA_PATH),
        "feature_rows_schema_sha256": sha256_file(FEATURE_SCHEMA_PATH),
    }


def implementation_manifest_sha256():
    return sha256_file(PACKAGE / "pinned" / "manifest.json")
