"""Independent ATS 3.8 verification hardening primitives (research only).

No function trusts a package's stored custody summary or digest field. Every
canonical digest is recomputed from raw bytes or locked source files. Missing
inputs, unknown policies and contradictory human-review claims fail closed.
"""
from __future__ import annotations

import base64
import csv
import gzip
import hashlib
import io
import json
import re
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from ats38 import protocol as p38

ET = ZoneInfo("America/New_York")


class VerificationError(ValueError):
    """Raised when independent verification fails closed."""


class HumanReviewPolicyError(VerificationError):
    """Raised when a human-review policy or disclosure is missing/inconsistent."""


def require(condition, message):
    if not condition:
        raise VerificationError(str(message))


def load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise VerificationError("cannot load JSON " + str(path) + ": " + str(exc)) from exc


def canonical_json_bytes(obj):
    try:
        return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                          allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise VerificationError("canonical JSON error: " + str(exc)) from exc


def sha256_bytes(data):
    return hashlib.sha256(bytes(data)).hexdigest()


def sha256_file(path):
    return sha256_bytes(Path(path).read_bytes())


def is_hex64(value):
    return (isinstance(value, str) and len(value) == 64 and
            all(c in "0123456789abcdef" for c in value))


def parse_utc(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError as exc:
        raise VerificationError("invalid UTC timestamp: " + str(value)) from exc


def zulu(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def verify_canonical_file(path, expected_obj, newline=True):
    raw = Path(path).read_bytes()
    expected = canonical_json_bytes(expected_obj) + (b"\n" if newline else b"")
    require(raw == expected, f"{path} is not canonical JSON as stored")
    return sha256_bytes(raw)


# ---------------- human-review policy consistency ----------------
def evaluate_human_review(subject, policy):
    """Evaluate human-review claims against an explicit policy.

    Accepted consistent pairs:
      (True, "PERFORMED")             - accepted under both policies
      (False, "NOT_PERFORMED")        - accepted only under DISCLOSED_ABSENCE_ALLOWED
    All other pairs, missing fields, non-boolean flags, unknown statuses, an
    unset policy and an unknown policy fail closed.
    """
    if policy is None or policy == "":
        raise HumanReviewPolicyError(
            "human-review policy is required and has no default (fail closed)")
    if policy not in p38.HUMAN_REVIEW_POLICIES:
        raise HumanReviewPolicyError("unknown human-review policy: " + repr(policy))
    if not isinstance(subject, dict):
        raise HumanReviewPolicyError("human-review subject must be an object")
    if "independent_human_evidence_review" not in subject:
        raise HumanReviewPolicyError("independent_human_evidence_review is missing")
    if "human_evidence_review_status" not in subject:
        raise HumanReviewPolicyError("human_evidence_review_status is missing")
    flag = subject.get("independent_human_evidence_review")
    status = subject.get("human_evidence_review_status")
    if type(flag) is not bool:
        raise HumanReviewPolicyError("independent_human_evidence_review must be boolean")
    if status not in (p38.HUMAN_REVIEW_STATUS_PERFORMED,
                      p38.HUMAN_REVIEW_STATUS_NOT_PERFORMED):
        raise HumanReviewPolicyError("unsupported human_evidence_review_status: " + repr(status))
    if flag is True and status != p38.HUMAN_REVIEW_STATUS_PERFORMED:
        raise HumanReviewPolicyError(
            "contradictory human-review claim: true with status " + status)
    if flag is False and status != p38.HUMAN_REVIEW_STATUS_NOT_PERFORMED:
        raise HumanReviewPolicyError(
            "contradictory human-review claim: false with status " + status)
    if flag is False:
        if policy == p38.HUMAN_REVIEW_POLICY_REQUIRED:
            raise HumanReviewPolicyError(
                "policy HUMAN_REVIEW_REQUIRED rejects human review absent/NOT_PERFORMED")
        return {
            "version": p38.HUMAN_REVIEW_POLICY_VERSION,
            "policy": policy,
            "allowed": True,
            "human_evidence_review_performed": False,
            "human_evidence_review_status": status,
            "disclosure_required": True,
            "note": "Documented disclosure of human-review absence accepted by policy.",
        }
    return {
        "version": p38.HUMAN_REVIEW_POLICY_VERSION,
        "policy": policy,
        "allowed": True,
        "human_evidence_review_performed": True,
        "human_evidence_review_status": status,
        "disclosure_required": False,
        "note": "Consistent performed human-review claim.",
    }


# ---------------- locked model versions ----------------
def _spec_list(specs):
    specs = p38.MODEL_SPECS if specs is None else specs
    if isinstance(specs, dict):
        return list(specs.values())
    return list(specs)


def _model_version_row(spec, hashes, protocol_sha):
    return {
        "model": spec["model"],
        "spec": list(spec["spec"]),
        "required_feature_blocks": list(spec["required_feature_blocks"]),
        "role": spec["role"],
        "version": spec["version"],
        "source_files": {rel: hashes[rel] for rel in spec["source_files"]},
        "protocol_file": spec.get("protocol_file"),
        "protocol_sha256": protocol_sha if spec.get("protocol_file") else None,
    }


def _required_paths(specs):
    paths = set()
    for spec in specs:
        paths.update(spec["source_files"])
        if spec.get("protocol_file"):
            paths.add(spec["protocol_file"])
    return sorted(paths)


def model_versions_from_directory(spreads_path, specs=None):
    specs = _spec_list(specs)
    spreads_path = Path(spreads_path)
    hashes = {}
    for rel in _required_paths(specs):
        path = spreads_path / rel
        if not path.is_file():
            raise VerificationError("locked model source missing: " + rel)
        hashes[rel] = sha256_file(path)
    rows = []
    for spec in specs:
        protocol_file = spec.get("protocol_file")
        rows.append(_model_version_row(spec, hashes, hashes.get(protocol_file)))
    return rows


def model_versions_from_git(repo, commit, spreads_rel="research/spreads", specs=None):
    specs = _spec_list(specs)
    repo = Path(repo)
    if not repo.exists():
        raise VerificationError("code repository does not exist: " + str(repo))
    hashes = {}
    for rel in _required_paths(specs):
        path = f"{spreads_rel}/{rel}"
        proc = subprocess.run(
            ["git", "-C", str(repo), "show", f"{commit}:{path}"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if proc.returncode != 0:
            raise VerificationError("git source missing at " + commit + ": " + path)
        hashes[rel] = sha256_bytes(proc.stdout)
    rows = []
    for spec in specs:
        protocol_file = spec.get("protocol_file")
        rows.append(_model_version_row(spec, hashes, hashes.get(protocol_file)))
    return rows


def locked_pipeline_hashes_from_git(repo, commit, files=None,
                                    spreads_rel="research/spreads"):
    files = list(p38.LOCKED_PIPELINE_FILES if files is None else files)
    repo = Path(repo)
    out = {}
    for rel in files:
        proc = subprocess.run(
            ["git", "-C", str(repo), "show", f"{commit}:{spreads_rel}/{rel}"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if proc.returncode != 0:
            raise VerificationError("git source missing at " + commit + ": " + rel)
        out[rel] = sha256_bytes(proc.stdout)
    return out


# ---------------- canonical binding ----------------
def build_market_snapshot(payload):
    games = payload.get("games")
    if not isinstance(games, list) or not games:
        raise VerificationError("lock games missing for market snapshot")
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
    if not isinstance(manifest, dict):
        raise VerificationError("evidence manifest missing")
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


def validate_lock_payload(payload, manifest=None):
    if not isinstance(payload, dict):
        raise VerificationError("lock payload must be an object")
    require(payload.get("version") == p38.EXPECTED_LOCK_VERSION,
            "unexpected lock version: " + repr(payload.get("version")))
    require(payload.get("season") == p38.SEASON and payload.get("week") == p38.WEEK,
            "lock season/week mismatch")
    require(payload.get("status") == p38.NO_BET and payload.get("research_only") is True,
            "lock must be research-only NO BET")
    require(payload.get("no_2027") is True and payload.get("primary_validation_untouched") is True,
            "lock must preserve primary validation and exclude 2027")
    require(payload.get("synthetic_only") is False and payload.get("synthetic_rehearsal") is False,
            "live hard-verification lock must not be synthetic")
    require(payload.get("models") == p38.EXPECTED_PRIMARY_MODELS,
            "lock secondary model set mismatch")
    require(is_hex64(payload.get("evidence_manifest_sha256")),
            "lock evidence manifest digest invalid")
    require(is_hex64(payload.get("feature_snapshot_sha256")),
            "lock feature snapshot digest invalid")
    require(is_hex64(payload.get("schedule_sha256")), "lock schedule digest invalid")
    games = payload.get("games")
    require(isinstance(games, list) and len(games) == 16, "lock must contain 16 games")
    ids = [g.get("game_id") for g in games]
    require(len(set(ids)) == 16 and all(isinstance(g, str) and g for g in ids),
            "lock game IDs must be 16 unique strings")
    preds = payload.get("predictions", [])
    keys = [(p.get("game_id"), p.get("model"), p.get("mode")) for p in preds]
    require(len(preds) == 128 and len(set(keys)) == 128,
            "lock must contain 128 unique model/mode predictions")
    require(set(p.get("game_id") for p in preds) == set(ids),
            "lock predictions game IDs mismatch")
    require(set(p.get("model") for p in preds) == set(p38.EXPECTED_PRIMARY_MODELS),
            "lock predictions model set mismatch")
    require(set(p.get("mode") for p in preds) == set(p38.EXPECTED_MODES),
            "lock prediction modes mismatch")
    if manifest is not None:
        require(manifest.get("manifest_sha256") == payload.get("evidence_manifest_sha256"),
                "lock evidence manifest digest does not match manifest")
    return ids


def build_binding(payload, manifest, path_shadow_sha256, model_versions,
                  purpose=p38.PRIMARY_TIMESTAMP_PURPOSE):
    validate_lock_payload(payload, manifest)
    require(is_hex64(path_shadow_sha256), "path shadow digest invalid")
    require(isinstance(manifest, dict), "manifest must be an object")
    manifest_sha = manifest.get("manifest_sha256")
    require(is_hex64(manifest_sha), "manifest digest invalid")
    require(manifest_sha == payload.get("evidence_manifest_sha256"),
            "lock evidence manifest digest does not match manifest")
    lock_sha = sha256_bytes(canonical_json_bytes(payload) + b"\n")
    ids = sorted(g["game_id"] for g in payload["games"])
    models = list(model_versions)
    if [m.get("model") for m in models] != [s["model"] for s in p38.MODEL_SPECS]:
        raise VerificationError("model version list does not match fixed research models")
    markets = build_market_snapshot(payload)
    binding = {
        "version": p38.SECONDARY_BINDING_VERSION,
        "purpose": purpose,
        "status": p38.NO_BET,
        "season": int(payload["season"]),
        "week": int(payload["week"]),
        "locked_at_utc": payload["locked_at_utc"],
        "cutoff_utc": payload["cutoff_utc"],
        "lock_sha256": lock_sha,
        "path_shadow_sha256": path_shadow_sha256,
        "payload_models": list(payload["models"]),
        "model_versions": models,
        "model_versions_sha256": sha256_bytes(canonical_json_bytes(models)),
        "game_ids": ids,
        "game_count": len(ids),
        "game_ids_sha256": sha256_bytes(canonical_json_bytes(ids)),
        "market_snapshot": markets,
        "market_snapshot_sha256": sha256_bytes(canonical_json_bytes(markets)),
        "feature_snapshot_sha256": payload["feature_snapshot_sha256"],
        "schedule_sha256": payload["schedule_sha256"],
        "evidence_manifest_sha256": manifest_sha,
        "evidence_manifest_components": build_manifest_components(manifest),
        "primary_2027_protocol_preserved": True,
        "no_2027": True,
        "research_only": True,
        "no_bet": p38.NO_BET,
    }
    return binding, sha256_bytes(canonical_json_bytes(binding))


def verify_binding(binding, binding_sha256, payload, manifest,
                   path_shadow_sha256, model_versions,
                   purpose=p38.PRIMARY_TIMESTAMP_PURPOSE):
    expected, expected_sha = build_binding(
        payload, manifest, path_shadow_sha256, model_versions, purpose=purpose)
    require(isinstance(binding, dict), "stored binding must be an object")
    require(binding == expected, "canonical binding differs from recomputed components")
    require(binding_sha256 == expected_sha, "canonical binding digest mismatch")
    return expected, expected_sha


# ---------------- archive manifest chain ----------------
def verify_archive_manifest_chain(lines, expected_lock_sha256=None,
                                  expected_lock_path=None, expected_locked_at_utc=None):
    if isinstance(lines, str):
        lines = lines.splitlines()
    records, prev, ok_chain = [], "0" * 64, True
    for idx, line in enumerate(lines, 1):
        try:
            rec = json.loads(line)
        except ValueError as exc:
            raise VerificationError(f"archive manifest invalid JSON at line {idx}") from exc
        body = {k: v for k, v in rec.items() if k != "record_sha256"}
        require(rec.get("seq") == idx, f"archive manifest seq mismatch at line {idx}")
        require(rec.get("prev_record_sha256") == prev,
                f"archive manifest prev digest mismatch at line {idx}")
        require(sha256_bytes(canonical_json_bytes(body)) == rec.get("record_sha256"),
                f"archive manifest record digest mismatch at line {idx}")
        prev = rec.get("record_sha256")
        records.append(rec)
    require(len(records) >= 1, "archive manifest is empty")
    if expected_lock_sha256 is not None:
        matches = [r for r in records if r.get("lock_sha256") == expected_lock_sha256]
        require(len(matches) == 1, "archive manifest does not contain exactly one lock record")
        rec = matches[0]
        if expected_lock_path is not None:
            require(rec.get("lock_path") == expected_lock_path, "archive manifest lock path mismatch")
        if expected_locked_at_utc is not None:
            require(rec.get("locked_at_utc") == expected_locked_at_utc,
                    "archive manifest locked_at mismatch")
    return {"records": records, "head_sha256": prev, "record_count": len(records)}


# ---------------- Path archive canonical binding ----------------
def build_path_archive_record(path_shadow, payload, manifest, model_versions,
                              warning=None, note=None):
    warning = warning if warning is not None else p38.PATH_WARNING
    note = note if note is not None else p38.PATH_NOTE
    validate_lock_payload(payload, manifest)
    if not isinstance(path_shadow, dict):
        raise VerificationError("path shadow must be an object")
    shadow_sha = sha256_bytes(canonical_json_bytes(path_shadow) + b"\n")
    ids = sorted(g["game_id"] for g in payload["games"])
    require(path_shadow.get("season") == payload["season"] and
            path_shadow.get("week") == payload["week"],
            "path shadow season/week mismatch")
    require(path_shadow.get("version") == p38.PATH_SHADOW_VERSION,
            "path shadow version mismatch")
    require(path_shadow.get("model") == "path" and path_shadow.get("status") == p38.NO_BET,
            "path shadow must be Path research NO BET")
    preds = path_shadow.get("predictions", [])
    require(len(preds) == 32, "path shadow must hold 32 predictions")
    require({p.get("game_id") for p in preds} == set(ids) and
            len({(p.get("game_id"), p.get("mode")) for p in preds}) == 32,
            "path shadow must cover 16 games in both modes")
    require({p.get("model") for p in preds} == {"path"} and
            {p.get("mode") for p in preds} == set(p38.EXPECTED_MODES),
            "path shadow prediction model/mode mismatch")
    path_rows = [m for m in model_versions if m.get("model") == "path"]
    require(len(path_rows) == 1, "path model version missing or duplicated")
    path_version = path_rows[0]
    mv_sha = sha256_bytes(canonical_json_bytes([path_version]))
    ids_sha = sha256_bytes(canonical_json_bytes(ids))
    lock_sha = sha256_bytes(canonical_json_bytes(payload) + b"\n")
    archive_doc = {
        "version": p38.PATH_ARCHIVE_VERSION,
        "warning": warning,
        "status": p38.NO_BET,
        "research_only": True,
        "synthetic_only": False,
        "separate_research_archive": True,
        "separate_from_locked_ats34_archive": True,
        "included_in_locked_ats34_archive_rows": False,
        "included_in_grading": False,
        "graded": False,
        "not_the_locked_prediction_archive": True,
        "season": payload["season"],
        "week": payload["week"],
        "model": "path",
        "locked_at_utc": payload["locked_at_utc"],
        "cutoff_utc": payload["cutoff_utc"],
        "path_shadow_version": path_shadow["version"],
        "path_shadow_sha256": shadow_sha,
        "source_lock_sha256": lock_sha,
        "evidence_manifest_sha256": manifest["manifest_sha256"],
        "game_ids": ids,
        "game_count": 16,
        "game_ids_sha256": ids_sha,
        "model_versions": [path_version],
        "model_versions_sha256": mv_sha,
        "predictions": preds,
        "no_2027": True,
        "primary_validation_untouched": True,
        "original_2027_protocol_preserved": True,
        "no_bet": p38.NO_BET,
        "note": note,
    }
    archive_sha = sha256_bytes(canonical_json_bytes(archive_doc))
    binding_doc = {
        "version": p38.PATH_BINDING_VERSION,
        "purpose": p38.PATH_TIMESTAMP_PURPOSE,
        "status": p38.NO_BET,
        "season": payload["season"],
        "week": payload["week"],
        "archive_sha256": archive_sha,
        "path_shadow_sha256": shadow_sha,
        "source_lock_sha256": lock_sha,
        "evidence_manifest_sha256": manifest["manifest_sha256"],
        "game_ids": ids,
        "game_count": 16,
        "game_ids_sha256": ids_sha,
        "model_versions": [path_version],
        "model_versions_sha256": mv_sha,
        "synthetic_only": False,
        "separate_research_archive": True,
        "separate_from_locked_ats34_archive": True,
        "included_in_locked_ats34_archive_rows": False,
        "included_in_grading": False,
        "graded": False,
        "no_2027": True,
        "primary_2027_protocol_preserved": True,
        "research_only": True,
        "no_bet": p38.NO_BET,
    }
    binding_sha = sha256_bytes(canonical_json_bytes(binding_doc))
    return {
        "version": p38.PATH_ARCHIVE_VERSION,
        "warning": warning,
        "archive": archive_doc,
        "archive_sha256": archive_sha,
        "binding": binding_doc,
        "binding_sha256": binding_sha,
        "path_shadow": path_shadow,
        "evidence_manifest": manifest,
    }


def verify_path_archive_record(record, payload, payload_sha256, manifest,
                               path_shadow, path_shadow_sha256, model_versions,
                               warning=None, note=None):
    expected = build_path_archive_record(
        path_shadow, payload, manifest, model_versions, warning=warning, note=note)
    require(isinstance(record, dict), "Path archive record must be an object")
    require(record == expected, "Path archive record differs from recomputed components")
    require(sha256_bytes(canonical_json_bytes(record["archive"])) == record["archive_sha256"],
            "Path archive archive digest mismatch")
    require(sha256_bytes(canonical_json_bytes(record["binding"])) == record["binding_sha256"],
            "Path archive binding digest mismatch")
    require(payload_sha256 == record["archive"]["source_lock_sha256"],
            "Path archive source lock digest mismatch")
    require(path_shadow_sha256 == record["archive"]["path_shadow_sha256"],
            "Path shadow digest mismatch")
    return {
        "archive_sha256": record["archive_sha256"],
        "binding_sha256": record["binding_sha256"],
        "path_shadow_sha256": record["archive"]["path_shadow_sha256"],
        "source_lock_sha256": record["archive"]["source_lock_sha256"],
        "record": record,
    }


# ---------------- receipt verification (record + raw OpenSSL) ----------------
def _openssl(args):
    proc = subprocess.run(["openssl"] + args, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return proc


def _parse_digest_block(text, label="Message data"):
    m = re.search(rf"^{re.escape(label)}:\n((?:\s+[0-9a-f]{{4}} - .*\n)+)", text, re.M)
    if not m:
        return None
    out = bytearray()
    for line in m.group(1).splitlines():
        area = line.split(" - ", 1)[1]
        hex_area = area.split("  ", 1)[0]
        out.extend(bytes.fromhex("".join(re.findall(r"[0-9a-f]{2}", hex_area))))
    return out.hex()


def _parse_reply_fields(text):
    nonce_hex = serial_hex = gen_time = None
    m = re.search(r"Nonce:\s*0x([0-9A-Fa-f]+)", text)
    if m:
        nonce_hex = m.group(1).upper()
    m = re.search(r"Serial number:\s*0x([0-9A-Fa-f]+)", text)
    if m:
        serial_hex = m.group(1).upper()
    m = re.search(
        r"Time stamp:\s*([A-Z][a-z]{2}\s+\d{1,2}\s+\d\d:\d\d:\d\d(?:\.\d+)?\s+\d{4})\s+GMT",
        text)
    if m:
        raw = re.sub(r"\s+", " ", m.group(1).strip())
        fmt = "%b %d %H:%M:%S.%f %Y" if "." in raw else "%b %d %H:%M:%S %Y"
        dt = datetime.strptime(raw, fmt).replace(tzinfo=timezone.utc)
        gen_time = zulu(dt)
    return {"nonce": nonce_hex, "serial": serial_hex, "gen_time_utc": gen_time}


def _anchor_map(anchors):
    if isinstance(anchors, dict):
        return anchors
    if isinstance(anchors, list):
        return {a["authority_id"]: a for a in anchors}
    raise VerificationError("anchors must be a list or object")


def verify_receipt_record(receipt, expected_binding_sha256, expected_purpose,
                          anchors, root_pems=None, locked_at_utc=None,
                          cutoff_utc=None, verify_openssl=True,
                          receipt_dir=None):
    """Independently verify one RFC3161 receipt record (and optionally raw token)."""
    if not isinstance(receipt, dict):
        raise VerificationError("receipt must be an object")
    required = [
        "version", "scheme", "hash_algorithm", "authority_id", "operator",
        "anchor_id", "anchor_operator", "anchor_root_der_sha256", "endpoint",
        "purpose", "binding_sha256", "query_sha256", "response_sha256",
        "query_b64", "response_b64", "message_imprint_sha256", "gen_time_utc",
        "requested_at_utc", "retrieved_at_utc", "serial", "receipt_sha256",
        "signer_cert_der_sha256",
    ]
    for key in required:
        if key not in receipt:
            raise VerificationError("receipt missing field: " + key)
    require(receipt.get("version") == "ats35-tsa-receipt-1.0" and
            receipt.get("scheme") == "rfc3161" and
            receipt.get("hash_algorithm") == "sha256",
            "receipt version/scheme/hash algorithm invalid")
    rbody = {k: v for k, v in receipt.items() if k != "receipt_sha256"}
    require(sha256_bytes(canonical_json_bytes(rbody)) == receipt.get("receipt_sha256"),
            "receipt record digest mismatch")
    require(receipt.get("purpose") == expected_purpose,
            "receipt purpose mismatch: " + str(receipt.get("purpose")))
    require(receipt.get("binding_sha256") == expected_binding_sha256,
            "receipt binding digest mismatch")
    require(receipt.get("message_imprint_sha256") == expected_binding_sha256,
            "receipt message imprint field mismatch")
    aid = receipt.get("authority_id")
    amap = _anchor_map(anchors)
    require(aid in amap, "receipt authority is not pinned: " + str(aid))
    anchor = amap[aid]
    require(receipt.get("anchor_id") == aid, "receipt anchor_id mismatch")
    require(receipt.get("operator") == anchor.get("operator") and
            receipt.get("anchor_operator") == anchor.get("operator"),
            "receipt operator mismatch")
    require(receipt.get("endpoint") == anchor.get("endpoint"),
            "receipt endpoint mismatch")
    require(receipt.get("anchor_root_der_sha256") == anchor.get("root_der_sha256"),
            "receipt pinned root mismatch")
    try:
        query = base64.b64decode(receipt["query_b64"], validate=True)
        response = base64.b64decode(receipt["response_b64"], validate=True)
    except (ValueError, TypeError) as exc:
        raise VerificationError("receipt base64 invalid") from exc
    require(sha256_bytes(query) == receipt.get("query_sha256"),
            "receipt query byte hash mismatch")
    require(sha256_bytes(response) == receipt.get("response_sha256"),
            "receipt response byte hash mismatch")
    requested = parse_utc(receipt["requested_at_utc"])
    retrieved = parse_utc(receipt["retrieved_at_utc"])
    gen_time = parse_utc(receipt["gen_time_utc"])
    if cutoff_utc is not None:
        cutoff = parse_utc(cutoff_utc)
        require(requested <= retrieved < cutoff,
                "receipt request/retrieval timing outside cutoff")
        require(gen_time < cutoff, "receipt genTime at/after cutoff")
    else:
        require(requested <= retrieved, "receipt request/retrieval order invalid")
    require(gen_time <= retrieved, "receipt genTime after retrieval")
    if locked_at_utc is not None:
        require(parse_utc(locked_at_utc) <= gen_time,
                "receipt genTime before lock time")
    if receipt_dir is not None:
        rd = Path(receipt_dir)
        require((rd / "request.tsq").is_file() and
                sha256_file(rd / "request.tsq") == receipt["query_sha256"],
                "raw receipt request.tsq does not match record")
        require((rd / "response.tsr").is_file() and
                sha256_file(rd / "response.tsr") == receipt["response_sha256"],
                "raw receipt response.tsr does not match record")
        if (rd / "token.der").is_file() and (rd / "response.tsr").is_file():
            tok = _openssl(["ts", "-reply", "-in", str(rd / "response.tsr"), "-token_out"])
            require(tok.returncode == 0 and sha256_bytes(tok.stdout) == sha256_file(rd / "token.der"),
                    "raw receipt token.der does not match response.tsr")
    result = {
        "authority_id": aid,
        "operator": receipt.get("operator"),
        "endpoint": receipt.get("endpoint"),
        "gen_time_utc": receipt.get("gen_time_utc"),
        "serial": receipt.get("serial"),
        "response_sha256": receipt.get("response_sha256"),
        "signer_cert_der_sha256": receipt.get("signer_cert_der_sha256"),
        "anchor_root_der_sha256": receipt.get("anchor_root_der_sha256"),
    }
    if not verify_openssl:
        require(receipt.get("openssl_ts_verify") == "OK" and
                receipt.get("openssl_signer_verify") == "OK",
                "recorded OpenSSL flags are not OK")
        return result
    if not root_pems or aid not in root_pems or not Path(root_pems[aid]).is_file():
        raise VerificationError("independent pinned root PEM required for " + str(aid))
    root_pem = str(root_pems[aid])
    with tempfile.TemporaryDirectory(prefix="ats38_receipt_") as td:
        tdp = Path(td)
        req_p = tdp / "request.tsq"
        resp_p = tdp / "response.tsr"
        tok_p = tdp / "token.der"
        req_p.write_bytes(query)
        resp_p.write_bytes(response)
        tok = _openssl(["ts", "-reply", "-in", str(resp_p), "-token_out"])
        require(tok.returncode == 0, "openssl could not extract token")
        tok_p.write_bytes(tok.stdout)
        ts_v = _openssl(["ts", "-verify", "-in", str(tok_p), "-token_in",
                         "-queryfile", str(req_p), "-CAfile", root_pem])
        require(ts_v.returncode == 0 and b"Verification: OK" in ts_v.stdout + ts_v.stderr,
                "OpenSSL RFC3161 token verification failed: " +
                (ts_v.stdout + ts_v.stderr).decode(errors="replace")[:200])
        cms_v = _openssl(["cms", "-verify", "-inform", "DER", "-in", str(tok_p),
                          "-CAfile", root_pem, "-purpose", "timestampsign",
                          "-out", str(tdp / "cms.out")])
        require(cms_v.returncode == 0, "OpenSSL CMS signature verification failed")
        qtxt = _openssl(["ts", "-query", "-in", str(req_p), "-text"]).stdout.decode()
        rtxt = _openssl(["ts", "-reply", "-in", str(resp_p), "-text"]).stdout.decode()
        qdig = _parse_digest_block(qtxt, "Message data")
        rdig = _parse_digest_block(rtxt, "Message data")
        require(qdig == expected_binding_sha256, "query message imprint is not expected binding")
        require(rdig is not None and rdig == qdig, "reply message imprint differs from query")
        qnonce_m = re.search(r"Nonce:\s*0x([0-9A-Fa-f]+)", qtxt)
        qnonce = qnonce_m.group(1).upper().lstrip("0") if qnonce_m else None
        rfields = _parse_reply_fields(rtxt)
        rnonce = rfields["nonce"].lstrip("0") if rfields["nonce"] else None
        require(qnonce is not None and qnonce == rnonce, "query/reply nonce mismatch")
        require(rfields["gen_time_utc"] == receipt.get("gen_time_utc"),
                "reply genTime differs from receipt")
        try:
            exp_serial = int(str(receipt.get("serial", "")).upper().replace("0X", ""), 16)
            got_serial = int(rfields["serial"], 16) if rfields["serial"] else None
        except ValueError as exc:
            raise VerificationError("receipt serial invalid") from exc
        require(got_serial == exp_serial, "reply serial differs from receipt")
        certs_txt = _openssl(["pkcs7", "-inform", "DER", "-in", str(tok_p),
                              "-print_certs"]).stdout
        blocks = re.findall(rb"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----",
                            certs_txt, re.S)
        require(blocks, "no signer certificate in token")
        signer_p = tdp / "signer.pem"
        signer_p.write_bytes(blocks[0] + b"\n")
        signer_der = _openssl(["x509", "-in", str(signer_p), "-outform", "DER"]).stdout
        require(sha256_bytes(signer_der) == receipt.get("signer_cert_der_sha256"),
                "signer certificate hash mismatch")
        epoch = int(gen_time.timestamp())
        cmd = ["verify", "-purpose", "timestampsign", "-attime", str(epoch),
               "-CAfile", root_pem]
        if len(blocks) > 1:
            chain_p = tdp / "chain.pem"
            chain_p.write_bytes(b"".join(b + b"\n" for b in blocks[1:]))
            cmd += ["-untrusted", str(chain_p)]
        cmd.append(str(signer_p))
        v = _openssl(cmd)
        require(v.returncode == 0 and b": OK" in v.stdout,
                "signer chain/EKU verification at genTime failed: " +
                (v.stdout + v.stderr).decode(errors="replace")[:200])
    return result


# ---------------- schedule coverage ----------------
def _read_raw_csv(path):
    raw = Path(path).read_bytes()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))


def verify_schedule_coverage(coverage, raw_snapshot_path, *,
                             raw_snapshot_sha256=None, captures=None,
                             production_schedule=None,
                             production_week16_ids=None):
    """Independently verify isolated Weeks 16-18 schedule coverage from raw rows."""
    require(isinstance(coverage, dict), "schedule coverage must be an object")
    require(coverage.get("season") == p38.SEASON and coverage.get("no_bet") == p38.NO_BET and
            coverage.get("research_only") is True,
            "schedule coverage season/NO BET/research flags invalid")
    require(coverage.get("no_2027_season_rows") is True,
            "schedule coverage must exclude 2027 season rows")
    require(coverage.get("production_schedule_modified") is False,
            "schedule coverage claims production schedule modified")
    require(coverage.get("isolated_coverage_prepared") is True and
            coverage.get("weeks_covered") == [16, 17, 18] and
            coverage.get("total_games") == 48 and coverage.get("unique_game_ids") == 48 and
            coverage.get("cross_week_ids_unique") is True and
            coverage.get("cross_week_espn_ids_unique") is True,
            "schedule coverage top-level isolation/count fields invalid")
    if production_schedule is not None:
        prod_weeks = sorted({int(w["week"]) for w in production_schedule.get("weeks", [])})
        require(prod_weeks == [15, 16],
                "production schedule must remain Weeks 15-16 only; got " + str(prod_weeks))
        require(coverage.get("schedule_snapshot_weeks_present") == prod_weeks and
                coverage.get("schedule_snapshot_missing_weeks") == [17, 18],
                "schedule coverage snapshot week fields invalid")
    raw_path = Path(raw_snapshot_path)
    raw_sha = sha256_file(raw_path)
    if raw_snapshot_sha256 is not None:
        require(raw_sha == raw_snapshot_sha256, "raw schedule snapshot SHA-256 mismatch")
    rows = _read_raw_csv(raw_path)
    require(not any(r.get("season") == "2027" for r in rows),
            "raw schedule snapshot contains 2027 season rows")
    capture = None
    if captures is not None:
        matches = [c for c in captures if c.get("sha256") == raw_sha]
        require(len(matches) == 1 and matches[0].get("source_id") == "nfldata_games_raw",
                "raw schedule snapshot is not the unique live nfldata capture")
        capture = matches[0]
    all_rows = []
    week_summaries = {}
    for wk in (16, 17, 18):
        wk_rows = [r for r in rows if r.get("season") == "2026" and
                   r.get("week") == str(wk) and r.get("game_type") == "REG"]
        all_rows.extend(wk_rows)
        gids = [r.get("game_id") for r in wk_rows]
        espns = [str(r.get("espn", "")).strip() for r in wk_rows]
        teams = {t for r in wk_rows for t in (r.get("away_team"), r.get("home_team"))}
        require(len(wk_rows) == 16 and len(set(gids)) == 16 and len(set(espns)) == 16 and
                len(teams) == 32, f"Week {wk} raw rows must have 16 games/32 teams")
        require(all(gid == f"2026_{wk:02d}_{r.get('away_team')}_{r.get('home_team')}"
                    for gid, r in zip(gids, wk_rows)),
                f"Week {wk} game ID format/mismatch")
        require(all(e.isdigit() for e in espns), f"Week {wk} ESPN ID invalid")
        kick = {}
        for r in wk_rows:
            local = datetime.fromisoformat(r["gameday"] + "T" + r["gametime"]).replace(tzinfo=ET)
            kick[r["game_id"]] = zulu(local.astimezone(timezone.utc))
        cov_week = coverage.get(f"week{wk}", {})
        cov_games = {g.get("game_id"): g for g in cov_week.get("games", [])}
        require(len(cov_games) == 16 and set(cov_games) == set(kick),
                f"Week {wk} coverage game IDs differ from raw snapshot")
        for gid, g in cov_games.items():
            raw_r = next(r for r in wk_rows if r["game_id"] == gid)
            require(g.get("kickoff_utc") == kick[gid],
                    f"Week {wk} kickoff mismatch for " + gid)
            require(g.get("away") == raw_r.get("away_team") and
                    g.get("home") == raw_r.get("home_team") and
                    g.get("espn_id") == str(raw_r.get("espn")) and
                    g.get("gameday") == raw_r.get("gameday") and
                    g.get("gametime_et") == raw_r.get("gametime"),
                    f"Week {wk} metadata mismatch for " + gid)
            require(g.get("game_id") == f"2026_{wk:02d}_{g['away']}_{g['home']}",
                    f"Week {wk} coverage game ID invalid")
        require(cov_week.get("game_count") == 16 and cov_week.get("teams_count") == 32 and
                cov_week.get("unique_game_ids") == 16 and cov_week.get("unique_espn_ids") == 16 and
                sorted(cov_week.get("game_ids", [])) == sorted(gids) and
                sorted(cov_week.get("espn_ids", [])) == sorted(espns) and
                cov_week.get("first_kickoff_utc") == min(kick.values()) and
                cov_week.get("last_kickoff_utc") == max(kick.values()),
                f"Week {wk} coverage summary/count fields invalid")
        if capture is not None and wk in (17, 18):
            require(cov_week.get("source_record_sha256") == capture.get("record_sha256") and
                    cov_week.get("source_retrieved_at_utc") == capture.get("retrieved_at_utc"),
                    f"Week {wk} source capture link mismatch")
        week_summaries[f"week{wk}"] = {
            "games": 16,
            "teams": 32,
            "first_kickoff_utc": min(kick.values()),
            "last_kickoff_utc": max(kick.values()),
            "gamedays": sorted({r["gameday"] for r in wk_rows}),
        }
    ids_all = [r.get("game_id") for r in all_rows]
    espn_all = [str(r.get("espn", "")).strip() for r in all_rows]
    require(len(ids_all) == 48 and len(set(ids_all)) == 48,
            "game IDs across weeks 16-18 must be 48 unique values")
    require(len(espn_all) == 48 and len(set(espn_all)) == 48,
            "ESPN IDs across weeks 16-18 must be 48 unique values")
    w16, w17, w18 = week_summaries["week16"], week_summaries["week17"], week_summaries["week18"]
    require(w16["last_kickoff_utc"] < w17["first_kickoff_utc"] and
            w17["last_kickoff_utc"] < w18["first_kickoff_utc"],
            "schedule weeks are not chronologically ordered")
    if production_week16_ids is not None:
        require(sorted(production_week16_ids) == sorted(coverage["week16"]["game_ids"]),
                "coverage Week 16 game IDs differ from production schedule")
    return {
        "raw_snapshot_sha256": raw_sha,
        "capture_record_sha256": capture.get("record_sha256") if capture else None,
        "weeks": week_summaries,
        "calendar_2027_events_in_season_2026": {
            "week17": any(d >= "2027-01-01" for d in week_summaries["week17"]["gamedays"]) or
                      week_summaries["week17"]["first_kickoff_utc"] >= "2027-01-01",
            "week18": any(d >= "2027-01-01" for d in week_summaries["week18"]["gamedays"]) or
                      week_summaries["week18"]["first_kickoff_utc"] >= "2027-01-01",
        },
        "production_schedule_modified": False,
        "no_2027_season_rows": True,
    }


# ---------------- feature/historical reproduction artifact check ----------------
def verify_reproduction_artifacts(package_root, repro_dir):
    package_root, repro_dir = Path(package_root), Path(repro_dir)
    pkg_rows_path = package_root / "artifacts/work/reviewed_feature_rows.json"
    pkg_prov_path = package_root / "artifacts/work/feature_provenance.json"
    rep_rows_path = repro_dir / "reviewed_feature_rows.json"
    rep_prov_path = repro_dir / "feature_provenance.json"
    for path in (pkg_rows_path, pkg_prov_path, rep_rows_path, rep_prov_path):
        require(path.is_file(), "reproduction input missing: " + str(path))
    pkg_rows_raw = pkg_rows_path.read_bytes()
    rep_rows_raw = rep_rows_path.read_bytes()
    require(rep_rows_raw == pkg_rows_raw,
            "regenerated 16 feature rows are not byte-identical to package rows")
    pkg_prov = load_json(pkg_prov_path)
    rep_prov = load_json(rep_prov_path)
    for key in ("version", "development_commit", "locked_pipeline_code_sha256",
                "raw_stats", "games", "flags", "feature_rows_sha256"):
        require(rep_prov.get(key) == pkg_prov.get(key),
                "regenerated feature provenance mismatch: " + key)
    require(sha256_bytes(rep_rows_raw) == pkg_prov.get("feature_rows_sha256"),
            "package reviewed rows SHA does not match feature provenance")
    for label in ("monday", "early", "late"):
        rp = rep_prov.get("market_snapshots", {}).get(label, {})
        pp = pkg_prov.get("market_snapshots", {}).get(label, {})
        require(rp.get("sha256") == pp.get("sha256"),
                "regenerated market snapshot SHA mismatch: " + label)
        for key in ("commit_sha", "commit_time_utc"):
            if label in ("monday", "early"):
                require(rp.get(key) == pp.get(key),
                        f"regenerated market snapshot {key} mismatch: {label}")
        if label == "late":
            for key in ("seq", "record_sha256", "retrieved_at_utc", "source_id"):
                require(rp.get(key) == pp.get(key),
                        f"regenerated late capture {key} mismatch")
    pkg29_path = package_root / "artifacts/provenance/locked_week14_reproduction.json"
    rep29_candidates = [
        repro_dir / "cwd/scratch/ats37_week16_provenance/locked_week14_reproduction.json",
        repro_dir / "locked_week14_reproduction.json",
    ]
    rep29_path = next((p for p in rep29_candidates if p.is_file()), None)
    require(pkg29_path.is_file() and rep29_path is not None,
            "29-game reproduction output missing")
    pkg29 = load_json(pkg29_path)
    rep29 = load_json(rep29_path)
    require(rep29 == pkg29, "regenerated 29-game reproduction differs from package copy")
    require(rep29.get("all_passed") is True and rep29.get("game_count") == 29 and
            rep29.get("weeks_game_counts") == {"2026_13": 14, "2026_14": 15} and
            rep29.get("checks") == {
                "agreement": True, "disruption": True, "qb_pass_epa_diff": True,
                "rest_diff": True, "trenches": True},
            "29-game reproduction did not pass all historical checks")
    return {
        "feature_rows_sha256": sha256_bytes(rep_rows_raw),
        "games": len(load_json(rep_rows_path).get("rows", [])),
        "historical_games": rep29.get("game_count"),
        "weeks_game_counts": rep29.get("weeks_game_counts"),
        "evidence": "byte-identical regenerated rows and 29-game reproduction file",
    }
