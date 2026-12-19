#!/usr/bin/env python3
"""Immutable pre-freeze inputs, coverage and card binding for Research 4.8.

Research only. NO BET. Before freeze_at, intake persists actual evidence
content (raw text or binary bytes), the signed source attestation, the full
evidence manifest and hashes of the complete prediction inputs. After freeze,
publication reads only those persisted inputs. Forged flags, tampered digests,
swapped or missing evidence, and wrong card bindings fail closed.
"""
from __future__ import annotations

import base64
import copy
import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

PKG = Path(__file__).resolve().parent
BASE45 = PKG.parent / "unified-nfl-4.5"
BASE47 = PKG.parent / "unified-nfl-4.7"
for _p in (str(BASE45), str(BASE47), str(PKG)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from archive_base import ArchiveError, canonical_json, iso_us, parse_utc, sha256_text  # noqa: E402
import prefreeze as prefreeze47  # noqa: E402
from source_auth import SourceAuthenticator  # noqa: E402
from attestation import (  # noqa: E402
    SourceAttestor,
    evidence_set_sha256,
    input_keys_sha256,
    input_manifest_rows,
    prediction_input_sha256,
    verify_attestation,
    verify_content_digest,
)


def is_staging_job(job: Mapping[str, Any]) -> bool:
    return prefreeze47.is_staging_job(dict(job))


def evidence_cutoff(job: Mapping[str, Any]):
    return prefreeze47.evidence_cutoff(dict(job))


def _entry_item(entry: Mapping[str, Any], built: Mapping[str, Any], cache_dir: Optional[Path]) -> Dict[str, Any]:
    key = str(entry.get("evidence_key", ""))
    item: Dict[str, Any] = {
        "evidence_key": key,
        "source": entry.get("source", ""),
        "url": entry.get("url"),
        "kind": entry.get("kind", "MANIFEST"),
        "retrieved_at": entry.get("retrieved_at"),
        "published_at": entry.get("published_at"),
        "sha256": entry.get("sha256"),
        "bytes": int(entry.get("bytes", 0)),
        "publisher": entry.get("publisher", ""),
        "metadata": dict(entry.get("metadata") or {}),
    }
    if entry.get("raw_text") is not None:
        item["raw_text"] = entry["raw_text"]
    if entry.get("content_bytes") is not None:
        content = entry["content_bytes"]
        item["content_bytes"] = content.encode("utf-8") if isinstance(content, str) else bytes(content)
    if entry.get("signature") is not None:
        item["signature"] = entry["signature"]
    if item.get("raw_text") is None and item.get("content_bytes") is None:
        if key.startswith("nflverse:") and cache_dir is not None:
            filename = key.split(":", 1)[1]
            path = Path(cache_dir) / filename
            if path.is_file():
                item["content_bytes"] = path.read_bytes()
        elif (key.startswith("weather:") or key.startswith("nflverse_weather:")):
            weather_path = (built.get("meta") or {}).get("weather_path")
            if weather_path and Path(weather_path).is_file():
                item["content_bytes"] = Path(weather_path).read_bytes()
    if not item["publisher"]:
        key_l = key.lower()
        url = str(item.get("url") or "")
        if key_l.startswith("nflverse:") or "github.com/nflverse/nflverse-data" in url:
            item["publisher"] = "nflverse-data"
        elif key_l.startswith("weather:") or "open-meteo.com" in url:
            item["publisher"] = "Open-Meteo"
        elif item.get("kind") == "OFFICIAL_TEAM_PAGE" or "nfl.com" in url or ".com/news/" in url:
            item["publisher"] = "official NFL team site"
    return item


def items_from_built(built: Mapping[str, Any], cache_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Build the complete authenticatable item set from acquired inputs."""
    items: List[Dict[str, Any]] = []
    for entry in built.get("evidence_entries", []) or []:
        items.append(_entry_item(entry, built, cache_dir))
    official = built.get("official") or {}
    for record in official.get("records", []) or []:
        key = "official:" + str(
            record.get("key") or sha256_text(str(record.get("source", "")))[:16]
        )
        item: Dict[str, Any] = {
            "evidence_key": key,
            "source": "official NFL team page",
            "url": record.get("source"),
            "kind": "OFFICIAL_TEAM_PAGE",
            "publisher": record.get("publisher", "official NFL team site"),
            "retrieved_at": record.get("retrieved_at"),
            "published_at": record.get("published"),
            "sha256": record.get("sha256"),
            "bytes": int(record.get("bytes", 0)),
            "raw_text": record.get("raw_text"),
            "metadata": {
                "game": record.get("game"), "team": record.get("team"),
                "player": record.get("player"), "player_status": record.get("status"),
                "reason": record.get("reason"), "final_url": record.get("final_url"),
                "http_status": record.get("http_status"),
            },
        }
        if record.get("content_bytes") is not None:
            item["content_bytes"] = bytes(record["content_bytes"])
        if record.get("signature") is not None:
            item["signature"] = record["signature"]
        items.append(item)
    return items


def commit_prospective_bundle(archive: Any, job: Mapping[str, Any], built: Mapping[str, Any],
                              authenticator: SourceAuthenticator, attestor: SourceAttestor,
                              now_fn: Callable[[], Any], *,
                              cache_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Persist immutable inputs, signed attestations, evidence rows and bundle before freeze."""
    job_id = str(job.get("id") or "")
    if not job_id:
        raise ArchiveError("EVIDENCE_INTAKE_INVALID", "job id required")
    if is_staging_job(job):
        raise ArchiveError("EVIDENCE_INTAKE_INVALID", "prospective bundle is for non-staging jobs")
    now = parse_utc(now_fn())
    cutoff = evidence_cutoff(job)
    if now >= cutoff:
        raise ArchiveError("EVIDENCE_POST_FREEZE", f"intake at/after cutoff {iso_us(cutoff)}")
    items = items_from_built(built, cache_dir)
    if not items:
        raise ArchiveError("EVIDENCE_MISSING", "no prospective evidence supplied")
    prepared: List[Dict[str, Any]] = []
    seen = set()
    for item in items:
        key = item.get("evidence_key")
        if not isinstance(key, str) or not key.strip() or key in seen:
            raise ArchiveError("EVIDENCE_INTAKE_INVALID", "unique evidence_key required")
        seen.add(key)
        retrieved = parse_utc(item.get("retrieved_at") or now)
        published_raw = item.get("published_at")
        published = parse_utc(published_raw) if published_raw else None
        if retrieved >= cutoff:
            raise ArchiveError("EVIDENCE_LATE", f"{key}: retrieved_at at/after cutoff")
        if published is not None and published >= cutoff:
            raise ArchiveError("EVIDENCE_LATE", f"{key}: published_at at/after cutoff")
        if retrieved > now:
            raise ArchiveError("EVIDENCE_TIME_INVALID", f"{key}: retrieved_at is in the future")
        if published is not None and published > retrieved:
            raise ArchiveError("EVIDENCE_TIME_INVALID", f"{key}: published_at after retrieved_at")
        auth = authenticator.verify_item(item)
        raw_text = item.get("raw_text")
        content_bytes = item.get("content_bytes")
        data = verify_content_digest(
            raw_text=raw_text, content_bytes=content_bytes,
            sha256=item.get("sha256"), size_bytes=int(item.get("bytes", 0)),
        )
        prepared.append({
            **item,
            "retrieved_at": retrieved,
            "published_at": published,
            "auth": auth,
            "data": data,
            "raw_text": raw_text,
            "content_bytes": None if raw_text is not None else data,
        })
    prepared.sort(key=lambda row: row["evidence_key"])
    snapshots_sha = str(built.get("snapshots_sha256") or "")
    if len(snapshots_sha) != 64:
        snapshots_sha = sha256_text(canonical_json(built.get("document") or {}))
    manifest_rows = [
        {
            "evidence_key": row["evidence_key"],
            "sha256": row["sha256"],
            "bytes": int(row["bytes"]),
            "source_id": row["auth"]["source_id"],
        }
        for row in prepared
    ]
    keys_sha = input_keys_sha256(row["evidence_key"] for row in manifest_rows)
    set_sha = evidence_set_sha256(manifest_rows)
    pred_sha = prediction_input_sha256(snapshots_sha, keys_sha, set_sha)

    committed: List[Dict[str, Any]] = []
    for row in prepared:
        auth = row["auth"]
        attestation = attestor.sign(
            job_id=job_id, evidence_key=row["evidence_key"], kind=row["kind"],
            url=row["url"], sha256=row["sha256"], size_bytes=int(row["bytes"]),
            source_id=auth["source_id"], publisher=auth["publisher"],
            prediction_input_sha256_value=pred_sha,
        )
        metadata = dict(row.get("metadata") or {})
        metadata.update({
            "source_auth": auth,
            "pre_freeze": True,
            "prospective_intake": True,
            "prefreeze_input_key": row["evidence_key"],
            "evidence_set_sha256": set_sha,
            "input_keys_sha256": keys_sha,
            "prediction_input_sha256": pred_sha,
            "attestation": attestation,
            "content_sha256": row["sha256"],
            "content_bytes_length": int(row["bytes"]),
        })
        if auth.get("binary_verified"):
            metadata["binary_verified"] = True
        content_b64 = base64.b64encode(row["data"]).decode("ascii") if row["raw_text"] is None else None
        input_result = archive.record_prefreeze_input(
            job_id=job_id, input_key=row["evidence_key"], source=row["source"],
            url=row["url"], kind=row["kind"], sha256=row["sha256"],
            size_bytes=int(row["bytes"]), raw_text=row["raw_text"],
            content_bytes=row["content_bytes"], source_id=auth["source_id"],
            publisher=auth["publisher"], prediction_input_sha256=pred_sha,
            attestation=attestation, metadata=metadata,
            content_base64=content_b64,
        )
        ev_result = archive.record_evidence(
            job_id=job_id, evidence_key=row["evidence_key"], source=row["source"],
            url=row["url"], kind=row["kind"], retrieved_at=iso_us(row["retrieved_at"]),
            published_at=iso_us(row["published_at"]) if row["published_at"] else None,
            sha256=row["sha256"], size_bytes=int(row["bytes"]), status="VERIFIED",
            pre_freeze=True, raw_text=row["raw_text"], metadata=metadata,
        )
        committed.append({
            "evidence_key": row["evidence_key"],
            "duplicate": bool(ev_result.get("duplicate")),
            "input_duplicate": bool(input_result.get("duplicate")),
        })

    bundle_doc = copy.deepcopy(dict(built))
    bundle_doc["research48"] = {
        "version": "bfo_research48.bundle.v1",
        "snapshots_sha256": snapshots_sha,
        "input_keys_sha256": keys_sha,
        "evidence_set_sha256": set_sha,
        "prediction_input_sha256": pred_sha,
        "input_count": len(prepared),
        "inputs": manifest_rows,
    }
    bundle_text = canonical_json(bundle_doc)
    bundle_sha = sha256_text(bundle_text)
    sealed = archive.seal_prefreeze_bundle(
        job_id=job_id, bundle_text=bundle_text, bundle_sha256=bundle_sha,
        snapshots_sha256=snapshots_sha, input_keys_sha256=keys_sha,
        evidence_set_sha256=set_sha, prediction_input_sha256=pred_sha,
        input_count=len(prepared),
    )
    return {
        "status": "EVIDENCE_COMMITTED",
        "committed": len(committed),
        "duplicates": sum(1 for row in committed if row["duplicate"]),
        "items": committed,
        "bundle_sha256": bundle_sha,
        "input_keys_sha256": keys_sha,
        "evidence_set_sha256": set_sha,
        "prediction_input_sha256": pred_sha,
        "input_count": len(prepared),
        "cutoff_utc": iso_us(cutoff),
        "freeze_utc": iso_us(parse_utc(job["freeze_at"])),
        "staging_segregated": False,
        "research_only": True,
        "wager": "NO BET",
        "subsequent_bundle_duplicate": bool(sealed.get("duplicate")),
    }


def load_persisted_bundle(archive: Any, job_id: str, *,
                          attestor_key: Optional[str] = None) -> Dict[str, Any]:
    stored = archive.get_prefreeze_bundle(job_id)
    if not stored:
        raise ArchiveError("EVIDENCE_BUNDLE_MISSING", "no persisted pre-freeze bundle for job")
    bundle_text = stored.get("bundle_text")
    if not isinstance(bundle_text, str) or not bundle_text:
        raise ArchiveError("EVIDENCE_BUNDLE_INVALID", "stored bundle text missing")
    if sha256_text(bundle_text) != stored.get("bundle_sha256"):
        raise ArchiveError("EVIDENCE_BUNDLE_TAMPERED", "stored bundle digest differs")
    try:
        bundle = json.loads(bundle_text)
    except Exception:
        raise ArchiveError("EVIDENCE_BUNDLE_INVALID", "stored bundle is not JSON") from None
    meta = bundle.get("research48") if isinstance(bundle.get("research48"), dict) else {}
    for field in ("snapshots_sha256", "input_keys_sha256", "evidence_set_sha256", "prediction_input_sha256"):
        if str(meta.get(field)) != str(stored.get(field)):
            raise ArchiveError("EVIDENCE_BUNDLE_TAMPERED", f"bundle {field} differs from sealed record")
    inputs = archive.get_prefreeze_inputs(job_id)
    manifest = input_manifest_rows([
        {
            "evidence_key": row["input_key"], "sha256": row["sha256"],
            "bytes": int(row["bytes"]), "source_id": row["source_id"],
        }
        for row in inputs
    ])
    if sha256_text("\n".join(
        f"{r['evidence_key']}|{r['sha256']}|{r['bytes']}|{r['source_id']}" for r in manifest
    )) != stored.get("evidence_set_sha256"):
        raise ArchiveError("EVIDENCE_BUNDLE_TAMPERED", "persisted inputs differ from sealed evidence set")
    if sha256_text("\n".join(r["evidence_key"] for r in manifest)) != stored.get("input_keys_sha256"):
        raise ArchiveError("EVIDENCE_BUNDLE_TAMPERED", "persisted input keys differ")
    expected_pred = prediction_input_sha256(
        str(stored.get("snapshots_sha256")), str(stored.get("input_keys_sha256")),
        str(stored.get("evidence_set_sha256")),
    )
    if expected_pred != stored.get("prediction_input_sha256"):
        raise ArchiveError("EVIDENCE_BUNDLE_TAMPERED", "prediction input digest differs")
    declared = meta.get("inputs") if isinstance(meta.get("inputs"), list) else []
    declared_norm = sorted(
        [{"evidence_key": str(r.get("evidence_key")), "sha256": str(r.get("sha256")),
          "bytes": int(r.get("bytes", -1)), "source_id": str(r.get("source_id"))}
         for r in declared if isinstance(r, dict)],
        key=lambda r: r["evidence_key"],
    )
    if declared_norm != manifest:
        raise ArchiveError("EVIDENCE_COVERAGE_MISMATCH", "bundle input manifest differs from persisted inputs")
    if int(stored.get("input_count", -1)) != len(inputs) or not inputs:
        raise ArchiveError("EVIDENCE_COVERAGE_MISMATCH", "persisted input count differs")
    input_by_key = {row["input_key"]: row for row in inputs}
    if attestor_key:
        for row in inputs:
            data = verify_content_digest(
                raw_text=row.get("raw_text"), content_bytes=row.get("content_bytes"),
                sha256=row["sha256"], size_bytes=int(row["bytes"]),
            )
            verify_attestation(
                row.get("attestation"), attestor_key,
                job_id=job_id, evidence_key=row["input_key"], kind=row["kind"],
                url=row["url"], sha256=row["sha256"], size_bytes=int(row["bytes"]),
                source_id=row["source_id"], publisher=row["publisher"],
                prediction_input_sha256_value=str(row["prediction_input_sha256"]),
            )
            if row["prediction_input_sha256"] != expected_pred:
                raise ArchiveError("EVIDENCE_BINDING_MISMATCH", "input attestation binds a different prediction set")
            if data is not None and len(data) != int(row["bytes"]):
                raise ArchiveError("EVIDENCE_BINDING_MISMATCH", "persisted content length differs")
    return {
        "stored": stored,
        "bundle": bundle,
        "inputs": inputs,
        "input_by_key": input_by_key,
        "bundle_sha256": stored.get("bundle_sha256"),
        "input_keys_sha256": stored.get("input_keys_sha256"),
        "evidence_set_sha256": stored.get("evidence_set_sha256"),
        "prediction_input_sha256": stored.get("prediction_input_sha256"),
        "snapshots_sha256": stored.get("snapshots_sha256"),
        "input_count": len(inputs),
        "attestation_count": sum(1 for row in inputs if isinstance(row.get("attestation"), dict)),
    }


def binding_fields(info: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "binding_version": "bfo_research48.binding.v1",
        "bundle_sha256": info["bundle_sha256"],
        "input_keys_sha256": info["input_keys_sha256"],
        "evidence_set_sha256": info["evidence_set_sha256"],
        "prediction_input_sha256": info["prediction_input_sha256"],
        "attestation_count": int(info["attestation_count"]),
        "prefreeze_input_count": int(info["input_count"]),
    }


def verify_evidence_rows(rows: Sequence[Mapping[str, Any]], info: Mapping[str, Any]) -> Dict[str, Any]:
    inputs = info["input_by_key"]
    verified = [
        dict(row) for row in rows
        if row.get("status") == "VERIFIED" and row.get("pre_freeze") in (True, 1, "true")
    ]
    if not verified:
        raise ArchiveError("EVIDENCE_MISSING_PRE_FREEZE", "no verified pre-freeze evidence")
    seen = set()
    for row in verified:
        meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        key = str(meta.get("prefreeze_input_key") or row.get("evidence_key"))
        if key in seen:
            raise ArchiveError("EVIDENCE_COVERAGE_MISMATCH", f"duplicate evidence item {key}")
        seen.add(key)
        inp = inputs.get(key)
        if inp is None:
            raise ArchiveError("EVIDENCE_COVERAGE_MISMATCH", f"{key}: no persisted pre-freeze input")
        if (row.get("evidence_key") != key or row.get("sha256") != inp["sha256"]
                or int(row.get("bytes", -1)) != int(inp["bytes"])
                or row.get("url") != inp["url"] or row.get("kind") != inp["kind"]
                or row.get("source") != inp["source"]):
            raise ArchiveError("EVIDENCE_BINDING_MISMATCH", f"{key}: evidence differs from persisted input")
        if str(meta.get("prediction_input_sha256")) != str(info["prediction_input_sha256"]):
            raise ArchiveError("EVIDENCE_BINDING_MISMATCH", f"{key}: prediction binding differs")
        if str(meta.get("evidence_set_sha256")) != str(info["evidence_set_sha256"]):
            raise ArchiveError("EVIDENCE_BINDING_MISMATCH", f"{key}: evidence-set binding differs")
        auth = meta.get("source_auth") if isinstance(meta.get("source_auth"), dict) else {}
        if auth.get("verified") is not True:
            raise ArchiveError("EVIDENCE_GATE_FAILED", f"{key}: source not authenticated")
        if (auth.get("digest") != inp["sha256"] or int(auth.get("bytes", -1)) != int(inp["bytes"])
                or str(auth.get("source_id", "")) != str(inp["source_id"])
                or str(auth.get("publisher", "")) != str(inp["publisher"])):
            raise ArchiveError("EVIDENCE_GATE_FAILED", f"{key}: source_auth differs from attested input")
        if row.get("raw_text") is not None:
            if auth.get("binary_verified") is True or auth.get("raw_present") is not True:
                raise ArchiveError("EVIDENCE_GATE_FAILED", f"{key}: forged binary/raw flag on raw evidence")
        else:
            if inp.get("raw_text") is not None:
                raise ArchiveError("EVIDENCE_BINDING_MISMATCH", f"{key}: raw_text was dropped")
            if not inp.get("content_bytes"):
                raise ArchiveError("EVIDENCE_BINDING_MISMATCH", f"{key}: binary content missing")
            if auth.get("raw_present") is True:
                raise ArchiveError("EVIDENCE_GATE_FAILED", f"{key}: forged raw flag on binary evidence")
            if meta.get("binary_verified") is True and auth.get("binary_verified") is not True:
                raise ArchiveError("EVIDENCE_GATE_FAILED", f"{key}: forged binary_verified flag")
        if row.get("raw_text") is not None and row.get("raw_text") != inp.get("raw_text"):
            raise ArchiveError("EVIDENCE_BINDING_MISMATCH", f"{key}: raw_text differs from persisted input")
    missing = sorted(set(inputs) - seen)
    if missing:
        raise ArchiveError("EVIDENCE_COVERAGE_MISMATCH", "missing evidence item(s): " + ", ".join(missing))
    if len(verified) != int(info["input_count"]):
        raise ArchiveError("EVIDENCE_COVERAGE_MISMATCH", "verified evidence count differs from persisted inputs")
    return {
        "count": len(verified),
        "evidence_keys": sorted(seen),
        "binding": binding_fields(info),
    }


def binding_card_gate(rows: Sequence[Mapping[str, Any]], info: Mapping[str, Any],
                      job: Mapping[str, Any], card: Mapping[str, Any],
                      now_fn: Callable[[], Any]) -> Dict[str, Any]:
    """Require complete attested evidence and matching binding fields in the card."""
    if is_staging_job(job):
        return {"ok": True, "staging_segregated": True}
    now = parse_utc(now_fn())
    if now < parse_utc(job["freeze_at"]):
        raise ArchiveError("EVIDENCE_TOO_EARLY", "research card cannot seal before freeze")
    checked = verify_evidence_rows(rows, info)
    evidence = card.get("evidence") if isinstance(card, dict) else None
    if not isinstance(evidence, dict):
        raise ArchiveError("CARD_BINDING_MISSING", "card evidence object required")
    expected = binding_fields(info)
    for field in ("bundle_sha256", "input_keys_sha256", "evidence_set_sha256",
                  "prediction_input_sha256"):
        if evidence.get(field) != expected[field]:
            raise ArchiveError("CARD_BINDING_MISMATCH", f"card {field} differs from persisted inputs")
    try:
        count = int(evidence.get("pre_freeze_verified_count", -1))
        att_count = int(evidence.get("attestation_count", -1))
        inp_count = int(evidence.get("prefreeze_input_count", -1))
    except Exception:
        raise ArchiveError("CARD_BINDING_MISMATCH", "card binding counts invalid") from None
    if (count != checked["count"] or att_count != info["attestation_count"]
            or inp_count != info["input_count"]):
        raise ArchiveError("CARD_BINDING_MISMATCH", "card binding counts differ from persisted inputs")
    if evidence.get("source_authenticated") is not True or evidence.get("pre_freeze_verified") is not True:
        raise ArchiveError("EVIDENCE_GATE_FAILED", "card must declare authenticated pre-freeze evidence")
    return {
        "ok": True,
        **checked,
        "source_authenticated": True,
        "pre_freeze_verified": True,
        "staging_segregated": False,
    }


def assert_published_binding(binding: Optional[Mapping[str, Any]], info: Mapping[str, Any]) -> None:
    if not binding:
        raise ArchiveError("PUBLICATION_BINDING_MISSING", "publication binding record missing")
    expected = binding_fields(info)
    for field in ("bundle_sha256", "input_keys_sha256", "evidence_set_sha256",
                  "prediction_input_sha256"):
        if str(binding.get(field)) != str(expected[field]):
            raise ArchiveError("PUBLICATION_BINDING_MISMATCH", f"publication {field} differs")
    if int(binding.get("input_count", -1)) != int(info["input_count"]):
        raise ArchiveError("PUBLICATION_BINDING_MISMATCH", "publication input count differs")
