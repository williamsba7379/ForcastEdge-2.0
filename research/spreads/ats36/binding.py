"""ATS 3.6 complete-archive binding for independent timestamp receipts.

The RFC 3161 query digest binds the SHA-256 of a canonical binding that includes
the complete prediction lock archive digest, the mandatory evidence manifest
digest and summary, model versions/specs and source hashes, all game IDs,
the complete market snapshot, feature snapshot digest, schedule digest and the
Path research-shadow predictions digest. Changing any bound component changes
the binding digest and invalidates existing receipts.
"""
import hashlib
import json
from pathlib import Path

from ats36 import protocol as p36

ROOT = Path(__file__).resolve().parent
SPREADS = ROOT.parent


class BindingError(ValueError):
    pass


def canonical_json_bytes(obj):
    try:
        return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                          allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise BindingError("canonical JSON error: " + str(exc))


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    return sha256_bytes(Path(path).read_bytes())


def lock_bytes(payload):
    return canonical_json_bytes(payload) + b"\n"


def path_shadow_bytes(path_shadow):
    return canonical_json_bytes(path_shadow) + b"\n"


def _hex64(value):
    return isinstance(value, str) and len(value) == 64 and all(
        c in "0123456789abcdef" for c in value)


def model_versions():
    """Return fixed model versions with SHA-256 of locked source files."""
    rows = []
    for model in p36.RESEARCH_MODELS:
        info = p36.MODEL_SPECS[model]
        sources = {}
        for rel in info["source_files"]:
            p = SPREADS / rel
            if not p.exists():
                raise BindingError("locked model source missing: " + rel)
            sources[rel] = sha256_file(p)
        protocol_file = info.get("protocol_file")
        protocol_sha = None
        if protocol_file:
            pp = SPREADS / protocol_file
            if not pp.exists():
                raise BindingError("locked protocol missing: " + protocol_file)
            protocol_sha = sha256_file(pp)
        rows.append(dict(
            model=model,
            spec=list(info["spec"]),
            required_feature_blocks=list(info["required_feature_blocks"]),
            role=info["role"],
            version=info["version"],
            source_files=sources,
            protocol_file=protocol_file,
            protocol_sha256=protocol_sha,
        ))
    return rows


def market_snapshot(payload):
    games = payload.get("games")
    if not isinstance(games, list) or not games:
        raise BindingError("lock games missing for market snapshot")
    rows = []
    for g in games:
        rows.append(dict(
            game_id=g["game_id"], home=g["home"], away=g["away"],
            kickoff_utc=g["kickoff_utc"],
            market_line=g["market_line"],
            home_price=g["home_price"], away_price=g["away_price"],
        ))
    rows.sort(key=lambda r: r["game_id"])
    return rows


def game_ids(payload):
    ids = sorted(g["game_id"] for g in payload.get("games", []))
    if not ids or len(ids) != len(set(ids)):
        raise BindingError("lock game IDs missing or duplicated")
    return ids


def manifest_components(manifest):
    if not isinstance(manifest, dict):
        raise BindingError("evidence manifest missing")
    return dict(
        manifest_sha256=manifest.get("manifest_sha256"),
        cutoff_utc=manifest.get("cutoff_utc"),
        as_of_utc=manifest.get("as_of_utc"),
        store_head_sha256=manifest.get("store_head_sha256"),
        captured_classes=sorted(manifest.get("captured_classes", [])),
        expected_classes=sorted(manifest.get("expected_classes", [])),
        missing_classes=sorted(manifest.get("missing_classes", [])),
        records_considered=manifest.get("records_considered"),
        entries=[dict(source_id=e["source_id"], record_sha256=e["record_sha256"],
                      sha256=e["sha256"], bytes=e["bytes"],
                      retrieved_at_utc=e["retrieved_at_utc"],
                      evidence_classes=sorted(e["evidence_classes"]))
                 for e in sorted(manifest.get("entries", []),
                                 key=lambda x: x["source_id"])],
    )


def binding_components(payload, manifest, path_shadow_sha256, purpose=None):
    """Compute every bound component deterministically from the archive."""
    if not isinstance(payload, dict) or not isinstance(manifest, dict):
        raise BindingError("payload and manifest must be dicts")
    lock_sha = sha256_bytes(lock_bytes(payload))
    manifest_sha = manifest.get("manifest_sha256")
    if manifest_sha != payload.get("evidence_manifest_sha256"):
        raise BindingError("lock evidence manifest digest does not match manifest")
    if not _hex64(manifest_sha):
        raise BindingError("invalid evidence manifest digest")
    if not _hex64(payload.get("feature_snapshot_sha256")):
        raise BindingError("invalid feature snapshot digest")
    if not _hex64(payload.get("schedule_sha256")):
        raise BindingError("invalid schedule digest")
    if not _hex64(path_shadow_sha256):
        raise BindingError("invalid path shadow digest")
    models = model_versions()
    models_sha = sha256_bytes(canonical_json_bytes(models))
    ids = game_ids(payload)
    ids_sha = sha256_bytes(canonical_json_bytes(ids))
    markets = market_snapshot(payload)
    markets_sha = sha256_bytes(canonical_json_bytes(markets))
    mc = manifest_components(manifest)
    return dict(
        version=p36.BINDING_VERSION,
        purpose=purpose or "PROSPECTIVE_PREDICTION_LOCK",
        status=p36.NO_BET,
        season=int(payload["season"]),
        week=int(payload["week"]),
        locked_at_utc=payload["locked_at_utc"],
        cutoff_utc=payload["cutoff_utc"],
        lock_sha256=lock_sha,
        path_shadow_sha256=path_shadow_sha256,
        payload_models=list(payload.get("models", [])),
        model_versions=models,
        model_versions_sha256=models_sha,
        game_ids=ids,
        game_count=len(ids),
        game_ids_sha256=ids_sha,
        market_snapshot=markets,
        market_snapshot_sha256=markets_sha,
        feature_snapshot_sha256=payload["feature_snapshot_sha256"],
        schedule_sha256=payload["schedule_sha256"],
        evidence_manifest_sha256=manifest_sha,
        evidence_manifest_components=mc,
        primary_2027_protocol_preserved=True,
        no_2027=True,
        research_only=True,
        no_bet=p36.NO_BET,
    )


def make_binding(payload, manifest, path_shadow_sha256,
                 purpose="PROSPECTIVE_PREDICTION_LOCK"):
    binding = binding_components(payload, manifest, path_shadow_sha256, purpose=purpose)
    return binding, sha256_bytes(canonical_json_bytes(binding))


def verify_binding(binding, binding_sha256, payload, manifest, path_shadow_sha256,
                   purpose="PROSPECTIVE_PREDICTION_LOCK"):
    """Recompute the complete binding and require exact equality."""
    expected, expected_sha = make_binding(
        payload, manifest, path_shadow_sha256, purpose=purpose)
    if not isinstance(binding, dict):
        raise BindingError("binding must be a dict")
    if binding != expected:
        raise BindingError("binding does not match complete archive components")
    if binding_sha256 != expected_sha:
        raise BindingError("binding digest mismatch")
    if binding.get("version") != p36.BINDING_VERSION:
        raise BindingError("binding version mismatch")
    if binding.get("purpose") != purpose:
        raise BindingError("binding purpose mismatch")
    if binding.get("lock_sha256") != sha256_bytes(lock_bytes(payload)):
        raise BindingError("binding lock digest mismatch")
    if binding.get("path_shadow_sha256") != path_shadow_sha256:
        raise BindingError("binding path shadow digest mismatch")
    if (binding.get("evidence_manifest_sha256") != manifest.get("manifest_sha256") or
            manifest.get("manifest_sha256") != payload.get("evidence_manifest_sha256")):
        raise BindingError("binding evidence manifest digest mismatch")
    if set(binding.get("payload_models", [])) != set(p36.SECONDARY_MODELS) or \
            len(binding.get("payload_models", [])) != len(p36.SECONDARY_MODELS):
        raise BindingError("binding payload model set mismatch")
    if [m["model"] for m in binding.get("model_versions", [])] != list(p36.RESEARCH_MODELS):
        raise BindingError("binding missing research model version")
    if binding.get("game_count") != len(payload.get("games", [])):
        raise BindingError("binding game count mismatch")
    if binding.get("primary_2027_protocol_preserved") is not True or \
            binding.get("no_2027") is not True:
        raise BindingError("binding must preserve 2027 protocol and exclude 2027")
    return binding, expected_sha


def probe_binding(probe_id, created_at_utc, purpose="TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK"):
    return dict(
        version=p36.BINDING_VERSION,
        purpose=purpose,
        probe_id=probe_id,
        created_at_utc=created_at_utc,
        no_lock_created=True,
    )


def probe_binding_sha(binding):
    return sha256_bytes(canonical_json_bytes(binding))
