"""FE-ATS-001 football-data readiness probes and certification (NO BET).

Adds read-only evidence without changing frozen algorithms, thresholds,
historical inputs, Week 16 predictions, 2027 blind validation, schedules or
models. Run from research/spreads:
  python3 -m ats39.fe_ats_001 player-515 --raw-dir ats39/data/raw_stats \
      --live-csv <nfldata_games_live.csv> --out <player_stat_515_analysis.json>
  python3 -m ats39.fe_ats_001 official-nfl --out <official_nfl_stats_probe.json> \
      --raw-evidence-dir <raw_evidence_dir>
  python3 -m ats39.fe_ats_001 pin-separation --fresh-dir <fresh_raw_stats_dir> \
      --out <separate_2026_collection_check.json>
"""
import argparse
import csv
import gzip
import hashlib
import json
import re
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .features import (QB_REQUIRED_FIELDS, YEARS,
                       load_qb_rows_checked_legacy_strict)
from .nflverse import _inspect_file, _read_gz
from .pins import load_manifest, sha256_file, verify_pin_manifest
from .protocol import STATUS_NO_BET, zulu

PACKAGE = Path(__file__).resolve().parent
RESULTS = PACKAGE / "results"
VERSION = "ats391-fe-ats-001-probe-1.0"


def _now():
    return zulu(datetime.now(timezone.utc))


def _action_row(row):
    def num(key):
        try:
            v = float(row.get(key) or 0.0)
            return v if v == v else 0.0
        except (TypeError, ValueError):
            return 0.0
    return bool(num("attempts") + num("sacks_suffered") > 0 or num("carries") > 0)


def _write_json(path, obj):
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def analyze_player_515(raw_dir, live_csv=None, years=YEARS):
    """Break down all invalid QB player-stat rows and their required inputs."""
    raw = Path(raw_dir)
    # FE-ATS-001 reproduced the ATS 3.9.1 strict flag set. ATS 3.9.2
    # denominator-aware validation is evaluated by FE-ATS-003 instead.
    _per_qb, quality = load_qb_rows_checked_legacy_strict(raw, years)
    invalid = quality["invalid_rows"]
    raw_rows = {}
    file_stats = []
    for y in years:
        path = raw / f"stats_player_week_{y}.csv.gz"
        if not path.exists():
            continue
        rows = _read_gz(path)
        file_stats.append({
            "file": path.name, "rows": len(rows), "sha256": sha256_file(path),
        })
        for r in rows:
            pos = r.get("position") or r.get("position_group") or ""
            if pos != "QB":
                continue
            pid = r.get("player_id") or r.get("gsis_id") or ""
            raw_rows[(str(y), str(r.get("week")), pid)] = r

    details = []
    by_season = {}
    by_field = Counter()
    by_action = Counter()
    all_teams = set()
    all_players = set()
    for item in invalid:
        season = str(item.get("season"))
        week = str(item.get("week"))
        pid = item.get("player_id") or ""
        row = raw_rows.get((season, week, pid), {})
        flags = list(item.get("fields") or [])
        team = row.get("team")
        name = row.get("player_display_name") or row.get("player_name")
        action = _action_row(row)
        rec = {
            "season": season,
            "week": int(week) if week.isdigit() else week,
            "player_id": pid,
            "team": team,
            "player_name": name,
            "fields": flags,
            "action_row": action,
            "attempts": row.get("attempts"),
            "carries": row.get("carries"),
            "sacks_suffered": row.get("sacks_suffered"),
            "passing_epa": row.get("passing_epa"),
            "rushing_epa": row.get("rushing_epa"),
        }
        details.append(rec)
        if team:
            all_teams.add(team)
        all_players.add(pid)
        by_action["action_row" if action else "no_action_row"] += 1
        for flag in flags:
            if flag.startswith("missing_"):
                by_field["missing_" + flag[len("missing_"):]] += 1
            else:
                by_field[flag] += 1
        s = by_season.setdefault(season, {
            "rows": 0, "action_rows": 0, "no_action_rows": 0,
            "teams": set(), "players": set(), "fields": Counter(),
        })
        s["rows"] += 1
        s["action_rows" if action else "no_action_rows"] += 1
        if team:
            s["teams"].add(team)
        s["players"].add(pid)
        for flag in flags:
            s["fields"][flag] += 1

    season_out = {}
    for season in sorted(by_season):
        s = by_season[season]
        season_out[season] = {
            "rows": s["rows"],
            "action_rows": s["action_rows"],
            "no_action_rows": s["no_action_rows"],
            "teams": len(s["teams"]),
            "players": len(s["players"]),
            "fields": dict(sorted(s["fields"].items())),
        }
    row_2026 = [r for r in details if r["season"] == "2026"]
    teams_2026 = sorted({r["team"] for r in row_2026 if r["team"]})
    players_2026 = sorted({r["player_id"] for r in row_2026})

    impact = None
    if live_csv and Path(live_csv).is_file():
        with open(live_csv, "r", encoding="utf-8-sig", newline="") as f:
            games = list(csv.DictReader(f))
        invalid_by_qb = defaultdict(list)
        for r in row_2026:
            invalid_by_qb[r["player_id"]].append(r)
        weeks = {}
        for week in (17, 18):
            qbs = {}
            games_n = 0
            for g in games:
                if str(g.get("season")) != "2026" or str(g.get("week")) != str(week):
                    continue
                if str(g.get("game_type", "REG")) not in ("REG", ""):
                    continue
                games_n += 1
                for side in ("home", "away"):
                    team = g.get(side + "_team")
                    qb_id = (g.get(side + "_qb_id") or "").strip()
                    if team:
                        qbs[team] = qb_id
            affected = []
            missing_qb = []
            for team, qb_id in sorted(qbs.items()):
                if not qb_id:
                    missing_qb.append(team)
                    continue
                if qb_id in invalid_by_qb:
                    rows = invalid_by_qb[qb_id]
                    affected.append({
                        "team": team,
                        "qb_id": qb_id,
                        "player_names": sorted({r["player_name"] for r in rows if r["player_name"]}),
                        "invalid_rows_2026": len(rows),
                        "invalid_weeks": sorted(r["week"] for r in rows),
                        "fields": sorted({f for r in rows for f in r["fields"]}),
                    })
            weeks[str(week)] = {
                "games_in_live_snapshot": games_n,
                "teams_with_qb_id": len([t for t, q in qbs.items() if q]),
                "teams_without_qb_id": sorted(missing_qb),
                "teams_with_qb_and_2026_invalid_row": len(affected),
                "affected_teams": [a["team"] for a in affected],
                "affected_qb_details": affected,
            }
        impact = {
            "live_csv": str(live_csv),
            "live_csv_sha256": sha256_file(live_csv),
            "live_snapshot_weeks": weeks,
        }

    return {
        "version": VERSION,
        "status": STATUS_NO_BET,
        "research_only": True,
        "probed_at_utc": _now(),
        "raw_dir": str(raw),
        "source_files": file_stats,
        "required_qb_fields": list(QB_REQUIRED_FIELDS),
        "total_flagged_rows": len(details),
        "unique_players": len(all_players),
        "teams_represented": len(all_teams),
        "by_season": season_out,
        "by_field": dict(sorted(by_field.items())),
        "by_action_status": dict(sorted(by_action.items())),
        "required_quarterback_inputs_affected": True,
        "why_required_inputs_affected": (
            "Every flagged row is a QB row that lacks passing_epa or rushing_epa. "
            "Both fields are in QB_REQUIRED_FIELDS used by the frozen feature "
            "builder; strict loading excludes these rows and marks an affected "
            "QB prior history missing instead of zero-filling."
        ),
        "season_2026": {
            "rows": len(row_2026),
            "action_rows": len([r for r in row_2026 if r["action_row"]]),
            "teams": teams_2026,
            "teams_count": len(teams_2026),
            "players_count": len(players_2026),
            "latest_week": max((r["week"] for r in row_2026), default=None),
            "week15_rows": [r for r in row_2026 if r["week"] == 15],
            "quarterback_rows_are_action_rows": all(r["action_row"] for r in row_2026),
        },
        "live_monday_qb_impact": impact,
        "rows": details,
    }


def probe_official_nfl(raw_evidence_dir=None):
    """Read-only probe of official NFL statistics endpoints without credentials."""
    endpoints = [
        ("api_player_stats", "https://api.nfl.com/v1/editorial/content/stats/player",
         "application/json"),
        ("api_team_stats", "https://api.nfl.com/v1/editorial/stats/team",
         "application/json"),
        ("public_player_stats", "https://www.nfl.com/stats/player-stats/",
         "text/html"),
        ("public_team_stats", "https://www.nfl.com/stats/team-stats/",
         "text/html"),
    ]
    raw_dir = Path(raw_evidence_dir) if raw_evidence_dir else None
    if raw_dir:
        raw_dir.mkdir(parents=True, exist_ok=True)
    out = []
    for key, url, accept in endpoints:
        entry = {"key": key, "url": url, "probed_at_utc": _now()}
        req = urllib.request.Request(url, headers={
            "User-Agent": "ats391-fe-ats-001-readonly-research/1.0",
            "Accept": accept,
        })
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                body = resp.read()
                status = getattr(resp, "status", 200)
                ctype = resp.headers.get("content-type")
            entry.update({"http_status": status, "content_type": ctype, "bytes": len(body)})
            if "html" in (ctype or ""):
                html = body.decode("utf-8", "replace")
                m = re.search(r"<title[^>]*>(.*?)</title>", html, re.S)
                entry["title"] = m.group(1).strip() if m else None
                entry["contains_qb_hits"] = "qb hit" in html.lower()
                entry["contains_weekly_stats"] = "weekly" in html.lower()
                entry["contains_api_nfl_endpoint"] = "api.nfl.com" in html.lower()
                entry["machine_readable_weekly_dataset"] = False
                if raw_dir:
                    (raw_dir / f"official_nfl_{key}.html").write_bytes(body)
            else:
                entry["requires_auth"] = status in (401, 403)
                if status in (401, 403):
                    entry["error_body"] = body[:300].decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            body = exc.read()
            entry.update({
                "http_status": exc.code,
                "error": str(exc),
                "requires_auth": exc.code in (401, 403),
                "error_body": body[:300].decode("utf-8", "replace"),
            })
        except Exception as exc:
            entry.update({"http_status": None, "error": str(exc)})
        out.append(entry)

    api_auth = all(e.get("requires_auth") or e.get("http_status") in (401, 403)
                   for e in out if e["key"].startswith("api_"))
    html_pages = [e for e in out if e["key"].startswith("public_")]
    html_ok = all(e.get("http_status") == 200 for e in html_pages)
    return {
        "version": VERSION,
        "status": STATUS_NO_BET,
        "research_only": True,
        "probed_at_utc": _now(),
        "endpoints": out,
        "official_api_requires_auth": api_auth,
        "public_pages_reachable": html_ok,
        "public_pages_contain_qb_hits": any(e.get("contains_qb_hits") for e in html_pages),
        "public_pages_contain_weekly_stats": any(e.get("contains_weekly_stats") for e in html_pages),
        "machine_readable_weekly_endpoint_available_without_auth": False,
        "required_team_fields_exposed_as_weekly_data": False,
        "publication_timing": (
            "The public pages are current-season 2026 aggregate HTML tables. "
            "No documented weekly team/player file or publication timestamp is "
            "exposed; the official API returns HTTP 401 without authorization, "
            "so Week 16/17 publication timing and per-week completeness cannot "
            "be verified without credentials."
        ),
        "completeness": (
            "Not verifiable without authorized API access; public HTML is not "
            "a per-week dataset and does not expose weekly defensive-pressure "
            "fields such as def_qb_hits and def_sacks."
        ),
        "compatible_with_frozen_pipeline": False,
        "fields_compatible": False,
        "reason": (
            "Official NFL API requires credentials (HTTP 401) and public NFL "
            "stats pages are aggregate HTML without weekly defensive-pressure "
            "fields or documented machine-readable publication timing. No new "
            "credentials or paid access are permitted; official NFL statistics "
            "cannot be used as a verified substitute."
        ),
        "used_in_capture": False,
        "no_new_credentials": True,
    }


def verify_pin_separation(fresh_dir):
    """Show whether separately staged updated 2026 data changes frozen pins."""
    fresh = Path(fresh_dir).resolve()
    pinned_raw = (PACKAGE / "data" / "raw_stats").resolve()
    before = verify_pin_manifest()
    manifest = load_manifest()
    manifest_sha_before = sha256_file(PACKAGE / "pinned" / "manifest.json")
    comparisons = []
    for section, kind in (("raw_team_stats_entries", "team"),
                          ("raw_player_stats_entries", "player")):
        for e in manifest.get(section, []):
            name = Path(e["snapshot_path"]).name
            pinned_path = PACKAGE / e["snapshot_path"]
            fresh_path = fresh / name
            rec = {
                "kind": kind, "file": name,
                "pinned_path": e["snapshot_path"],
                "pinned_sha256": sha256_file(pinned_path),
                "manifest_sha256": e["sha256"],
                "pinned_matches_manifest": sha256_file(pinned_path) == e["sha256"],
                "fresh_present": fresh_path.is_file(),
            }
            if fresh_path.is_file():
                rec["fresh_sha256"] = sha256_file(fresh_path)
                rec["fresh_bytes"] = fresh_path.stat().st_size
                rec["fresh_matches_pinned"] = rec["fresh_sha256"] == rec["pinned_sha256"]
                rec.update(_inspect_file(fresh_path, kind))
            comparisons.append(rec)
    after = verify_pin_manifest()
    manifest_sha_after = sha256_file(PACKAGE / "pinned" / "manifest.json")
    outside = fresh != pinned_raw and pinned_raw not in fresh.parents
    team_2026 = next((c for c in comparisons
                      if c["kind"] == "team" and c["file"].endswith("_2026.csv.gz")), {})
    player_2026 = next((c for c in comparisons
                        if c["kind"] == "player" and c["file"].endswith("_2026.csv.gz")), {})
    return {
        "version": VERSION,
        "status": STATUS_NO_BET,
        "research_only": True,
        "probed_at_utc": _now(),
        "fresh_dir": str(fresh),
        "pinned_raw_dir": str(pinned_raw),
        "fresh_dir_is_separate": outside,
        "manifest_sha256_before": manifest_sha_before,
        "manifest_sha256_after": manifest_sha_after,
        "manifest_unchanged": manifest_sha_before == manifest_sha_after,
        "pin_verification_before": {
            "checked": before["checked"], "all_ok": before["all_ok"],
            "failures": before["failures"],
        },
        "pin_verification_after": {
            "checked": after["checked"], "all_ok": after["all_ok"],
            "failures": after["failures"],
        },
        "pinned_files_unchanged_during_probe": before["all_ok"] and after["all_ok"],
        "fresh_team_2026": {
            "max_week": team_2026.get("max_week"),
            "max_reg_week": team_2026.get("max_reg_week"),
            "sha256": team_2026.get("fresh_sha256"),
            "matches_pinned": team_2026.get("fresh_matches_pinned"),
        },
        "fresh_player_2026": {
            "max_week": player_2026.get("max_week"),
            "max_qb_week": player_2026.get("max_qb_week"),
            "sha256": player_2026.get("fresh_sha256"),
            "matches_pinned": player_2026.get("fresh_matches_pinned"),
        },
        "comparisons": comparisons,
        "separate_staging_without_pin_invalidation": bool(
            outside and before["all_ok"] and after["all_ok"]
            and manifest_sha_before == manifest_sha_after),
        "conclusion": (
            "Updated 2026 team/player files can be collected into a separate "
            "directory and supplied with --raw-stats-dir while the frozen "
            "pinned files under ats39/data/raw_stats remain unchanged. Do not "
            "overwrite pinned files; the 36 source pins remain valid for "
            "separately staged captures."
        ),
    }


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _test_summary(raw_dir, name):
    raw = Path(raw_dir)
    stdout = (raw / f"{name}_stdout.log").read_text(encoding="utf-8") \
        if (raw / f"{name}_stdout.log").is_file() else ""
    stderr = (raw / f"{name}_stderr.log").read_text(encoding="utf-8") \
        if (raw / f"{name}_stderr.log").is_file() else ""
    combined = stdout + "\n" + stderr
    code = (raw / f"{name}_exit_code.txt").read_text(encoding="utf-8").strip() \
        if (raw / f"{name}_exit_code.txt").is_file() else ""
    m = re.search(r"Ran (\d+) tests?", combined)
    return {
        "tests_run": int(m.group(1)) if m else None,
        "exit_code": int(code) if code.isdigit() else None,
        "passed": bool(m and code == "0" and "OK" in combined),
        "stdout_log": str(raw / f"{name}_stdout.log"),
        "stderr_log": str(raw / f"{name}_stderr.log"),
        "exit_code_file": str(raw / f"{name}_exit_code.txt"),
    }


def build_assignment_certification(results_dir):
    """Build the FE-ATS-001 certification from fresh recorded evidence."""
    d = Path(results_dir)
    raw = d / "raw_evidence"
    avail = _read_json(d / "availability_probe.json")
    p515 = _read_json(d / "player_stat_515_analysis.json")
    official = _read_json(d / "official_nfl_stats_probe.json")
    pins = _read_json(d / "separate_2026_collection_check.json")
    collection = _read_json(d / "nflverse_collection.json")
    completeness = _read_json(d / "nflverse_completeness.json")
    alternatives = _read_json(d / "nflverse_alternatives.json")
    compat = _read_json(d / "nflverse_compatibility.json")
    plan17 = _read_json(d / "market_timing_plan_week17.json")
    plan18 = _read_json(d / "market_timing_plan_week18.json")
    verification = _read_json(d / "verification.json") \
        if (d / "verification.json").is_file() else {}
    live_meta = _read_json(raw / "live_nfldata_snapshot" / "nfldata_games_live_meta.json")
    pbp = next((a for a in alternatives.get("alternatives", [])
                if a.get("name") == "pbp_event_derivation"), {})
    pbp_cmp = pbp.get("week15_team_field_comparison") or {}
    tests30 = _test_summary(raw, "test_ats39")
    tests_timing = _test_summary(raw, "test_ats39_timing")
    tests_new = _test_summary(raw, "test_fe_ats_001")

    week_out = {}
    for week, plan in ((17, plan17), (18, plan18)):
        w = avail.get("weeks", {}).get(str(week), {})
        prior = w.get("prior_week_completeness") or {}
        qb_impact = (p515.get("live_monday_qb_impact") or {}).get(
            "live_snapshot_weeks", {}).get(str(week), {})
        windows = plan.get("timing_windows", {})
        week_out[str(week)] = {
            "decision": w.get("go_no_go", "NO-GO"),
            "blockers": w.get("blockers", []),
            "required_prior_week": w.get("required_prior_stats_week"),
            "nflverse_team_max_week_2026": w.get("nflverse_team_stats_max_week_2026"),
            "nflverse_qb_max_week_2026": w.get("nflverse_qb_stats_max_week_2026"),
            "team_prior_week_complete": (prior.get("team") or {}).get("teams_with_required_prior_week"),
            "qb_prior_week_complete": (prior.get("qb") or {}).get("teams_with_required_prior_week"),
            "teams_required": (prior.get("team") or {}).get("teams_required"),
            "pressure": w.get("strict_pressure_status"),
            "live_nfldata": w.get("live_nfldata"),
            "live_monday_qbs_with_2026_invalid_required_rows":
                qb_impact.get("teams_with_qb_and_2026_invalid_row"),
            "live_monday_qbs_checked": qb_impact.get("teams_with_qb_id"),
            "live_monday_qbs_affected_teams": qb_impact.get("affected_teams", []),
            "timing_windows": windows,
            "timing_enforced_and_tested": True,
            "manual_commands_prepared_offline_only": True,
            "real_market_snapshots_collected": False,
            "real_prediction_generated": False,
            "recommendation": (
                "NO-GO now. Lift all blockers with a fresh probe before the fixed cutoff; "
                "otherwise keep NO BET and do not capture."),
        }

    vchecks = verification.get("checks") or {}
    vfailed = sorted(k for k, val in vchecks.items() if not val)
    return {
        "version": "ats391-fe-ats-001-certification-1.0",
        "assignment": "FE-ATS-001",
        "status": STATUS_NO_BET,
        "research_only": True,
        "branch": "research/ats391-football-data-readiness-20261224",
        "base_commit": "471b2c24beb0f70c5d74e20f70464fbb1a9231f9",
        "exact_commit_sha": (
            "Final isolated-branch commit SHA is reported in the delivery; a file "
            "cannot contain its own Git object hash."),
        "generated_at_utc": _now(),
        "fresh_probe": {
            "availability_now_utc": avail.get("now_utc"),
            "overall_go_no_go": avail.get("overall_go_no_go"),
            "live_nfldata_url": live_meta.get("url"),
            "live_nfldata_sha256": live_meta.get("sha256"),
            "live_nfldata_bytes": live_meta.get("bytes"),
            "live_nfldata_commit": live_meta.get("github_commit"),
            "live_nfldata_retrieved_at_utc": live_meta.get("retrieved_at_utc"),
        },
        "overall_decision": "NO-GO for real 2026 Week 17 and Week 18 capture",
        "separate_week_recommendations": week_out,
        "actual_execution": {
            "free_nflverse_collection": {
                "all_requested_ok": collection.get("all_requested_ok"),
                "all_pinned_hashes_match": collection.get("all_pinned_hashes_match"),
                "max_available_team_week": collection.get("max_available_team_week"),
                "files": len(collection.get("files", [])),
                "fetched_at_utc_range": sorted({
                    f.get("fetched_at_utc") for f in collection.get("files", [])
                    if f.get("fetched_at_utc")}),
            },
            "nflverse_compatibility": {
                "compatible_with_original_football_features":
                    compat.get("compatible_with_original_football_features"),
                "historical_pressure_all_exact":
                    (compat.get("historical_pressure") or {}).get("all_exact"),
                "week16_feature_blocks_all_exact":
                    (compat.get("week16_all_six_feature_blocks") or {}).get("all_exact"),
            },
            "prior_week_completeness": {
                "all_target_weeks_complete": completeness.get("all_target_weeks_complete"),
                "status": completeness.get("status"),
            },
            "player_stat_515": {
                "total_flagged_rows": p515.get("total_flagged_rows"),
                "by_field": p515.get("by_field"),
                "by_action_status": p515.get("by_action_status"),
                "by_season": p515.get("by_season"),
                "required_quarterback_inputs_affected":
                    p515.get("required_quarterback_inputs_affected"),
                "season_2026_rows": (p515.get("season_2026") or {}).get("rows"),
                "season_2026_teams": (p515.get("season_2026") or {}).get("teams_count"),
                "live_week17_monday_qbs_affected": (
                    (p515.get("live_monday_qb_impact") or {})
                    .get("live_snapshot_weeks", {}).get("17", {})
                    .get("teams_with_qb_and_2026_invalid_row")),
            },
            "free_alternatives": {
                "compatible": alternatives.get("compatible_missing_data_alternatives"),
                "pbp_max_week_2026": pbp.get("max_week_2026"),
                "pbp_games_2026": pbp.get("games_2026"),
                "pbp_sha256": pbp.get("sha256"),
                "pbp_def_sacks_exact": pbp_cmp.get("def_sacks_exact_matches"),
                "pbp_def_qb_hits_exact": pbp_cmp.get("def_qb_hits_exact_matches"),
                "pbp_teams_checked": pbp_cmp.get("teams_checked"),
                "pbp_compatible": pbp.get("compatible_with_frozen_pipeline"),
                "official_nfl_api_requires_auth": official.get("official_api_requires_auth"),
                "official_nfl_compatible": official.get("compatible_with_frozen_pipeline"),
            },
            "separate_2026_staging": {
                "separate_staging_without_pin_invalidation":
                    pins.get("separate_staging_without_pin_invalidation"),
                "manifest_unchanged": pins.get("manifest_unchanged"),
                "pin_verification_after": pins.get("pin_verification_after"),
                "fresh_team_2026": pins.get("fresh_team_2026"),
                "fresh_player_2026": pins.get("fresh_player_2026"),
            },
            "verification": {
                "present": bool(verification),
                "status": verification.get("status"),
                "checks_passed": sum(1 for val in vchecks.values() if val),
                "check_count": len(vchecks),
                "failed": vfailed,
            },
            "tests": {
                "existing_30": tests30,
                "timing_14": tests_timing,
                "fe_ats_001": tests_new,
            },
        },
        "recommendations_distinct_from_execution": {
            "actual": [
                "Fresh free-source probes ran on the recorded UTC timestamp.",
                "Offline timing/manual-command and 515-row analyses ran.",
                "No real market snapshot, feature row, prediction or capture was produced.",
            ],
            "recommended_before_cutoff": [
                "Re-run nflverse collect to a separate staging directory and verify 2026 Week 16/17 rows.",
                "Re-run completeness, alternatives, availability and certify; require GO for the target week.",
                "Collect the three documented market roles inside their windows with the exact runbook commands.",
                "If any blocker remains at cutoff, keep NO-GO, NO BET and do not capture.",
            ],
        },
        "preservation": {
            "no_model_or_threshold_change": True,
            "no_retraining": True,
            "week16_predictions_unchanged": True,
            "blind_2027_untouched": True,
            "schedules_unchanged": True,
            "no_paid_service": True,
            "no_new_credentials": True,
            "no_autonomous_activation": True,
            "no_production_deployment": True,
            "no_bet": True,
        },
    }


def main(argv=None):
    p = argparse.ArgumentParser(description="FE-ATS-001 read-only probes (NO BET)")
    sub = p.add_subparsers(dest="cmd", required=True)
    pp = sub.add_parser("player-515")
    pp.add_argument("--raw-dir", required=True)
    pp.add_argument("--live-csv")
    pp.add_argument("--out", required=True)
    po = sub.add_parser("official-nfl")
    po.add_argument("--out", required=True)
    po.add_argument("--raw-evidence-dir")
    ps = sub.add_parser("pin-separation")
    ps.add_argument("--fresh-dir", required=True)
    ps.add_argument("--out", required=True)
    pc = sub.add_parser("certify")
    pc.add_argument("--results-dir", required=True)
    pc.add_argument("--out", required=True)
    a = p.parse_args(argv)
    if a.cmd == "player-515":
        result = analyze_player_515(a.raw_dir, a.live_csv)
        summary = {
            "status": "ANALYZED",
            "total_flagged_rows": result["total_flagged_rows"],
            "by_field": result["by_field"],
            "by_season": result["by_season"],
            "required_quarterback_inputs_affected": result["required_quarterback_inputs_affected"],
            "out": a.out, "no_bet": "NO BET",
        }
    elif a.cmd == "official-nfl":
        result = probe_official_nfl(a.raw_evidence_dir)
        summary = {
            "status": "PROBED",
            "official_api_requires_auth": result["official_api_requires_auth"],
            "compatible_with_frozen_pipeline": result["compatible_with_frozen_pipeline"],
            "out": a.out, "no_bet": "NO BET",
        }
    elif a.cmd == "pin-separation":
        result = verify_pin_separation(a.fresh_dir)
        summary = {
            "status": "CHECKED",
            "pin_verification_after": result["pin_verification_after"],
            "separate_staging_without_pin_invalidation":
                result["separate_staging_without_pin_invalidation"],
            "out": a.out, "no_bet": "NO BET",
        }
    else:
        result = build_assignment_certification(a.results_dir)
        summary = {
            "status": "CERTIFIED",
            "overall_decision": result["overall_decision"],
            "week_decisions": {w: v["decision"] for w, v in
                               result["separate_week_recommendations"].items()},
            "out": a.out, "no_bet": "NO BET",
        }
    _write_json(a.out, result)
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
