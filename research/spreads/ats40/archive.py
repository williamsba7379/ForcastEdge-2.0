"""Generalized ATS 4.0 archive and Path verification for Weeks 16-18.

The verifier never trusts stored custody fields. It recomputes lock validation,
canonical bindings, archive manifest chains, Path separation/grading flags,
strict UTC timestamps and actual OpenSSL RFC 3161 receipt custody for any fixed
season 2026 week (16, 17 or 18).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from ats34 import evidence
from ats36 import binding as b36
from ats36 import custody
from ats36 import reservation as resmod
from ats37 import path_archive as pa
from ats38 import hardening as h38
from ats40 import crypto, runtime
from ats40 import protocol as p40
from ats40.timeparse import TimestampError, parse_utc, validate_utc_fields, zulu

HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


class ArchiveVerificationError(ValueError):
    """Raised when ATS 4.0 archive verification fails closed."""


def require(condition, message):
    if not condition:
        raise ArchiveVerificationError(str(message))


def _hex64(value):
    return isinstance(value, str) and bool(HEX64_RE.match(value))


def _canon_sha(obj):
    return h38.sha256_bytes(h38.canonical_json_bytes(obj))


def _strict_scan(obj, label):
    try:
        validate_utc_fields(obj, label)
    except TimestampError as exc:
        raise ArchiveVerificationError(str(exc)) from exc


def _strict_parse(value, label):
    try:
        return parse_utc(value)
    except TimestampError as exc:
        raise ArchiveVerificationError(label + ": " + str(exc)) from exc


def reject_path_grading(subject, label, require_explicit_false=True):
    try:
        return runtime.reject_unauthorized_grading(
            subject, label, require_explicit_false=require_explicit_false)
    except runtime.RuntimeGateError as exc:
        raise ArchiveVerificationError(str(exc)) from exc


def _is_synthetic(payload):
    return (payload.get("synthetic_only") is True or
            payload.get("synthetic_rehearsal") is True)


def validate_lock_payload(payload, manifest=None, *, season=None, week=None,
                          allow_synthetic=True):
    """Validate a lock payload for any fixed 2026 week (16-18)."""
    require(isinstance(payload, dict), "lock payload must be an object")
    require(payload.get("version") == p40.EXPECTED_LOCK_VERSION,
            "unexpected lock version: " + repr(payload.get("version")))
    if season is None:
        season = payload.get("season")
    if week is None:
        week = payload.get("week")
    require(not isinstance(season, bool) and not isinstance(week, bool),
            "lock season/week must be integers")
    try:
        season, week = int(season), int(week)
        p40.week_config(season, week)
    except (TypeError, ValueError) as exc:
        raise ArchiveVerificationError("lock season/week invalid: " + str(exc)) from exc
    require(payload.get("season") == season and payload.get("week") == week,
            "lock season/week mismatch")
    require(payload.get("status") == p40.NO_BET and
            payload.get("research_only") is True,
            "lock must be research-only NO BET")
    require(payload.get("no_2027") is True and
            payload.get("primary_validation_untouched") is True,
            "lock must preserve primary validation and exclude 2027")
    syn_flag = payload.get("synthetic_only")
    syn_reh = payload.get("synthetic_rehearsal")
    for key, value in (("synthetic_only", syn_flag),
                       ("synthetic_rehearsal", syn_reh)):
        if value is not None:
            require(type(value) is bool, "lock " + key + " must be boolean")
    if not allow_synthetic:
        require(syn_flag is False and syn_reh is False,
                "live lock must explicitly set synthetic flags false")
    if syn_flag is True or syn_reh is True:
        require(allow_synthetic, "synthetic lock rejected in live-only verification")
    require(payload.get("models") == p40.EXPECTED_PRIMARY_MODELS,
            "lock secondary model set mismatch; Path must not be a graded model")
    for key in ("evidence_manifest_sha256", "feature_snapshot_sha256", "schedule_sha256"):
        require(_hex64(payload.get(key)), "lock digest field invalid: " + key)
    _strict_scan(payload, f"lock[{season}/week-{week:02d}]")
    locked = _strict_parse(payload.get("locked_at_utc"), "lock.locked_at_utc")
    cutoff = _strict_parse(payload.get("cutoff_utc"), "lock.cutoff_utc")
    require(locked < cutoff, "lock time must be strictly before cutoff")
    games = payload.get("games")
    require(isinstance(games, list) and len(games) == 16,
            "lock must contain 16 games")
    ids = []
    prefix = p40.expected_week_game_prefix(season, week)
    for g in games:
        require(isinstance(g, dict), "lock game row must be an object")
        for key in ("game_id", "home", "away", "kickoff_utc",
                    "market_line", "home_price", "away_price"):
            require(key in g, "lock game row missing " + key)
        gid = g.get("game_id")
        require(isinstance(gid, str) and gid.startswith(prefix),
                "lock game ID must match season/week prefix: " + str(gid))
        require(g.get("home") != g.get("away"), "lock game home equals away")
        kick = _strict_parse(g.get("kickoff_utc"), "lock game kickoff")
        require(kick > cutoff, "lock game kickoff must be after cutoff: " + str(gid))
        ids.append(gid)
    require(len(set(ids)) == 16 and all(isinstance(x, str) and x for x in ids),
            "lock game IDs must be 16 unique strings")
    preds = payload.get("predictions", [])
    keys = [(p.get("game_id"), p.get("model"), p.get("mode"))
            for p in preds if isinstance(p, dict)]
    require(len(preds) == 128 and len(set(keys)) == 128,
            "lock must contain 128 unique model/mode predictions")
    require(set(p.get("game_id") for p in preds) == set(ids),
            "lock predictions game IDs mismatch")
    require(set(p.get("model") for p in preds) == set(p40.EXPECTED_PRIMARY_MODELS),
            "lock predictions model set mismatch; Path must not be graded")
    require(set(p.get("mode") for p in preds) == set(p40.EXPECTED_MODES),
            "lock prediction modes mismatch")
    if manifest is not None:
        require(isinstance(manifest, dict), "manifest must be an object")
        require(manifest.get("manifest_sha256") == payload.get("evidence_manifest_sha256"),
                "lock evidence manifest digest does not match manifest")
    reject_path_grading(payload, "lock_payload", require_explicit_false=False)
    return ids


def build_market_snapshot(payload):
    games = payload.get("games")
    require(isinstance(games, list) and games, "lock games missing for market snapshot")
    rows = [{
        "game_id": g["game_id"],
        "home": g["home"],
        "away": g["away"],
        "kickoff_utc": g["kickoff_utc"],
        "market_line": g["market_line"],
        "home_price": g["home_price"],
        "away_price": g["away_price"],
    } for g in games]
    rows.sort(key=lambda r: r["game_id"])
    return rows


def build_manifest_components(manifest):
    require(isinstance(manifest, dict), "manifest must be an object")
    entries = []
    for entry in sorted(manifest.get("entries", []), key=lambda x: x["source_id"]):
        entries.append({
            "source_id": entry["source_id"],
            "record_sha256": entry["record_sha256"],
            "sha256": entry["sha256"],
            "bytes": entry["bytes"],
            "retrieved_at_utc": entry["retrieved_at_utc"],
            "evidence_classes": sorted(entry["evidence_classes"]),
        })
    return {
        "manifest_sha256": manifest.get("manifest_sha256"),
        "cutoff_utc": manifest.get("cutoff_utc"),
        "as_of_utc": manifest.get("as_of_utc"),
        "store_head_sha256": manifest.get("store_head_sha256"),
        "captured_classes": sorted(manifest.get("captured_classes", [])),
        "expected_classes": sorted(manifest.get("expected_classes", [])),
        "missing_classes": sorted(manifest.get("missing_classes", [])),
        "records_considered": manifest.get("records_considered"),
        "entries": entries,
    }


def build_binding(payload, manifest, path_shadow_sha256, model_versions):
    """Recompute the canonical complete-archive binding for any week."""
    validate_lock_payload(payload, manifest)
    require(_hex64(path_shadow_sha256), "path shadow digest invalid")
    require(isinstance(manifest, dict), "manifest must be an object")
    manifest_sha = manifest.get("manifest_sha256")
    require(_hex64(manifest_sha), "manifest digest invalid")
    require(manifest_sha == payload.get("evidence_manifest_sha256"),
            "lock evidence manifest digest does not match manifest")
    # Canonical lock bytes include a trailing newline in every prior protocol.
    lock_sha = h38.sha256_bytes(h38.canonical_json_bytes(payload) + b"\n")
    ids = sorted(g["game_id"] for g in payload["games"])
    models = list(model_versions)
    if [m.get("model") for m in models] != [s["model"] for s in p40.MODEL_SPECS]:
        raise ArchiveVerificationError(
            "model version list does not match fixed research models")
    markets = build_market_snapshot(payload)
    binding = {
        "version": p40.SECONDARY_BINDING_VERSION,
        "purpose": p40.PRIMARY_TIMESTAMP_PURPOSE,
        "status": p40.NO_BET,
        "season": int(payload["season"]),
        "week": int(payload["week"]),
        "locked_at_utc": payload["locked_at_utc"],
        "cutoff_utc": payload["cutoff_utc"],
        "lock_sha256": lock_sha,
        "path_shadow_sha256": path_shadow_sha256,
        "payload_models": list(payload["models"]),
        "model_versions": models,
        "model_versions_sha256": _canon_sha(models),
        "game_ids": ids,
        "game_count": len(ids),
        "game_ids_sha256": _canon_sha(ids),
        "market_snapshot": markets,
        "market_snapshot_sha256": _canon_sha(markets),
        "feature_snapshot_sha256": payload["feature_snapshot_sha256"],
        "schedule_sha256": payload["schedule_sha256"],
        "evidence_manifest_sha256": manifest_sha,
        "evidence_manifest_components": build_manifest_components(manifest),
        "primary_2027_protocol_preserved": True,
        "no_2027": True,
        "research_only": True,
        "no_bet": p40.NO_BET,
    }
    return binding, _canon_sha(binding)


def verify_archive_manifest_chain(lines, *, expected_lock_sha256=None,
                                  expected_lock_path=None,
                                  expected_locked_at_utc=None):
    if isinstance(lines, str):
        lines = lines.splitlines()
    records, prev = [], "0" * 64
    try:
        for idx, line in enumerate(lines, 1):
            rec = json.loads(line)
            body = {k: v for k, v in rec.items() if k != "record_sha256"}
            require(rec.get("seq") == idx,
                    f"archive manifest seq mismatch at line {idx}")
            require(rec.get("prev_record_sha256") == prev,
                    f"archive manifest prev digest mismatch at line {idx}")
            require(h38.sha256_bytes(h38.canonical_json_bytes(body)) ==
                    rec.get("record_sha256"),
                    f"archive manifest record digest mismatch at line {idx}")
            _strict_scan(rec, f"archive_manifest[{idx}]")
            season, week = rec.get("season"), rec.get("week")
            require(type(season) is int and type(week) is int,
                    f"archive manifest season/week invalid at line {idx}")
            try:
                p40.week_config(season, week)
            except ValueError as exc:
                raise ArchiveVerificationError(
                    f"archive manifest week unsupported at line {idx}: " + str(exc)) from exc
            require(rec.get("lock_path") == f"{season}/week-{week:02d}/lock.json",
                    f"archive manifest lock path invalid at line {idx}")
            prev = rec["record_sha256"]
            records.append(rec)
    except json.JSONDecodeError as exc:
        raise ArchiveVerificationError("archive manifest invalid JSON: " + str(exc)) from exc
    require(records, "archive manifest is empty")
    if expected_lock_sha256 is not None:
        matches = [r for r in records if r.get("lock_sha256") == expected_lock_sha256]
        require(len(matches) == 1,
                "archive manifest does not contain exactly one target lock record")
        rec = matches[0]
        if expected_lock_path is not None:
            require(rec.get("lock_path") == expected_lock_path,
                    "archive manifest lock path mismatch")
        if expected_locked_at_utc is not None:
            require(_strict_parse(rec.get("locked_at_utc"), "manifest.locked_at_utc") ==
                    _strict_parse(expected_locked_at_utc, "expected_locked_at_utc"),
                    "archive manifest locked_at mismatch")
    return {"records": records, "head_sha256": prev, "record_count": len(records)}


def _check_custody_shape(bundle_custody, actual, label):
    require(isinstance(bundle_custody, dict), label + ": stored custody summary missing")
    require(bundle_custody.get("verified") is True, label + ": stored custody not verified")
    require(bundle_custody.get("binding_sha256") == actual["binding_sha256"],
            label + ": stored custody binding digest mismatch")
    require(bundle_custody.get("distinct_authorities") == actual["distinct_authorities"],
            label + ": stored custody authority count mismatch")
    require(bundle_custody.get("distinct_operators") == actual["distinct_operators"],
            label + ": stored custody operator count mismatch")
    require(bundle_custody.get("receipt_count") == actual["receipt_count"],
            label + ": stored custody receipt count mismatch")
    stored = bundle_custody.get("receipts")
    require(isinstance(stored, list) and len(stored) == actual["receipt_count"],
            label + ": stored custody receipt list mismatch")
    by_auth = {r.get("authority_id"): r for r in stored}
    for rec in actual["receipts"]:
        saved = by_auth.get(rec["authority_id"])
        require(saved is not None,
                label + ": stored custody missing authority " + str(rec["authority_id"]))
        for key in ("authority_id", "operator", "endpoint", "gen_time_utc",
                    "serial", "response_sha256", "signer_cert_der_sha256",
                    "anchor_root_der_sha256"):
            require(saved.get(key) == rec.get(key),
                    f"{label}: stored custody {key} differs from verified receipt "
                    f"for {rec['authority_id']}")
    return True


def verify_archive_root(archive_root, anchors, *, season=None, week=None,
                        expected_digest=None, model_versions=None,
                        evidence_store=None, root_pems=None, now_utc=None,
                        allow_synthetic=True, require_reservation=True):
    """Verify custody archive(s) for Weeks 16-18, including actual receipts."""
    root = Path(archive_root)
    require(root.is_dir(), "archive root missing: " + str(root))
    if season is not None or week is not None:
        require(season is not None and week is not None,
                "both season and week are required when targeting a week")
        try:
            season, week = int(season), int(week)
            p40.week_config(season, week)
        except (TypeError, ValueError) as exc:
            raise ArchiveVerificationError("target season/week invalid: " + str(exc)) from exc
    lock_paths = sorted(root.glob("*/week-*/lock.json"))
    require(lock_paths, "archive contains no lock files")
    targets = []
    for lock_path in lock_paths:
        rel = str(lock_path.relative_to(root)).replace("\\", "/")
        payload = json.loads(lock_path.read_text(encoding="utf-8"))
        ls, lw = payload.get("season"), payload.get("week")
        require(rel == f"{int(ls)}/week-{int(lw):02d}/lock.json",
                "lock path does not match season/week: " + rel)
        if season is not None and (int(ls), int(lw)) != (season, week):
            continue
        targets.append((lock_path, rel, payload))
    require(targets, "archive does not contain requested week")
    if season is None:
        if len(targets) == 1:
            season = int(targets[0][2]["season"])
            week = int(targets[0][2]["week"])
        else:
            season = week = None
    manifest_path = root / "archive_manifest.jsonl"
    require(manifest_path.is_file(), "archive manifest missing")
    chain = verify_archive_manifest_chain(
        manifest_path.read_text(encoding="utf-8").splitlines(),
        expected_lock_sha256=expected_digest,
        expected_lock_path=(f"{season}/week-{week:02d}/lock.json"
                            if season is not None else None),
        expected_locked_at_utc=(targets[0][2].get("locked_at_utc")
                                if season is not None and len(targets) == 1 else None))
    if model_versions is None:
        model_versions = b36.model_versions()
    summaries = []
    seen_ts, seen_shadow = set(), set()
    for lock_path, rel, payload in targets:
        payload = json.loads(lock_path.read_text(encoding="utf-8"))
        ls, lw = int(payload["season"]), int(payload["week"])
        require(rel == f"{ls}/week-{lw:02d}/lock.json",
                "lock path does not match payload season/week")
        lock_raw = lock_path.read_bytes()
        lock_sha = h38.sha256_bytes(lock_raw)
        require(h38.verify_canonical_file(lock_path, payload) == lock_sha,
                "lock file is not canonical JSON")
        game_ids = validate_lock_payload(
            payload, allow_synthetic=allow_synthetic)
        cfg = p40.week_config(ls, lw)
        synthetic = _is_synthetic(payload)
        ts_rel = f"{ls}/week-{lw:02d}/timestamps.json"
        shadow_rel = f"{ls}/week-{lw:02d}/path_shadow.json"
        ts_path, shadow_path = root / ts_rel, root / shadow_rel
        require(ts_path.is_file(),
                "partial publication: missing timestamp bundle for " + rel)
        require(shadow_path.is_file(),
                "partial publication: missing Path shadow for " + rel)
        try:
            bundle = json.loads(ts_path.read_text(encoding="utf-8"))
            shadow = json.loads(shadow_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ArchiveVerificationError("invalid archive JSON: " + str(exc)) from exc
        _strict_scan(bundle, "timestamps_bundle")
        _strict_scan(shadow, "path_shadow")
        reject_path_grading(shadow, "path_shadow", require_explicit_false=False)
        require(h38.verify_canonical_file(shadow_path, shadow) ==
                h38.sha256_bytes(shadow_path.read_bytes()),
                "path shadow file is not canonical JSON")
        shadow_sha = h38.sha256_bytes(shadow_path.read_bytes())
        require(isinstance(bundle, dict) and
                bundle.get("version") == p40.SECONDARY_BUNDLE_VERSION,
                "invalid custody bundle version")
        body = {k: v for k, v in bundle.items() if k != "bundle_sha256"}
        require(bundle.get("bundle_sha256") == _canon_sha(body),
                "custody bundle hash mismatch")
        require(bundle.get("season") == ls and bundle.get("week") == lw,
                "custody bundle season/week mismatch")
        require(bundle.get("lock_path") == rel,
                "custody bundle lock path mismatch")
        require(bundle.get("lock_sha256") == lock_sha,
                "custody bundle lock digest mismatch")
        require(bundle.get("path_shadow_path") == shadow_rel,
                "custody bundle path shadow path mismatch")
        require(bundle.get("path_shadow_sha256") == shadow_sha,
                "custody bundle path shadow digest mismatch")
        require(bundle.get("locked_at_utc") == payload.get("locked_at_utc") and
                bundle.get("cutoff_utc") == payload.get("cutoff_utc"),
                "custody bundle times differ from lock")
        if "published_at_utc" in bundle:
            published = _strict_parse(bundle.get("published_at_utc"),
                                      "custody_bundle.published_at_utc")
            locked_t = _strict_parse(payload.get("locked_at_utc"),
                                     "lock.locked_at_utc")
            cutoff_t = _strict_parse(payload.get("cutoff_utc"),
                                     "lock.cutoff_utc")
            require(locked_t <= published < cutoff_t,
                    "actual publication time outside lock/cutoff window")
        record_publication_time = bundle.get("published_at_utc")
        try:
            custody.validate_path_shadow(shadow, payload)
            manifest = bundle.get("evidence_manifest")
            if synthetic:
                win_open = payload.get("synthetic_window_open_utc")
                win_cut = payload.get("synthetic_window_cutoff_utc")
                require(win_open is not None and win_cut is not None,
                        "synthetic archive requires complete synthetic window fields in lock")
                require(_strict_parse(win_cut, "synthetic_window_cutoff_utc") ==
                        parse_utc(payload["cutoff_utc"]),
                        "synthetic window cutoff differs from lock cutoff")
                runtime.validate_evidence_in_window(
                    manifest, payload, season=ls, week=lw,
                    locked_at_utc=payload["locked_at_utc"],
                    window_open_utc=win_open, cutoff_utc=win_cut,
                    official=False, evidence_store=evidence_store,
                    label=f"archive[{ls}/week-{lw:02d}]")
            else:
                runtime.validate_evidence_in_window(
                    manifest, payload, season=ls, week=lw,
                    locked_at_utc=payload["locked_at_utc"],
                    window_open_utc=cfg["window_open_utc"],
                    cutoff_utc=cfg["cutoff_utc"], official=True,
                    evidence_store=evidence_store,
                    label=f"archive[{ls}/week-{lw:02d}]")
        except (ValueError, KeyError) as exc:
            if isinstance(exc, ArchiveVerificationError):
                raise
            raise ArchiveVerificationError(
                "archive evidence/shadow validation failed: " + str(exc)) from exc
        expected_binding, expected_binding_sha = build_binding(
            payload, manifest, shadow_sha, model_versions)
        require(bundle.get("binding") == expected_binding,
                "archive binding differs from independently recomputed binding")
        require(bundle.get("binding_sha256") == expected_binding_sha,
                "archive binding digest mismatch")
        require(bundle.get("independent_timestamp_proof") is True,
                "bundle must state independent_timestamp_proof=true")
        try:
            policy = runtime.human_review_gate(bundle, "timestamps_bundle")
        except runtime.RuntimeGateError as exc:
            raise ArchiveVerificationError(str(exc)) from exc
        reservation = bundle.get("reservation")
        if require_reservation:
            require(reservation is not None,
                    "archive reservation is required for ATS 4.0 verification")
        if reservation is not None:
            try:
                resmod.validate_record(reservation, ls, lw)
            except resmod.ReservationError as exc:
                raise ArchiveVerificationError("embedded reservation invalid: " +
                                               str(exc)) from exc
            _strict_scan(reservation, "reservation")
            require(reservation.get("lock_sha256") == lock_sha,
                    "embedded reservation lock digest mismatch")
        actual_crypto = crypto.verify_receipt_set(
            bundle.get("receipts"), expected_binding_sha,
            p40.PRIMARY_TIMESTAMP_PURPOSE, anchors,
            locked_at_utc=payload.get("locked_at_utc"),
            cutoff_utc=payload.get("cutoff_utc"), root_pems=root_pems)
        _check_custody_shape(bundle.get("custody"), actual_crypto,
                             f"archive[{ls}/week-{lw:02d}]")
        summaries.append({
            "season": ls, "week": lw, "lock_path": rel,
            "lock_sha256": lock_sha, "path_shadow_sha256": shadow_sha,
            "bundle_sha256": bundle["bundle_sha256"],
            "binding_sha256": expected_binding_sha,
            "distinct_authorities": actual_crypto["distinct_authorities"],
            "distinct_operators": actual_crypto["distinct_operators"],
            "receipt_count": actual_crypto["receipt_count"],
            "gen_times": [r["gen_time_utc"] for r in actual_crypto["receipts"]],
            "published_at_utc": bundle.get("published_at_utc"),
            "cryptographic_receipt_verification": actual_crypto,
            "human_review": policy,
            "independent_timestamp_proof": True,
            "hidden_boolean_only_proof_accepted": False,
            "synthetic": synthetic,
            "synthetic_grading_deadline_min": cfg["earliest_score_capture_utc"],
            "path_shadow_graded": False,
            "included_in_grading": False,
            "game_ids": sorted(game_ids),
        })
        seen_ts.add(ts_rel)
        seen_shadow.add(shadow_rel)
    actual_ts = {str(p.relative_to(root)).replace("\\", "/")
                 for p in root.glob("*/week-*/timestamps.json")}
    actual_shadow = {str(p.relative_to(root)).replace("\\", "/")
                     for p in root.glob("*/week-*/path_shadow.json")}
    require(actual_shadow - seen_shadow == set(),
            "partial publication: orphan or unlisted Path shadow file")
    require(actual_ts == seen_ts,
            "archive contains unlisted or missing timestamp bundles")
    require(actual_shadow == seen_shadow, "archive missing Path shadow files")
    result = {
        "version": "ats40-archive-verification-1.0",
        "verified": True,
        "archive_root": str(root),
        "records": chain["record_count"],
        "locks": sorted(rel for _, rel, _ in targets),
        "manifest_head_sha256": chain["head_sha256"],
        "timestamp_bundles": len(summaries),
        "path_shadows": len(actual_shadow),
        "complete_binding_verified": True,
        "independent_timestamp_proof": True,
        "cryptographic_receipt_verification": True,
        "boolean_only_timestamp_proof_accepted": False,
        "human_evidence_review_status": (
            summaries[0]["human_review"]["human_evidence_review_status"]
            if summaries else "NOT_PERFORMED"),
        "human_review_not_implied": True,
        "path_never_graded": True,
        "no_bet": p40.NO_BET,
        "no_2027": True,
        "verified_locks": summaries,
    }
    if season is not None:
        result["season"] = season
        result["week"] = week
        result["lock"] = summaries[0] if len(summaries) == 1 else None
    return result


def verify_path_archive_root(path_archive_root, anchors, *,
                             season=None, week=None, source_payload=None,
                             store_root=None, root_pems=None, now_utc=None,
                             require_reservation=True):
    """Verify a separate Path research archive with strict no-grading checks."""
    root = Path(path_archive_root)
    require(root.is_dir(), "Path archive root missing: " + str(root))
    records = sorted(root.glob("*/week-*/path_archive.json"))
    require(len(records) == 1,
            "expected exactly one immutable Path archive file")
    archive_path = records[0]
    rel = str(archive_path.relative_to(root)).replace("\\", "/")
    try:
        record = json.loads(archive_path.read_text(encoding="utf-8"))
        ts_path = archive_path.parent / "timestamps.json"
        require(ts_path.is_file(),
                "partial Path publication: timestamp bundle missing")
        bundle = json.loads(ts_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ArchiveVerificationError("invalid Path archive JSON: " + str(exc)) from exc
    _strict_scan(record, "path_archive_record")
    _strict_scan(bundle, "path_timestamp_bundle")
    archive_doc = record.get("archive")
    binding_doc = record.get("binding")
    require(isinstance(archive_doc, dict) and isinstance(binding_doc, dict),
            "Path archive components must be objects")
    ls, lw = int(archive_doc.get("season")), int(archive_doc.get("week"))
    try:
        p40.week_config(ls, lw)
    except ValueError as exc:
        raise ArchiveVerificationError("Path archive week invalid: " + str(exc)) from exc
    if season is not None or week is not None:
        require(int(season) == ls and int(week) == lw,
                "Path archive season/week differs from requested week")
    require(rel == f"{ls}/week-{lw:02d}/path_archive.json",
            "Path archive path does not match season/week")
    # Explicitly reject every unauthorized Path grading claim.
    reject_path_grading(record, "path_archive_record", require_explicit_false=False)
    reject_path_grading(bundle, "path_timestamp_bundle", require_explicit_false=False)
    for doc, label in ((archive_doc, "path_archive"), (binding_doc, "path_binding")):
        reject_path_grading(doc, label, require_explicit_false=True)
    require(archive_doc.get("model") == p40.PATH_MODEL,
            "Path archive must be Path model only")
    require(binding_doc.get("purpose") == p40.PATH_TIMESTAMP_PURPOSE,
            "Path binding purpose mismatch")
    require(archive_doc.get("included_in_grading") is False and
            binding_doc.get("included_in_grading") is False and
            archive_doc.get("graded") is False and
            binding_doc.get("graded") is False and
            archive_doc.get("included_in_locked_ats34_archive_rows") is False and
            binding_doc.get("included_in_locked_ats34_archive_rows") is False,
            "Path archive must explicitly set graded and inclusion flags false")
    locked_dt = _strict_parse(archive_doc.get("locked_at_utc"),
                              "path.archive.locked_at_utc")
    cutoff_dt = _strict_parse(archive_doc.get("cutoff_utc"),
                              "path.archive.cutoff_utc")
    require(locked_dt < cutoff_dt, "Path lock time must be before cutoff")
    try:
        canonical = pa.verify_path_record(
            record, source_payload=source_payload, store_root=store_root,
            now_utc=now_utc, require_reservation=False, timestamps=None)
    except (pa.PathArchiveError, ValueError) as exc:
        raise ArchiveVerificationError("Path archive canonical verification failed: " +
                                       str(exc)) from exc
    require(canonical.get("graded") is False and
            canonical.get("included_in_grading") is False,
            "Path archive canonical verification must be not graded")
    require(bundle.get("version") == p40.PATH_BUNDLE_VERSION,
            "Path timestamp bundle version mismatch")
    require(bundle.get("purpose") == p40.PATH_TIMESTAMP_PURPOSE,
            "Path timestamp bundle purpose mismatch")
    require(bundle.get("archive_sha256") == record.get("archive_sha256") and
            bundle.get("binding_sha256") == record.get("binding_sha256"),
            "Path timestamp bundle link mismatch")
    bundle_body = {k: v for k, v in bundle.items() if k != "bundle_sha256"}
    require(bundle.get("bundle_sha256") == _canon_sha(bundle_body),
            "Path timestamp bundle hash mismatch")
    for time_key in ("written_at_utc", "published_at_utc"):
        if time_key in bundle:
            t = _strict_parse(bundle.get(time_key),
                              "path_timestamp_bundle." + time_key)
            require(locked_dt <= t < cutoff_dt,
                    "Path publication time outside lock/cutoff window: " + time_key)
    require(bundle.get("independent_timestamp_proof") is True,
            "Path timestamp bundle must claim independent_timestamp_proof=true")
    try:
        policy = runtime.human_review_gate(bundle, "path_timestamp_bundle")
    except runtime.RuntimeGateError as exc:
        raise ArchiveVerificationError(str(exc)) from exc
    reservation = bundle.get("reservation")
    if require_reservation:
        require(reservation is not None,
                "Path archive reservation is required for ATS 4.0 verification")
    if reservation is not None:
        try:
            resmod.validate_record(reservation, ls, lw)
        except resmod.ReservationError as exc:
            raise ArchiveVerificationError("Path reservation invalid: " + str(exc)) from exc
        _strict_scan(reservation, "path_reservation")
        require(reservation.get("lock_sha256") == record.get("binding_sha256"),
                "Path reservation digest mismatch")
        require(reservation.get("metadata", {}).get("archive_sha256") ==
                record.get("archive_sha256"),
                "Path reservation archive digest mismatch")
        require(reservation.get("metadata", {}).get("separate_research_archive") is True,
                "Path reservation is not marked separate research archive")
    actual_crypto = crypto.verify_receipt_set(
        bundle.get("receipts"), record.get("binding_sha256"),
        p40.PATH_TIMESTAMP_PURPOSE, anchors,
        locked_at_utc=archive_doc.get("locked_at_utc"),
        cutoff_utc=archive_doc.get("cutoff_utc"), root_pems=root_pems)
    _check_custody_shape(bundle.get("custody"), actual_crypto, "path_timestamp_bundle")
    return {
        "version": "ats40-path-archive-verification-1.0",
        "verified": True,
        "archive_path": rel,
        "season": ls, "week": lw,
        "archive_sha256": record["archive_sha256"],
        "binding_sha256": record["binding_sha256"],
        "path_shadow_sha256": archive_doc["path_shadow_sha256"],
        "game_count": len(archive_doc.get("game_ids", [])),
        "path_predictions": len(archive_doc.get("predictions", [])),
        "graded": False,
        "included_in_grading": False,
        "included_in_locked_ats34_archive_rows": False,
        "path_shadow_graded": False,
        "separate_from_locked_ats34_archive": True,
        "original_2027_protocol_preserved": True,
        "no_2027": True,
        "research_only": True,
        "no_bet": p40.NO_BET,
        "independent_timestamp_proof": True,
        "cryptographic_receipt_verification": True,
        "boolean_only_timestamp_proof_accepted": False,
        "human_review": policy,
        "timestamp_custody": {
            "bundle_sha256": bundle["bundle_sha256"],
            "purpose": p40.PATH_TIMESTAMP_PURPOSE,
            "cryptographic_receipt_verification": actual_crypto,
            "reservation": reservation,
            "synthetic_only": canonical.get("synthetic_only"),
            "no_bet": p40.NO_BET,
        },
        "unauthorized_path_grading_rejected": True,
        "canonical_path_verification": canonical,
    }
