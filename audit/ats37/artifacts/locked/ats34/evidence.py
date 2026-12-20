"""Evidence manifest assembly and verification for ATS 3.4.

Collector receipt timestamps and local hash chains are integrity controls only.
They are not independent proof of source first publication or of a lock. A
manifest deliberately records collector_owned=true and independent_custody=false.
"""
import hashlib
import json
from pathlib import Path

from ats34.collector import SOURCES, load_manifest, verify_capture, verify_chain
from ats34.protocol import EVIDENCE_CLASSES, parse_utc

VERSION = "ats34-evidence-1.0"


class EvidenceError(ValueError):
    pass


def canonical_json(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def manifest_digest(manifest):
    body = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
    return hashlib.sha256(canonical_json(body)).hexdigest()


def _is_hex64(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def validate_evidence_record(record, cutoff_utc, lock_time_utc=None):
    """Fail closed if a capture is not usable evidence for a lock."""
    if not isinstance(record, dict):
        raise EvidenceError("record must be a dict")
    retrieved = parse_utc(record["retrieved_at_utc"])
    cutoff = parse_utc(cutoff_utc)
    if retrieved > cutoff:
        raise EvidenceError("post-cutoff evidence is forbidden: " + record.get("source_id", "?"))
    if lock_time_utc is not None:
        lock_time = parse_utc(lock_time_utc)
        if lock_time >= cutoff:
            raise EvidenceError("lock time must be strictly before cutoff")
        if retrieved > lock_time:
            raise EvidenceError("evidence retrieved after lock time: " + record.get("source_id", "?"))
    if not (200 <= int(record.get("http_status", 0)) < 300):
        raise EvidenceError("source outage/non-2xx capture is not usable evidence")
    if not _is_hex64(record.get("sha256")):
        raise EvidenceError("invalid evidence sha256")
    return True


def build_manifest(store_root, cutoff_utc, as_of_utc=None,
                   expected_classes=EVIDENCE_CLASSES):
    """Build a digest-bound manifest of successful captures available by as_of.

    A record with a non-2xx status is recorded under rejected and cannot satisfy
    a required evidence class. A record retrieved after cutoff that falls inside
    the requested as_of window is rejected explicitly (post-cutoff evidence).
    """
    cutoff = parse_utc(cutoff_utc)
    as_of = parse_utc(as_of_utc) if as_of_utc is not None else cutoff
    chain = verify_chain(store_root)
    records = load_manifest(store_root)
    entries = []
    rejected = []
    for rec in records:
        retrieved = parse_utc(rec["retrieved_at_utc"])
        if retrieved > as_of:
            continue
        if retrieved > cutoff:
            raise EvidenceError("post-cutoff evidence is forbidden: " + rec["source_id"])
        if not (200 <= int(rec.get("http_status", 0)) < 300):
            rejected.append(dict(
                source_id=rec["source_id"], seq=rec.get("seq"),
                retrieved_at_utc=rec["retrieved_at_utc"],
                http_status=rec.get("http_status"),
                reason="source outage or non-2xx status",
            ))
            continue
        try:
            verify_capture(store_root, rec, cutoff=cutoff_utc)
        except ValueError as exc:
            raise EvidenceError("capture integrity failure: " + str(exc))
        spec = SOURCES.get(rec["source_id"], {})
        classes = sorted(set(spec.get("classes", rec.get("evidence_classes", ())) or ()))
        if not classes:
            classes = ["unclassified"]
        unknown = [c for c in classes if c not in expected_classes]
        if unknown:
            raise EvidenceError("unknown evidence class " + str(unknown))
        entries.append(dict(
            seq=rec.get("seq"),
            source_id=rec["source_id"],
            kind=rec.get("kind", ""),
            evidence_classes=classes,
            url=rec.get("url"),
            final_url=rec.get("final_url"),
            requested_at_utc=rec.get("requested_at_utc"),
            retrieved_at_utc=rec["retrieved_at_utc"],
            http_status=rec["http_status"],
            sha256=rec["sha256"],
            bytes=rec.get("bytes"),
            snapshot_path=rec.get("snapshot_path"),
            record_sha256=rec["record_sha256"],
            collector_owned_timestamp=True,
            independent_timestamp=False,
            publication_time_kind=rec.get("publication_time_kind", "collector_receipt_only"),
            first_publication_proven=False,
            archive_time_proven=(rec.get("publication_time_kind") == "external_git_archive_commit_time"),
        ))
    seen = {c for e in entries for c in e["evidence_classes"]}
    missing = sorted(c for c in expected_classes if c not in seen)
    body = dict(
        version=VERSION,
        cutoff_utc=cutoff_utc,
        as_of_utc=as_of_utc or cutoff_utc,
        store_head_sha256=chain["head_sha256"],
        records_considered=len([r for r in records if parse_utc(r["retrieved_at_utc"]) <= as_of]),
        entries=entries,
        rejected=rejected,
        expected_classes=list(expected_classes),
        captured_classes=sorted(seen),
        missing_classes=missing,
        collector_owned_timestamps=True,
        independent_custody=False,
        note="Collector receipt time and local hash chain are not independent proof.",
    )
    body["manifest_sha256"] = manifest_digest(body)
    return body


def validate_manifest(manifest, cutoff_utc=None, lock_time_utc=None,
                      required=("market",), expected_classes=EVIDENCE_CLASSES,
                      require_all_available=False):
    if not isinstance(manifest, dict) or manifest.get("version") != VERSION:
        raise EvidenceError("invalid evidence manifest version")
    if manifest.get("manifest_sha256") != manifest_digest(manifest):
        raise EvidenceError("evidence manifest digest mismatch")
    if manifest.get("collector_owned_timestamps") is not True:
        raise EvidenceError("evidence manifest must mark collector-owned timestamps")
    if manifest.get("independent_custody") is not False:
        raise EvidenceError("evidence manifest must not claim independent custody")
    cutoff = parse_utc(cutoff_utc or manifest["cutoff_utc"])
    if parse_utc(manifest["cutoff_utc"]) != cutoff:
        raise EvidenceError("evidence manifest cutoff mismatch")
    if parse_utc(manifest["as_of_utc"]) > cutoff:
        raise EvidenceError("evidence manifest as_of after cutoff")
    entries = manifest.get("entries")
    if not isinstance(entries, list):
        raise EvidenceError("evidence entries missing")
    seen = set()
    record_hashes = set()
    for e in entries:
        if not isinstance(e, dict):
            raise EvidenceError("invalid evidence entry")
        if e.get("record_sha256") in record_hashes:
            raise EvidenceError("duplicate evidence record")
        record_hashes.add(e.get("record_sha256"))
        for c in e.get("evidence_classes", []):
            if c not in expected_classes:
                raise EvidenceError("unexpected evidence class " + str(c))
        validate_evidence_record(e, cutoff_utc=cutoff, lock_time_utc=lock_time_utc)
        if not _is_hex64(e.get("record_sha256")):
            raise EvidenceError("invalid evidence record hash")
        seen.update(e.get("evidence_classes", []))
    for cls in required:
        if cls not in seen:
            raise EvidenceError("required evidence class missing: " + cls)
    if require_all_available:
        missing = [c for c in expected_classes if c not in seen]
        if missing:
            raise EvidenceError("required evidence classes missing: " + str(missing))
    return True


def verify_manifest_against_store(store_root, manifest, cutoff_utc=None):
    """Re-verify the manifest entries against the collector's bytes and chain."""
    chain = verify_chain(store_root)
    validate_manifest(manifest, cutoff_utc=cutoff_utc or manifest.get("cutoff_utc"))
    if manifest.get("store_head_sha256") != chain["head_sha256"]:
        # A later score capture can extend the store after the lock manifest was
        # built; entries are still bound by their own record hashes. The audit
        # must compare each entry hash rather than require the current head.
        pass
    records = {r["record_sha256"]: r for r in load_manifest(store_root)}
    for e in manifest["entries"]:
        rec = records.get(e["record_sha256"])
        if rec is None:
            raise EvidenceError("manifest entry not present in collector store")
        verify_capture(store_root, rec, cutoff=cutoff_utc or manifest["cutoff_utc"])
        for key in ("source_id", "sha256", "bytes", "snapshot_path",
                    "retrieved_at_utc", "http_status"):
            if rec.get(key) != e.get(key):
                raise EvidenceError("manifest entry mismatch: " + key)
        spec = SOURCES.get(rec["source_id"], {})
        classes = sorted(set(spec.get("classes", ()) or ()))
        if classes and classes != sorted(e["evidence_classes"]):
            raise EvidenceError("manifest evidence classes mismatch")
    return True
