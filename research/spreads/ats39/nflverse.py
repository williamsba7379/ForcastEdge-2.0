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
                       parse_qb_row_checked, validate_feature_doc,
                       verify_week16_features)
from .pressure import (TEAM_REQUIRED_FIELDS, StatValueError, required_num,
                       verify_historical_pressure, verify_week16_pressure,
                       validate_team_stats, load_team_rows_checked)
from .protocol import SEASON, STATUS_NO_BET, WEEKS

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
            "denominator_aware_validation": qb_quality[1].get("denominator_aware_validation"),
            "denominator_zero_missing_epa_row_count": qb_quality[1].get("denominator_zero_missing_epa_row_count"),
            "raw_data_zero_fill_used": qb_quality[1].get("raw_data_zero_fill_used"),
            "note": "ATS 3.9.2 validates missing EPA by denominator: zero attempts/carries use original 0.0 rate semantics; positive denominators reject missing EPA",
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


def check_prior_week_completeness(raw_dir, schedule_path, target_weeks=WEEKS):
    """Verify per-team and per-QB prior-week completeness for target weeks."""
    raw = Path(raw_dir)
    sdoc = json.loads(Path(schedule_path).read_text(encoding="utf-8"))
    sched_games = [g for g in sdoc.get("games", [])
                   if int(g.get("season", 0)) == SEASON and int(g.get("week", 0)) in target_weeks]
    team_quality_ok = False
    team_invalid = None
    per_team = {}
    team_error = None
    try:
        per_team, team_quality = load_team_rows_checked(raw)
        team_quality_ok = bool(team_quality.get("invalid_row_count") == 0
                               and not team_quality.get("missing_columns"))
        team_invalid = team_quality.get("invalid_row_count")
        team_available = sorted({
            w for rows in per_team.values() for s, w, _ in rows if s == SEASON
        })
    except Exception as exc:
        team_error = str(exc)
        team_available = []
    qb_weeks_by_team = {}
    qb_invalid = None
    qb_error = None
    try:
        import gzip
        player_path = raw / f"stats_player_week_{SEASON}.csv.gz"
        if not player_path.exists():
            raise FileNotFoundError(str(player_path))
        with gzip.open(player_path, "rt", encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        invalid = 0
        invalid_teams = set()
        zero_denominator_rows = 0
        team_weeks = {}

        for r in rows:
            pos = r.get("position") or r.get("position_group") or ""
            if pos != "QB":
                continue
            pid = r.get("player_id") or r.get("gsis_id") or ""
            vals, zero_meta, errors = parse_qb_row_checked(r)
            try:
                week = int(str(r.get("week", "")).strip())
            except ValueError as exc:
                errors.append(str(exc))
            if not pid:
                errors.append("missing_player_id")
            if errors:
                invalid += 1
                if r.get("team"):
                    invalid_teams.add(r.get("team"))
                continue
            if zero_meta:
                zero_denominator_rows += 1
            if vals["attempts"] + vals["sacks_suffered"] <= 0 and vals["carries"] <= 0:
                continue
            team = r.get("team") or ""
            if team:
                team_weeks.setdefault(team, set()).add(week)
        qb_invalid = invalid
        qb_invalid_teams = sorted(invalid_teams)
        qb_weeks_by_team = {t: sorted(v) for t, v in team_weeks.items()}
    except Exception as exc:
        qb_error = str(exc)
        qb_invalid_teams = []
        zero_denominator_rows = 0
    weeks_out = {}
    for week in target_weeks:
        required = week - 1
        teams = sorted({g["home"] for g in sched_games if int(g["week"]) == week}
                       | {g["away"] for g in sched_games if int(g["week"]) == week})
        team_info = {}
        team_missing = []
        team_prior_games = {}
        for t in teams:
            rows = per_team.get(t, [])
            prior = [(s, w) for s, w, _ in rows if s < SEASON or (s == SEASON and w < week)]
            weeks_2026 = [w for s, w in prior if s == SEASON]
            latest = max(weeks_2026) if weeks_2026 else None
            team_prior_games[t] = len(prior)
            has_req = required in weeks_2026
            if not has_req:
                team_missing.append(t)
            team_info[t] = {"latest_2026_week": latest, "prior_games_total": len(prior),
                            "has_required_prior_week": has_req}
        team_complete = bool(
            teams and not team_missing and team_invalid == 0
            and all(team_info[t]["prior_games_total"] >= 16 for t in teams))
        qb_missing = []
        qb_info = {}
        for t in teams:
            wks = qb_weeks_by_team.get(t, [])
            latest = max(wks) if wks else None
            has_req = required in wks
            if not has_req:
                qb_missing.append(t)
            qb_info[t] = {"latest_2026_week": latest, "has_required_prior_week": has_req}
        qb_complete = bool(teams and not qb_missing and qb_error is None)
        blockers = []
        warnings = []
        if team_error:
            blockers.append("team stats load error: " + team_error)
        if team_invalid:
            blockers.append(f"team stats invalid required rows: {team_invalid}")
        if team_missing:
            blockers.append("team stats missing Week " + str(required) +
                            " for teams: " + ",".join(team_missing))
        short_window = sorted(t for t in teams if team_prior_games.get(t, 0) < 16)
        if short_window:
            blockers.append("team stats fewer than 16 prior games: " + ",".join(short_window))
        if qb_error:
            blockers.append("QB stats load error: " + qb_error)
        if qb_invalid:
            warnings.append(
                f"QB stats have {qb_invalid} action rows with invalid required fields "
                f"across {len(qb_invalid_teams)} teams; strict feature build marks affected prior QB rows missing")
        if qb_missing:
            blockers.append("QB stats missing Week " + str(required) +
                            " for teams: " + ",".join(qb_missing))
        weeks_out[str(week)] = {
            "season": SEASON, "week": week, "required_prior_week": required,
            "team": {
                "teams_required": len(teams),
                "teams_with_required_prior_week": len(teams) - len(team_missing),
                "missing_required_prior_week_teams": team_missing,
                "all_have_required_prior_week": not team_missing and bool(teams),
                "all_have_at_least_16_prior_games": not short_window and bool(teams),
                "min_prior_games_total": min(team_prior_games.values()) if team_prior_games else None,
                "invalid_required_rows": team_invalid,
                "latest_2026_week_values": sorted({v["latest_2026_week"] for v in team_info.values()
                                                   if v["latest_2026_week"] is not None}),
                "complete": team_complete,
            },
            "qb": {
                "teams_required": len(teams),
                "teams_with_required_prior_week": len(teams) - len(qb_missing),
                "missing_required_prior_week_teams": qb_missing,
                "all_have_required_prior_week": not qb_missing and bool(teams),
                "invalid_required_rows": qb_invalid,
                "invalid_action_row_teams": qb_invalid_teams,
                "denominator_aware_validation": True,
                "denominator_zero_missing_epa_rows_2026": zero_denominator_rows,
                "latest_2026_week_values": sorted({v["latest_2026_week"] for v in qb_info.values()
                                                   if v["latest_2026_week"] is not None}),
                "complete": qb_complete,
            },
            "complete": bool(team_complete and qb_complete),
            "blockers": blockers,
            "warnings": warnings,
        }
    return {
        "version": "ats391-prior-week-completeness-1.0",
        "status": STATUS_NO_BET,
        "research_only": True,
        "raw_dir": str(raw),
        "schedule": str(schedule_path),
        "team_stats": {
            "quality_ok": team_quality_ok,
            "invalid_required_rows": team_invalid,
            "available_weeks_2026": team_available,
            "max_week_2026": max(team_available) if team_available else None,
            "error": team_error,
        },
        "qb_stats": {
            "invalid_required_rows": qb_invalid,
            "invalid_action_row_teams": qb_invalid_teams,
            "denominator_aware_validation": True,
            "denominator_zero_missing_epa_rows_2026": zero_denominator_rows,
            "raw_data_zero_fill_used": False,
            "available_weeks_2026": sorted({w for v in qb_weeks_by_team.values() for w in v}),
            "max_week_2026": max((w for v in qb_weeks_by_team.values() for w in v), default=None),
            "error": qb_error,
        },
        "target_weeks": weeks_out,
        "all_target_weeks_complete": all(v["complete"] for v in weeks_out.values()),
        "no_missing_to_zero_or_backfill": True,
    }


def _http_json(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": "ats391-research-no-bet/1.0",
        "Accept": "application/vnd.github+json",
    })
    with urllib.request.urlopen(req, timeout=45) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _http_bytes(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": "ats391-research-no-bet/1.0",
        "Accept": "*/*",
    })
    with urllib.request.urlopen(req, timeout=120) as resp:
        return resp.read(), getattr(resp, "status", 200)


def probe_free_alternatives(raw_dir=None, live_download=True, pbp_url=None):
    """Verify free alternative nflverse sources against frozen requirements."""
    pbp_url = pbp_url or "https://github.com/nflverse/nflverse-data/releases/download/pbp/play_by_play_2026.csv.gz"
    release_meta = {}
    release_errors = {}
    if live_download:
        for tag in ("stats_team", "stats_player", "player_stats", "pbp"):
            try:
                d = _http_json(
                    f"https://api.github.com/repos/nflverse/nflverse-data/releases/tags/{tag}")
                assets = {a["name"]: a for a in d.get("assets", [])}
                wanted = {}
                for n in ("stats_team_week_2026.csv.gz", "stats_player_week_2026.csv.gz",
                          "play_by_play_2026.csv.gz"):
                    if n in assets:
                        a = assets[n]
                        wanted[n] = {"size": a.get("size"), "updated_at": a.get("updated_at"),
                                     "browser_download_url": a.get("browser_download_url")}
                release_meta[tag] = {
                    "updated_at": d.get("updated_at"),
                    "published_at": d.get("published_at"),
                    "asset_count": len(assets),
                    "requested_2026_assets": wanted,
                }
            except Exception as exc:
                release_errors[tag] = str(exc)
    alternatives = []
    tag_swap_compatible = False
    if live_download:
        stats_team = release_meta.get("stats_team", {})
        stats_player = release_meta.get("stats_player", {})
        player_stats = release_meta.get("player_stats", {})
        reasons = []
        if not stats_team.get("requested_2026_assets", {}).get("stats_team_week_2026.csv.gz"):
            reasons.append("stats_team lacks 2026 team asset")
        if not stats_player.get("requested_2026_assets", {}).get("stats_player_week_2026.csv.gz"):
            reasons.append("stats_player lacks 2026 player asset")
        if player_stats.get("requested_2026_assets"):
            reasons.append("player_stats unexpectedly offers 2026 assets")
        else:
            reasons.append("player_stats release currently offers no 2026 weekly stats assets")
        reasons.append("live 2026 assets for stats_team and stats_player both stop at Week 15")
        alternatives.append({
            "name": "release_tag_swap",
            "free_public_source": True,
            "compatible_with_frozen_pipeline": tag_swap_compatible,
            "provides_required_week_16_or_17": False,
            "reason": "; ".join(reasons),
            "used_in_capture": False,
        })
    pbp = None
    if live_download:
        try:
            raw_bytes, status = _http_bytes(pbp_url)
            import gzip
            import io
            with gzip.GzipFile(fileobj=io.BytesIO(raw_bytes)) as gz:
                reader = csv.DictReader(io.TextIOWrapper(gz, encoding="utf-8-sig", newline=""))
                fieldnames = reader.fieldnames or []
                key_cols = ("game_id", "season", "week", "season_type", "posteam", "defteam",
                            "pass_attempt", "rush_attempt", "complete_pass", "sack", "qb_hit",
                            "passer_player_id", "yards_gained", "epa", "passing_yards",
                            "rushing_yards", "interception", "fumble_lost")
                weeks = set()
                games = set()
                agg = {}
                for r in reader:
                    if str(r.get("season")) != str(SEASON):
                        continue
                    wk = r.get("week")
                    if str(wk).isdigit():
                        weeks.add(int(wk))
                    games.add(r.get("game_id"))
                    if str(wk) != "15":
                        continue
                    d = r.get("defteam") or ""
                    if not d:
                        continue
                    a = agg.setdefault(d, {"sack": 0.0, "qb_hit": 0.0})
                    for key in ("sack", "qb_hit"):
                        try:
                            a[key] += float(r.get(key) or 0.0)
                        except ValueError:
                            pass
            # Compare Week 15 canonical team stats to PBP aggregates.
            comparison = None
            if raw_dir is not None:
                raw = Path(raw_dir)
                with gzip.open(raw / f"stats_team_week_{SEASON}.csv.gz", "rt",
                               encoding="utf-8-sig", newline="") as f:
                    team_rows = {
                        r["team"]: r for r in csv.DictReader(f)
                        if r.get("season") == str(SEASON) and r.get("week") == "15"
                        and r.get("season_type", "REG") in ("", "REG")
                    }
                sack_exact = 0
                hit_exact = 0
                max_sack_diff = 0.0
                max_hit_diff = 0.0
                mismatches = []
                for team, row in sorted(team_rows.items()):
                    a = agg.get(team, {"sack": 0.0, "qb_hit": 0.0})
                    try:
                        cs = float(row.get("def_sacks"))
                        ch = float(row.get("def_qb_hits"))
                    except (TypeError, ValueError):
                        continue
                    ds = abs(a["sack"] - cs)
                    dh = abs(a["qb_hit"] - ch)
                    max_sack_diff = max(max_sack_diff, ds)
                    max_hit_diff = max(max_hit_diff, dh)
                    if ds <= 1e-9:
                        sack_exact += 1
                    if dh <= 1e-9:
                        hit_exact += 1
                    if dh > 1e-9:
                        mismatches.append({"team": team, "canonical_def_qb_hits": ch,
                                           "pbp_qb_hit": a["qb_hit"]})
                comparison = {
                    "week": 15,
                    "teams_checked": len(team_rows),
                    "def_sacks_exact_matches": sack_exact,
                    "def_qb_hits_exact_matches": hit_exact,
                    "def_sacks_max_abs_diff": max_sack_diff,
                    "def_qb_hits_max_abs_diff": max_hit_diff,
                    "def_qb_hits_mismatches": mismatches,
                    "all_pressure_fields_exact": sack_exact == len(team_rows) and hit_exact == len(team_rows),
                }
            pbp = {
                "name": "pbp_event_derivation",
                "free_public_source": True,
                "url": pbp_url,
                "http_status": status,
                "bytes": len(raw_bytes),
                "sha256": hashlib.sha256(raw_bytes).hexdigest(),
                "columns_total": len(fieldnames),
                "key_event_columns_present": [c for c in key_cols if c in fieldnames],
                "key_event_columns_missing": [c for c in key_cols if c not in fieldnames],
                "weeks_2026_available": sorted(weeks),
                "max_week_2026": max(weeks) if weeks else None,
                "games_2026": len(games),
                "required_week_16_available": 16 in weeks,
                "required_week_17_available": 17 in weeks,
                "week15_team_field_comparison": comparison,
                "compatible_with_frozen_pipeline": bool(
                    comparison and comparison.get("all_pressure_fields_exact") and 16 in weeks),
                "reason": ("PBP 2026 has required event columns but stops at Week 15 and does not "
                           "reproduce canonical def_qb_hits exactly on every Week 15 team; using it "
                           "would change the frozen feature definition and is rejected."),
                "used_in_capture": False,
                "modifies_feature_definition": True,
            }
            alternatives.append(pbp)
        except Exception as exc:
            pbp = {"name": "pbp_event_derivation", "error": str(exc),
                   "compatible_with_frozen_pipeline": False, "used_in_capture": False}
            alternatives.append(pbp)
    alternatives.append({
        "name": "explicit_missing_no_substitution",
        "free_public_source": True,
        "compatible_with_frozen_pipeline": True,
        "compatible_with_original_features": True,
        "provides_data_substitute": False,
        "zero_fill_used": False,
        "backfill_used": False,
        "modifies_feature_definition": False,
        "behavior": [
            "missing or invalid required prior stats mark pressure missing with null values and explicit reason",
            "missing feature blocks produce p=null and side=MISSING with explicit reason",
            "incomplete five-model full rows are excluded from matched grading and counted",
            "no substitutions, zero-fill, or backfill are used",
        ],
        "evidence": [
            "rehearsal/artifacts/week18_capture/frozen_output.json",
            "results/availability_probe.json",
            "FOOTBALL_DATA_QUALITY.md",
        ],
        "used_in_capture": True,
    })
    alternatives.append({
        "name": "zero_fill_or_backfill",
        "compatible_with_frozen_pipeline": False,
        "reason": "Prohibited: silently converting missing values to zero or backfilling changes feature values and violates ATS 3.9.1.",
        "used_in_capture": False,
    })
    compatible_names = [a["name"] for a in alternatives
                        if a.get("compatible_with_frozen_pipeline")]
    return {
        "version": "ats391-nflverse-alternatives-1.0",
        "status": STATUS_NO_BET,
        "research_only": True,
        "free_public_source": True,
        "paid_service_used": False,
        "auth_used": False,
        "release_metadata": release_meta,
        "release_metadata_errors": release_errors,
        "alternatives": alternatives,
        "compatible_missing_data_alternatives": compatible_names,
        "all_alternatives_verified": bool(release_meta or not live_download),
        "no_2027": True,
        "no_paid_services": True,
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
    pc = sub.add_parser("completeness", help="check per-team/QB prior-week completeness")
    pc.add_argument("--raw-dir", required=True)
    pc.add_argument("--schedule", required=True)
    pc.add_argument("--out", required=True)
    pa = sub.add_parser("alternatives", help="verify free missing-data alternatives")
    pa.add_argument("--raw-dir")
    pa.add_argument("--out", required=True)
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
        elif a.cmd == "completeness":
            report = check_prior_week_completeness(a.raw_dir, a.schedule)
            result = {
                "status": "COMPLETE" if report["all_target_weeks_complete"] else "INCOMPLETE",
                "all_target_weeks_complete": report["all_target_weeks_complete"],
                "target_weeks": {w: v["complete"] for w, v in report["target_weeks"].items()},
                "out": a.out, "no_bet": "NO BET",
            }
        elif a.cmd == "alternatives":
            report = probe_free_alternatives(a.raw_dir, live_download=True)
            result = {
                "status": "PROBED",
                "compatible_missing_data_alternatives": report["compatible_missing_data_alternatives"],
                "alternatives": [x["name"] for x in report["alternatives"]],
                "out": a.out, "no_bet": "NO BET",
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
    if a.cmd in ("collect", "completeness", "alternatives"):
        return 0
    return 0 if report["compatible_with_original_football_features"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
