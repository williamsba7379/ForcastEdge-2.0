"""Separate Path research archive with its own independent RFC 3161 custody.

Research shadow only, NO BET. This archive preserves the 32 Path shadow
predictions separately from the locked ATS 3.4 secondary archive. It never adds
Path to the locked archive model set or grading and never changes the original
2027 validation protocol. It supports a real live archive inside the official
window (reservation first, then TSA fallback and immutable first-lock write) and
clearly marked synthetic timestamp proofs for pre-window testing.
"""
import argparse
import json
import os
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from ats34 import archive, evidence
from ats35 import tsa
from ats36 import binding as b36
from ats36 import custody
from ats36 import protocol as p36
from ats36.protocol import parse_utc, zulu
from ats37 import operational, protocol as p37

PATH_TIMESTAMP_BUNDLE_VERSION = "ats37-path-timestamp-bundle-1.0"
WARNING = ("SEPARATE PATH RESEARCH ARCHIVE ONLY. NO BET. NOT THE LOCKED ATS 3.4 "
           "SECONDARY ARCHIVE AND NOT INCLUDED IN GRADING. PRIMARY 2027 PROTOCOL "
           "PRESERVED AND NOT EVALUATED.")


class PathArchiveError(ValueError):
    pass


class DuplicatePathArchiveError(PathArchiveError):
    pass


def _sha(data):
    return b36.sha256_bytes(data)


def _path_model_version():
    rows = b36.model_versions()
    matches = [r for r in rows if r["model"] == p37.PATH_MODEL]
    if len(matches) != 1:
        raise PathArchiveError("Path model version missing or duplicated")
    return matches[0]


def _canonical_sha(path_shadow):
    return _sha(b36.path_shadow_bytes(path_shadow))


def build_path_record(path_shadow, payload, manifest, synthetic_only=False,
                      warning=None):
    """Build the separate Path archive and its timestamp binding digest."""
    season, week = int(payload["season"]), int(payload["week"])
    if season >= 2027:
        raise PathArchiveError("Path archive must not archive 2027 or later")
    if int(path_shadow.get("season", -1)) != season or \
            int(path_shadow.get("week", -1)) != week:
        raise PathArchiveError("Path shadow season/week mismatch")
    custody.validate_path_shadow(path_shadow, payload)
    if not isinstance(manifest, dict) or \
            manifest.get("manifest_sha256") != payload.get("evidence_manifest_sha256"):
        raise PathArchiveError("Path archive evidence manifest digest mismatch")
    shadow_sha = _canonical_sha(path_shadow)
    source_lock_sha = _sha(b36.lock_bytes(payload))
    game_ids = sorted(g["game_id"] for g in payload["games"])
    if len(game_ids) != 16 or len(set(game_ids)) != 16:
        raise PathArchiveError("Path archive requires 16 unique game IDs")
    game_ids_sha = _sha(b36.canonical_json_bytes(game_ids))
    model_version = _path_model_version()
    model_versions_sha = _sha(b36.canonical_json_bytes([model_version]))
    archive_doc = dict(
        version=p37.PATH_ARCHIVE_VERSION,
        warning=warning or WARNING,
        status=p37.NO_BET,
        research_only=True,
        synthetic_only=bool(synthetic_only),
        separate_research_archive=True,
        separate_from_locked_ats34_archive=True,
        included_in_locked_ats34_archive_rows=False,
        included_in_grading=False,
        graded=False,
        not_the_locked_prediction_archive=True,
        season=season, week=week, model=p37.PATH_MODEL,
        locked_at_utc=payload["locked_at_utc"],
        cutoff_utc=payload["cutoff_utc"],
        path_shadow_version=path_shadow["version"],
        path_shadow_sha256=shadow_sha,
        source_lock_sha256=source_lock_sha,
        evidence_manifest_sha256=manifest["manifest_sha256"],
        game_ids=game_ids, game_count=len(game_ids),
        game_ids_sha256=game_ids_sha,
        model_versions=[model_version],
        model_versions_sha256=model_versions_sha,
        predictions=path_shadow["predictions"],
        no_2027=True,
        primary_validation_untouched=True,
        original_2027_protocol_preserved=True,
        no_bet=p37.NO_BET,
        note=("Path research shadow archive only. Separate from the locked ATS 3.4 "
              "secondary archive. Path is not graded. Original 2027 protocol preserved."),
    )
    archive_sha = _sha(b36.canonical_json_bytes(archive_doc))
    binding_doc = dict(
        version=p37.PATH_BINDING_VERSION,
        purpose=p37.PATH_TIMESTAMP_PURPOSE,
        status=p37.NO_BET,
        season=season, week=week,
        archive_sha256=archive_sha,
        path_shadow_sha256=shadow_sha,
        source_lock_sha256=source_lock_sha,
        evidence_manifest_sha256=manifest["manifest_sha256"],
        game_ids=game_ids, game_count=len(game_ids),
        game_ids_sha256=game_ids_sha,
        model_versions=[model_version],
        model_versions_sha256=model_versions_sha,
        synthetic_only=bool(synthetic_only),
        separate_research_archive=True,
        separate_from_locked_ats34_archive=True,
        included_in_locked_ats34_archive_rows=False,
        included_in_grading=False,
        graded=False,
        no_2027=True,
        primary_2027_protocol_preserved=True,
        research_only=True,
        no_bet=p37.NO_BET,
    )
    binding_sha = _sha(b36.canonical_json_bytes(binding_doc))
    return dict(
        version=p37.PATH_ARCHIVE_VERSION,
        warning=warning or WARNING,
        archive=archive_doc,
        archive_sha256=archive_sha,
        binding=binding_doc,
        binding_sha256=binding_sha,
        path_shadow=path_shadow,
        evidence_manifest=manifest,
    )


def verify_path_record(record, source_payload=None, store_root=None,
                       now_utc=None, require_reservation=False, timestamps=None):
    """Recompute the separate Path archive, binding and optional custody."""
    if not isinstance(record, dict) or record.get("version") != p37.PATH_ARCHIVE_VERSION:
        raise PathArchiveError("invalid Path archive record version")
    for key in ("archive", "archive_sha256", "binding", "binding_sha256",
                "path_shadow", "evidence_manifest"):
        if key not in record:
            raise PathArchiveError("Path archive record missing " + key)
    archive_doc = record["archive"]
    binding_doc = record["binding"]
    shadow = record["path_shadow"]
    manifest = record["evidence_manifest"]
    if not isinstance(archive_doc, dict) or not isinstance(binding_doc, dict):
        raise PathArchiveError("Path archive components must be dicts")
    if _sha(b36.canonical_json_bytes(archive_doc)) != record["archive_sha256"]:
        raise PathArchiveError("Path archive digest mismatch")
    if _sha(b36.canonical_json_bytes(binding_doc)) != record["binding_sha256"]:
        raise PathArchiveError("Path binding digest mismatch")
    if archive_doc.get("version") != p37.PATH_ARCHIVE_VERSION or \
            binding_doc.get("version") != p37.PATH_BINDING_VERSION:
        raise PathArchiveError("Path archive or binding version mismatch")
    if archive_doc.get("purpose") is not None or \
            binding_doc.get("purpose") != p37.PATH_TIMESTAMP_PURPOSE:
        raise PathArchiveError("Path purpose mismatch")
    if archive_doc.get("model") != p37.PATH_MODEL or \
            binding_doc.get("status") != p37.NO_BET or archive_doc.get("status") != p37.NO_BET:
        raise PathArchiveError("Path archive must be Path only and NO BET")
    for key in ("separate_research_archive", "separate_from_locked_ats34_archive",
                "primary_validation_untouched", "original_2027_protocol_preserved",
                "no_2027"):
        if archive_doc.get(key) is not True:
            raise PathArchiveError("Path archive flag invalid: " + key)
    for key in ("separate_research_archive", "separate_from_locked_ats34_archive",
                "no_2027", "primary_2027_protocol_preserved", "research_only"):
        if binding_doc.get(key) is not True:
            raise PathArchiveError("Path binding flag invalid: " + key)
    for doc, label in ((archive_doc, "archive"), (binding_doc, "binding")):
        if doc.get("included_in_grading") is not False or \
                doc.get("included_in_locked_ats34_archive_rows") is not False or \
                doc.get("graded") is not False:
            raise PathArchiveError("Path must not be included in grading: " + label)
    season, week = int(archive_doc["season"]), int(archive_doc["week"])
    if season >= 2027:
        raise PathArchiveError("Path archive must not contain 2027")
    if int(binding_doc["season"]) != season or int(binding_doc["week"]) != week:
        raise PathArchiveError("Path binding season/week mismatch")
    shadow_sha = _canonical_sha(shadow)
    if archive_doc.get("path_shadow_sha256") != shadow_sha or \
            binding_doc.get("path_shadow_sha256") != shadow_sha or \
            record.get("archive", {}).get("path_shadow_sha256") != shadow_sha:
        raise PathArchiveError("Path shadow digest mismatch")
    game_ids = sorted(archive_doc.get("game_ids", []))
    if len(game_ids) != 16 or len(set(game_ids)) != 16 or \
            not all(str(g).startswith(f"{season}_{week:02d}_") for g in game_ids) or \
            not all(not str(g).startswith("2027_") for g in game_ids):
        raise PathArchiveError("Path archive game IDs invalid")
    if binding_doc.get("game_ids") != game_ids or archive_doc.get("game_count") != 16:
        raise PathArchiveError("Path archive game ID list mismatch")
    game_ids_sha = _sha(b36.canonical_json_bytes(game_ids))
    if archive_doc.get("game_ids_sha256") != game_ids_sha or \
            binding_doc.get("game_ids_sha256") != game_ids_sha:
        raise PathArchiveError("Path archive game ID digest mismatch")
    custody.validate_path_shadow(
        shadow, dict(season=season, week=week,
                     games=[dict(game_id=g) for g in game_ids]))
    preds = shadow.get("predictions", [])
    if len(preds) != 32 or {p.get("model") for p in preds} != {p37.PATH_MODEL}:
        raise PathArchiveError("Path archive must hold 32 Path predictions only")
    if archive_doc.get("predictions") != preds:
        raise PathArchiveError("Path archive predictions differ from shadow predictions")
    # Evidence manifest and canonical digest.
    if not isinstance(manifest, dict) or \
            manifest.get("manifest_sha256") != archive_doc.get("evidence_manifest_sha256") or \
            binding_doc.get("evidence_manifest_sha256") != manifest.get("manifest_sha256"):
        raise PathArchiveError("Path evidence manifest digest mismatch")
    if manifest.get("manifest_sha256") != evidence.manifest_digest(manifest):
        raise PathArchiveError("Path evidence manifest hash mismatch")
    if store_root is not None:
        try:
            evidence.verify_manifest_against_store(
                store_root, manifest, cutoff_utc=archive_doc["cutoff_utc"])
        except ValueError as exc:
            raise PathArchiveError("Path evidence manifest store mismatch: " + str(exc))
    # Model version must be the current locked Path model source hashes.
    mv = _path_model_version()
    if archive_doc.get("model_versions") != [mv] or binding_doc.get("model_versions") != [mv]:
        raise PathArchiveError("Path model version mismatch")
    mv_sha = _sha(b36.canonical_json_bytes([mv]))
    if archive_doc.get("model_versions_sha256") != mv_sha or \
            binding_doc.get("model_versions_sha256") != mv_sha:
        raise PathArchiveError("Path model version digest mismatch")
    # Recompute the archive and binding deterministically from explicit fields.
    expected_archive = dict(
        version=p37.PATH_ARCHIVE_VERSION,
        warning=archive_doc.get("warning"),
        status=p37.NO_BET,
        research_only=True,
        synthetic_only=bool(archive_doc.get("synthetic_only")),
        separate_research_archive=True,
        separate_from_locked_ats34_archive=True,
        included_in_locked_ats34_archive_rows=False,
        included_in_grading=False,
        graded=False,
        not_the_locked_prediction_archive=True,
        season=season, week=week, model=p37.PATH_MODEL,
        locked_at_utc=archive_doc["locked_at_utc"],
        cutoff_utc=archive_doc["cutoff_utc"],
        path_shadow_version=shadow["version"],
        path_shadow_sha256=shadow_sha,
        source_lock_sha256=archive_doc["source_lock_sha256"],
        evidence_manifest_sha256=manifest["manifest_sha256"],
        game_ids=game_ids, game_count=16, game_ids_sha256=game_ids_sha,
        model_versions=[mv], model_versions_sha256=mv_sha,
        predictions=preds,
        no_2027=True,
        primary_validation_untouched=True,
        original_2027_protocol_preserved=True,
        no_bet=p37.NO_BET,
        note=archive_doc.get("note"),
    )
    if expected_archive != archive_doc:
        raise PathArchiveError("Path archive does not match recomputed components")
    if not isinstance(archive_doc.get("source_lock_sha256"), str) or \
            len(archive_doc["source_lock_sha256"]) != 64:
        raise PathArchiveError("Path source lock digest invalid")
    if parse_utc(archive_doc["locked_at_utc"]) >= parse_utc(archive_doc["cutoff_utc"]):
        raise PathArchiveError("Path archive lock time must be before cutoff")
    expected_binding = dict(
        version=p37.PATH_BINDING_VERSION,
        purpose=p37.PATH_TIMESTAMP_PURPOSE,
        status=p37.NO_BET,
        season=season, week=week,
        archive_sha256=record["archive_sha256"],
        path_shadow_sha256=shadow_sha,
        source_lock_sha256=archive_doc["source_lock_sha256"],
        evidence_manifest_sha256=manifest["manifest_sha256"],
        game_ids=game_ids, game_count=16, game_ids_sha256=game_ids_sha,
        model_versions=[mv], model_versions_sha256=mv_sha,
        synthetic_only=bool(archive_doc.get("synthetic_only")),
        separate_research_archive=True,
        separate_from_locked_ats34_archive=True,
        included_in_locked_ats34_archive_rows=False,
        included_in_grading=False,
        graded=False,
        no_2027=True,
        primary_2027_protocol_preserved=True,
        research_only=True,
        no_bet=p37.NO_BET,
    )
    if expected_binding != binding_doc:
        raise PathArchiveError("Path binding does not match recomputed components")
    if source_payload is not None:
        if _sha(b36.lock_bytes(source_payload)) != archive_doc["source_lock_sha256"] or \
                int(source_payload["season"]) != season or \
                int(source_payload["week"]) != week:
            raise PathArchiveError("Path source payload does not match archive link")
        if sorted(g["game_id"] for g in source_payload["games"]) != game_ids:
            raise PathArchiveError("Path source payload game IDs mismatch")
    result = dict(
        archive_sha256=record["archive_sha256"],
        binding_sha256=record["binding_sha256"],
        path_shadow_sha256=shadow_sha,
        source_lock_sha256=archive_doc["source_lock_sha256"],
        season=season, week=week,
        path_predictions=len(preds), game_ids=game_ids,
        separate_from_locked_ats34_archive=True,
        included_in_grading=False,
        graded=False,
        synthetic_only=bool(archive_doc.get("synthetic_only")),
        no_2027=True,
        original_2027_protocol_preserved=True,
        research_only=True,
        no_bet=p37.NO_BET,
    )
    if timestamps is not None:
        custody_summary = verify_path_timestamps(
            timestamps, record["archive_sha256"], record["binding_sha256"],
            archive_doc["locked_at_utc"], archive_doc["cutoff_utc"],
            _anchors_from(timestamps), now_utc=now_utc,
            require_reservation=require_reservation)
        result["timestamp_custody"] = custody_summary
    return result


# ---------------- independent Path RFC3161 receipts ----------------
def issue_path_receipt(authority_id, binding_sha256, not_before_utc, cutoff_utc,
                       anchors, purpose=None, now_utc=None, timeout=30,
                       endpoints=None):
    if purpose is not None and purpose != p37.PATH_TIMESTAMP_PURPOSE:
        raise PathArchiveError("invalid Path timestamp purpose")
    if authority_id not in anchors:
        raise tsa.TSAError("timestamp authority is not pinned: " + str(authority_id))
    anchor = anchors[authority_id]
    endpoint = (endpoints or {}).get(authority_id, anchor["endpoint"])
    query, _ = tsa.build_query(binding_sha256)
    resp = tsa.submit_query(endpoint, query, timeout=timeout)
    if not resp["ok"] or not resp["body"]:
        raise tsa.TSAError(
            "Path timestamp submission failed for " + authority_id + ": " +
            str(resp.get("error") or ("HTTP " + str(resp.get("status")))))
    now = parse_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
    meta = tsa.verify_reply(
        authority_id, query, resp["body"], binding_sha256,
        not_before_utc, cutoff_utc, anchors, now_utc=now, enforce_time=True)
    return tsa.make_receipt(
        authority_id, query, resp["body"], meta,
        resp["requested_at_utc"], resp["retrieved_at_utc"], binding_sha256,
        p37.PATH_TIMESTAMP_PURPOSE, http_status=resp["status"], endpoint=endpoint,
        final_url=resp.get("final_url"))


def verify_path_receipt(receipt, expected_binding_sha256, not_before_utc,
                        cutoff_utc, anchors, now_utc=None):
    if not isinstance(receipt, dict):
        raise PathArchiveError("Path receipt must be a dict")
    for key in ("version", "scheme", "authority_id", "operator", "endpoint",
                "purpose", "binding_sha256", "query_sha256", "response_sha256",
                "query_b64", "response_b64", "gen_time_utc", "anchor_id",
                "anchor_operator", "anchor_root_der_sha256", "receipt_sha256"):
        if key not in receipt:
            raise PathArchiveError("Path receipt missing " + key)
    if receipt["version"] != "ats35-tsa-receipt-1.0" or \
            receipt["scheme"] != "rfc3161":
        raise PathArchiveError("Path receipt scheme/version invalid")
    body = {k: v for k, v in receipt.items() if k != "receipt_sha256"}
    if receipt["receipt_sha256"] != _sha(tsa.canonical_json(body)):
        raise PathArchiveError("Path receipt record hash mismatch")
    if receipt["purpose"] != p37.PATH_TIMESTAMP_PURPOSE:
        raise PathArchiveError("Path receipt purpose mismatch")
    if receipt["binding_sha256"] != expected_binding_sha256:
        raise PathArchiveError("Path receipt binding digest mismatch")
    aid = receipt["authority_id"]
    if aid not in anchors or receipt.get("anchor_id") != aid:
        raise PathArchiveError("Path receipt authority not pinned")
    anchor = anchors[aid]
    if receipt["operator"] != anchor["operator"] or \
            receipt.get("anchor_operator") != anchor["operator"]:
        raise PathArchiveError("Path receipt operator mismatch")
    if receipt["anchor_root_der_sha256"] != anchor["root_der_sha256"]:
        raise PathArchiveError("Path receipt pinned root mismatch")
    if receipt["endpoint"] != anchor["endpoint"]:
        raise PathArchiveError("Path receipt endpoint mismatch")
    try:
        query = __import__("base64").b64decode(receipt["query_b64"], validate=True)
        reply = __import__("base64").b64decode(receipt["response_b64"], validate=True)
    except (ValueError, TypeError):
        raise PathArchiveError("Path receipt base64 invalid")
    if _sha(query) != receipt["query_sha256"] or _sha(reply) != receipt["response_sha256"]:
        raise PathArchiveError("Path receipt byte hash mismatch")
    requested = parse_utc(receipt["requested_at_utc"])
    retrieved = parse_utc(receipt["retrieved_at_utc"])
    cutoff = parse_utc(cutoff_utc)
    if requested > retrieved or requested >= cutoff or retrieved >= cutoff:
        raise PathArchiveError("Path receipt timing invalid")
    meta = tsa.verify_reply(
        aid, query, reply, expected_binding_sha256, not_before_utc,
        cutoff_utc, anchors, now_utc=now_utc, enforce_time=True)
    for key, value in meta.items():
        if key in receipt and receipt[key] != value:
            raise PathArchiveError("Path receipt metadata mismatch: " + key)
    return meta


def verify_path_custody(receipts, expected_binding_sha256, not_before_utc,
                        cutoff_utc, anchors, now_utc=None,
                        require_authorities=2, require_operators=2):
    if not isinstance(receipts, list) or not receipts:
        raise PathArchiveError("Path timestamp receipts missing")
    authorities, operators, responses, verified = [], [], set(), []
    for rec in receipts:
        meta = verify_path_receipt(
            rec, expected_binding_sha256, not_before_utc, cutoff_utc,
            anchors, now_utc=now_utc)
        aid = rec["authority_id"]
        if aid in authorities:
            raise PathArchiveError("duplicate Path timestamp authority")
        if rec["response_sha256"] in responses:
            raise PathArchiveError("duplicate Path timestamp response")
        responses.add(rec["response_sha256"])
        if meta["operator"] in operators:
            raise PathArchiveError("Path timestamp receipts must use distinct operators")
        authorities.append(aid)
        operators.append(meta["operator"])
        verified.append(dict(
            authority_id=aid, operator=meta["operator"], endpoint=rec["endpoint"],
            gen_time_utc=meta["gen_time_utc"], serial=meta["serial"],
            response_sha256=rec["response_sha256"],
            signer_cert_der_sha256=meta["signer_cert_der_sha256"],
            anchor_root_der_sha256=meta["anchor_root_der_sha256"]))
    if len(set(authorities)) < require_authorities or len(set(operators)) < require_operators:
        raise PathArchiveError("Path timestamp custody requires distinct authorities/operators")
    return dict(
        version="ats37-path-timestamp-custody-1.0",
        verified=True,
        purpose=p37.PATH_TIMESTAMP_PURPOSE,
        independent_timestamp_proof=True,
        independent_human_evidence_review=False,
        human_evidence_review_status="NOT_PERFORMED",
        distinct_authorities=len(set(authorities)),
        distinct_operators=len(set(operators)),
        receipt_count=len(verified),
        binding_sha256=expected_binding_sha256,
        not_before_utc=zulu(parse_utc(not_before_utc)),
        cutoff_utc=zulu(parse_utc(cutoff_utc)),
        receipts=verified,
        note=("Independent RFC3161 timestamp proof for the separate Path research "
              "archive only. Not human evidence review and not a graded prediction."),
    )


def issue_path_with_fallback(binding_sha256, anchors, locked_at_utc, cutoff_utc,
                             now_utc=None, preferred=None, retries=2,
                             retry_delay=0.0, issuer=None, timeout=30,
                             endpoints=None):
    order = list(preferred or tuple(anchors.keys()))
    for aid in order:
        if aid not in anchors:
            raise PathArchiveError("Path fallback contains unpinned authority: " + str(aid))
    order.extend(sorted(a for a in anchors if a not in order))
    issuer = issuer or issue_path_receipt
    receipts, operators, attempts = [], set(), []
    for aid in order:
        anchor = anchors[aid]
        if len(receipts) >= 2 and len(operators) >= 2:
            break
        if anchor["operator"] in operators:
            attempts.append(dict(authority_id=aid, operator=anchor["operator"],
                                 status="skipped_same_operator", attempt=0,
                                 error="operator already verified; not independent"))
            continue
        accepted = None
        for attempt in range(1, max(1, retries) + 1):
            item = dict(authority_id=aid, operator=anchor["operator"],
                        attempt=attempt, status="failed", error=None)
            try:
                rec = issuer(
                    aid, binding_sha256, locked_at_utc, cutoff_utc, anchors,
                    purpose=p37.PATH_TIMESTAMP_PURPOSE, now_utc=now_utc,
                    timeout=timeout, endpoints=endpoints)
                verify_path_custody(
                    [rec], binding_sha256, locked_at_utc, cutoff_utc, anchors,
                    now_utc=now_utc, require_authorities=1, require_operators=1)
                if rec["authority_id"] != aid or rec["operator"] != anchor["operator"]:
                    raise PathArchiveError("Path issuer returned wrong authority/operator")
                if anchor["operator"] in operators:
                    raise PathArchiveError("Path operator already verified")
                accepted = rec
                item["status"] = "verified"
                item["gen_time_utc"] = rec["gen_time_utc"]
                item["serial"] = rec["serial"]
                attempts.append(item)
                break
            except Exception as exc:
                item["error"] = type(exc).__name__ + ": " + str(exc)
                attempts.append(item)
                if attempt < max(1, retries) and retry_delay > 0:
                    time.sleep(retry_delay)
        if accepted is not None:
            receipts.append(accepted)
            operators.add(anchor["operator"])
    if len(receipts) < 2 or len(operators) < 2:
        raise PathArchiveError("Path TSA fallback failed to get 2 distinct operators")
    custody_summary = verify_path_custody(
        receipts, binding_sha256, locked_at_utc, cutoff_utc, anchors,
        now_utc=now_utc, require_authorities=2, require_operators=2)
    failed = sorted({a["authority_id"] for a in attempts if a["status"] == "failed"} -
                    {r["authority_id"] for r in receipts})
    return dict(
        version="ats37-path-tsa-fallback-1.0",
        purpose=p37.PATH_TIMESTAMP_PURPOSE,
        binding_sha256=binding_sha256,
        preferred_order=list(preferred or tuple(anchors.keys())),
        receipts=receipts,
        custody=custody_summary,
        attempts=attempts,
        failed_authorities=failed,
        verified_authorities=[r["authority_id"] for r in receipts],
        verified_operators=[r["operator"] for r in receipts],
        fallback_used=bool(failed or len(receipts) > 2),
        independent_timestamp_proof=True,
        independent_human_evidence_review=False,
        human_evidence_review_status="NOT_PERFORMED",
        no_bet=p37.NO_BET,
    )


def _anchors_from(timestamps):
    if timestamps is None:
        return {}
    anchors = timestamps.get("anchors")
    if not isinstance(anchors, dict) or not anchors:
        raise PathArchiveError("Path timestamps need pinned anchors for verification")
    return anchors


def _bundle_digest(bundle):
    body = {k: v for k, v in bundle.items() if k != "bundle_sha256"}
    return _sha(b36.canonical_json_bytes(body))


def _write_new(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / (".tmp-" + uuid.uuid4().hex + ".part")
    try:
        with tmp.open("x", encoding="utf-8") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(tmp, path)
        except FileExistsError:
            raise DuplicatePathArchiveError(
                "duplicate Path archive publication rejected: " + str(path))
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


def verify_path_timestamps(bundle, archive_sha256, binding_sha256,
                           locked_at_utc, cutoff_utc, anchors, now_utc=None,
                           require_reservation=False):
    if not isinstance(bundle, dict) or \
            bundle.get("version") != PATH_TIMESTAMP_BUNDLE_VERSION:
        raise PathArchiveError("Path timestamp bundle missing or wrong version")
    if bundle.get("bundle_sha256") != _bundle_digest(bundle):
        raise PathArchiveError("Path timestamp bundle hash mismatch")
    if bundle.get("purpose") != p37.PATH_TIMESTAMP_PURPOSE:
        raise PathArchiveError("Path timestamp bundle purpose mismatch")
    if bundle.get("archive_sha256") != archive_sha256 or \
            bundle.get("binding_sha256") != binding_sha256:
        raise PathArchiveError("Path timestamp bundle digest link mismatch")
    if bundle.get("independent_timestamp_proof") is not True or \
            bundle.get("independent_human_evidence_review") is not False or \
            bundle.get("human_evidence_review_status") != "NOT_PERFORMED":
        raise PathArchiveError("Path timestamp bundle claim flags invalid")
    if not isinstance(anchors, dict) or not anchors:
        raise PathArchiveError("Path timestamp verification requires pinned anchors")
    summary = verify_path_custody(
        bundle.get("receipts"), binding_sha256, locked_at_utc, cutoff_utc,
        anchors, now_utc=now_utc, require_authorities=2, require_operators=2)
    if summary != bundle.get("custody"):
        raise PathArchiveError("Path timestamp custody summary mismatch")
    reservation = bundle.get("reservation")
    if require_reservation and reservation is None:
        raise PathArchiveError("Path archive reservation missing")
    if reservation is not None:
        from ats36 import reservation as resmod
        resmod.validate_record(reservation)
        if reservation["lock_sha256"] != binding_sha256:
            raise PathArchiveError("Path reservation digest mismatch")
        if reservation.get("metadata", {}).get("archive_sha256") != archive_sha256 or \
                reservation.get("metadata", {}).get("separate_research_archive") is not True:
            raise PathArchiveError("Path reservation metadata mismatch")
    return dict(
        archive_sha256=archive_sha256,
        binding_sha256=binding_sha256,
        bundle_sha256=bundle["bundle_sha256"],
        purpose=p37.PATH_TIMESTAMP_PURPOSE,
        reservation=reservation,
        custody=summary,
        independent_timestamp_proof=True,
        independent_human_evidence_review=False,
        human_evidence_review_status="NOT_PERFORMED",
        no_bet=p37.NO_BET,
    )


def publish_path_archive(archive_root, path_shadow, payload, manifest,
                         evidence_store=None, now_utc=None, registry=None,
                         holder="ats37-path-week16", anchors=None,
                         preferred=None, retries=2, retry_delay=0.0,
                         issuer=None, timeout=30, endpoints=None,
                         official=True, window_open_utc=None,
                         cutoff_utc=None, synthetic_only=False,
                         warning=None, write=True):
    """Reserve separately, timestamp separately and write immutable Path archive."""
    if registry is None:
        raise operational.OperationalGateError(
            "atomic Path archive reservation registry is required")
    now = parse_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
    cutoff_s = cutoff_utc or payload["cutoff_utc"]
    gate = operational.require_operation_window(
        now, payload.get("locked_at_utc"),
        action="Path archive reservation and publication", official=official,
        window_open_utc=window_open_utc, cutoff_utc=cutoff_s)
    ev = operational.validate_evidence_in_window(
        manifest, payload, evidence_store=evidence_store, official=official,
        window_open_utc=window_open_utc, cutoff_utc=cutoff_s)
    record = build_path_record(
        path_shadow, payload, manifest, synthetic_only=synthetic_only,
        warning=warning)
    if anchors is None:
        anchors = custody.load_anchors()
    season, week = int(payload["season"]), int(payload["week"])
    root = Path(archive_root)
    rel_dir = root / str(season) / f"week-{week:02d}"
    archive_path = rel_dir / "path_archive.json"
    ts_path = rel_dir / "timestamps.json"
    if archive_path.exists() or ts_path.exists():
        raise DuplicatePathArchiveError(
            "duplicate Path archive rejected; first files are immutable")
    outcome = registry.reserve(
        season, week, record["binding_sha256"], holder,
        metadata=dict(archive_sha256=record["archive_sha256"],
                      path_shadow_sha256=record["archive"]["path_shadow_sha256"],
                      purpose=p37.PATH_TIMESTAMP_PURPOSE,
                      separate_research_archive=True,
                      synthetic_only=bool(synthetic_only)),
        now_utc=zulu(now))
    reservation_record = outcome["record"]
    fb = issue_path_with_fallback(
        record["binding_sha256"], anchors, payload["locked_at_utc"],
        payload["cutoff_utc"], now_utc=zulu(now), preferred=preferred,
        retries=retries, retry_delay=retry_delay, issuer=issuer,
        timeout=timeout, endpoints=endpoints)
    bundle = dict(
        version=PATH_TIMESTAMP_BUNDLE_VERSION,
        purpose=p37.PATH_TIMESTAMP_PURPOSE,
        season=season, week=week,
        archive_sha256=record["archive_sha256"],
        binding_sha256=record["binding_sha256"],
        written_at_utc=zulu(now),
        receipts=fb["receipts"],
        custody=fb["custody"],
        attempts=fb["attempts"],
        failed_authorities=fb["failed_authorities"],
        reservation=reservation_record,
        anchors=anchors,
        independent_timestamp_proof=True,
        independent_human_evidence_review=False,
        human_evidence_review_status="NOT_PERFORMED",
        no_bet=p37.NO_BET,
        note=("Separate Path research archive custody. Path is not graded and the "
              "original 2027 validation protocol is preserved."),
    )
    bundle["bundle_sha256"] = _bundle_digest(bundle)
    if write:
        _write_new(archive_path, json.dumps(record, indent=2, sort_keys=True) + "\n")
        _write_new(ts_path, json.dumps(bundle, indent=2, sort_keys=True) + "\n")
        verified = verify_path_archive_on_disk(
            root, store_root=None, now_utc=zulu(now), anchors=anchors)
    else:
        verified = verify_path_record(
            record, source_payload=payload, store_root=evidence_store,
            now_utc=zulu(now), require_reservation=True, timestamps=bundle)
    return dict(
        archive_path=str(archive_path),
        timestamps_path=str(ts_path),
        archive_sha256=record["archive_sha256"],
        binding_sha256=record["binding_sha256"],
        path_shadow_sha256=record["archive"]["path_shadow_sha256"],
        bundle_sha256=bundle["bundle_sha256"],
        path_predictions=32,
        path_shadow_graded=False,
        included_in_grading=False,
        reservation=reservation_record,
        reservation_outcome=dict(created=outcome["created"], retry=outcome["retry"]),
        fallback=dict(used=fb["fallback_used"],
                      failed_authorities=fb["failed_authorities"],
                      verified_authorities=fb["verified_authorities"],
                      verified_operators=fb["verified_operators"],
                      attempts=fb["attempts"]),
        operational_gate=dict(window=gate, evidence=ev),
        verification=verified,
        independent_timestamp_proof=True,
        independent_human_evidence_review=False,
        human_evidence_review_status="NOT_PERFORMED",
        no_bet=p37.NO_BET,
    )


def verify_path_archive_on_disk(archive_root, store_root=None, now_utc=None,
                                anchors=None):
    root = Path(archive_root)
    records = sorted(root.glob("*/week-*/path_archive.json"))
    if len(records) != 1:
        raise PathArchiveError("expected exactly one immutable Path archive file")
    archive_path = records[0]
    rel = archive_path.relative_to(root)
    week_dir = archive_path.parent
    ts_path = week_dir / "timestamps.json"
    if not ts_path.exists():
        raise PathArchiveError("partial Path publication: timestamp bundle missing")
    try:
        record = json.loads(archive_path.read_text())
        bundle = json.loads(ts_path.read_text())
    except json.JSONDecodeError as exc:
        raise PathArchiveError("invalid Path archive JSON: " + str(exc))
    expected_rel = Path(str(record["archive"]["season"])) / (
        "week-%02d" % int(record["archive"]["week"])) / "path_archive.json"
    if str(rel).replace("\\", "/") != str(expected_rel).replace("\\", "/"):
        raise PathArchiveError("Path archive path does not match season/week")
    anchors = anchors or bundle.get("anchors")
    verified = verify_path_record(
        record, store_root=store_root, now_utc=now_utc,
        require_reservation=True,
        timestamps=dict(bundle, anchors=anchors))
    # Reject orphan timestamp bundles or extra Path archives.
    all_ts = {str(p.relative_to(root)).replace("\\", "/")
              for p in root.glob("*/week-*/timestamps.json")}
    expected_ts = {str(Path(str(record["archive"]["season"])) /
                       ("week-%02d" % int(record["archive"]["week"])) /
                       "timestamps.json").replace("\\", "/")}
    if all_ts != expected_ts:
        raise PathArchiveError("Path archive contains unlisted or missing timestamp bundles")
    return verified


def _read_json(path):
    return json.loads(Path(path).read_text())


def main():
    p = argparse.ArgumentParser(description="ATS 3.7 separate Path research archive (NO BET)")
    sub = p.add_subparsers(dest="cmd", required=True)
    pub = sub.add_parser("publish")
    pub.add_argument("--archive", required=True)
    pub.add_argument("--payload", required=True)
    pub.add_argument("--path-shadow", required=True)
    pub.add_argument("--manifest", required=True)
    pub.add_argument("--store", required=True)
    pub.add_argument("--local-registry")
    pub.add_argument("--git-remote")
    pub.add_argument("--holder", default="ats37-path-week16")
    pub.add_argument("--preferred", default="freetsa,digicert,sectigo,globalsign")
    pub.add_argument("--now")
    pub.add_argument("--timeout", type=int, default=30)
    pub.add_argument("--retries", type=int, default=2)
    pub.add_argument("--retry-delay", type=float, default=0.5)
    pub.add_argument("--out")
    v = sub.add_parser("verify")
    v.add_argument("--archive", required=True)
    v.add_argument("--store")
    v.add_argument("--anchors")
    v.add_argument("--now")
    v.add_argument("--out")
    a = p.parse_args()
    if a.cmd == "publish":
        from ats36 import reservation
        if a.git_remote:
            registry = reservation.GitRefReservationRegistry(
                a.git_remote, ref_prefix="refs/ats37-path-archive-reservations")
        elif a.local_registry:
            registry = reservation.LocalFileRegistry(a.local_registry)
        else:
            raise SystemExit("provide --local-registry or --git-remote")
        anchors = custody.load_anchors()
        now = a.now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        out = publish_path_archive(
            a.archive, _read_json(a.path_shadow), _read_json(a.payload),
            _read_json(a.manifest), evidence_store=a.store, now_utc=now,
            registry=registry, holder=a.holder, anchors=anchors,
            preferred=a.preferred.split(","), retries=a.retries,
            retry_delay=a.retry_delay, timeout=a.timeout)
    else:
        anchors = custody.load_anchors(a.anchors) if a.anchors else None
        out = verify_path_archive_on_disk(
            a.archive, store_root=a.store, now_utc=a.now, anchors=anchors)
    if a.out:
        Path(a.out).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    print(json.dumps(out, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
