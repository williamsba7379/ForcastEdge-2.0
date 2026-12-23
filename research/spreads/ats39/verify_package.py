#!/usr/bin/env python3
"""ATS 3.9 independent live evidence package verifier and CLI.

Research only, NO BET. Verification never trusts stored custody fields: it
recomputes canonical bindings, archive hashes, manifest chains, raw receipt
tokens against independently downloaded roots, schedule coverage from raw CSVs,
and feature/historical reproduction outputs. It applies the user-approved
prospective Option B human-review policy consistently to all five bound
subjects. ATS 3.9 does not apply that policy retroactively to change Week 16
evidence; it only evaluates it explicitly.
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
from zoneinfo import ZoneInfo

from ats38 import hardening as h
from ats38 import protocol as p38
from ats39 import policy as policy39
from ats39 import protocol as p39

ET = ZoneInfo("America/New_York")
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
            "version": "ats39-package-verification-1.0",
            "verified_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
            "prospective_only": True,
            "retroactive_policy_application": False,
            "checks": self.checks,
            "summary": self.summary(),
        }
        if extra:
            out.update(extra)
        return out


def _run_openssl(args):
    proc = subprocess.run(["openssl"] + args, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        raise h.VerificationError("openssl failed: " + proc.stderr.decode(errors="replace")[:200])
    return proc.stdout


def prepare_root_pems(anchors, roots_dir, work_dir, overrides=None):
    """Independently load roots, convert to PEM and compare DER hashes to pins."""
    overrides = overrides or {}
    roots = {}
    for anchor in anchors:
        aid = anchor["authority_id"]
        candidates = []
        if aid in overrides:
            candidates = [Path(overrides[aid])]
        elif roots_dir is not None:
            base = Path(roots_dir)
            candidates = [base / ROOT_FILES.get(aid, aid + ".pem"), base / (aid + ".pem"),
                          base / (aid + ".crt")]
        src = next((p for p in candidates if p.is_file()), None)
        if src is None:
            roots[aid] = {"pem": None, "der_sha256": None, "source": None,
                          "matches_pinned": False}
            continue
        pem_path = Path(work_dir) / f"{aid}_independent_root.pem"
        raw = src.read_bytes()
        if b"BEGIN CERTIFICATE" in raw:
            blocks = re.findall(rb"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", raw, re.S)
            if not blocks:
                roots[aid] = {"pem": None, "der_sha256": None, "source": str(src),
                              "matches_pinned": False}
                continue
            pem_path.write_bytes(blocks[0] + b"\n")
        else:
            pem_path.write_bytes(_run_openssl(
                ["x509", "-inform", "DER", "-in", str(src), "-outform", "PEM"]))
        der = _run_openssl(["x509", "-in", str(pem_path), "-outform", "DER"])
        der_sha = h.sha256_bytes(der)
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


def verify_live_package(package_root, roots_dir, code_repo, dev_commit,
                        policy=p39.HUMAN_REVIEW_POLICY, live_repo=None, live_commit=None,
                        repro_dir=None, verify_openssl=True, root_overrides=None):
    """Run independent ATS 3.9 hardening over an ATS 3.7/3.9 evidence package."""
    package = Path(package_root).resolve()
    report = Report()
    work_dir = Path(tempfile.mkdtemp(prefix="ats39_roots_"))
    try:
        # ---- load package files ----
        def p(rel):
            return package / rel

        try:
            anchors_doc = h.load_json(p("artifacts/anchors/anchors.json"))
            anchors = anchors_doc["anchors"]
            lock_raw = p("artifacts/archive/2026/week-16/lock.json").read_bytes()
            shadow_raw = p("artifacts/archive/2026/week-16/path_shadow.json").read_bytes()
            ts_raw = p("artifacts/archive/2026/week-16/timestamps.json").read_bytes()
            pa = h.load_json(p("artifacts/path_archive/2026/week-16/path_archive.json"))
            pts_raw = p("artifacts/path_archive/2026/week-16/timestamps.json").read_bytes()
            lock = json.loads(lock_raw)
            shadow = json.loads(shadow_raw)
            ts = json.loads(ts_raw)
            pts = json.loads(pts_raw)
            manifest_lines = p("artifacts/archive/archive_manifest.jsonl").read_text().splitlines()
            manifest = h.load_json(p("artifacts/work/evidence_manifest.json"))
            binding_doc = h.load_json(p("artifacts/work/binding.json"))
            feature_snapshot = h.load_json(p("artifacts/work/feature_snapshot.json"))
            reviewed_rows = h.load_json(p("artifacts/work/reviewed_feature_rows.json"))
            prov = h.load_json(p("artifacts/work/feature_provenance.json"))
            schedule_work = h.load_json(p("artifacts/work/schedule.json"))
            schedule_cov = h.load_json(p("artifacts/work/schedule_coverage.json"))
            published = h.load_json(p("artifacts/work/published.json"))
            path_published = h.load_json(p("artifacts/work/path_published.json"))
            verified = h.load_json(p("artifacts/work/verified.json"))
            path_verified = h.load_json(p("artifacts/work/path_verified.json"))
            captures = [json.loads(line) for line in
                        p("artifacts/store/captures.jsonl").read_text().splitlines()
                        if line.strip()]
        except Exception as exc:
            report.add("package.load", False, {"error": str(exc)})
            return report.as_dict({"human_review_policy": policy})

        # ---- package file hash map ----
        def check_package_hashes():
            listed = {}
            for line in p("results/package_sha256.txt").read_text().splitlines():
                if "  " in line:
                    digest, rel = line.split("  ", 1)
                    listed[rel] = digest
            on_disk = sorted(str(x.relative_to(package)) for x in package.rglob("*")
                             if x.is_file() and x.name != "package_sha256.txt")
            mismatches = [rel for rel, digest in listed.items()
                          if not (package / rel).is_file() or
                          h.sha256_file(package / rel) != digest]
            if mismatches:
                raise h.VerificationError("package files differ from package_sha256.txt: " +
                                          ",".join(mismatches[:5]))
            if sorted(listed) != on_disk:
                raise h.VerificationError("package_sha256.txt file coverage mismatch")
            return {"files": len(on_disk)}
        report.run("package.file_hash_manifest", check_package_hashes)

        # ---- approved prospective human-review policy (Option B) ----
        policy_results = {}
        for label, subject in (
            ("timestamps", ts), ("path_timestamps", pts), ("published", published),
            ("path_published", path_published),
            ("feature_provenance", prov.get("flags", {})),
        ):
            try:
                policy_results[label] = policy39.evaluate_human_review(subject, policy)
                report.add("human_review." + label, True, policy_results[label])
            except Exception as exc:
                report.add("human_review." + label, False, {"error": str(exc)})

        # ---- independent TSA roots ----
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

        # ---- canonical lock/path shadow and lock validation ----
        lock_sha = report.run(
            "lock.canonical_and_published_digest",
            lambda: (
                h.verify_canonical_file(p("artifacts/archive/2026/week-16/lock.json"), lock),
                h.require(h.sha256_file(p("artifacts/archive/2026/week-16/lock.json")) ==
                          published["written"]["lock_sha256"],
                          "lock SHA differs from published lock_sha256"),
                h.require(h.is_hex64(published["written"]["lock_sha256"]),
                          "published lock SHA invalid"),
            ) and h.sha256_file(p("artifacts/archive/2026/week-16/lock.json")))
        shadow_sha = report.run(
            "path_shadow.canonical_digest",
            lambda: (
                h.verify_canonical_file(
                    p("artifacts/archive/2026/week-16/path_shadow.json"), shadow),
                h.require(h.sha256_file(
                    p("artifacts/archive/2026/week-16/path_shadow.json")) ==
                    published["written"]["path_shadow_sha256"],
                    "path shadow SHA differs from published path_shadow_sha256"),
            ) and h.sha256_file(p("artifacts/archive/2026/week-16/path_shadow.json")))
        try:
            game_ids = h.validate_lock_payload(lock, manifest)
            report.add("lock.payload_validation", True, {"games": len(game_ids)})
        except Exception as exc:
            game_ids = sorted(g.get("game_id") for g in lock.get("games", []))
            report.add("lock.payload_validation", False, {"error": str(exc)})

        # ---- manifest and feature package links ----
        manifest_digest = report.run(
            "evidence_manifest.self_digest",
            lambda: (
                (lambda body: h.require(
                    h.sha256_bytes(h.canonical_json_bytes(body)) ==
                    manifest.get("manifest_sha256"), "manifest self digest mismatch"))(
                        {k: v for k, v in manifest.items() if k != "manifest_sha256"}),
                h.require(manifest.get("manifest_sha256") == lock.get("evidence_manifest_sha256"),
                          "manifest digest does not match lock"),
                h.require(len(manifest.get("entries", [])) == 16 and
                          len({e.get("source_id") for e in manifest.get("entries", [])}) == 8,
                          "manifest source count mismatch"),
                h.require(sorted(set(c for e in manifest.get("entries", [])
                                     for c in e.get("evidence_classes", []))) ==
                          sorted(p38.EXPECTED_EVIDENCE_CLASSES),
                          "manifest evidence classes mismatch"),
                h.require(all(p38.WINDOW_OPEN_UTC <= e.get("retrieved_at_utc", "") <
                              p38.CUTOFF_UTC and
                              e.get("retrieved_at_utc", "") < lock.get("locked_at_utc", "")
                              for e in manifest.get("entries", [])),
                          "manifest retrieval not in window before lock"),
                manifest.get("manifest_sha256"),
            ) and manifest.get("manifest_sha256"))
        report.run(
            "feature_snapshot.links",
            lambda: (
                h.require(h.sha256_bytes(h.canonical_json_bytes(feature_snapshot)) ==
                          lock.get("feature_snapshot_sha256"),
                          "feature snapshot digest differs from lock"),
                h.require(feature_snapshot.get("rows") == reviewed_rows.get("rows"),
                          "feature snapshot rows differ from reviewed rows"),
                h.require(feature_snapshot.get("evidence_manifest_sha256") ==
                          manifest.get("manifest_sha256"),
                          "feature snapshot manifest link mismatch"),
                h.require(h.sha256_file(p("artifacts/work/reviewed_feature_rows.json")) ==
                          prov.get("feature_rows_sha256"),
                          "reviewed rows SHA differs from feature provenance"),
                h.require(prov.get("development_commit") == dev_commit,
                          "feature provenance development commit mismatch"),
                h.require(policy39.evaluate_human_review(
                    prov.get("flags", {}))["allowed"] is True,
                    "feature provenance human-review policy/disclosure mismatch"),
                {"rows": len(reviewed_rows.get("rows", [])),
                 "feature_rows_sha256": prov.get("feature_rows_sha256")},
            ))
        report.run(
            "schedule.work_link",
            lambda: (
                h.require(len(schedule_work.get("games", [])) == 16 and
                          sorted(g.get("game_id") for g in schedule_work["games"]) ==
                          sorted(game_ids),
                          "schedule work game IDs differ from lock"),
                h.require(h.sha256_bytes(h.canonical_json_bytes(schedule_work["games"])) ==
                          lock.get("schedule_sha256"),
                          "schedule work digest differs from lock"),
                {"games": 16},
            ))

        # ---- locked source hashes and canonical binding ----
        try:
            pipeline_hashes = h.locked_pipeline_hashes_from_git(code_repo, dev_commit)
            report.run(
                "feature_provenance.locked_pipeline_code_hashes",
                lambda: (
                    h.require(prov.get("locked_pipeline_code_sha256") == pipeline_hashes,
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
            model_versions = h.model_versions_from_git(code_repo, dev_commit)
            h.require(model_versions == (binding_doc.get("binding", {}).get("model_versions") or
                                         model_versions),
                      "binding model versions differ from git source hashes")
            binding, binding_sha = h.build_binding(
                lock, manifest, shadow_sha, model_versions, purpose=p38.PRIMARY_TIMESTAMP_PURPOSE)
            h.require(ts.get("binding") == binding,
                      "timestamps binding differs from independently recomputed binding")
            h.require(binding_doc.get("binding") == binding,
                      "stored work binding differs from independently recomputed binding")
            h.require(binding_sha == ts.get("binding_sha256") ==
                      binding_doc.get("binding_sha256") ==
                      published["written"]["binding_sha256"],
                      "binding digest mismatch across timestamps/work/published")
            h.verify_binding(binding_doc.get("binding"), binding_doc.get("binding_sha256"),
                             lock, manifest, shadow_sha, model_versions)
            return {
                "binding_sha256": binding_sha,
                "model_versions_sha256": h.sha256_bytes(h.canonical_json_bytes(model_versions)),
                "market_snapshot_sha256": binding["market_snapshot_sha256"],
                "game_ids_sha256": binding["game_ids_sha256"],
            }
        report.run("binding.canonical_independent", compute_binding)

        # ---- archive manifest chain ----
        def check_archive_manifest():
            result = h.verify_archive_manifest_chain(
                manifest_lines, expected_lock_sha256=lock_sha,
                expected_lock_path="2026/week-16/lock.json",
                expected_locked_at_utc=lock.get("locked_at_utc"))
            h.require(verified.get("manifest_head_sha256") == result["head_sha256"],
                      "verified manifest head mismatch")
            return {"records": result["record_count"], "head_sha256": result["head_sha256"]}
        report.run("archive_manifest.hash_chain", check_archive_manifest)

        # ---- timestamps bundle and secondary receipts ----
        report.run(
            "timestamps.bundle_and_binding_links",
            lambda: (
                h.require(ts_raw == h.canonical_json_bytes(ts) + b"\n",
                          "timestamps bundle is not canonical JSON"),
                h.require(h.sha256_bytes(h.canonical_json_bytes(
                    {k: v for k, v in ts.items() if k != "bundle_sha256"})) ==
                    ts.get("bundle_sha256"),
                    "timestamps bundle self-digest mismatch"),
                h.require(ts.get("bundle_sha256") == published["written"]["bundle_sha256"] ==
                          verified.get("verified_locks", [{}])[0].get("bundle_sha256"),
                          "timestamps bundle digest differs across published/verified"),
                h.require(ts.get("version") == p38.SECONDARY_BUNDLE_VERSION and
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
            "receipts.secondary_count_and_independence",
            lambda: (
                h.require(len(secondary_receipts) == 2 and
                          len({r.get("authority_id") for r in secondary_receipts}) == 2 and
                          len({r.get("operator") for r in secondary_receipts}) == 2,
                          "secondary receipts require 2 distinct authorities and operators"),
                {"authorities": [r.get("authority_id") for r in secondary_receipts]},
            ))
        for i, rec in enumerate(secondary_receipts):
            aid = rec.get("authority_id")
            label = f"secondary_{i}_{aid}"
            report.run(
                f"receipt.secondary.{i}.{aid}",
                lambda rec=rec, label=label: h.verify_receipt_record(
                    rec, binding_sha, p38.PRIMARY_TIMESTAMP_PURPOSE, anchors,
                    root_pems, lock.get("locked_at_utc"), lock.get("cutoff_utc"),
                    verify_openssl=verify_openssl,
                    receipt_dir=p("artifacts/receipts") / label))

        # ---- Path archive and receipts ----
        path_result = None
        if model_versions is not None:
            def check_path_record():
                nonlocal path_result
                path_result = h.verify_path_archive_record(
                    pa, lock, lock_sha, manifest, shadow, shadow_sha, model_versions,
                    warning=p38.PATH_WARNING, note=p38.PATH_NOTE)
                h.require(path_result["archive_sha256"] == pts.get("archive_sha256") ==
                          path_published.get("archive_sha256") ==
                          path_verified.get("archive_sha256"),
                          "Path archive SHA mismatch across timestamps/published/verified")
                h.require(path_result["binding_sha256"] == pts.get("binding_sha256") ==
                          path_published.get("binding_sha256") ==
                          path_verified.get("binding_sha256"),
                          "Path binding SHA mismatch across timestamps/published/verified")
                return {
                    "archive_sha256": path_result["archive_sha256"],
                    "binding_sha256": path_result["binding_sha256"],
                }
            report.run("path_archive.canonical_independent", check_path_record)
        else:
            report.add("path_archive.canonical_independent", False,
                       {"error": "model versions unavailable"})
        path_binding_sha = path_result.get("binding_sha256") if path_result else None
        report.run(
            "path_timestamps.bundle_links",
            lambda: (
                h.require(pts.get("version") == p38.PATH_BUNDLE_VERSION and
                          pts.get("purpose") == p38.PATH_TIMESTAMP_PURPOSE and
                          pts.get("archive_sha256") == path_result["archive_sha256"] and
                          pts.get("binding_sha256") == path_result["binding_sha256"],
                          "Path timestamp bundle identity/link mismatch"),
                h.require(h.sha256_bytes(h.canonical_json_bytes(
                    {k: v for k, v in pts.items() if k != "bundle_sha256"})) ==
                    pts.get("bundle_sha256"),
                    "Path timestamp bundle self-digest mismatch"),
                h.require(pts.get("bundle_sha256") == path_published.get("bundle_sha256") ==
                          path_verified.get("timestamp_custody", {}).get("bundle_sha256"),
                          "Path timestamp bundle digest differs across published/verified"),
                h.require(pts.get("independent_timestamp_proof") is True and
                          policy39.evaluate_human_review(pts)["allowed"] is True,
                          "Path timestamp claim fields mismatch"),
                {"bundle_sha256": pts.get("bundle_sha256")},
            ))
        path_receipts = pts.get("receipts", [])
        report.run(
            "receipts.path_count_and_independence",
            lambda: (
                h.require(len(path_receipts) == 2 and
                          len({r.get("authority_id") for r in path_receipts}) == 2 and
                          len({r.get("operator") for r in path_receipts}) == 2,
                          "Path receipts require 2 distinct authorities and operators"),
                {"authorities": [r.get("authority_id") for r in path_receipts]},
            ))
        if path_binding_sha:
            for i, rec in enumerate(path_receipts):
                aid = rec.get("authority_id")
                label = f"path_{i}_{aid}"
                report.run(
                    f"receipt.path.{i}.{aid}",
                    lambda rec=rec, label=label: h.verify_receipt_record(
                        rec, path_binding_sha, p38.PATH_TIMESTAMP_PURPOSE, anchors,
                        root_pems, lock.get("locked_at_utc"), lock.get("cutoff_utc"),
                        verify_openssl=verify_openssl,
                        receipt_dir=p("artifacts/receipts") / label))
        else:
            report.add("receipts.path_verification", False,
                       {"error": "Path binding unavailable"})

        # ---- market raw evidence vs lock ----
        def check_market_raw():
            late_info = prov.get("market_snapshots", {}).get("late", {})
            late_sha = late_info.get("sha256")
            matches = [c for c in captures
                       if c.get("source_id") == "nfldata_games_raw" and
                       c.get("sha256") == late_sha]
            h.require(len(matches) == 1, "late nfldata capture not unique in store")
            snapshot = p("artifacts/store") / matches[0]["snapshot_path"]
            h.require(h.sha256_file(snapshot) == late_sha, "late snapshot SHA mismatch")
            rows = {r["game_id"]: r for r in _load_csv_rows(snapshot)
                    if r.get("season") == "2026" and r.get("week") == "16" and
                    r.get("game_type") == "REG"}
            h.require(len(rows) == 16, "late snapshot does not have 16 Week 16 rows")
            for g in lock["games"]:
                r = rows.get(g["game_id"])
                h.require(r is not None, "late snapshot missing game " + g["game_id"])
                h.require(r.get("away_team") == g["away"] and
                          r.get("home_team") == g["home"] and
                          float(r.get("spread_line")) == g["market_line"] and
                          int(float(r.get("home_spread_odds"))) == g["home_price"] and
                          int(float(r.get("away_spread_odds"))) == g["away_price"],
                          "late snapshot market fields differ from lock for " + g["game_id"])
            return {"late_snapshot_sha256": late_sha}
        report.run("market_snapshot.raw_late_matches_lock", check_market_raw)

        # ---- Weeks 17-18 isolated schedule coverage ----
        def check_schedule_coverage():
            late_sha = prov.get("market_snapshots", {}).get("late", {}).get("sha256")
            matches = [c for c in captures
                       if c.get("source_id") == "nfldata_games_raw" and
                       c.get("sha256") == late_sha]
            h.require(len(matches) == 1, "late nfldata capture not unique")
            raw_path = p("artifacts/store") / matches[0]["snapshot_path"]
            prod_sched = None
            prod_ids = None
            if live_repo is not None:
                prod_path = Path(live_repo) / "data/nfl-schedule.json"
                h.require(prod_path.is_file(), "production schedule missing: " + str(prod_path))
                prod_sched = h.load_json(prod_path)
                if live_commit is not None:
                    proc = subprocess.run(
                        ["git", "-C", str(live_repo), "show",
                         f"{live_commit}:data/nfl-schedule.json"],
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                    h.require(proc.returncode == 0,
                              "cannot read production schedule at live commit")
                    h.require(prod_path.read_bytes() == proc.stdout,
                              "production schedule file differs from live commit")
                try:
                    week16 = next(w for w in prod_sched["weeks"] if w["week"] == 16)
                    prod_ids = sorted(
                        f"2026_16_{TEAM_ABBR[g['away']]}_{TEAM_ABBR[g['home']]}"
                        for g in week16["games"])
                except Exception as exc:
                    raise h.VerificationError("production Week 16 schedule invalid: " + str(exc))
            return h.verify_schedule_coverage(
                schedule_cov, raw_path, raw_snapshot_sha256=late_sha,
                captures=captures, production_schedule=prod_sched,
                production_week16_ids=prod_ids)
        report.run("schedule.weeks17_18_isolated_coverage", check_schedule_coverage)

        # ---- feature/historical reproduction artifacts (optional) ----
        if repro_dir is not None:
            report.run(
                "reproduction.rows16_and_games29",
                lambda: h.verify_reproduction_artifacts(package, repro_dir))

        extra = {
            "package_root": str(package),
            "human_review_policy": policy,
            "human_review_policy_version": p39.HUMAN_REVIEW_POLICY_VERSION,
            "human_review_policy_approval": p39.HUMAN_REVIEW_POLICY_APPROVAL,
            "human_review_policy_prospective_only": True,
            "human_review_policy_results": policy_results,
            "roots": {aid: {k: (str(v) if k == "pem" else v)
                            for k, v in info.items()} for aid, info in roots.items()},
            "binding": {"sha256": binding_sha} if binding_sha else None,
            "path_archive": path_result,
            "schedule_coverage": schedule_cov.get("weeks_covered"),
            "nodeployment": True,
            "no_bet": p38.NO_BET,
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
    ap = argparse.ArgumentParser(description="ATS 3.9 prospective verification and packaging (NO BET)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    vp = sub.add_parser("verify-package", help="independently verify an ATS 3.7/3.9 evidence package")
    vp.add_argument("--package", required=True)
    vp.add_argument("--roots-dir", required=True)
    vp.add_argument("--root", action="append", default=[],
                    help="optional override authority_id=path for an independently downloaded root")
    vp.add_argument("--code-repo", required=True)
    vp.add_argument("--dev-commit", required=True)
    vp.add_argument("--live-repo")
    vp.add_argument("--live-commit")
    vp.add_argument("--repro-dir")
    vp.add_argument("--policy", default=p39.HUMAN_REVIEW_POLICY,
                    choices=[p39.HUMAN_REVIEW_POLICY])
    vp.add_argument("--no-openssl", action="store_true")
    vp.add_argument("--out")

    vs = sub.add_parser("verify-standalone", help="verify a repaired ATS 3.9 standalone bundle")
    vs.add_argument("--package", required=True)
    vs.add_argument("--roots-dir", required=True)
    vs.add_argument("--root", action="append", default=[])
    vs.add_argument("--code-repo", required=True)
    vs.add_argument("--dev-commit", required=True)
    vs.add_argument("--live-repo")
    vs.add_argument("--live-commit")
    vs.add_argument("--repro-dir")
    vs.add_argument("--no-openssl", action="store_true")
    vs.add_argument("--out")

    bs = sub.add_parser("build-standalone", help="create a repaired standalone bundle from an immutable package")
    bs.add_argument("--source-package", required=True)
    bs.add_argument("--bundle", required=True)
    bs.add_argument("--monday-meta")
    bs.add_argument("--early-meta")
    bs.add_argument("--out")

    rs = sub.add_parser("reproduce-standalone", help="run portable 16-row and 29-game reproduction")
    rs.add_argument("--package", required=True)
    rs.add_argument("--code-repo", required=True)
    rs.add_argument("--out-dir", required=True)
    rs.add_argument("--out")

    sc = sub.add_parser("schedule-coverage", help="verify isolated Weeks 17-18 coverage")
    sc.add_argument("--coverage", required=True)
    sc.add_argument("--raw-snapshot", required=True)
    sc.add_argument("--captures")
    sc.add_argument("--production-schedule")
    sc.add_argument("--production-week16-ids", help="comma-separated production Week 16 IDs")
    sc.add_argument("--out")

    hr = sub.add_parser("human-review", help="evaluate the approved ATS 3.9 human-review policy")
    hr.add_argument("--subject", required=True)
    hr.add_argument("--policy", default=p39.HUMAN_REVIEW_POLICY,
                    choices=[p39.HUMAN_REVIEW_POLICY])
    hr.add_argument("--out")

    args = ap.parse_args()
    if args.cmd == "verify-package":
        result = verify_live_package(
            args.package, args.roots_dir, args.code_repo, args.dev_commit,
            args.policy, live_repo=args.live_repo, live_commit=args.live_commit,
            repro_dir=args.repro_dir, verify_openssl=not args.no_openssl,
            root_overrides=_parse_roots(args.root))
        text = json.dumps(result, indent=2, sort_keys=True) + "\n"
        if args.out:
            Path(args.out).write_text(text)
        print(json.dumps({"summary": result["summary"],
                          "human_review_policy": result.get("human_review_policy"),
                          "human_review_policy_results": result.get("human_review_policy_results")},
                         indent=2, sort_keys=True))
        return 0 if result["summary"]["all_passed"] else 1
    if args.cmd == "verify-standalone":
        from ats39 import standalone
        result = standalone.verify_standalone_package(
            args.package, args.roots_dir, args.code_repo, args.dev_commit,
            live_repo=args.live_repo, live_commit=args.live_commit,
            repro_dir=args.repro_dir, verify_openssl=not args.no_openssl,
            root_overrides=_parse_roots(args.root))
        text = json.dumps(result, indent=2, sort_keys=True) + "\n"
        if args.out:
            Path(args.out).write_text(text)
        print(json.dumps({"summary": result["summary"],
                          "human_review_policy": result.get("human_review_policy"),
                          "standalone_packaging": result.get("standalone_packaging")},
                         indent=2, sort_keys=True))
        return 0 if result["summary"]["all_passed"] else 1
    if args.cmd == "build-standalone":
        from ats39 import standalone
        result = standalone.build_standalone_bundle(
            args.source_package, args.bundle,
            monday_meta=args.monday_meta, early_meta=args.early_meta)
        text = json.dumps(result, indent=2, sort_keys=True) + "\n"
        if args.out:
            Path(args.out).write_text(text)
        print(text)
        return 0
    if args.cmd == "reproduce-standalone":
        from ats39 import standalone
        result = standalone.reproduce_standalone_package(
            args.package, args.code_repo, args.out_dir)
        text = json.dumps(result, indent=2, sort_keys=True) + "\n"
        if args.out:
            Path(args.out).write_text(text)
        print(text)
        return 0 if result.get("all_passed") else 1
    if args.cmd == "schedule-coverage":
        coverage = h.load_json(args.coverage)
        captures = None
        if args.captures:
            captures = [json.loads(line) for line in Path(args.captures).read_text().splitlines()
                        if line.strip()]
        prod = h.load_json(args.production_schedule) if args.production_schedule else None
        prod_ids = args.production_week16_ids.split(",") if args.production_week16_ids else None
        result = h.verify_schedule_coverage(
            coverage, args.raw_snapshot, captures=captures,
            production_schedule=prod, production_week16_ids=prod_ids)
        text = json.dumps(result, indent=2, sort_keys=True) + "\n"
        if args.out:
            Path(args.out).write_text(text)
        print(text)
        return 0
    if args.cmd == "human-review":
        result = policy39.evaluate_human_review(h.load_json(args.subject), args.policy)
        text = json.dumps(result, indent=2, sort_keys=True) + "\n"
        if args.out:
            Path(args.out).write_text(text)
        print(text)
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
