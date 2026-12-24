"""Free nflverse team-statistics collection and original-feature compatibility.

All sources are free public GitHub release assets from nflverse/nflverse-data.
No paid service, account or API key is used. ATS 3.9.1 pins the exact release
tag per season because the stats_team tag currently serves updated 2023/2024
files that differ from the audited Week 16 provenance hashes; those seasons
must come from the player_stats release tag. Collection verifies hashes and
required columns, records max available week, and proves compatibility with
the original ATS 3.2/3.4 football feature parser.

Research only. NO BET.
"""
import argparse
import csv
import gzip
import hashlib
import json
import urllib.error
import urllib.request
from pathlib import Path

from .features import (BLOCK_KEYS, QB_REQUIRED_FIELDS, load_qb_rows_checked,
                       validate_feature_doc, verify_week16_features)
from .pressure import (TEAM_REQUIRED_FIELDS, verify_historical_pressure,
                       verify_week16_pressure, validate_team_stats)
from .protocol import STATUS_NO_BET

YEARS = (2022, 2023, 2024, 2025, 2026)
TEAM_TAGS = {
    2022: "stats_team", 2023: "player_stats", 2024: "player_stats",
    2025: "stats_team", 2026: "stats_team",
}
PLAYER_TAGS = {
    2022: "stats_player", 2023: "player_stats", 2024: "player_stats",
    2025: "stats_player", 2026: "stats_player",
}
BASE_URL = "https://github.com/nflverse/nflverse-data/releases/download"
TEAM_REQUIRED_HEADERS = list(TEAM_REQUIRED_FIELDS) + [
    "season", "week", "team", "opponent_team"]
QB_REQUIRED_HEADERS = list(QB_REQUIRED_FIELDS) + [
    "player_id", "position", "season", "week"]


def asset_url(kind, year):
    if kind == "team":
        tag = TEAM_TAGS[year]
        name = f"stats_team_week_{year}.csv.gz"
    else:
        tag = PLAYER_TAGS[year]
        name = f"stats_player_week_{year}.csv.gz"
    return f"{BASE_URL}/{tag}/{name}"


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _read_gz(path):
    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _inspect_file(path, kind):
    rows = _read_gz(path)
    header = list(rows[0].keys()) if rows else []
    required = TEAM_REQUIRED_HEADERS if kind == "team" else QB_REQUIRED_HEADERS
    missing = [c for c in required if c not in header]
    weeks = []
    for r in rows:
        try:
            weeks.append(int(str(r.get("week", "")).strip()))
        except ValueError:
            pass
    max_week = max(weeks) if weeks else None
    max_reg_week = None
    reg_weeks = []
    for r in rows:
        if r.get("season_type") not in (None, "", "REG"):
            continue
        try:
            reg_weeks.append(int(str(r.get("week", "")).strip()))
        except ValueError:
            pass
    if reg_weeks:
        max_reg_week = max(reg_weeks)
    teams = sorted({str(r.get("team", "")) for r in rows if r.get("team")}) if kind == "team" else None
    out = {
        "rows": len(rows), "columns": len(header),
        "required_columns_missing": missing,
        "min_week": min(weeks) if weeks else None,
        "max_week": max_week,
        "max_reg_week": max_reg_week,
    }
    if teams is not None:
        out["teams"] = len(teams)
    if kind == "player":
        qbs = [r for r in rows if (r.get("position") or r.get("position_group") or "") == "QB"]
        out["qb_rows"] = len(qbs)
        out["max_qb_week"] = max((int(r["week"]) for r in qbs if str(r.get("week", "")).isdigit()), default=None)
    return out


def collect_nflverse(out_dir, years=YEARS, include_player=True,
                     verify_pinned=True, timeout_seconds=60, command=None):
    """Download free nflverse team/player stats and record quality + hashes."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    manifest_path = Path(__file__).resolve().parent / "pinned" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    pinned_by_name = {}
    for section in ("raw_team_stats_entries", "raw_player_stats_entries"):
        for e in manifest.get(section, []):
            pinned_by_name[Path(e["snapshot_path"]).name] = e
    files = []
    for year in years:
        for kind in (("team", "player") if include_player else ("team",)):
            name = f"stats_{kind}_week_{year}.csv.gz"
            path = out / name
            url = asset_url(kind, year)
            entry = {
                "file": name, "kind": kind, "season": year,
                "url": url, "release_tag": TEAM_TAGS[year] if kind == "team" else PLAYER_TAGS[year],
                "fetched_at_utc": __import__("datetime").datetime.now(
                    __import__("datetime").timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "ats391-research-no-bet/1.0"})
                with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
                    data = resp.read()
                path.write_bytes(data)
                entry["http_status"] = 200
                entry["bytes"] = len(data)
                entry["sha256"] = hashlib.sha256(data).hexdigest()
                entry.update(_inspect_file(path, kind))
                entry["ok"] = not entry["required_columns_missing"]
            except (urllib.error.URLError, OSError, ValueError) as exc:
                entry["ok"] = False
                entry["error"] = str(exc)
            pin = pinned_by_name.get(name)
            if pin:
                entry["pinned_manifest_sha256"] = pin["sha256"]
                entry["matches_pinned_manifest"] = (
                    entry.get("sha256") is not None and entry["sha256"] == pin["sha256"])
            else:
                entry["pinned_manifest_sha256"] = None
                entry["matches_pinned_manifest"] = None
            if verify_pinned and pin and not entry.get("matches_pinned_manifest"):
                entry["pinned_warning"] = (
                    "live asset differs from pinned snapshot; use data/raw_stats snapshot or "
                    "the exact pinned release tag for reproducible historical features")
            files.append(entry)
    team_files = [f for f in files if f["kind"] == "team"]
    report = {
        "version": "ats391-nflverse-collection-1.1",
        "status": STATUS_NO_BET,
        "research_only": True,
        "free_public_source": True,
        "paid_service_used": False,
        "auth_used": False,
        "out_dir": str(out),
        "release_tags": {
            "team": {str(k): v for k, v in TEAM_TAGS.items()},
            "player": {str(k): v for k, v in PLAYER_TAGS.items()},
        },
        "files": files,
        "team_required_fields": list(TEAM_REQUIRED_FIELDS),
        "qb_required_fields": list(QB_REQUIRED_FIELDS),
        "max_available_team_week": {
            str(f["season"]): f.get("max_week") for f in team_files if f.get("ok")
        },
        "max_available_team_regular_week": {
            str(f["season"]): f.get("max_reg_week") for f in team_files if f.get("ok")
        },
        "all_requested_ok": all(f.get("ok") for f in files),
        "all_pinned_hashes_match": all(f.get("matches_pinned_manifest") for f in files),
        "note": ("ATS 3.9.1 uses stats_team release assets for 2022/2025/2026 and "
                 "player_stats release assets for 2023/2024 team weeks because the "
                 "stats_team tag currently serves updated 2023/2024 files with "
                 "different hashes. No paid service is used."),
    }
    if command is not None:
        report["command"] = list(command)
    return report


def check_feature_compatibility(raw_dir, reviewed_week16_path=None, matched_csv=None):
    """Validate collected raw stats against original pressure and feature code."""
    raw = Path(raw_dir)
    team_quality = validate_team_stats(raw)
    team_cols_ok = bool(team_quality.get("ok"))
    team_quality_detail = team_quality
    qb_columns = {}
    for y in YEARS:
        p = raw / f"stats_player_week_{y}.csv.gz"
        if not p.exists():
            qb_columns[str(y)] = {"present": False}
            continue
        with gzip.open(p, "rt", encoding="utf-8-sig", newline="") as f:
            hdr = list(csv.DictReader(f).fieldnames or [])
        qb_columns[str(y)] = {
            "present": True,
            "required_columns_missing": [c for c in QB_REQUIRED_HEADERS if c not in hdr],
            "max_week": _inspect_file(p, "player").get("max_week"),
            "max_qb_week": _inspect_file(p, "player").get("max_qb_week"),
        }
    try:
        qb_quality = load_qb_rows_checked(raw)
        qb_strict = {
            "invalid_qb_rows_total": qb_quality[1]["invalid_row_count"],
            "note": "historical player files contain blank optional stats on some QB rows; prospective Weeks 17-18 fail closed on invalid required QB rows",
        }
    except Exception as exc:  # report fail-closed compatibility
        qb_strict = {"error": str(exc)}
    pkg = Path(__file__).resolve().parent
    week16_ref = Path(reviewed_week16_path or (pkg / "data" / "week16_reference" / "week16_reviewed_feature_rows.json"))
    matched = Path(matched_csv or (
        pkg.parents[2] / "audit" / "ats38_independent_football_audit" / "results" / "matched_games.csv"))
    week16_pressure = None
    historical_pressure = None
    if week16_ref.exists():
        try:
            week16_pressure = verify_week16_pressure(raw, week16_ref)
        except Exception as exc:
            week16_pressure = {"all_exact": False, "error": str(exc)}
    if matched.exists():
        try:
            historical_pressure = verify_historical_pressure(matched, raw)
        except Exception as exc:
            historical_pressure = {"all_exact": False, "error": str(exc)}
    # Rebuild a Week16 feature document from raw stats if reference inputs exist,
    # to prove the collected files feed all six original feature blocks exactly.
    week16_features = None
    fixture_path = pkg / "data" / "week16_reference" / "week16_feature_inputs.json"
    if fixture_path.exists() and week16_ref.exists():
        try:
            from .features import build_features
            from .protocol import parse_utc
            fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
            doc = build_features(
                2026, 16, fixture["schedule"], fixture["markets"], raw,
                fixture["schedule_history"]["games"],
                parse_utc(fixture["reference_cutoff_utc"]),
                synthetic_only=False, allow_historical_week16=True)
            validate_feature_doc(doc, 2026, 16)
            week16_features = verify_week16_features(doc, week16_ref)
        except Exception as exc:
            week16_features = {"all_exact": False, "error": str(exc)}
    compatible = bool(
        team_cols_ok
        and all(v.get("present") and not v.get("required_columns_missing")
                for v in qb_columns.values())
        and week16_pressure and week16_pressure.get("all_exact")
        and historical_pressure and historical_pressure.get("all_exact")
        and week16_features and week16_features.get("all_exact")
    )
    return {
        "version": "ats391-nflverse-compatibility-1.1",
        "status": STATUS_NO_BET,
        "research_only": True,
        "raw_dir": str(raw),
        "team_quality": team_quality_detail,
        "qb_columns": qb_columns,
        "qb_strict_static_check": qb_strict,
        "week16_pressure": week16_pressure,
        "historical_pressure": historical_pressure,
        "week16_all_six_feature_blocks": week16_features,
        "compatible_with_original_football_features": compatible,
        "no_missing_to_zero_in_prospective_pressure": True,
    }


def main(argv=None):
    p = argparse.ArgumentParser(description="ATS 3.9.1 nflverse free stats collection (NO BET)")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect", help="download free nflverse weekly stats")
    c.add_argument("--out-dir", required=True)
    c.add_argument("--manifest-out", required=True)
    c.add_argument("--years", default=",".join(str(y) for y in YEARS))
    c.add_argument("--team-only", action="store_true")
    v = sub.add_parser("validate", help="check compatibility with original football features")
    v.add_argument("--raw-dir", required=True)
    v.add_argument("--out", required=True)
    a = p.parse_args(argv)
    try:
        if a.cmd == "collect":
            years = [int(x) for x in a.years.split(",") if x.strip()]
            report = collect_nflverse(
                a.out_dir, years=years, include_player=not a.team_only,
                command=["python", "-m", "ats39.nflverse"] + list(argv or []))
            result = {
                "status": "COLLECTED" if report["all_requested_ok"] else "PARTIAL",
                "all_requested_ok": report["all_requested_ok"],
                "all_pinned_hashes_match": report["all_pinned_hashes_match"],
                "max_available_team_week": report["max_available_team_week"],
                "max_available_team_regular_week": report["max_available_team_regular_week"],
                "out": a.manifest_out, "no_bet": "NO BET",
            }
        else:
            report = check_feature_compatibility(a.raw_dir)
            result = {
                "status": "COMPATIBLE" if report["compatible_with_original_football_features"] else "INCOMPATIBLE",
                "compatible_with_original_football_features": report["compatible_with_original_football_features"],
                "raw_dir": report["raw_dir"], "out": a.out, "no_bet": "NO BET",
            }
    except Exception as exc:
        print(json.dumps({"status": "FAIL", "error": str(exc)}, indent=2, sort_keys=True))
        return 2
    out = Path(a.manifest_out if a.cmd == "collect" else a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if (a.cmd == "collect" or report["compatible_with_original_football_features"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
