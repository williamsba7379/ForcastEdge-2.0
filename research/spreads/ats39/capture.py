"""Research-only prospective capture and immutable freeze for 2026 Weeks 17-18.

This module does not train models, fit coefficients or generate probabilities.
It accepts existing frozen model outputs, a documented pre-cutoff market
snapshot (document-level and per-game captured_at_utc required), the isolated
schedule reference, and raw team-week archives for the original 16-game
defensive-pressure feature. It validates timing, scope, market timestamps,
model list, side thresholds, strict pressure validity and missingness, then
writes an immutable bundle.

Exact command (from research/spreads):
  python -m ats39.capture freeze --season 2026 --week 17 \
    --schedule ats39/data/schedule_2026_weeks17_18.json \
    --market <in-window-market.json> \
    --frozen-output <existing-frozen-model-outputs.json> \
    --raw-stats-dir ats39/data/raw_stats \
    --source-commit <40-char-source-commit> \
    --out-dir <new-isolated-output-dir>
"""
import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from .market import MarketError, validate_market_doc, validate_market_roles
from .pins import load_manifest, sha256_file, verify_pin_manifest
from .pressure import build_pressure_for_games
from .protocol import (
    CAPTURE_MANIFEST_VERSION,
    FROZEN_INPUT_VERSION,
    FROZEN_OUTPUT_VERSION,
    MARKET_ROLES,
    MODELS,
    MODES,
    PATH_MODEL,
    ProtocolError,
    SEASON,
    STATUS_NO_BET,
    WEEKS,
    cutoff_utc,
    parse_utc,
    validate_scope,
    zulu,
)
from .schema import (
    SchemaError,
    implementation_manifest_sha256,
    schema_hashes,
    summarize_missing,
    validate_frozen_input,
    validate_frozen_output,
)

PACKAGE = Path(__file__).resolve().parent


class CaptureError(ValueError):
    pass


def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CaptureError("cannot read JSON " + str(path) + ": " + str(exc)) from exc


def _load_schedule(path, season, week):
    doc = _read_json(path)
    rows = doc.get("games") if isinstance(doc, dict) else None
    if not isinstance(rows, list):
        raise CaptureError("schedule file must contain a games list")
    selected = []
    seen = set()
    for g in rows:
        if not isinstance(g, dict):
            raise CaptureError("schedule game must be an object")
        if int(g.get("season", 0)) != season or int(g.get("week", 0)) != week:
            continue
        gid = str(g.get("game_id", ""))
        if gid in seen:
            raise CaptureError("duplicate schedule game_id: " + gid)
        seen.add(gid)
        for key in ("home", "away", "kickoff_utc"):
            if not isinstance(g.get(key), str) or not g[key]:
                raise CaptureError("schedule game missing " + key + ": " + gid)
        selected.append({
            "season": season, "week": week, "game_id": gid,
            "home": g["home"], "away": g["away"],
            "kickoff_utc": zulu(parse_utc(g["kickoff_utc"])),
        })
    if len(selected) != 16:
        raise CaptureError("schedule must contain exactly 16 games for season/week")
    selected.sort(key=lambda x: x["game_id"])
    return selected, doc


def _load_market(path, schedule_games, captured_at, cutoff, synthetic_only):
    doc = _read_json(path)
    try:
        normalized = validate_market_doc(
            doc, SEASON, int(schedule_games[0].get("week", 0)),
            schedule_games, cutoff, captured_at=captured_at,
            require_synthetic=bool(synthetic_only), require_role="late")
    except (MarketError, ProtocolError) as exc:
        raise CaptureError("market snapshot invalid: " + str(exc)) from exc
    return normalized["games"], doc, normalized

def _index_input_rows(doc):
    out = {}
    for key, models in (("predictions", MODELS), ("path_predictions", (PATH_MODEL,))):
        for row in doc[key]:
            k = (row["game_id"], row["model"], row["mode"])
            if k in out:
                raise CaptureError("duplicate input prediction row: " + str(k))
            out[k] = row
    return out


def _normalize_rows(doc, schedule_games, market_by_id, source_rows):
    predictions = []
    path_predictions = []
    for g in schedule_games:
        gid = g["game_id"]
        mkt = market_by_id[gid]
        q = None
        if mkt["market_status"] == "ok":
            q = (mkt["market_line"], mkt["home_price"], mkt["away_price"])
        for model, target in ((m, predictions) for m in MODELS):
            for mode in MODES:
                target.append(_normalize_one(gid, model, mode, source_rows.get((gid, model, mode)), q, mkt))
        for mode in MODES:
            path_predictions.append(_normalize_one(
                gid, PATH_MODEL, mode, source_rows.get((gid, PATH_MODEL, mode)), q, mkt))
    return predictions, path_predictions


def _normalize_one(gid, model, mode, src, q, market):
    if src is None:
        return {
            "game_id": gid, "model": model, "mode": mode,
            "p": None, "side": "MISSING", "status": STATUS_NO_BET,
            "missing_reason": "not_present_in_frozen_output",
        }
    p = src.get("p")
    side = src.get("side")
    if p is None:
        return {
            "game_id": gid, "model": model, "mode": mode,
            "p": None, "side": "MISSING", "status": STATUS_NO_BET,
            "missing_reason": src.get("missing_reason") or "null_p_in_frozen_output",
        }
    if p is False or p is True or not isinstance(p, (int, float)):
        raise CaptureError("non-numeric p for " + gid + " " + model + " " + mode)
    p = float(p)
    if not (0.0 <= p <= 1.0):
        raise CaptureError("p outside [0,1] for " + gid + " " + model + " " + mode)
    if side == "MISSING" or side not in ("HOME", "AWAY", "PASS"):
        raise CaptureError("present p requires HOME/AWAY/PASS side for " + gid + " " + model + " " + mode)
    if q is not None:
        from .pins import choose_side
        expected = choose_side(p, mode, q)
        if side != expected:
            raise CaptureError(
                "frozen side does not match locked threshold/price rule for "
                f"{gid} {model} {mode}: got {side}, expected {expected}")
    return {
        "game_id": gid, "model": model, "mode": mode,
        "p": p, "side": side, "status": STATUS_NO_BET,
        "missing_reason": None,
    }


def _copy_hashed(src_path, dest_path, role, bundle_dir):
    src = Path(src_path)
    if not src.is_file():
        raise CaptureError("source file missing: " + str(src_path))
    dest = Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)
    return {
        "role": role,
        "filename": str(dest.relative_to(bundle_dir)).replace("\\", "/"),
        "sha256": sha256_file(dest),
        "bytes": dest.stat().st_size,
    }


def freeze(
    season,
    week,
    schedule_path,
    market_path,
    frozen_output_path,
    raw_stats_dir,
    source_commit,
    out_dir,
    captured_at_utc=None,
    now_utc=None,
    synthetic_only=False,
    command=None,
    monday_path=None,
    early_path=None,
):
    """Validate and capture one week. Returns (frozen_doc, manifest_doc)."""
    validate_scope(season, week)
    cutoff = cutoff_utc(season, week)
    clock_overridden = captured_at_utc is not None or now_utc is not None
    if clock_overridden and not synthetic_only:
        raise CaptureError("clock overrides are allowed only for synthetic rehearsal")
    if not synthetic_only and (not monday_path or not early_path):
        raise CaptureError(
            "real capture requires --monday and --early market snapshots to "
            "enforce the original Monday/early/late timing sequence")
    if bool(monday_path) != bool(early_path):
        raise CaptureError("--monday and --early must be supplied together")
    now = parse_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
    captured = parse_utc(captured_at_utc) if captured_at_utc is not None else now
    if captured > now:
        raise CaptureError("captured_at_utc cannot be after now_utc")
    if captured >= cutoff:
        raise CaptureError("capture must occur strictly before the fixed cutoff")
    if now >= cutoff:
        raise CaptureError("capture process must finish strictly before the fixed cutoff")
    if not isinstance(source_commit, str) or len(source_commit) != 40 or any(
            c not in "0123456789abcdef" for c in source_commit):
        raise CaptureError("source_commit must be 40-char lowercase hex")
    out = Path(out_dir)
    if out.exists():
        raise CaptureError("output directory already exists; capture is immutable")
    out.mkdir(parents=True, exist_ok=False)

    pin_check = verify_pin_manifest()
    if not pin_check["all_ok"]:
        raise CaptureError("pinned implementation manifest verification failed")
    pin_sha = implementation_manifest_sha256()

    schedule_games, schedule_doc = _load_schedule(schedule_path, season, week)
    first_kickoff = min(parse_utc(g["kickoff_utc"]) for g in schedule_games)
    if captured >= first_kickoff:
        raise CaptureError("capture must occur before the first kickoff")

    market_by_id, market_doc, market_info = _load_market(
        market_path, schedule_games, captured, cutoff, synthetic_only)
    market_timing = None
    market_sequence_validated = False
    if monday_path and early_path:
        monday_doc = _read_json(monday_path)
        early_doc = _read_json(early_path)
        try:
            seq = validate_market_roles(
                {"monday": monday_doc, "early": early_doc, "late": market_doc},
                ("monday", "early", "late"), season, week, schedule_games,
                cutoff, captured_at=captured,
                require_synthetic=bool(synthetic_only))
        except (MarketError, ProtocolError) as exc:
            raise CaptureError("market timing sequence invalid: " + str(exc)) from exc
        market_timing = seq["timing"]
        market_sequence_validated = True
    input_doc = _read_json(frozen_output_path)
    try:
        validate_frozen_input(input_doc, season, week)
    except SchemaError as exc:
        raise CaptureError("frozen input invalid: " + str(exc)) from exc
    if input_doc["source_commit"] != source_commit:
        raise CaptureError("frozen input source_commit does not match --source-commit")
    schedule_ids = {g["game_id"] for g in schedule_games}
    for key in ("predictions", "path_predictions"):
        for row in input_doc[key]:
            if row["game_id"] not in schedule_ids:
                raise CaptureError("frozen input game_id not in schedule: " + row["game_id"])
    source_rows = _index_input_rows(input_doc)
    predictions, path_predictions = _normalize_rows(
        input_doc, schedule_games, market_by_id, source_rows)

    pressure_by_game = build_pressure_for_games(raw_stats_dir, schedule_games, prospective=True)
    games = []
    for g in schedule_games:
        gid = g["game_id"]
        mkt = market_by_id[gid]
        games.append({
            "game_id": gid, "home": g["home"], "away": g["away"],
            "kickoff_utc": g["kickoff_utc"],
            "market_status": mkt["market_status"],
            "market_line": mkt["market_line"],
            "home_price": mkt["home_price"],
            "away_price": mkt["away_price"],
            "market_captured_at_utc": mkt["captured_at_utc"],
            "pressure": pressure_by_game[gid],
        })
    missing = summarize_missing(games, predictions, path_predictions)

    sources_dir = out / "sources"
    input_sources = []
    input_sources.append(_copy_hashed(schedule_path, sources_dir / "schedule.json", "schedule", out))
    input_sources.append(_copy_hashed(market_path, sources_dir / "market.json", "market", out))
    if market_sequence_validated:
        input_sources.append(_copy_hashed(
            monday_path, sources_dir / "market_monday.json", "market_monday", out))
        input_sources.append(_copy_hashed(
            early_path, sources_dir / "market_early.json", "market_early", out))
    input_sources.append(_copy_hashed(
        frozen_output_path, sources_dir / "frozen_model_outputs.json", "frozen_model_outputs", out))
    raw_dir = Path(raw_stats_dir)
    raw_files = sorted(raw_dir.glob("stats_team_week_*.csv.gz")) if raw_dir.is_dir() else []
    for p in raw_files:
        input_sources.append(_copy_hashed(
            p, sources_dir / "raw_stats" / p.name, "raw_stats", out))
    if not raw_files:
        input_sources.append({
            "role": "raw_stats_missing",
            "filename": "sources/raw_stats_missing.txt",
            "sha256": hashlib.sha256(b"no raw stats available").hexdigest(),
            "bytes": 0,
        })
        (sources_dir / "raw_stats_missing.txt").write_bytes(b"")
    input_sources.sort(key=lambda x: (x["role"], x["filename"]))

    cmd = list(command) if command else ["python", "-m", "ats39.capture", "freeze"]
    doc = {
        "version": FROZEN_OUTPUT_VERSION,
        "season": season,
        "week": week,
        "status": STATUS_NO_BET,
        "research_only": True,
        "synthetic_only": bool(synthetic_only),
        "primary_validation_untouched": True,
        "original_2027_protocol_preserved": True,
        "no_2027": True,
        "path_separate": True,
        "market": {
            "document_timestamp_utc": market_info["document_timestamp_utc"],
            "source": market_info["source"],
            "role": market_info["role"],
        },
        "captured_at_utc": zulu(captured),
        "now_utc": zulu(now),
        "cutoff_utc": zulu(cutoff),
        "source_commit": source_commit,
        "implementation_manifest_sha256": pin_sha,
        "models": list(MODELS),
        "path_model": PATH_MODEL,
        "games": games,
        "predictions": predictions,
        "path_predictions": path_predictions,
        "missing": missing,
        "capture": {
            "command": cmd,
            "captured_at_utc": zulu(captured),
            "cutoff_utc": zulu(cutoff),
            "clock_overridden": bool(clock_overridden),
            "input_sources": input_sources,
            "schema_hashes": schema_hashes(),
            "market_sequence_validated": bool(market_sequence_validated),
            "market_timing": market_timing,
        },
    }
    try:
        validate_frozen_output(doc)
    except SchemaError as exc:
        raise CaptureError("captured document failed schema: " + str(exc)) from exc
    doc_text = json.dumps(doc, indent=2, sort_keys=True) + "\n"
    (out / "frozen_output.json").write_text(doc_text, encoding="utf-8")
    manifest = {
        "version": CAPTURE_MANIFEST_VERSION,
        "status": STATUS_NO_BET,
        "research_only": True,
        "synthetic_only": bool(synthetic_only),
        "season": season,
        "week": week,
        "captured_at_utc": zulu(captured),
        "now_utc": zulu(now),
        "cutoff_utc": zulu(cutoff),
        "clock_overridden": bool(clock_overridden),
        "source_commit": source_commit,
        "implementation_manifest_sha256": pin_sha,
        "frozen_output_sha256": sha256_file(out / "frozen_output.json"),
        "frozen_output_bytes": (out / "frozen_output.json").stat().st_size,
        "schema_hashes": schema_hashes(),
        "command": cmd,
        "input_sources": input_sources,
        "missing_counts": missing["counts"],
        "market_document_timestamp_utc": market_info["document_timestamp_utc"],
        "market_role": market_info["role"],
        "market_timestamp_required": True,
        "market_sequence_validated": bool(market_sequence_validated),
        "market_timing": market_timing,
        "model_pins": {
            m["name"]: {
                "family": m["family"],
                "feature_blocks": m["feature_blocks"],
                "path_separate": m["path_separate"],
            }
            for m in load_manifest()["models"]
        },
        "no_2027": True,
        "path_separate": True,
        "primary_validation_untouched": True,
        "original_2027_protocol_preserved": True,
        "no_model_training_performed": True,
    }
    (out / "capture_manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    lines = []
    for p in sorted(out.rglob("*")):
        if p.is_file() and p.name != "SHA256SUMS.txt":
            lines.append(f"{sha256_file(p)}  {p.relative_to(out).as_posix()}")
    (out / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return doc, manifest


def verify_bundle(bundle_dir):
    """Verify immutable hash sums, manifest link and schema for a captured bundle."""
    root = Path(bundle_dir)
    failures = []
    sums_path = root / "SHA256SUMS.txt"
    if not sums_path.is_file():
        return {"all_ok": False, "failures": ["SHA256SUMS.txt missing"]}
    listed = {}
    for line in sums_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        digest, rel = line.split("  ", 1)
        listed[rel] = digest
        fp = root / rel
        if not fp.is_file() or sha256_file(fp) != digest:
            failures.append("hash mismatch: " + rel)
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.name != "SHA256SUMS.txt":
            rel = p.relative_to(root).as_posix()
            if rel not in listed:
                failures.append("file not listed in SHA256SUMS.txt: " + rel)
    try:
        doc = json.loads((root / "frozen_output.json").read_text(encoding="utf-8"))
        manifest = json.loads((root / "capture_manifest.json").read_text(encoding="utf-8"))
        validate_frozen_output(doc)
        if manifest.get("frozen_output_sha256") != sha256_file(root / "frozen_output.json"):
            failures.append("manifest frozen_output_sha256 mismatch")
        if manifest.get("synthetic_only") != doc.get("synthetic_only"):
            failures.append("synthetic flag mismatch")
        if manifest.get("no_bet", "NO BET") != "NO BET" or doc.get("status") != "NO BET":
            failures.append("NO BET status mismatch")
    except Exception as exc:  # report fail-closed verification result
        failures.append("bundle validation error: " + str(exc))
    return {"all_ok": not failures, "failures": failures, "bundle": str(root)}


def main(argv=None):
    p = argparse.ArgumentParser(description="ATS 3.9 research-only prospective capture (NO BET)")
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("freeze", help="freeze one week of existing frozen football outputs")
    f.add_argument("--season", type=int, required=True)
    f.add_argument("--week", type=int, required=True)
    f.add_argument("--schedule", required=True)
    f.add_argument("--market", required=True, help="late market snapshot")
    f.add_argument("--monday", help="Monday market snapshot (required for real capture)")
    f.add_argument("--early", help="early market snapshot (required for real capture)")
    f.add_argument("--frozen-output", required=True)
    f.add_argument("--raw-stats-dir", required=True)
    f.add_argument("--source-commit", required=True)
    f.add_argument("--out-dir", required=True)
    f.add_argument("--captured-at", help="synthetic rehearsal clock override only")
    f.add_argument("--now", help="synthetic rehearsal clock override only")
    f.add_argument("--synthetic", action="store_true", help="mark synthetic rehearsal; not real evidence")
    a = p.parse_args(argv)
    if a.cmd == "freeze":
        command = ["python", "-m", "ats39.capture"] + list(sys.argv[1:] if argv is None else argv)
        try:
            doc, manifest = freeze(
                a.season, a.week, a.schedule, a.market, a.frozen_output,
                a.raw_stats_dir, a.source_commit, a.out_dir,
                captured_at_utc=a.captured_at, now_utc=a.now,
                synthetic_only=a.synthetic, command=command,
                monday_path=a.monday, early_path=a.early)
        except (CaptureError, SchemaError, ProtocolError, ValueError, OSError) as exc:
            print(json.dumps({"status": "FAIL", "error": str(exc)}, indent=2, sort_keys=True))
            return 2
        print(json.dumps({
            "status": "CAPTURED",
            "season": doc["season"], "week": doc["week"],
            "synthetic_only": doc["synthetic_only"],
            "frozen_output_sha256": manifest["frozen_output_sha256"],
            "missing_counts": manifest["missing_counts"],
            "no_bet": "NO BET",
        }, indent=2, sort_keys=True))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
