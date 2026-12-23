#!/usr/bin/env python3
"""ATS 4.0 generalized evidence package verifier (Weeks 16-18).

Research only, NO BET. The verifier takes explicit season and week arguments,
builds archive/path/work paths for that week, recomputes bindings and manifest
chains, rejects timezone-naive timestamps, verifies actual RFC 3161 tokens
against independent roots, and rejects any unauthorized Path grading.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from ats34 import evidence as evidence34
from ats38 import hardening as h38
from ats39 import policy as policy39
from ats40 import archive as archive40
from ats40 import crypto, runtime
from ats40 import protocol as p40
from ats40.timeparse import TimestampError, parse_utc, validate_utc_fields, zulu

ROOT_FILES = {
    "freetsa": "freetsa_cacert.pem",
    "digicert": "digicert_root_g4.crt",
    "sectigo": "sectigo_usertrust.crt",
    "globalsign": "globalsign_root_r6.crt",
}
TEAM_ABBR = {
    "Arizona Cardinals": "ARI", "Atlanta Falcons": "ATL", "Baltimore Ravens": "BAL",
    "Buffalo Bills": "BUF", "Carolina Panthers": "CAR", "Chicago Bears": "CHI",
    "Cincinnati Bengals": "CIN", "Cleveland Browns": "CLE", "Dallas Cowboys": "DAL",
    "Denver Broncos": "DEN", "Detroit Lions": "DET", "Green Bay Packers": "GB",
    "Houston Texans": "HOU", "Indianapolis Colts": "IND", "Jacksonville Jaguars": "JAX",
    "Kansas City Chiefs": "KC", "Las Vegas Raiders": "LV", "Los Angeles Chargers": "LAC",
    "Los Angeles Rams": "LA", "Miami Dolphins": "MIA", "Minnesota Vikings": "MIN",
    "New England Patriots": "NE", "New Orleans Saints": "NO", "New York Giants": "NYG",
    "New York Jets": "NYJ", "Philadelphia Eagles": "PHI", "Pittsburgh Steelers": "PIT",
    "San Francisco 49ers": "SF", "Seattle Seahawks": "SEA", "Tampa Bay Buccaneers": "TB",
    "Tennessee Titans": "TEN", "Washington Commanders": "WAS",
}


class Report:
    def __init__(self):
        self.checks = []

    def add(self, name, ok, detail=None):
        self.checks.append({"name": name, "ok": bool(ok),
                            "detail": detail if detail is not None else None})
        return bool(ok)

    def run(self, name, fn, detail_fn=None):
        try:
            value = fn()
            self.add(name, True, detail_fn(value) if detail_fn else value)
            return value
        except Exception as exc:
            self.add(name, False, {"error": str(exc)})
            return None

    def summary(self):
        failed = [c for c in self.checks if not c["ok"]]
        return {
            "all_passed": not failed,
            "checks_total": len(self.checks),
            "checks_failed": len(failed),
            "checks_passed": len(self.checks) - len(failed),
            "failed_checks": failed,
        }

    def as_dict(self, extra=None):
        out = {
            "version": "ats40-package-verification-1.0",
            "verified_at_utc": zulu(datetime.now(timezone.utc)),
            "prospective_only": True,
            "retroactive_policy_application": False,
            "checks": self.checks,
            "summary": self.summary(),
        }
        if extra:
            out.update(extra)
        return out


def _run_openssl(args):
    proc = subprocess.run(["openssl"] + args, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE)
    if proc.returncode != 0:
        raise h38.VerificationError(
            "openssl failed: " + proc.stderr.decode(errors="replace")[:200])
    return proc.stdout


def prepare_root_pems(anchors, roots_dir, work_dir, overrides=None):
    overrides = overrides or {}
    roots = {}
    for anchor in anchors:
        aid = anchor["authority_id"]
        candidates = []
        if aid in overrides:
            candidates = [Path(overrides[aid])]
        elif roots_dir is not None:
            base = Path(roots_dir)
            candidates = [base / ROOT_FILES.get(aid, aid + ".pem"),
                          base / (aid + ".pem"), base / (aid + ".crt")]
        src = next((p for p in candidates if p.is_file()), None)
        if src is None:
            roots[aid] = {"pem": None, "der_sha256": None, "source": None,
                          "matches_pinned": False}
            continue
        raw = src.read_bytes()
        pem_path = Path(work_dir) / f"{aid}_independent_root.pem"
        if b"BEGIN CERTIFICATE" in raw:
            blocks = re.findall(
                rb"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----",
                raw, re.S)
            if not blocks:
                roots[aid] = {"pem": None, "der_sha256": None, "source": str(src),
                              "matches_pinned": False}
                continue
            pem_path.write_bytes(blocks[0] + b"\n")
        else:
            pem_path.write_bytes(_run_openssl(
                ["x509", "-inform", "DER", "-in", str(src), "-outform", "PEM"]))
        der = _run_openssl(["x509", "-in", str(pem_path), "-outform", "DER"])
        der_sha = h38.sha256_bytes(der)
        roots[aid] = {
            "pem": str(pem_path),
            "der_sha256": der_sha,
            "source": str(src),
            "matches_pinned": der_sha == anchor.get("root_der_sha256"),
        }
    return roots


def _load_csv_rows(path):
    raw = Path(path).read_bytes()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))


def _strict_parse(value, label):
    try:
        return parse_utc(value)
    except TimestampError as exc:
        raise h38.VerificationError(label + ": " + str(exc)) from exc


def _bounds_for_lock(lock, season, week):
    cfg = p40.week_config(season, week)
    if (lock.get("synthetic_only") is True or
            lock.get("synthetic_rehearsal") is True):
        open_s = lock.get("synthetic_window_open_utc")
        cut_s = lock.get("synthetic_window_cutoff_utc") or lock.get("cutoff_utc")
        if open_s is None or cut_s is None:
            raise h38.VerificationError(
                "synthetic lock missing complete synthetic window fields")
        return parse_utc(open_s), parse_utc(cut_s)
    return parse_utc(cfg["window_open_utc"]), parse_utc(cfg["cutoff_utc"])


def verify_live_package(package_root, roots_dir, code_repo, dev_commit,
                        policy=p40.HUMAN_REVIEW_POLICY, season=p40.SEASON,
                        week=p40.WEEK, live_repo=None, live_commit=None,
                        repro_dir=None, verify_openssl=True, root_overrides=None):
    """Independently verify an evidence package for a fixed 2026 week."""
    package = Path(package_root).resolve()
    report = Report()
    work_dir = Path(tempfile.mkdtemp(prefix="ats40_roots_"))
    try:
        try:
            season, week = int(season), int(week)
            p40.week_config(season, week)
        except (TypeError, ValueError) as exc:
            report.add("package.week_parameters", False, {"error": str(exc)})
            return report.as_dict({"season": season, "week": week,
                                   "human_review_policy": policy})
        week_rel = f"{season}/week-{week:02d}"
        archive_root = package / "artifacts/archive"
        path_archive_root = package / "artifacts/path_archive"
        store_root = package / "artifacts/store"

        def p(rel):
            return package / rel

        try:
            anchors_doc = h38.load_json(p("artifacts/anchors/anchors.json"))
            anchors = anchors_doc["anchors"]
            lock_path = archive_root / week_rel / "lock.json"
            shadow_path = archive_root / week_rel / "path_shadow.json"
            ts_path = archive_root / week_rel / "timestamps.json"
            path_archive_path = path_archive_root / week_rel / "path_archive.json"
            path_ts_path = path_archive_root / week_rel / "timestamps.json"
            lock_raw = lock_path.read_bytes()
            shadow_raw = shadow_path.read_bytes()
            ts_raw = ts_path.read_bytes()
            pa = h38.load_json(path_archive_path)
            pts_raw = path_ts_path.read_bytes()
            lock = json.loads(lock_raw)
            shadow = json.loads(shadow_raw)
            ts = json.loads(ts_raw)
            pts = json.loads(pts_raw)
            manifest_lines = (archive_root / "archive_manifest.jsonl").read_text().splitlines()
            manifest = h38.load_json(p("artifacts/work/evidence_manifest.json"))
            binding_doc = h38.load_json(p("artifacts/work/binding.json"))
            feature_snapshot = h38.load_json(p("artifacts/work/feature_snapshot.json"))
            reviewed_rows = h38.load_json(p("artifacts/work/reviewed_feature_rows.json"))
            prov = h38.load_json(p("artifacts/work/feature_provenance.json"))
            schedule_work = h38.load_json(p("artifacts/work/schedule.json"))
            schedule_cov = h38.load_json(p("artifacts/work/schedule_coverage.json"))
            published = h38.load_json(p("artifacts/work/published.json"))
            path_published = h38.load_json(p("artifacts/work/path_published.json"))
            verified = h38.load_json(p("artifacts/work/verified.json"))
            path_verified = h38.load_json(p("artifacts/work/path_verified.json"))
            captures = [json.loads(line) for line in
                        (store_root / "captures.jsonl").read_text().splitlines()
                        if line.strip()]
        except Exception as exc:
            report.add("package.load", False, {"error": str(exc)})
            return report.as_dict({"season": season, "week": week,
                                   "week_rel": week_rel,
                                   "human_review_policy": policy})

        report.add("package.week_parameters", True,
                   {"season": season, "week": week, "week_rel": week_rel})

        def check_package_hashes():
            listed = {}
            for line in p("results/package_sha256.txt").read_text().splitlines():
                if "  " in line:
                    digest, rel = line.split("  ", 1)
                    listed[rel] = digest
            on_disk = sorted(
                str(x.relative_to(package)) for x in package.rglob("*")
                if x.is_file() and x.name != "package_sha256.txt")
            mismatches = [rel for rel, digest in listed.items()
                          if not (package / rel).is_file() or
                          h38.sha256_file(package / rel) != digest]
            if mismatches:
                raise h38.VerificationError(
                    "package files differ from package_sha256.txt: " +
                    ",".join(mismatches[:5]))
            if sorted(listed) != on_disk:
                raise h38.VerificationError(
                    "package_sha256.txt file coverage mismatch")
            return {"files": len(on_disk)}
        report.run("package.file_hash_manifest", check_package_hashes)

        policy_results = {}
        for label, subject in (
                ("timestamps", ts), ("path_timestamps", pts),
                ("published", published), ("path_published", path_published),
                ("feature_provenance", prov.get("flags", {}))):
            try:
                policy_results[label] = policy39.evaluate_human_review(subject, policy)
                report.add("human_review." + label, True, policy_results[label])
            except Exception as exc:
                report.add("human_review." + label, False, {"error": str(exc)})

        roots = prepare_root_pems(anchors, roots_dir, work_dir, overrides=root_overrides)
        for anchor in anchors:
            aid = anchor["authority_id"]
            info = roots.get(aid, {})
            report.add(
                "roots." + aid + ".independent_matches_pinned",
                info.get("matches_pinned") is True,
                {"independent_der_sha256": info.get("der_sha256"),
                 "pinned_der_sha256": anchor.get("root_der_sha256"),
                 "source": info.get("source")})
        root_pems = {aid: info.get("pem") for aid, info in roots.items() if info.get("pem")}

        lock_sha = report.run(
            "lock.canonical_and_published_digest",
            lambda: (
                h38.verify_canonical_file(lock_path, lock),
                h38.require(h38.sha256_file(lock_path) ==
                            published["written"]["lock_sha256"],
                            "lock SHA differs from published lock_sha256"),
                h38.require(h38.is_hex64(published["written"]["lock_sha256"]),
                            "published lock SHA invalid"),
            ) and h38.sha256_file(lock_path))
        shadow_sha = report.run(
            "path_shadow.canonical_digest",
            lambda: (
                h38.verify_canonical_file(shadow_path, shadow),
                h38.require(h38.sha256_file(shadow_path) ==
                            published["written"]["path_shadow_sha256"],
                            "path shadow SHA differs from published path_shadow_sha256"),
            ) and h38.sha256_file(shadow_path))
        try:
            game_ids = archive40.validate_lock_payload(
                lock, manifest, season=season, week=week, allow_synthetic=True)
            report.add("lock.payload_validation", True,
                       {"games": len(game_ids), "week": week})
        except Exception as exc:
            game_ids = sorted(g.get("game_id") for g in lock.get("games", []))
            report.add("lock.payload_validation", False, {"error": str(exc)})

        bounds = None
        try:
            bounds = _bounds_for_lock(lock, season, week)
            report.add("lock.week_bounds_complete", True,
                       {"window_open_utc": zulu(bounds[0]),
                        "cutoff_utc": zulu(bounds[1]),
                        "synthetic": bool(lock.get("synthetic_only") is True or
                                          lock.get("synthetic_rehearsal") is True)})
        except Exception as exc:
            report.add("lock.week_bounds_complete", False, {"error": str(exc)})

        def check_manifest():
            nonlocal bounds
            body = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
            h38.require(h38.sha256_bytes(h38.canonical_json_bytes(body)) ==
                        manifest.get("manifest_sha256"),
                        "manifest self digest mismatch")
            h38.require(manifest.get("manifest_sha256") ==
                        lock.get("evidence_manifest_sha256"),
                        "manifest digest does not match lock")
            entries = manifest.get("entries", [])
            h38.require(len(entries) >= 8 and
                        len({e.get("source_id") for e in entries}) >= 8,
                        "manifest source count below required evidence sources")
            h38.require(sorted(set(c for e in entries
                                   for c in e.get("evidence_classes", []))) ==
                        sorted(p40.EXPECTED_EVIDENCE_CLASSES),
                        "manifest evidence classes mismatch")
            h38.require(manifest.get("missing_classes") == [],
                        "manifest reports missing evidence classes")
            h38.require(bounds is not None, "week bounds unavailable")
            open_dt, cut_dt = bounds
            lock_dt = _strict_parse(lock.get("locked_at_utc"), "lock.locked_at_utc")
            h38.require(_strict_parse(manifest.get("cutoff_utc"),
                                      "manifest.cutoff_utc") == cut_dt,
                        "manifest cutoff differs from hard cutoff")
            as_of = _strict_parse(manifest.get("as_of_utc"), "manifest.as_of_utc")
            h38.require(open_dt <= as_of <= lock_dt < cut_dt,
                        "manifest as_of not inside window before lock")
            for entry in entries:
                ts = _strict_parse(entry.get("retrieved_at_utc"),
                                   "manifest entry retrieved_at_utc")
                h38.require(open_dt <= ts < lock_dt and ts < cut_dt,
                            "manifest retrieval not in window before lock")
            try:
                evidence34.validate_manifest(
                    manifest, cutoff_utc=zulu(cut_dt), lock_time_utc=zulu(lock_dt),
                    required=(), expected_classes=p40.EXPECTED_EVIDENCE_CLASSES,
                    require_all_available=True)
                evidence34.verify_manifest_against_store(
                    store_root, manifest, cutoff_utc=zulu(cut_dt))
            except ValueError as exc:
                raise h38.VerificationError("evidence manifest/store failed: " +
                                            str(exc)) from exc
            return manifest.get("manifest_sha256")
        manifest_digest = report.run("evidence_manifest.self_digest_and_store",
                                     check_manifest)

        report.run(
            "feature_snapshot.links",
            lambda: (
                h38.require(h38.sha256_bytes(h38.canonical_json_bytes(feature_snapshot)) ==
                            lock.get("feature_snapshot_sha256"),
                            "feature snapshot digest differs from lock"),
                h38.require(feature_snapshot.get("rows") == reviewed_rows.get("rows"),
                            "feature snapshot rows differ from reviewed rows"),
                h38.require(feature_snapshot.get("evidence_manifest_sha256") ==
                            manifest.get("manifest_sha256"),
                            "feature snapshot manifest link mismatch"),
                h38.require(h38.sha256_file(p("artifacts/work/reviewed_feature_rows.json")) ==
                            prov.get("feature_rows_sha256"),
                            "reviewed rows SHA differs from feature provenance"),
                h38.require(prov.get("development_commit") == dev_commit,
                            "feature provenance development commit mismatch"),
                h38.require(policy39.evaluate_human_review(
                    prov.get("flags", {}))["allowed"] is True,
                    "feature provenance human-review policy/disclosure mismatch"),
                {"rows": len(reviewed_rows.get("rows", [])),
                 "feature_rows_sha256": prov.get("feature_rows_sha256")},
            ))
        report.run(
            "schedule.work_link",
            lambda: (
                h38.require(len(schedule_work.get("games", [])) == 16 and
                            sorted(g.get("game_id") for g in schedule_work["games"]) ==
                            sorted(game_ids),
                            "schedule work game IDs differ from lock"),
                h38.require(h38.sha256_bytes(h38.canonical_json_bytes(
                    schedule_work["games"])) == lock.get("schedule_sha256"),
                    "schedule work digest differs from lock"),
                {"games": 16},
            ))

        try:
            pipeline_hashes = h38.locked_pipeline_hashes_from_git(code_repo, dev_commit)
            report.run(
                "feature_provenance.locked_pipeline_code_hashes",
                lambda: (
                    h38.require(prov.get("locked_pipeline_code_sha256") == pipeline_hashes,
                                "feature provenance locked pipeline hashes mismatch"),
                    {"files": len(pipeline_hashes)},
                ))
        except Exception as exc:
            report.add("feature_provenance.locked_pipeline_code_hashes", False,
                       {"error": str(exc)})

        model_versions = None
        binding = None
        binding_sha = None

        def compute_binding():
            nonlocal model_versions, binding, binding_sha
            h38.require(bounds is not None, "week bounds unavailable")
            model_versions = h38.model_versions_from_git(code_repo, dev_commit)
            h38.require(model_versions ==
                        (binding_doc.get("binding", {}).get("model_versions") or
                         model_versions),
                        "binding model versions differ from git source hashes")
            binding, binding_sha = archive40.build_binding(
                lock, manifest, shadow_sha, model_versions)
            h38.require(ts.get("binding") == binding,
                        "timestamps binding differs from independently recomputed binding")
            h38.require(binding_doc.get("binding") == binding,
                        "stored work binding differs from independently recomputed binding")
            h38.require(binding_sha == ts.get("binding_sha256") ==
                        binding_doc.get("binding_sha256") ==
                        published["written"]["binding_sha256"],
                        "binding digest mismatch across timestamps/work/published")
            h38.require(_strict_parse(lock.get("cutoff_utc"), "lock.cutoff_utc") ==
                        bounds[1], "lock cutoff differs from week hard cutoff")
            return {
                "binding_sha256": binding_sha,
                "season": season, "week": week,
                "model_versions_sha256":
                    h38.sha256_bytes(h38.canonical_json_bytes(model_versions)),
                "market_snapshot_sha256": binding["market_snapshot_sha256"],
                "game_ids_sha256": binding["game_ids_sha256"],
            }
        report.run("binding.canonical_independent", compute_binding)

        def check_archive_manifest():
            result = archive40.verify_archive_manifest_chain(
                manifest_lines, expected_lock_sha256=lock_sha,
                expected_lock_path=f"{week_rel}/lock.json",
                expected_locked_at_utc=lock.get("locked_at_utc"))
            h38.require(verified.get("manifest_head_sha256") == result["head_sha256"],
                        "verified manifest head mismatch")
            return {"records": result["record_count"],
                    "head_sha256": result["head_sha256"]}
        report.run("archive_manifest.hash_chain", check_archive_manifest)

        report.run(
            "archive_root.week_specific_custody",
            lambda: archive40.verify_archive_root(
                archive_root, anchors, season=season, week=week,
                expected_digest=lock_sha, model_versions=model_versions,
                evidence_store=store_root, root_pems=root_pems,
                now_utc=zulu(datetime.now(timezone.utc)), allow_synthetic=True,
                require_reservation=True))

        report.run(
            "timestamps.bundle_and_binding_links",
            lambda: (
                h38.require(ts_raw == h38.canonical_json_bytes(ts) + b"\n",
                            "timestamps bundle is not canonical JSON"),
                h38.require(h38.sha256_bytes(h38.canonical_json_bytes(
                    {k: v for k, v in ts.items() if k != "bundle_sha256"})) ==
                    ts.get("bundle_sha256"),
                    "timestamps bundle self-digest mismatch"),
                h38.require(ts.get("bundle_sha256") ==
                            published["written"]["bundle_sha256"] ==
                            verified.get("verified_locks", [{}])[0].get("bundle_sha256"),
                            "timestamps bundle digest differs across published/verified"),
                h38.require(ts.get("version") == p40.SECONDARY_BUNDLE_VERSION and
                            ts.get("season") == season and ts.get("week") == week and
                            ts.get("lock_sha256") == lock_sha and
                            ts.get("path_shadow_sha256") == shadow_sha and
                            ts.get("evidence_manifest") == manifest and
                            ts.get("locked_at_utc") == lock.get("locked_at_utc") and
                            ts.get("cutoff_utc") == lock.get("cutoff_utc") and
                            ts.get("independent_timestamp_proof") is True and
                            policy39.evaluate_human_review(ts)["allowed"] is True,
                            "timestamps bundle identity/claim fields mismatch"),
                {"bundle_sha256": ts.get("bundle_sha256")},
            ))

        secondary_receipts = ts.get("receipts", [])
        report.run(
            "receipts.secondary_week_crypto_verification",
            lambda: (
                h38.require(binding_sha is not None, "binding unavailable"),
                crypto.verify_receipt_set(
                    secondary_receipts, binding_sha,
                    p40.PRIMARY_TIMESTAMP_PURPOSE, anchors,
                    locked_at_utc=lock.get("locked_at_utc"),
                    cutoff_utc=lock.get("cutoff_utc"),
                    root_pems=root_pems),
            ))

        path_result = None
        if model_versions is not None:
            def check_path_record():
                nonlocal path_result
                path_result = archive40.verify_path_archive_root(
                    path_archive_root, anchors, season=season, week=week,
                    source_payload=lock, store_root=store_root,
                    root_pems=root_pems,
                    now_utc=zulu(datetime.now(timezone.utc)))
                h38.require(path_result["archive_sha256"] ==
                            pts.get("archive_sha256") ==
                            path_published.get("archive_sha256") ==
                            path_verified.get("archive_sha256"),
                            "Path archive SHA mismatch across timestamps/published/verified")
                h38.require(path_result["binding_sha256"] ==
                            pts.get("binding_sha256") ==
                            path_published.get("binding_sha256") ==
                            path_verified.get("binding_sha256"),
                            "Path binding SHA mismatch across timestamps/published/verified")
                h38.require(path_result["graded"] is False and
                            path_result["included_in_grading"] is False and
                            path_result["included_in_locked_ats34_archive_rows"] is False,
                            "Path archive grading flags are not all false")
                return {
                    "archive_sha256": path_result["archive_sha256"],
                    "binding_sha256": path_result["binding_sha256"],
                    "graded": False,
                    "included_in_grading": False,
                    "week": week,
                }
            report.run("path_archive.week_specific_and_not_graded",
                       check_path_record)
        else:
            report.add("path_archive.week_specific_and_not_graded", False,
                       {"error": "model versions unavailable"})

        report.run(
            "path_timestamps.bundle_links",
            lambda: (
                h38.require(pts.get("version") == p40.PATH_BUNDLE_VERSION and
                            pts.get("purpose") == p40.PATH_TIMESTAMP_PURPOSE and
                            pts.get("season") == season and pts.get("week") == week and
                            pts.get("archive_sha256") == path_result["archive_sha256"] and
                            pts.get("binding_sha256") == path_result["binding_sha256"],
                            "Path timestamp bundle identity/link mismatch"),
                h38.require(h38.sha256_bytes(h38.canonical_json_bytes(
                    {k: v for k, v in pts.items() if k != "bundle_sha256"})) ==
                    pts.get("bundle_sha256"),
                    "Path timestamp bundle self-digest mismatch"),
                h38.require(pts.get("bundle_sha256") ==
                            path_published.get("bundle_sha256") ==
                            path_verified.get("timestamp_custody", {}).get("bundle_sha256"),
                            "Path timestamp bundle digest differs across published/verified"),
                h38.require(pts.get("independent_timestamp_proof") is True and
                            policy39.evaluate_human_review(pts)["allowed"] is True,
                            "Path timestamp claim fields mismatch"),
                {"bundle_sha256": pts.get("bundle_sha256")},
            ))

        path_binding_sha = path_result.get("binding_sha256") if path_result else None
        report.run(
            "receipts.path_week_crypto_verification",
            lambda: (
                h38.require(path_binding_sha is not None, "Path binding unavailable"),
                crypto.verify_receipt_set(
                    pts.get("receipts", []), path_binding_sha,
                    p40.PATH_TIMESTAMP_PURPOSE, anchors,
                    locked_at_utc=lock.get("locked_at_utc"),
                    cutoff_utc=lock.get("cutoff_utc"),
                    root_pems=root_pems),
            ))

        def check_market_raw():
            late_info = prov.get("market_snapshots", {}).get("late", {})
            late_sha = late_info.get("sha256")
            matches = [c for c in captures
                       if c.get("source_id") == "nfldata_games_raw" and
                       c.get("sha256") == late_sha]
            h38.require(len(matches) == 1,
                        "late nfldata capture not unique in store")
            snapshot = store_root / matches[0]["snapshot_path"]
            h38.require(h38.sha256_file(snapshot) == late_sha,
                        "late snapshot SHA mismatch")
            rows = {r["game_id"]: r for r in _load_csv_rows(snapshot)
                    if r.get("season") == str(season) and
                    r.get("week") == str(week) and
                    r.get("game_type") == "REG"}
            h38.require(len(rows) == 16,
                        f"late snapshot does not have 16 Week {week} rows")
            for g in lock["games"]:
                r = rows.get(g["game_id"])
                h38.require(r is not None,
                            "late snapshot missing game " + g["game_id"])
                h38.require(r.get("away_team") == g["away"] and
                            r.get("home_team") == g["home"] and
                            float(r.get("spread_line")) == g["market_line"] and
                            int(float(r.get("home_spread_odds"))) == g["home_price"] and
                            int(float(r.get("away_spread_odds"))) == g["away_price"],
                            "late snapshot market fields differ from lock for " +
                            g["game_id"])
            return {"late_snapshot_sha256": late_sha,
                    "week": week, "games": 16}
        report.run("market_snapshot.raw_late_matches_lock", check_market_raw)

        def check_schedule_coverage():
            late_sha = prov.get("market_snapshots", {}).get("late", {}).get("sha256")
            matches = [c for c in captures
                       if c.get("source_id") == "nfldata_games_raw" and
                       c.get("sha256") == late_sha]
            h38.require(len(matches) == 1, "late nfldata capture not unique")
            raw_path = store_root / matches[0]["snapshot_path"]
            prod_sched = None
            prod_ids = None
            if live_repo is not None:
                prod_path = Path(live_repo) / "data/nfl-schedule.json"
                h38.require(prod_path.is_file(),
                            "production schedule missing: " + str(prod_path))
                prod_sched = h38.load_json(prod_path)
                if live_commit is not None:
                    proc = subprocess.run(
                        ["git", "-C", str(live_repo), "show",
                         f"{live_commit}:data/nfl-schedule.json"],
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                    h38.require(proc.returncode == 0,
                                "cannot read production schedule at live commit")
                    h38.require(prod_path.read_bytes() == proc.stdout,
                                "production schedule file differs from live commit")
                try:
                    week16 = next(w for w in prod_sched["weeks"] if w["week"] == 16)
                    prod_ids = sorted(
                        f"2026_16_{TEAM_ABBR[g['away']]}_{TEAM_ABBR[g['home']]}"
                        for g in week16["games"])
                except Exception as exc:
                    raise h38.VerificationError(
                        "production Week 16 schedule invalid: " + str(exc))
            return h38.verify_schedule_coverage(
                schedule_cov, raw_path, raw_snapshot_sha256=late_sha,
                captures=captures, production_schedule=prod_sched,
                production_week16_ids=prod_ids)
        report.run("schedule.weeks17_18_isolated_coverage", check_schedule_coverage)

        if repro_dir is not None:
            report.run(
                "reproduction.rows16_and_games29",
                lambda: h38.verify_reproduction_artifacts(package, repro_dir))

        extra = {
            "package_root": str(package),
            "season": season,
            "week": week,
            "week_rel": week_rel,
            "human_review_policy": policy,
            "human_review_policy_version": p40.HUMAN_REVIEW_POLICY_VERSION,
            "human_review_policy_approval": p40.HUMAN_REVIEW_POLICY_APPROVAL,
            "human_review_policy_prospective_only": True,
            "human_review_policy_results": policy_results,
            "roots": {aid: {k: (str(v) if k == "pem" else v)
                            for k, v in info.items()} for aid, info in roots.items()},
            "binding": {"sha256": binding_sha} if binding_sha else None,
            "path_archive": path_result,
            "schedule_coverage": schedule_cov.get("weeks_covered"),
            "nodeployment": True,
            "no_bet": p40.NO_BET,
            "no_2027": True,
        }
        return report.as_dict(extra)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def _parse_roots(items):
    overrides = {}
    for item in items or []:
        if "=" not in item:
            raise SystemExit("--root must be authority_id=path")
        aid, path = item.split("=", 1)
        overrides[aid] = path
    return overrides


def main():
    ap = argparse.ArgumentParser(
        description="ATS 4.0 generalized package verification (Weeks 16-18, NO BET)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    vp = sub.add_parser("verify-package", help="verify a package for an explicit week")
    vp.add_argument("--package", required=True)
    vp.add_argument("--roots-dir", required=True)
    vp.add_argument("--root", action="append", default=[],
                    help="optional override authority_id=path")
    vp.add_argument("--code-repo", required=True)
    vp.add_argument("--dev-commit", required=True)
    vp.add_argument("--season", type=int, default=p40.SEASON)
    vp.add_argument("--week", type=int, required=True,
                    help="fixed week to verify (16, 17 or 18)")
    vp.add_argument("--live-repo")
    vp.add_argument("--live-commit")
    vp.add_argument("--repro-dir")
    vp.add_argument("--policy", default=p40.HUMAN_REVIEW_POLICY,
                    choices=[p40.HUMAN_REVIEW_POLICY])
    vp.add_argument("--no-openssl", action="store_true")
    vp.add_argument("--out")
    args = ap.parse_args()
    if args.cmd == "verify-package":
        result = verify_live_package(
            args.package, args.roots_dir, args.code_repo, args.dev_commit,
            policy=args.policy, season=args.season, week=args.week,
            live_repo=args.live_repo, live_commit=args.live_commit,
            repro_dir=args.repro_dir, verify_openssl=not args.no_openssl,
            root_overrides=_parse_roots(args.root))
        text = json.dumps(result, indent=2, sort_keys=True) + "\n"
        if args.out:
            Path(args.out).write_text(text)
        print(json.dumps({"summary": result["summary"],
                          "season": result.get("season"),
                          "week": result.get("week"),
                          "week_rel": result.get("week_rel")},
                         indent=2, sort_keys=True))
        return 0 if result["summary"]["all_passed"] else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
