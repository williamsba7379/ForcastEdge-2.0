"""ATS 3.9 standalone evidence packaging repair and verification (NO BET).

The original ATS 3.7 Week 16 package at 28c007a is immutable. This module
creates a derived standalone bundle when explicitly invoked: it adds the
missing nfldata commit metadata, rewrites feature-provenance paths to be
package-relative, adds portable reproduction scripts, sanitizes the schedule
coverage path reference, and recomputes the derived bundle's package hash
manifest. It never edits the source package, lock, archive, receipts or
reservations, and it does not retroactively apply the ATS 3.9 policy.
"""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path, PurePosixPath

from ats38 import hardening as h
from ats39 import policy as policy39
from ats39 import protocol as p39

SOURCE_THRESHOLD_KEYS = (
    "version", "development_commit", "locked_pipeline_code_sha256",
    "raw_stats", "games", "flags", "feature_rows_sha256",
)


def _forbidden(value):
    text = str(value)
    return any(marker in text for marker in p39.FORBIDDEN_PATH_MARKERS)


def _safe_relative(value, label):
    if not isinstance(value, str) or not value:
        raise h.VerificationError(label + " path must be a non-empty string")
    if _forbidden(value):
        raise h.VerificationError(label + " path contains a forbidden absolute marker")
    pp = PurePosixPath(value)
    if pp.is_absolute() or "\\" in value or ".." in pp.parts:
        raise h.VerificationError(label + " path must be package-relative without ..")
    return value


def _load_json(path):
    return h.load_json(path)


def _parse_manifest(package_root):
    root = Path(package_root).resolve()
    manifest_path = root / "results/package_sha256.txt"
    if not manifest_path.is_file():
        raise h.VerificationError("package hash manifest missing: results/package_sha256.txt")
    listed = {}
    for line in manifest_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        if "  " not in line:
            raise h.VerificationError("invalid package hash manifest line")
        digest, rel = line.split("  ", 1)
        if rel in listed:
            raise h.VerificationError("duplicate package manifest entry: " + rel)
        if not h.is_hex64(digest):
            raise h.VerificationError("invalid package manifest digest for " + rel)
        listed[rel] = digest
    on_disk = sorted(
        x.relative_to(root).as_posix() for x in root.rglob("*")
        if x.is_file() and x.relative_to(root).as_posix() != "results/package_sha256.txt")
    mismatches = []
    for rel, digest in listed.items():
        target = root / rel
        if not target.is_file() or h.sha256_file(target) != digest:
            mismatches.append(rel)
    if mismatches:
        raise h.VerificationError(
            "package files differ from package_sha256.txt: " + ",".join(sorted(mismatches)[:5]))
    if sorted(listed) != on_disk:
        extra = sorted(set(on_disk) - set(listed))
        missing = sorted(set(listed) - set(on_disk))
        raise h.VerificationError(
            "package_sha256.txt file coverage mismatch; missing=" + str(missing[:5]) +
            " extra=" + str(extra[:5]))
    return listed


def verify_package_manifest(package_root):
    listed = _parse_manifest(package_root)
    root = Path(package_root).resolve()
    return {
        "files": len(listed),
        "manifest_sha256": h.sha256_file(root / "results/package_sha256.txt"),
    }


def _load_commit_object(path, label):
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(doc, list):
        if len(doc) != 1:
            raise h.VerificationError(label + " commit metadata must contain one commit")
        obj = doc[0]
    elif isinstance(doc, dict):
        obj = doc
    else:
        raise h.VerificationError(label + " commit metadata must be an object or list")
    if not isinstance(obj, dict):
        raise h.VerificationError(label + " commit metadata object invalid")
    sha = obj.get("sha")
    if not isinstance(sha, str) or len(sha) != 40 or any(c not in "0123456789abcdef" for c in sha):
        raise h.VerificationError(label + " commit metadata sha invalid")
    try:
        date = obj["commit"]["committer"]["date"]
    except (KeyError, TypeError) as exc:
        raise h.VerificationError(label + " commit metadata committer date missing") from exc
    h.parse_utc(date)
    return obj, {"sha": sha, "commit_time_utc": date}


def _metadata_list_doc(commit_obj, path):
    return [commit_obj]


def _source_market_path(package_root, provenance, label, expected_prefix):
    root = Path(package_root).resolve()
    info = provenance.get("market_snapshots", {}).get(label)
    if not isinstance(info, dict):
        raise h.VerificationError("feature provenance market snapshot missing: " + label)
    value = info.get("path")
    if not isinstance(value, str) or not value:
        raise h.VerificationError("feature provenance path missing: " + label)
    candidates = []
    if not Path(value).is_absolute() and ".." not in PurePosixPath(value).parts:
        candidates.append(root / value)
    candidates.append(root / expected_prefix / Path(value).name)
    target = next((p for p in candidates if p.is_file()), None)
    if target is None:
        raise h.VerificationError("packaged market input missing for " + label + ": " + Path(value).name)
    rel = target.resolve().relative_to(root).as_posix()
    if h.sha256_file(target) != info.get("sha256"):
        raise h.VerificationError("packaged market input SHA mismatch: " + label)
    if target.stat().st_size != info.get("bytes"):
        raise h.VerificationError("packaged market input byte size mismatch: " + label)
    if not rel.startswith(expected_prefix + "/"):
        raise h.VerificationError("packaged market input is outside expected package folder: " + label)
    return target, rel


def _write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _recompute_package_manifest(package_root):
    root = Path(package_root).resolve()
    files = sorted(
        x.relative_to(root).as_posix() for x in root.rglob("*")
        if x.is_file() and x.relative_to(root).as_posix() != "results/package_sha256.txt")
    manifest_path = root / "results/package_sha256.txt"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"{h.sha256_file(root / rel)}  {rel}" for rel in files]
    manifest_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _sha_or_none(path):
    path = Path(path)
    return h.sha256_file(path) if path.is_file() else None


def build_standalone_bundle(source_package, bundle_dir, monday_meta=None, early_meta=None):
    """Create a repaired, standalone derived bundle; source package is immutable."""
    source = Path(source_package).resolve()
    out = Path(bundle_dir).resolve()
    source_files_before = verify_package_manifest(source)
    if out.exists():
        if not out.is_dir():
            raise h.VerificationError("bundle destination is not a directory")
        if any(out.iterdir()):
            raise h.VerificationError("bundle destination must be empty or absent")
    else:
        out.mkdir(parents=True)

    source_prov_path = source / "artifacts/work/feature_provenance.json"
    source_prov_raw = source_prov_path.read_bytes()
    prov = json.loads(source_prov_raw)
    ms = prov.get("market_snapshots", {})
    monday_csv, monday_rel = _source_market_path(source, prov, "monday", "artifacts/provenance")
    early_csv, early_rel = _source_market_path(source, prov, "early", "artifacts/provenance")
    late_csv, late_rel = _source_market_path(source, prov, "late", "artifacts/store/snapshots")

    meta_specs = (
        ("monday", monday_meta, source / p39.NDFL_DATA_COMMIT_METADATA["monday"], monday_rel, ms["monday"]),
        ("early", early_meta, source / p39.NDFL_DATA_COMMIT_METADATA["early"], early_rel, ms["early"]),
    )
    commit_objects = {}
    metadata_rel = {}
    for label, supplied, default_path, csv_rel, csv_info in meta_specs:
        meta_path = Path(supplied) if supplied else default_path
        if not meta_path.is_file():
            raise h.VerificationError(
                "missing nfldata commit metadata for " + label + ": " + str(meta_path.name))
        obj, parsed = _load_commit_object(meta_path, label)
        if parsed["sha"] != csv_info.get("commit_sha"):
            raise h.VerificationError(label + " commit metadata SHA differs from provenance")
        if parsed["commit_time_utc"] != csv_info.get("commit_time_utc"):
            raise h.VerificationError(label + " commit metadata time differs from provenance")
        commit_objects[label] = obj
        metadata_rel[label] = p39.NDFL_DATA_COMMIT_METADATA[label]

    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(source, out, dirs_exist_ok=True, ignore=ignore)

    # Add the missing raw GitHub commit metadata expected by the feature builder.
    metadata_info = {}
    for label in ("monday", "early"):
        dest = out / metadata_rel[label]
        _write_json(dest, [commit_objects[label]])
        metadata_info[label] = {
            "path": metadata_rel[label],
            "sha256": h.sha256_file(dest),
            "bytes": dest.stat().st_size,
            "commit_sha": commit_objects[label]["sha"],
            "commit_time_utc": commit_objects[label]["commit"]["committer"]["date"],
        }

    # Rewrite feature provenance paths to package-relative portable paths.
    new_prov = copy.deepcopy(prov)
    news = new_prov["market_snapshots"]
    news["monday"]["path"] = monday_rel
    news["early"]["path"] = early_rel
    news["late"]["path"] = late_rel
    new_prov.update({
        "standalone_packaging_version": p39.STANDALONE_PACKAGING_VERSION,
        "path_base": "package_root",
        "portable_paths": True,
        "original_feature_provenance_sha256": h.sha256_bytes(source_prov_raw),
        "nfldata_commit_metadata": {
            "monday": {"path": metadata_rel["monday"], "sha256": metadata_info["monday"]["sha256"]},
            "early": {"path": metadata_rel["early"], "sha256": metadata_info["early"]["sha256"]},
        },
    })
    _write_json(out / "artifacts/work/feature_provenance.json", new_prov)

    # Remove the historical absolute production schedule path reference.
    sched_path = out / "artifacts/work/schedule_coverage.json"
    if sched_path.is_file():
        sched = _load_json(sched_path)
        old = sched.get("schedule_snapshot_path")
        if isinstance(old, str) and (Path(old).is_absolute() or _forbidden(old)):
            sched["schedule_snapshot_path"] = "code_repo:data/nfl-schedule.json"
            sched["schedule_snapshot_path_portable"] = True
            _write_json(sched_path, sched)

    # Add portable reproduction scripts from ATS 3.9 source templates.
    templates = Path(__file__).resolve().parent / "portable"
    script_info = {}
    for rel, name in (
        (p39.PORTABLE_BUILDER, "build_week16_features_portable.py"),
        (p39.PORTABLE_VALIDATOR, "validate_locked_features_portable.py"),
    ):
        src = templates / name
        if not src.is_file():
            raise h.VerificationError("portable script template missing: " + name)
        text = src.read_text(encoding="utf-8")
        if _forbidden(text):
            raise h.VerificationError("portable script template contains a forbidden absolute path")
        dest = out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        script_info[rel] = {"sha256": h.sha256_file(dest), "bytes": dest.stat().st_size}

    for rel, info in (
        (monday_rel, ms["monday"]), (early_rel, ms["early"]), (late_rel, ms["late"]),
    ):
        target = out / rel
        if h.sha256_file(target) != info["sha256"]:
            raise h.VerificationError("copied market input changed: " + rel)

    packaging_manifest = {
        "version": p39.STANDALONE_PACKAGING_VERSION,
        "status": "DERIVED_STANDALONE_BUNDLE",
        "research_only": True,
        "no_bet": p39.NO_BET,
        "no_2027": True,
        "original_2027_protocol_preserved": True,
        "prospective_packaging_only": True,
        "retroactive_policy_application": False,
        "human_review_policy_applied_to_historical_flags": False,
        "week16_lock_or_archive_modified": False,
        "source_package_manifest_sha256": source_files_before["manifest_sha256"],
        "source_package_file_count": source_files_before["files"],
        "source_feature_provenance_sha256": h.sha256_bytes(source_prov_raw),
        "lock_sha256": h.sha256_file(out / "artifacts/archive/2026/week-16/lock.json"),
        "path_archive_sha256": _sha_or_none(out / "artifacts/path_archive/2026/week-16/timestamps.json"),
        "archive_manifest_sha256": h.sha256_file(out / "artifacts/archive/archive_manifest.jsonl"),
        "market_paths": {
            "monday": monday_rel,
            "early": early_rel,
            "late": late_rel,
        },
        "nfldata_commit_metadata": metadata_info,
        "portable_scripts": script_info,
        "absolute_workspace_paths_removed_from_feature_provenance": True,
        "absolute_workspace_path_removed_from_schedule_coverage": True,
    }
    _write_json(out / "artifacts/provenance/standalone_packaging_manifest.json", packaging_manifest)

    _recompute_package_manifest(out)
    bundle_manifest = verify_package_manifest(out)

    # Explicitly prove the immutable source package did not change.
    source_files_after = verify_package_manifest(source)
    if source_files_after != source_files_before:
        raise h.VerificationError("immutable source package changed during bundle creation")
    if h.sha256_file(out / "artifacts/archive/2026/week-16/lock.json") != \
            h.sha256_file(source / "artifacts/archive/2026/week-16/lock.json"):
        raise h.VerificationError("derived lock differs from source lock")
    if h.sha256_file(out / "artifacts/archive/archive_manifest.jsonl") != \
            h.sha256_file(source / "artifacts/archive/archive_manifest.jsonl"):
        raise h.VerificationError("derived archive manifest differs from source archive manifest")

    return {
        "status": "BUILT_DERIVED_STANDALONE_BUNDLE",
        "version": p39.STANDALONE_PACKAGING_VERSION,
        "source_package": {
            "file_count": source_files_before["files"],
            "manifest_sha256": source_files_before["manifest_sha256"],
            "unchanged_after_build": True,
        },
        "bundle": {
            "file_count": bundle_manifest["files"],
            "manifest_sha256": bundle_manifest["manifest_sha256"],
        },
        "nfldata_commit_metadata": metadata_info,
        "market_paths": {
            "monday": monday_rel,
            "early": early_rel,
            "late": late_rel,
        },
        "portable_scripts": script_info,
        "lock_unchanged": True,
        "archive_manifest_unchanged": True,
        "feature_provenance_paths_portable": True,
        "schedule_coverage_path_portable": True,
        "no_bet": p39.NO_BET,
        "no_2027": True,
        "retroactive_policy_application": False,
    }


def _load_bundle_provenance(bundle_root):
    return _load_json(Path(bundle_root) / "artifacts/work/feature_provenance.json")


def check_feature_provenance_paths(bundle_root):
    root = Path(bundle_root).resolve()
    raw = (root / "artifacts/work/feature_provenance.json").read_text(encoding="utf-8")
    if _forbidden(raw):
        raise h.VerificationError("feature provenance still contains an absolute workspace path")
    prov = json.loads(raw)
    ms = prov.get("market_snapshots", {})
    expected_prefix = {
        "monday": "artifacts/provenance/",
        "early": "artifacts/provenance/",
        "late": "artifacts/store/snapshots/",
    }
    out = {}
    for label in ("monday", "early", "late"):
        info = ms.get(label, {})
        rel = _safe_relative(info.get("path"), label)
        if not rel.startswith(expected_prefix[label]):
            raise h.VerificationError(label + " market path is outside its package folder")
        target = (root / rel).resolve()
        try:
            target.relative_to(root)
        except ValueError as exc:
            raise h.VerificationError(label + " market path escapes package root") from exc
        if not target.is_file():
            raise h.VerificationError(label + " packaged market input missing: " + rel)
        if h.sha256_file(target) != info.get("sha256"):
            raise h.VerificationError(label + " packaged market input SHA mismatch")
        if target.stat().st_size != info.get("bytes"):
            raise h.VerificationError(label + " packaged market input byte size mismatch")
        out[label] = {"path": rel, "sha256": info["sha256"], "bytes": info["bytes"]}
    sched = _load_json(root / "artifacts/work/schedule_coverage.json")
    sp = sched.get("schedule_snapshot_path")
    if not isinstance(sp, str) or Path(sp).is_absolute() or _forbidden(sp):
        raise h.VerificationError("schedule coverage path is not portable/relative")
    out["schedule_snapshot_path"] = sp
    return out


def check_nfldata_commit_metadata(bundle_root):
    root = Path(bundle_root).resolve()
    prov = _load_bundle_provenance(root)
    ms = prov.get("market_snapshots", {})
    out = {}
    for label in ("monday", "early"):
        rel = p39.NDFL_DATA_COMMIT_METADATA[label]
        path = root / rel
        if not path.is_file():
            raise h.VerificationError("missing nfldata commit metadata file: " + rel)
        obj, parsed = _load_commit_object(path, label)
        info = ms.get(label, {})
        if parsed["sha"] != info.get("commit_sha"):
            raise h.VerificationError(label + " metadata commit SHA differs from provenance")
        if parsed["commit_time_utc"] != info.get("commit_time_utc"):
            raise h.VerificationError(label + " metadata commit time differs from provenance")
        link = prov.get("nfldata_commit_metadata", {}).get(label, {})
        if link.get("path") != rel or link.get("sha256") != h.sha256_file(path):
            raise h.VerificationError(label + " metadata link in provenance differs from file")
        csv_rel = _safe_relative(info.get("path"), label + " CSV")
        csv_path = root / csv_rel
        if not csv_path.is_file() or h.sha256_file(csv_path) != info.get("sha256"):
            raise h.VerificationError(label + " raw CSV SHA differs from provenance")
        out[label] = {
            "path": rel,
            "sha256": h.sha256_file(path),
            "commit_sha": parsed["sha"],
            "commit_time_utc": parsed["commit_time_utc"],
        }
    return out


def check_portable_scripts(bundle_root):
    root = Path(bundle_root).resolve()
    out = {}
    for rel in (p39.PORTABLE_BUILDER, p39.PORTABLE_VALIDATOR):
        path = root / rel
        if not path.is_file():
            raise h.VerificationError("portable script missing: " + rel)
        text = path.read_text(encoding="utf-8")
        if _forbidden(text):
            raise h.VerificationError("portable script contains a forbidden absolute marker: " + rel)
        if "--spreads-dir" not in text or "--package-root" not in text:
            raise h.VerificationError("portable script lacks required relative options: " + rel)
        out[rel] = {"sha256": h.sha256_file(path), "bytes": path.stat().st_size}
    return out


def check_repair_manifest(bundle_root):
    root = Path(bundle_root).resolve()
    listed = _parse_manifest(root)
    required = [
        "artifacts/work/feature_provenance.json",
        "artifacts/work/schedule_coverage.json",
        "artifacts/provenance/standalone_packaging_manifest.json",
        p39.PORTABLE_BUILDER,
        p39.PORTABLE_VALIDATOR,
        p39.NDFL_DATA_COMMIT_METADATA["monday"],
        p39.NDFL_DATA_COMMIT_METADATA["early"],
    ]
    missing = [rel for rel in required if rel not in listed]
    if missing:
        raise h.VerificationError("bundle manifest misses repaired entries: " + str(missing))
    return {
        "entries": len(listed),
        "required_entries_present": True,
        "repair_manifest_sha256": h.sha256_file(
            root / "artifacts/provenance/standalone_packaging_manifest.json"),
    }


def verify_standalone_package(package_root, roots_dir, code_repo, dev_commit,
                              live_repo=None, live_commit=None, repro_dir=None,
                              verify_openssl=True, root_overrides=None):
    """Run core ATS 3.9 verification plus standalone-packaging repair checks."""
    from ats39 import verify_package as vp39
    base = vp39.verify_live_package(
        package_root, roots_dir, code_repo, dev_commit,
        policy=p39.HUMAN_REVIEW_POLICY, live_repo=live_repo, live_commit=live_commit,
        repro_dir=repro_dir, verify_openssl=verify_openssl,
        root_overrides=root_overrides)
    checks = list(base.get("checks", []))
    details = {}

    def add(name, fn):
        try:
            value = fn()
            checks.append({"name": name, "ok": True, "detail": value})
            details[name] = value
        except Exception as exc:
            checks.append({"name": name, "ok": False, "detail": {"error": str(exc)}})

    add("standalone.feature_provenance_paths_portable",
        lambda: check_feature_provenance_paths(package_root))
    add("standalone.nfldata_commit_metadata_bound",
        lambda: check_nfldata_commit_metadata(package_root))
    add("standalone.portable_scripts_path_free",
        lambda: check_portable_scripts(package_root))
    add("standalone.package_manifest_includes_repairs",
        lambda: check_repair_manifest(package_root))

    failed = [c for c in checks if not c["ok"]]
    base["version"] = "ats39-standalone-package-verification-1.0"
    base["checks"] = checks
    base["summary"] = {
        "all_passed": not failed,
        "checks_total": len(checks),
        "checks_failed": len(failed),
        "checks_passed": len(checks) - len(failed),
        "failed_checks": failed,
    }
    base["standalone_packaging"] = {
        "version": p39.STANDALONE_PACKAGING_VERSION,
        "checks": details,
        "prospective_only": True,
        "retroactive_policy_application": False,
    }
    base["human_review_policy"] = p39.HUMAN_REVIEW_POLICY
    base["human_review_policy_version"] = p39.HUMAN_REVIEW_POLICY_VERSION
    base["human_review_policy_prospective_only"] = True
    return base


def reproduce_standalone_package(package_root, code_repo, out_dir):
    """Run the portable builder and validator using only package files + code repo."""
    root = Path(package_root).resolve()
    spreads = Path(code_repo).resolve() / "research/spreads"
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    rows_path = out / "reviewed_feature_rows.json"
    prov_path = out / "feature_provenance.json"
    games_path = out / "locked_week14_reproduction.json"

    builder = root / p39.PORTABLE_BUILDER
    validator = root / p39.PORTABLE_VALIDATOR
    if not builder.is_file() or not validator.is_file():
        raise h.VerificationError("portable reproduction scripts missing from bundle")
    if not spreads.is_dir():
        raise h.VerificationError("code repository research/spreads folder missing")

    p1 = subprocess.run(
        [sys.executable, str(builder), "--package-root", str(root),
         "--spreads-dir", str(spreads), "--out", str(rows_path),
         "--provenance-out", str(prov_path)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if p1.returncode != 0:
        raise h.VerificationError(
            "portable feature builder failed: " + (p1.stderr or p1.stdout)[-400:])

    p2 = subprocess.run(
        [sys.executable, str(validator), "--package-root", str(root),
         "--spreads-dir", str(spreads), "--out", str(games_path)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if p2.returncode != 0:
        raise h.VerificationError(
            "portable 29-game validator failed: " + (p2.stderr or p2.stdout)[-400:])

    pkg_rows = (root / "artifacts/work/reviewed_feature_rows.json").read_bytes()
    rep_rows = rows_path.read_bytes()
    if rep_rows != pkg_rows:
        raise h.VerificationError("portable regenerated 16 feature rows are not byte-identical")
    pkg_prov = _load_bundle_provenance(root)
    rep_prov = _load_json(prov_path)
    for key in SOURCE_THRESHOLD_KEYS:
        if rep_prov.get(key) != pkg_prov.get(key):
            raise h.VerificationError("portable feature provenance mismatch: " + key)
    if _forbidden(prov_path.read_text(encoding="utf-8")):
        raise h.VerificationError("portable regenerated provenance contains an absolute path")
    for label in ("monday", "early", "late"):
        rp = rep_prov.get("market_snapshots", {}).get(label, {})
        pp = pkg_prov.get("market_snapshots", {}).get(label, {})
        if rp.get("sha256") != pp.get("sha256"):
            raise h.VerificationError("portable market snapshot SHA mismatch: " + label)
        rpath = _safe_relative(rp.get("path"), "regenerated " + label)
        if rpath != pp.get("path"):
            raise h.VerificationError("portable market snapshot path mismatch: " + label)
        if label in ("monday", "early"):
            for key in ("commit_sha", "commit_time_utc"):
                if rp.get(key) != pp.get(key):
                    raise h.VerificationError("portable commit metadata mismatch: " + label + "." + key)
        else:
            for key in ("seq", "record_sha256", "retrieved_at_utc", "source_id"):
                if rp.get(key) != pp.get(key):
                    raise h.VerificationError("portable late capture mismatch: " + label + "." + key)

    pkg_games = (root / "artifacts/provenance/locked_week14_reproduction.json").read_bytes()
    rep_games = games_path.read_bytes()
    pkg_games_obj = json.loads(pkg_games)
    rep_games_obj = json.loads(rep_games)
    if rep_games_obj != pkg_games_obj:
        raise h.VerificationError("portable 29-game reproduction differs from packaged copy")
    if rep_games_obj.get("all_passed") is not True or rep_games_obj.get("game_count") != 29:
        raise h.VerificationError("portable 29-game reproduction did not pass all 29 games")
    if rep_games_obj.get("weeks_game_counts") != {"2026_13": 14, "2026_14": 15}:
        raise h.VerificationError("portable 29-game week counts mismatch")
    expected_checks = {
        "agreement": True, "disruption": True, "qb_pass_epa_diff": True,
        "rest_diff": True, "trenches": True,
    }
    if rep_games_obj.get("checks") != expected_checks:
        raise h.VerificationError("portable 29-game checks mismatch")

    return {
        "all_passed": True,
        "feature_rows_16": {
            "games": len(json.loads(rep_rows).get("rows", [])),
            "sha256": h.sha256_bytes(rep_rows),
            "byte_identical_to_package": True,
            "provenance_fields_match": True,
            "regenerated_market_paths_portable": True,
        },
        "historical_games_29": {
            "game_count": rep_games_obj["game_count"],
            "weeks_game_counts": rep_games_obj["weeks_game_counts"],
            "checks": rep_games_obj["checks"],
            "all_passed": rep_games_obj["all_passed"],
            "sha256": h.sha256_bytes(rep_games),
            "byte_identical_to_package": rep_games == pkg_games,
            "object_equal_to_package": True,
        },
        "outputs": {
            "rows": rows_path.name,
            "provenance": prov_path.name,
            "historical_reproduction": games_path.name,
        },
        "prospective_only": True,
        "retroactive_policy_application": False,
    }
