"""Synthetic ATS 4.0 evidence packages for Weeks 17-18 verifier tests.

All keys, receipts, evidence, predictions and archives are synthetic and
ephemeral. No real 2026 Week 17/18 lock, grade or bet is created. NO BET.
"""
from __future__ import annotations

import csv
import io
import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from ats34 import collector, evidence
from ats36 import binding as b36
from ats36 import reservation
from ats38 import hardening as h38
from ats40 import archive as archive40
from ats40 import operational, rehearsals
from ats40 import protocol as p40
from ats40.timeparse import parse_utc, zulu

ET = ZoneInfo("America/New_York")


def _write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, (dict, list)):
        data = json.dumps(data, indent=2, sort_keys=True) + "\n"
    if isinstance(data, str):
        path.write_text(data)
    else:
        path.write_bytes(data)
    return path


def _raw_schedule_rows(week):
    """Rows for Weeks 16-18, including market columns for the target week."""
    rows = []
    for wk in (16, 17, 18):
        games = rehearsals._synthetic_week_games(wk)
        for i, g in enumerate(games):
            kick = parse_utc(g["kickoff_utc"]).astimezone(ET)
            rows.append({
                "game_id": g["game_id"],
                "season": "2026", "game_type": "REG", "week": str(wk),
                "gameday": kick.strftime("%Y-%m-%d"),
                "gametime": kick.strftime("%H:%M"),
                "away_team": g["away"], "home_team": g["home"],
                "espn": str(910000 + wk * 100 + i),
                "spread_line": str(g["market_line"] if wk == week else 0.0),
                "home_spread_odds": str(g["home_price"] if wk == week else -110),
                "away_spread_odds": str(g["away_price"] if wk == week else -110),
            })
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return rows, buf.getvalue().encode("utf-8")


def _make_inputs(base, week, tsas, now_dt, lock_dt, open_dt, cutoff_dt):
    rows, raw_bytes = _raw_schedule_rows(week)
    store_root = Path(base) / "store"
    store = collector.CaptureStore(store_root)

    def fetcher(url, sid=None, raw=raw_bytes):
        if sid == "nfldata_games_raw":
            body = raw
            ctype = "text/csv"
        else:
            body = json.dumps({
                "synthetic": "ats40", "week": week,
                "warning": rehearsals.WARNING,
            }).encode()
            ctype = "application/json"
        return {"status": 200, "body": body,
                "headers": {"Content-Type": ctype}, "final_url": url}

    first_req = open_dt + timedelta(minutes=5)
    for i, sid in enumerate(collector.DEFAULT_CAPTURE_ORDER):
        req = first_req + timedelta(seconds=15 * i)
        store.capture(
            sid, url=f"https://example.test/ats40/{sid}",
            fetcher=lambda url, s=sid: fetcher(url, s),
            requested_at=req, retrieved_at=req + timedelta(seconds=2),
            cutoff=cutoff_dt)
    manifest = evidence.build_manifest(
        store_root, zulu(cutoff_dt), as_of_utc=zulu(lock_dt))
    evidence.validate_manifest(
        manifest, cutoff_utc=zulu(cutoff_dt), lock_time_utc=zulu(lock_dt),
        required=("market",), expected_classes=tuple(
            __import__("ats34.protocol", fromlist=["EVIDENCE_CLASSES"]).EVIDENCE_CLASSES),
        require_all_available=True)
    evidence.verify_manifest_against_store(
        store_root, manifest, cutoff_utc=zulu(cutoff_dt))
    captures = [json.loads(line) for line in
                (store_root / "captures.jsonl").read_text().splitlines()
                if line.strip()]
    late_capture = next(c for c in captures
                        if c.get("source_id") == "nfldata_games_raw")
    games_all = [r for r in rows if r["week"] == str(week)]
    games = rehearsals._synthetic_week_games(week)
    assert [r["game_id"] for r in games_all] == [g["game_id"] for g in games]
    schedule = [{
        "game_id": g["game_id"], "home": g["home"], "away": g["away"],
        "kickoff_utc": g["kickoff_utc"],
    } for g in games]
    schedule_sha = rehearsals._sha(schedule)
    reviewed_rows = [{"game_id": g["game_id"], "synthetic": True} for g in games]
    reviewed_doc = {"rows": reviewed_rows}
    reviewed_bytes = h38.canonical_json_bytes(reviewed_doc) + b"\n"
    feature_snapshot = {
        "rows": reviewed_rows,
        "evidence_manifest_sha256": manifest["manifest_sha256"],
    }
    predictions = []
    for model in p40.SECONDARY_MODELS:
        for mode in p40.MODES:
            for g in games:
                predictions.append({
                    "model": model, "mode": mode, "game_id": g["game_id"],
                    "p": 0.55, "side": "HOME" if mode == "full" else "PASS",
                })
    payload = {
        "version": p40.EXPECTED_LOCK_VERSION,
        "season": 2026, "week": week,
        "cutoff_utc": zulu(cutoff_dt), "locked_at_utc": zulu(lock_dt),
        "status": p40.NO_BET, "research_only": True,
        "synthetic_rehearsal": True, "primary_validation_untouched": True,
        "no_2027": True, "models": list(p40.SECONDARY_MODELS),
        "evidence_manifest_sha256": manifest["manifest_sha256"],
        "feature_snapshot_sha256": rehearsals._sha(feature_snapshot),
        "schedule_sha256": schedule_sha,
        "games": games, "predictions": predictions,
    }
    path_shadow = {
        "version": __import__("ats36.protocol",
                              fromlist=["PATH_SHADOW_VERSION"]).PATH_SHADOW_VERSION,
        "warning": rehearsals.WARNING,
        "season": 2026, "week": week,
        "model": __import__("ats36.protocol",
                            fromlist=["PATH_MODEL"]).PATH_MODEL,
        "status": p40.NO_BET, "research_only": True,
        "primary_validation_untouched": True,
        "original_2027_protocol_preserved": True,
        "predictions": [{
            "model": "path", "mode": mode, "game_id": g["game_id"],
            "p": 0.52, "side": "HOME" if mode == "full" else "PASS",
        } for mode in p40.MODES for g in games],
    }
    anchors = {}
    for t in tsas:
        anchors.update(t.anchors())
    return {
        "store_root": store_root, "manifest": manifest, "payload": payload,
        "path_shadow": path_shadow, "schedule": schedule, "anchors": anchors,
        "rows": rows, "raw_rows": [r for r in rows if r["week"] == str(week)],
        "late_capture": late_capture, "reviewed_doc": reviewed_doc,
        "reviewed_bytes": reviewed_bytes, "feature_snapshot": feature_snapshot,
        "now_dt": now_dt, "lock_dt": lock_dt, "open_dt": open_dt,
        "cutoff_dt": cutoff_dt,
    }


def _schedule_coverage(inputs, week, season=2026):
    rows = inputs["rows"]
    capture = inputs["late_capture"]
    week_entries = {}
    for wk in (16, 17, 18):
        wk_rows = [r for r in rows if r["week"] == str(wk)]
        games = []
        for r in wk_rows:
            local = datetime.fromisoformat(r["gameday"] + "T" + r["gametime"])
            local = local.replace(tzinfo=ET)
            kick = zulu(local.astimezone(timezone.utc))
            games.append({
                "game_id": r["game_id"], "away": r["away_team"],
                "home": r["home_team"], "espn_id": r["espn"],
                "gameday": r["gameday"], "gametime_et": r["gametime"],
                "kickoff_utc": kick,
            })
        games.sort(key=lambda g: g["game_id"])
        week_entries[f"week{wk}"] = {
            "week": wk, "game_count": 16, "unique_game_ids": 16,
            "unique_espn_ids": 16, "teams_count": 32,
            "game_ids": sorted(r["game_id"] for r in wk_rows),
            "espn_ids": sorted(r["espn"] for r in wk_rows),
            "first_kickoff_utc": min(g["kickoff_utc"] for g in games),
            "last_kickoff_utc": max(g["kickoff_utc"] for g in games),
            "games": games,
            "source_record_sha256": capture["record_sha256"],
            "source_retrieved_at_utc": capture["retrieved_at_utc"],
        }
    return {
        "version": "ats36-schedule-coverage-1.0", "season": season,
        "no_bet": p40.NO_BET, "research_only": True, "no_2027_season_rows": True,
        "schedule_snapshot_weeks_present": [15, 16],
        "schedule_snapshot_missing_weeks": [17, 18],
        "weeks_covered": [16, 17, 18], "total_games": 48,
        "unique_game_ids": 48, "unique_espn_ids": 48,
        "cross_week_ids_unique": True, "cross_week_espn_ids_unique": True,
        "isolated_coverage_prepared": True, "production_schedule_modified": False,
        **week_entries,
    }


def build_synthetic_package(package_root, roots_out, week, code_repo, dev_commit):
    """Build a complete synthetic package directory for a verifier test."""
    if week not in (17, 18):
        raise ValueError("synthetic package fixture supports Week 17 and Week 18")
    package = Path(package_root)
    roots_out = Path(roots_out)
    roots_out.mkdir(parents=True, exist_ok=True)
    with __import__("ats35.synthetic_tsa", fromlist=["SyntheticTSA"]).SyntheticTSA(
            f"pkg40_w{week}_tsa_a", f"Package W{week} Operator A") as tsa_a, \
         __import__("ats35.synthetic_tsa", fromlist=["SyntheticTSA"]).SyntheticTSA(
            f"pkg40_w{week}_tsa_b", f"Package W{week} Operator B") as tsa_b:
        tsas = [tsa_a, tsa_b]
        real_now = datetime.now(timezone.utc)
        now_dt = (real_now + timedelta(seconds=10)).replace(microsecond=0)
        lock_dt = now_dt - timedelta(minutes=5)
        open_dt = lock_dt - timedelta(hours=2)
        cutoff_dt = now_dt + timedelta(hours=6)
        inputs = _make_inputs(package / "_inputs", week, tsas, now_dt, lock_dt,
                              open_dt, cutoff_dt)
        payload = inputs["payload"]
        manifest = inputs["manifest"]
        path_shadow = inputs["path_shadow"]
        schedule = inputs["schedule"]
        anchors = inputs["anchors"]
        store_root = inputs["store_root"]
        now_s, lock_s = zulu(now_dt), zulu(lock_dt)
        open_s, cut_s = zulu(open_dt), zulu(cutoff_dt)
        _write(package / "artifacts/anchors/anchors.json",
               {"anchors": [anchors[aid] for aid in sorted(anchors)]})
        archive_root = package / "artifacts/archive"
        published = operational.publish_strict(
            archive_root, payload, manifest, path_shadow, cut_s, schedule,
            anchors, reservation.LocalFileRegistry(package / "_reg_primary"),
            f"synthetic-package-week-{week}",
            season=2026, week=week, now_utc=now_s, window_open_utc=open_s,
            official=False, evidence_store=store_root,
            preferred=[t.authority_id for t in tsas], retries=1,
            issuer=rehearsals.make_synthetic_issuer(tsas))
        path_pub = operational.publish_path_strict(
            package / "artifacts/path_archive", path_shadow, payload, manifest,
            cut_s, anchors,
            reservation.LocalFileRegistry(package / "_reg_path"),
            f"synthetic-package-path-{week}",
            season=2026, week=week, now_utc=now_s, window_open_utc=open_s,
            official=False, evidence_store=store_root,
            preferred=[t.authority_id for t in tsas], retries=1,
            issuer=rehearsals.make_synthetic_issuer(
                tsas, purpose=p40.PATH_TIMESTAMP_PURPOSE),
            warning="SYNTHETIC ATS 4.0 PACKAGE FIXTURE PATH. NO BET.")
        # Copy the store into the package artifacts store location.
        pkg_store = package / "artifacts/store"
        if pkg_store.exists():
            shutil.rmtree(pkg_store)
        shutil.copytree(store_root, pkg_store)
        week_rel = f"2026/week-{week:02d}"
        lock_path = archive_root / week_rel / "lock.json"
        lock_payload = json.loads(lock_path.read_text())
        lock_sha = published["lock_sha256"]
        shadow_sha = published["path_shadow_sha256"]
        model_versions = b36.model_versions()
        binding, binding_sha = archive40.build_binding(
            lock_payload, manifest, shadow_sha, model_versions)
        if binding_sha != published["binding_sha256"]:
            raise AssertionError("fixture binding mismatch with publication")
        manifest_lines = (archive_root / "archive_manifest.jsonl").read_text().splitlines()
        chain = archive40.verify_archive_manifest_chain(
            manifest_lines, expected_lock_sha256=lock_sha,
            expected_lock_path=f"{week_rel}/lock.json",
            expected_locked_at_utc=lock_payload["locked_at_utc"])
        work = package / "artifacts/work"
        _write(work / "evidence_manifest.json", manifest)
        _write(work / "binding.json",
               {"binding": binding, "binding_sha256": binding_sha})
        _write(work / "reviewed_feature_rows.json", inputs["reviewed_bytes"])
        feature_snapshot = inputs["feature_snapshot"]
        _write(work / "feature_snapshot.json", feature_snapshot)
        reviewed_path = work / "reviewed_feature_rows.json"
        provenance = {
            "development_commit": dev_commit,
            "feature_rows_sha256": h38.sha256_file(reviewed_path),
            "locked_pipeline_code_sha256":
                h38.locked_pipeline_hashes_from_git(code_repo, dev_commit),
            "flags": rehearsals.POLICY,
            "market_snapshots": {"late": {
                "sha256": inputs["late_capture"]["sha256"],
                "source_id": "nfldata_games_raw",
                "retrieved_at_utc": inputs["late_capture"]["retrieved_at_utc"],
            }},
            "synthetic_only": True,
        }
        _write(work / "feature_provenance.json", provenance)
        _write(work / "schedule.json", {"games": schedule})
        _write(work / "schedule_coverage.json",
               _schedule_coverage(inputs, week))
        _write(work / "published.json", {
            "written": {
                "lock_sha256": lock_sha,
                "path_shadow_sha256": shadow_sha,
                "binding_sha256": binding_sha,
                "bundle_sha256": published["bundle_sha256"],
            },
            "synthetic_rehearsal": True, **rehearsals.POLICY,
        })
        _write(work / "path_published.json", {
            "archive_sha256": path_pub["archive_sha256"],
            "binding_sha256": path_pub["binding_sha256"],
            "bundle_sha256": path_pub["bundle_sha256"],
            "synthetic_rehearsal": True, **rehearsals.POLICY,
        })
        _write(work / "verified.json", {
            "manifest_head_sha256": chain["head_sha256"],
            "verified_locks": [{"bundle_sha256": published["bundle_sha256"]}],
        })
        _write(work / "path_verified.json", {
            "archive_sha256": path_pub["archive_sha256"],
            "binding_sha256": path_pub["binding_sha256"],
            "timestamp_custody": {"bundle_sha256": path_pub["bundle_sha256"]},
        })
        # Remove the temporary inputs/registries after copying the store.
        shutil.rmtree(package / "_inputs", ignore_errors=True)
        shutil.rmtree(package / "_reg_primary", ignore_errors=True)
        shutil.rmtree(package / "_reg_path", ignore_errors=True)
        # Independent synthetic root certificates for verifier overrides.
        overrides = {}
        for t in tsas:
            dest = roots_out / f"{t.authority_id}.pem"
            shutil.copyfile(t.ca_cert, dest)
            overrides[t.authority_id] = str(dest)
        # Package SHA-256 manifest covers all files except itself.
        files = sorted(str(p.relative_to(package)) for p in package.rglob("*")
                       if p.is_file())
        manifest_path = package / "results/package_sha256.txt"
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text("".join(
            f"{h38.sha256_file(package / rel)}  {rel}\n" for rel in files))
        return {
            "package": str(package),
            "roots_out": str(roots_out),
            "root_overrides": overrides,
            "week": week,
            "lock_sha256": lock_sha,
            "binding_sha256": binding_sha,
            "path_archive_sha256": path_pub["archive_sha256"],
        }
