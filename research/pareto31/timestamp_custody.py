#!/usr/bin/env python3
"""Research-only Pareto 3.1 timestamp custody.

Cryptographically binds one prediction lock and its exact source hashes to free
external timestamps:

* RFC 3161 timestamps from pinned, independent free timestamp authorities
  (FreeTSA, open-tsa.eu, Sigstore public TSA), verified with OpenSSL against
  certificate chains anchored in pinned roots.
* OpenTimestamps proofs submitted to the public OpenTimestamps calendars and
  confirmed by a Bitcoin block header. Pending proofs are rejected.

No paid services. No production writes. No ATS logic. NO BET.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Errors and basic helpers
# ---------------------------------------------------------------------------

class CustodyError(ValueError):
    """Fail-closed custody error with a stable code."""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = str(detail)
        super().__init__(f"{code}: {detail}" if detail else code)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def parse_utc(value: Any, field: str = "time") -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise CustodyError("INVALID_TIME", f"{field} is missing")
    text = value.strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z", text):
        raise CustodyError("INVALID_TIME", f"{field} must be an ISO UTC timestamp ending in Z")
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise CustodyError("INVALID_TIME", f"{field} is not a valid timestamp") from exc
    return parsed.astimezone(timezone.utc)


def iso_z(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def iso_z_precise(value: datetime) -> str:
    value = value.astimezone(timezone.utc)
    if value.microsecond:
        return value.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return iso_z(value)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(Path(path).read_bytes())


def is_hex(value: Any, length: int, *, lower: bool = True) -> bool:
    if not isinstance(value, str) or len(value) != length:
        return False
    pattern = r"[0-9a-f]" if lower else r"[0-9a-fA-F]"
    return re.fullmatch(pattern + f"{{{length}}}", value) is not None


def load_json_unique(path: Path, label: str, max_bytes: int = 8 * 1024 * 1024) -> Any:
    path = Path(path)
    if not path.is_file():
        raise CustodyError("FILE_MISSING", f"{label} is missing: {path}")
    data = path.read_bytes()
    if len(data) > max_bytes:
        raise CustodyError("FILE_TOO_LARGE", f"{label} exceeds {max_bytes} bytes")

    def unique(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for key, value in pairs:
            if key in out:
                raise CustodyError("DUPLICATE_JSON_KEY", f"{label} has duplicate key {key!r}")
            out[key] = value
        return out

    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=unique)
    except CustodyError:
        raise
    except Exception as exc:
        raise CustodyError("INVALID_JSON", f"{label} is not valid JSON: {exc}") from exc


def canonical_bytes(obj: Any) -> bytes:
    try:
        return json.dumps(
            obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise CustodyError("INVALID_JSON", f"object cannot be canonicalized: {exc}") from exc


def write_once(path: Path, data: bytes) -> None:
    path = Path(path)
    if path.exists():
        raise CustodyError("FILE_EXISTS", f"refusing to overwrite existing file: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "xb") as handle:
        handle.write(data)


def canonical_lock_digest(lock: Any) -> str:
    """Same canonical digest rule as research/pareto3/trial.py:digest."""
    return sha256_bytes(canonical_bytes(lock))


# ---------------------------------------------------------------------------
# Prediction and source binding
# ---------------------------------------------------------------------------

BINDING_PROTOCOL = "forecastedge-pareto3.1-timestamp-binding-v1"
BINDING_KEYS = (
    "protocol", "season", "week", "rehearsal", "locked", "cutoff",
    "canonical_digest", "lock_sha256", "execution_commit",
    "source_manifest_sha256", "snapshot_bundle_sha256",
    "model_b_commit", "model_b_sha256", "collector",
)
REAL_SEASON = 2026
REAL_BASE_CUTOFF = datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc)


def pilot_window(week: int) -> Tuple[datetime, datetime]:
    if type(week) is not int or not 16 <= week <= 18:
        raise CustodyError("INVALID_WEEK", "week must be 16, 17 or 18")
    cutoff = REAL_BASE_CUTOFF + timedelta(weeks=week - 16)
    return cutoff - timedelta(hours=24), cutoff


def validate_binding(obj: Any) -> Dict[str, Any]:
    if not isinstance(obj, dict):
        raise CustodyError("BINDING_INVALID", "binding must be a JSON object")
    if set(obj) != set(BINDING_KEYS):
        missing = sorted(set(BINDING_KEYS) - set(obj))
        extra = sorted(set(obj) - set(BINDING_KEYS))
        raise CustodyError("BINDING_INVALID", f"binding keys differ; missing={missing} extra={extra}")
    if obj["protocol"] != BINDING_PROTOCOL:
        raise CustodyError("BINDING_INVALID", "binding protocol mismatch")
    if type(obj["season"]) is not int or obj["season"] != REAL_SEASON:
        raise CustodyError("BINDING_INVALID", "season must be 2026")
    if type(obj["week"]) is not int or not 16 <= obj["week"] <= 18:
        raise CustodyError("BINDING_INVALID", "week must be 16, 17 or 18")
    if type(obj["rehearsal"]) is not bool:
        raise CustodyError("BINDING_INVALID", "rehearsal must be a boolean")
    locked = parse_utc(obj["locked"], "binding.locked")
    cutoff = parse_utc(obj["cutoff"], "binding.cutoff")
    if not (locked < cutoff):
        raise CustodyError("BINDING_INVALID", "binding.locked must be before binding.cutoff")
    if not obj["rehearsal"]:
        expected_start, expected_cutoff = pilot_window(obj["week"])
        if cutoff != expected_cutoff:
            raise CustodyError(
                "BINDING_INVALID",
                f"real binding cutoff {iso_z(cutoff)} differs from pilot cutoff {iso_z(expected_cutoff)}",
            )
        if not (expected_start <= locked < cutoff):
            raise CustodyError(
                "BINDING_INVALID",
                f"real binding locked {iso_z(locked)} is outside the capture window",
            )
    for key in ("canonical_digest", "lock_sha256", "source_manifest_sha256",
                "snapshot_bundle_sha256", "model_b_sha256"):
        if not is_hex(obj[key], 64):
            raise CustodyError("BINDING_INVALID", f"{key} must be a lowercase 64-character SHA-256")
    for key in ("execution_commit", "model_b_commit"):
        if not is_hex(obj[key], 40):
            raise CustodyError("BINDING_INVALID", f"{key} must be a lowercase 40-character commit SHA")
    if not isinstance(obj["collector"], str) or not obj["collector"].strip():
        raise CustodyError("BINDING_INVALID", "collector must be a non-empty string")
    return obj


def binding_bytes(obj: Any) -> bytes:
    validate_binding(obj)
    return canonical_bytes(obj)


def make_binding(
    handoff: Dict[str, Any],
    *,
    lock_path: Path,
    model_b_path: Path,
    model_b_commit: str,
    rehearsal: bool,
) -> Dict[str, Any]:
    """Create the exact prediction/source binding from an existing 3.0 handoff."""
    if type(rehearsal) is not bool:
        raise CustodyError("BINDING_INVALID", "rehearsal must be explicitly true or false")
    if not isinstance(handoff, dict):
        raise CustodyError("BINDING_INVALID", "handoff must be an object")
    handoff_keys = (
        "week", "locked", "cutoff", "canonical_digest", "lock_sha256",
        "execution_commit", "source_manifest_sha256", "snapshot_bundle_sha256", "collector",
    )
    for key in handoff_keys:
        if key not in handoff:
            raise CustodyError("BINDING_INVALID", f"handoff is missing {key}")
    lock_path = Path(lock_path)
    if not lock_path.is_file():
        raise CustodyError("LOCK_MISSING", f"lock file is missing: {lock_path}")
    lock = load_json_unique(lock_path, "pilot lock")
    if not isinstance(lock, dict):
        raise CustodyError("LOCK_INVALID", "lock must be an object")
    lock_sha = sha256_file(lock_path)
    if lock_sha != handoff["lock_sha256"]:
        raise CustodyError("LOCK_REPLACED_OR_TAMPERED", "lock file SHA-256 differs from handoff")
    if canonical_lock_digest(lock) != handoff["canonical_digest"]:
        raise CustodyError("LOCK_REPLACED_OR_TAMPERED", "canonical lock digest differs from handoff")
    for lock_key, hand_key in (("week", "week"), ("locked", "locked"), ("cut", "cutoff")):
        if lock.get(lock_key) != handoff.get(hand_key):
            raise CustodyError("LOCK_REPLACED_OR_TAMPERED", f"lock field {lock_key} differs from handoff")
    model_b_path = Path(model_b_path)
    if not model_b_path.is_file() or model_b_path.stat().st_size == 0:
        raise CustodyError("MODEL_B_MISSING", f"Model B archive is missing or empty: {model_b_path}")
    if not is_hex(model_b_commit, 40):
        raise CustodyError("BINDING_INVALID", "model_b_commit must be a lowercase 40-character SHA")
    binding = {
        "protocol": BINDING_PROTOCOL,
        "season": REAL_SEASON,
        "week": handoff["week"],
        "rehearsal": rehearsal,
        "locked": handoff["locked"],
        "cutoff": handoff["cutoff"],
        "canonical_digest": handoff["canonical_digest"],
        "lock_sha256": handoff["lock_sha256"],
        "execution_commit": handoff["execution_commit"],
        "source_manifest_sha256": handoff["source_manifest_sha256"],
        "snapshot_bundle_sha256": handoff["snapshot_bundle_sha256"],
        "model_b_commit": model_b_commit,
        "model_b_sha256": sha256_file(model_b_path),
        "collector": handoff["collector"],
    }
    validate_binding(binding)
    return binding


def load_binding(path: Path) -> Dict[str, Any]:
    path = Path(path)
    if not path.is_file():
        raise CustodyError("BINDING_MISSING", f"binding file is missing: {path}")
    raw = path.read_bytes()
    if len(raw) > 1024 * 1024:
        raise CustodyError("BINDING_INVALID", "binding file too large")
    try:
        obj = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise CustodyError("BINDING_INVALID", f"binding is not valid JSON: {exc}") from exc
    validate_binding(obj)
    if canonical_bytes(obj) != raw:
        raise CustodyError("BINDING_TAMPERED", "binding file is not in canonical form")
    return obj


def _load_snapshot_manifest_module():
    import importlib.util

    path = Path(__file__).resolve().parent.parent / "pareto3" / "readiness" / "snapshot_manifest.py"
    if not path.is_file():
        raise CustodyError("SOURCE_BUNDLE_MISMATCH", f"snapshot manifest verifier is missing: {path}")
    spec = importlib.util.spec_from_file_location("pareto3_snapshot_manifest", path)
    if spec is None or spec.loader is None:
        raise CustodyError("SOURCE_BUNDLE_MISMATCH", "cannot load snapshot manifest verifier")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def verify_binding_materials(
    binding: Dict[str, Any],
    *,
    handoff: Optional[Dict[str, Any]] = None,
    lock_path: Optional[Path] = None,
    model_b_path: Optional[Path] = None,
    manifest_path: Optional[Path] = None,
    snapshot_dir: Optional[Path] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Re-check the binding against the retained lock, handoff, Model B and source bundle."""
    validate_binding(binding)
    if (manifest_path is None) != (snapshot_dir is None):
        raise CustodyError("INVALID_ARGUMENT", "manifest_path and snapshot_dir must be supplied together")
    checked: Dict[str, Any] = {}
    if handoff is not None:
        if not isinstance(handoff, dict):
            raise CustodyError("BINDING_MISMATCH", "handoff must be an object")
        for bkey, hkey in (
            ("week", "week"), ("locked", "locked"), ("cutoff", "cutoff"),
            ("canonical_digest", "canonical_digest"), ("lock_sha256", "lock_sha256"),
            ("execution_commit", "execution_commit"),
            ("source_manifest_sha256", "source_manifest_sha256"),
            ("snapshot_bundle_sha256", "snapshot_bundle_sha256"),
            ("collector", "collector"),
        ):
            if binding[bkey] != handoff.get(hkey):
                raise CustodyError("BINDING_MISMATCH", f"binding {bkey} differs from handoff")
        checked["handoff_match"] = True
    if lock_path is not None:
        lock_path = Path(lock_path)
        if not lock_path.is_file():
            raise CustodyError("LOCK_MISSING", f"lock file is missing: {lock_path}")
        if sha256_file(lock_path) != binding["lock_sha256"]:
            raise CustodyError("LOCK_REPLACED_OR_TAMPERED", "lock file SHA-256 differs from binding")
        lock = load_json_unique(lock_path, "pilot lock")
        if not isinstance(lock, dict) or canonical_lock_digest(lock) != binding["canonical_digest"]:
            raise CustodyError("LOCK_REPLACED_OR_TAMPERED", "canonical lock digest differs from binding")
        if lock.get("week") != binding["week"] or lock.get("locked") != binding["locked"] or lock.get("cut") != binding["cutoff"]:
            raise CustodyError("LOCK_REPLACED_OR_TAMPERED", "lock fields differ from binding")
        checked["lock_match"] = True
    if model_b_path is not None:
        model_b_path = Path(model_b_path)
        if not model_b_path.is_file():
            raise CustodyError("MODEL_B_MISSING", f"Model B archive is missing: {model_b_path}")
        if sha256_file(model_b_path) != binding["model_b_sha256"]:
            raise CustodyError("BINDING_MISMATCH", "Model B archive SHA-256 differs from binding")
        checked["model_b_match"] = True
    if manifest_path is not None:
        module = _load_snapshot_manifest_module()
        cutoff = parse_utc(binding["cutoff"], "binding.cutoff")
        check_now = now or utc_now()
        if check_now.tzinfo is None:
            raise CustodyError("INVALID_TIME", "now must be timezone-aware")
        window_start = None if binding["rehearsal"] else pilot_window(binding["week"])[0]
        try:
            info = module.verify_manifest(
                Path(manifest_path), Path(snapshot_dir),
                window_start=window_start, cutoff=cutoff, now=check_now,
            )
        except Exception as exc:
            raise CustodyError("SOURCE_BUNDLE_MISMATCH", str(exc)) from exc
        if info["manifest_sha256"] != binding["source_manifest_sha256"]:
            raise CustodyError("SOURCE_BUNDLE_MISMATCH", "source manifest SHA-256 differs from binding")
        if info["bundle_sha256"] != binding["snapshot_bundle_sha256"]:
            raise CustodyError("SOURCE_BUNDLE_MISMATCH", "snapshot bundle SHA-256 differs from binding")
        checked["source_manifest_match"] = True
        checked["snapshot_bundle_match"] = True
        checked["source_snapshot_count"] = info["entry_count"]
    return checked


# ---------------------------------------------------------------------------
# RFC 3161 timestamp authorities and OpenSSL verification
# ---------------------------------------------------------------------------

DEFAULT_TRUST_DIR = Path(__file__).resolve().parent / "trust"
TSA_TRUST_MANIFEST = "manifest.json"

# Root and chain files are pinned by SHA-256 in code as well as in the manifest.
PINNED_TSAS: Dict[str, Dict[str, Any]] = {
    "freetsa": {
        "url": "https://freetsa.org/tsr",
        "root_file": "freetsa-root.pem",
        "root_sha256": "2151b61137ffa86bf664691ba67e7da0b19f98c758e3d228d5d8ebf27e044438",
        "chain_file": None,
        "chain_sha256": None,
    },
    "open-tsa": {
        "url": "https://tsr.open-tsa.eu",
        "root_file": "open-tsa-root.pem",
        "root_sha256": "0edd16f56d0dcbdc18742dbaecadbe48a28973cb8b522290a26be40fd99bfff8",
        "chain_file": "open-tsa-chain.pem",
        "chain_sha256": "a7a3f5b520805bc243c6955ebd7ff5e1041f11d77c0fdf6ee213a22df27268e1",
    },
    "sigstore": {
        "url": "https://timestamp.sigstore.dev/api/v1/timestamp",
        "root_file": "sigstore-root.pem",
        "root_sha256": "bf6960b216d500905b7f71129be406a60a38a3dd34eea82fad5b36cc22dbb03f",
        "chain_file": None,
        "chain_sha256": None,
    },
}


def _hash_file_checked(path: Path, expected_sha: str, label: str) -> None:
    if not path.is_file():
        raise CustodyError("TSA_TRUST_STORE_INVALID", f"{label} is missing: {path}")
    actual = sha256_file(path)
    if actual != expected_sha:
        raise CustodyError(
            "TSA_TRUST_STORE_INVALID",
            f"{label} SHA-256 {actual} differs from pinned {expected_sha}",
        )


def resolve_authority(
    name: str,
    trust_dir: Optional[Path] = None,
    trust_override: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if trust_override is not None:
        cfg = dict(trust_override)
        cfg["name"] = name
        root = Path(cfg["root"])
        root_sha = cfg.get("root_sha256")
        if not is_hex(root_sha, 64):
            raise CustodyError("TSA_TRUST_STORE_INVALID", "override root_sha256 is required")
        _hash_file_checked(root, root_sha, f"{name} root")
        chain = Path(cfg["chain"]) if cfg.get("chain") else None
        if chain is not None and cfg.get("chain_sha256") is not None:
            _hash_file_checked(chain, cfg["chain_sha256"], f"{name} chain")
        cfg["root"] = root
        cfg["chain"] = chain
        return cfg
    if name not in PINNED_TSAS:
        raise CustodyError("UNKNOWN_AUTHORITY", f"unknown timestamp authority: {name}")
    pinned = PINNED_TSAS[name]
    base = Path(trust_dir) if trust_dir is not None else DEFAULT_TRUST_DIR
    manifest_path = base / TSA_TRUST_MANIFEST
    if not manifest_path.is_file():
        raise CustodyError("TSA_TRUST_STORE_INVALID", f"trust manifest is missing: {manifest_path}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise CustodyError("TSA_TRUST_STORE_INVALID", f"trust manifest is invalid: {exc}") from exc
    entry = (manifest.get("authorities") or {}).get(name) if isinstance(manifest, dict) else None
    if not isinstance(entry, dict):
        raise CustodyError("TSA_TRUST_STORE_INVALID", f"trust manifest lacks authority {name}")
    if entry.get("root_sha256") != pinned["root_sha256"]:
        raise CustodyError("TSA_TRUST_STORE_INVALID", f"manifest root pin differs for {name}")
    if entry.get("url") != pinned["url"]:
        raise CustodyError("TSA_TRUST_STORE_INVALID", f"manifest URL differs for {name}")
    root = base / pinned["root_file"]
    _hash_file_checked(root, pinned["root_sha256"], f"{name} root")
    chain = base / pinned["chain_file"] if pinned["chain_file"] else None
    if chain is not None:
        _hash_file_checked(chain, pinned["chain_sha256"], f"{name} chain")
    return {
        "name": name,
        "url": pinned["url"],
        "root": root,
        "root_sha256": pinned["root_sha256"],
        "chain": chain,
        "chain_sha256": pinned["chain_sha256"],
    }


def _openssl(args: List[str], timeout: int = 30) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["LC_ALL"] = "C"
    env["LANG"] = "C"
    try:
        return subprocess.run(
            ["openssl", *args], capture_output=True, text=True, timeout=timeout, env=env
        )
    except FileNotFoundError as exc:
        raise CustodyError("OPENSSL_UNAVAILABLE", "openssl is not installed") from exc
    except subprocess.TimeoutExpired as exc:
        raise CustodyError("OPENSSL_TIMEOUT", "openssl command timed out") from exc


def _openssl_output(proc: subprocess.CompletedProcess) -> str:
    return (proc.stdout or "") + (proc.stderr or "")


def _verification_ok(proc: subprocess.CompletedProcess) -> bool:
    return proc.returncode == 0 and "Verification: OK" in _openssl_output(proc)


def _parse_message_data(text: str) -> Optional[str]:
    lines = text.splitlines()
    start = None
    for index, line in enumerate(lines):
        if line.strip() == "Message data:":
            start = index + 1
            break
    if start is None:
        return None
    collected: List[str] = []
    for line in lines[start:]:
        match = re.match(r"^\s*[0-9a-fA-F]{4} - (.*)$", line)
        if not match:
            break
        hex_part = re.split(r"\s{2,}", match.group(1).strip())[0]
        tokens = [token for token in re.split(r"[\s-]+", hex_part) if token]
        for token in tokens:
            if not re.fullmatch(r"[0-9a-fA-F]{2}", token):
                raise CustodyError("TSA_RESPONSE_INVALID", "malformed message imprint hex")
            collected.append(token.lower())
    if not collected:
        return None
    return "".join(collected)


def _parse_ts_month_time(value: str) -> datetime:
    match = re.fullmatch(
        r"([A-Z][a-z]{2})\s+(\d{1,2})\s+(\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?\s+(\d{4})\s+GMT",
        value.strip(),
    )
    if not match:
        raise CustodyError("TSA_RESPONSE_INVALID", f"unrecognized timestamp time: {value!r}")
    months = {m: i for i, m in enumerate(
        ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1
    )}
    mon, day, hour, minute, second, frac, year = match.groups()
    if mon not in months:
        raise CustodyError("TSA_RESPONSE_INVALID", "unrecognized timestamp month")
    micro = int((frac or "0")[:6].ljust(6, "0"))
    try:
        return datetime(
            int(year), months[mon], int(day), int(hour), int(minute), int(second),
            micro, tzinfo=timezone.utc,
        )
    except ValueError as exc:
        raise CustodyError("TSA_RESPONSE_INVALID", "invalid timestamp time value") from exc


def _parse_nonce(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    text = value.strip().lower()
    if text.startswith("0x"):
        text = text[2:]
    if not text or not re.fullmatch(r"[0-9a-f]+", text):
        raise CustodyError("TSA_RESPONSE_INVALID", "malformed nonce")
    return text.lstrip("0") or "0"


def parse_ts_reply_text(text: str) -> Dict[str, Any]:
    def one(pattern: str, flags: int = re.M) -> Optional[str]:
        match = re.search(pattern, text, flags)
        return match.group(1).strip() if match else None

    status_raw = one(r"^Status:\s*(.+?)\s*$")
    if status_raw is None:
        raise CustodyError("TSA_RESPONSE_INVALID", "TSA response has no status")
    hash_algorithm = one(r"^Hash Algorithm:\s*(\S+)\s*$")
    policy = one(r"^Policy OID:\s*(.+?)\s*$")
    serial = one(r"^Serial number:\s*(\S+)\s*$")
    time_raw = one(r"^Time stamp:\s*(.+?)\s*$")
    nonce_raw = one(r"^Nonce:\s*(\S+)\s*$")
    tsa = one(r"^TSA:\s*(.+?)\s*$")
    return {
        "status": status_raw.strip().rstrip(".").lower(),
        "status_raw": status_raw,
        "hash_algorithm": hash_algorithm.strip().lower().replace("-", "") if hash_algorithm else None,
        "policy_oid": policy,
        "serial": serial,
        "gen_time": _parse_ts_month_time(time_raw) if time_raw else None,
        "nonce": _parse_nonce(nonce_raw),
        "tsa": tsa,
        "message_imprint": _parse_message_data(text),
    }


def parse_ts_query_text(text: str) -> Dict[str, Any]:
    hash_algorithm = re.search(r"^Hash Algorithm:\s*(\S+)\s*$", text, re.M)
    policy = re.search(r"^Policy OID:\s*(.+?)\s*$", text, re.M)
    nonce = re.search(r"^Nonce:\s*(\S+)\s*$", text, re.M)
    return {
        "hash_algorithm": hash_algorithm.group(1).strip().lower().replace("-", "") if hash_algorithm else None,
        "policy_oid": policy.group(1).strip() if policy else None,
        "nonce": _parse_nonce(nonce.group(1) if nonce else None),
        "message_imprint": _parse_message_data(text),
    }


def create_rfc3161_request(binding_path: Path, request_path: Path, timeout: int = 30) -> Dict[str, Any]:
    load_binding(Path(binding_path))
    request_path = Path(request_path)
    if request_path.exists():
        raise CustodyError("FILE_EXISTS", f"request already exists: {request_path}")
    request_path.parent.mkdir(parents=True, exist_ok=True)
    proc = _openssl(
        ["ts", "-query", "-data", str(binding_path), "-sha256", "-cert", "-out", str(request_path)],
        timeout=timeout,
    )
    if proc.returncode != 0 or not request_path.is_file():
        raise CustodyError("TSA_REQUEST_FAILED", _openssl_output(proc).strip()[:500])
    query_proc = _openssl(["ts", "-query", "-in", str(request_path), "-text"], timeout=timeout)
    if query_proc.returncode != 0:
        raise CustodyError("TSA_REQUEST_FAILED", "cannot parse generated timestamp request")
    query = parse_ts_query_text(query_proc.stdout)
    if query["hash_algorithm"] != "sha256" or query["message_imprint"] != sha256_file(Path(binding_path)):
        raise CustodyError("TSA_REQUEST_FAILED", "generated request does not match binding SHA-256")
    if not query["nonce"]:
        raise CustodyError("TSA_REQUEST_FAILED", "generated request has no nonce")
    return {
        "request_sha256": sha256_file(request_path),
        "binding_sha256": sha256_file(Path(binding_path)),
        "nonce": query["nonce"],
        "message_imprint": query["message_imprint"],
        "hash_algorithm": query["hash_algorithm"],
    }


class _SameHostHttpsRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old = urllib.parse.urlsplit(req.full_url)
        new = urllib.parse.urlsplit(newurl)
        if new.scheme != "https" or new.hostname != old.hostname:
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_HTTP_OPENER = urllib.request.build_opener(_SameHostHttpsRedirect())


def _http_request(
    url: str,
    *,
    data: Optional[bytes] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: int = 20,
    max_bytes: int = 1024 * 1024,
) -> bytes:
    request = urllib.request.Request(
        url,
        data=data,
        headers={
            "User-Agent": "ForecastEdge-Pareto31-TimestampCustody",
            **(headers or {}),
        },
        method="POST" if data is not None else "GET",
    )
    try:
        with _HTTP_OPENER.open(request, timeout=timeout) as response:
            if response.status != 200:
                raise CustodyError("HTTP_ERROR", f"HTTP {response.status} from {url}")
            body = response.read(max_bytes + 1)
    except CustodyError:
        raise
    except urllib.error.HTTPError as exc:
        raise CustodyError("HTTP_ERROR", f"HTTP {exc.code} from {url}") from exc
    except Exception as exc:
        raise CustodyError("HTTP_UNAVAILABLE", f"request to {url} failed: {exc}") from exc
    if len(body) > max_bytes:
        raise CustodyError("HTTP_RESPONSE_TOO_LARGE", f"response from {url} exceeds {max_bytes} bytes")
    return body


def request_rfc3161_timestamp(
    authority: str,
    request_path: Path,
    response_path: Path,
    *,
    timeout: int = 30,
    trust_dir: Optional[Path] = None,
    trust_override: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    cfg = resolve_authority(authority, trust_dir, trust_override)
    request_path = Path(request_path)
    response_path = Path(response_path)
    if not request_path.is_file():
        raise CustodyError("TSA_REQUEST_MISSING", f"request file is missing: {request_path}")
    if response_path.exists():
        raise CustodyError("FILE_EXISTS", f"response already exists: {response_path}")
    request_bytes = request_path.read_bytes()
    if len(request_bytes) > 64 * 1024:
        raise CustodyError("TSA_REQUEST_INVALID", "timestamp request is too large")
    try:
        body = _http_request(
            cfg["url"],
            data=request_bytes,
            headers={"Content-Type": "application/timestamp-query", "Accept": "application/timestamp-reply"},
            timeout=timeout,
            max_bytes=1024 * 1024,
        )
    except CustodyError as exc:
        if exc.code == "HTTP_ERROR":
            raise CustodyError("TSA_UNAVAILABLE", f"{authority} returned {exc.detail}") from exc
        raise CustodyError("TSA_UNAVAILABLE", f"{authority} request failed: {exc.detail}") from exc
    if not body:
        raise CustodyError("TSA_RESPONSE_INVALID", "empty timestamp response")
    write_once(response_path, body)
    return {
        "authority": authority,
        "url": cfg["url"],
        "request_path": str(request_path),
        "response_path": str(response_path),
        "request_sha256": sha256_file(request_path),
        "response_sha256": sha256_file(response_path),
        "response_bytes": len(body),
    }


def _check_tsa_signer_certificate_text(cert_text: str) -> None:
    eku = re.search(
        r"X509v3 Extended Key Usage:\s*(critical\s*)?\r?\n\s*([^\r\n]+)", cert_text
    )
    if not eku or not eku.group(1) or "Time Stamping" not in eku.group(2):
        raise CustodyError("TSA_CERT_INVALID", "signer certificate lacks critical Time Stamping EKU")
    ku = re.search(r"X509v3 Key Usage:\s*(critical\s*)?\r?\n\s*([^\r\n]+)", cert_text)
    if not ku or "Digital Signature" not in ku.group(2):
        raise CustodyError("TSA_CERT_INVALID", "signer certificate lacks Digital Signature key usage")
    # RFC 3161 requires the critical Time Stamping EKU; Basic Constraints are not
    # required by all public TSAs (Sigstore omits them) but a CA cert is refused.
    bc = re.search(r"X509v3 Basic Constraints:\s*(critical\s*)?\r?\n\s*([^\r\n]+)", cert_text)
    if bc is not None and "CA:FALSE" not in bc.group(2):
        raise CustodyError("TSA_CERT_INVALID", "signer certificate must not be a CA certificate")


def verify_rfc3161_receipt(
    authority: str,
    response_path: Path,
    binding_path: Path,
    request_path: Optional[Path] = None,
    *,
    now: Optional[datetime] = None,
    trust_dir: Optional[Path] = None,
    trust_override: Optional[Dict[str, Any]] = None,
    max_future_skew_seconds: int = 300,
) -> Dict[str, Any]:
    """Verify a real RFC 3161 response, its trusted cert chain, binding and time."""
    now = now or utc_now()
    if now.tzinfo is None:
        raise CustodyError("INVALID_TIME", "now must be timezone-aware")
    now = now.astimezone(timezone.utc)
    cfg = resolve_authority(authority, trust_dir, trust_override)
    binding = load_binding(Path(binding_path))
    binding_raw = Path(binding_path).read_bytes()
    binding_sha = sha256_bytes(binding_raw)
    response_path = Path(response_path)
    if not response_path.is_file():
        raise CustodyError("RECEIPT_MISSING", f"timestamp response is missing: {response_path}")
    response_bytes = response_path.read_bytes()
    if not response_bytes or len(response_bytes) > 1024 * 1024:
        raise CustodyError("TSA_RESPONSE_INVALID", "timestamp response is empty or too large")

    reply_proc = _openssl(["ts", "-reply", "-in", str(response_path), "-text"])
    if reply_proc.returncode != 0:
        raise CustodyError("TSA_RESPONSE_INVALID", _openssl_output(reply_proc).strip()[:400])
    meta = parse_ts_reply_text(reply_proc.stdout)
    if meta["status"] != "granted":
        raise CustodyError("TSA_STATUS_NOT_GRANTED", f"TSA status is {meta['status_raw']!r}")
    if meta["hash_algorithm"] != "sha256":
        raise CustodyError("TSA_IMPRINT_MISMATCH", f"unexpected hash algorithm {meta['hash_algorithm']!r}")
    if meta["message_imprint"] != binding_sha:
        raise CustodyError("TSA_IMPRINT_MISMATCH", "token message imprint differs from binding SHA-256")
    if meta["gen_time"] is None:
        raise CustodyError("TSA_RESPONSE_INVALID", "token has no timestamp time")
    gen_time: datetime = meta["gen_time"]

    root = cfg["root"]
    chain = cfg.get("chain")
    with tempfile.TemporaryDirectory(prefix="pareto31-tsa-") as tmp:
        tmpdir = Path(tmp)
        token_path = tmpdir / "token.der"
        signer_path = tmpdir / "signer.pem"
        extract = _openssl([
            "ts", "-reply", "-in", str(response_path), "-token_out", "-out", str(token_path)
        ])
        if extract.returncode != 0 or not token_path.is_file():
            raise CustodyError("TSA_RESPONSE_INVALID", "cannot extract CMS token from response")
        cms = _openssl([
            "cms", "-verify", "-inform", "DER", "-in", str(token_path),
            "-noverify", "-signer", str(signer_path), "-out", os.devnull,
        ])
        if cms.returncode != 0 or not signer_path.is_file():
            raise CustodyError("TSA_TOKEN_INVALID", "cannot extract timestamp signer certificate")
        cert_proc = _openssl(["x509", "-in", str(signer_path), "-noout", "-text"])
        if cert_proc.returncode != 0:
            raise CustodyError("TSA_TOKEN_INVALID", "cannot parse timestamp signer certificate")
        _check_tsa_signer_certificate_text(cert_proc.stdout)
        verify_chain = _openssl([
            "verify", "-CAfile", str(root),
            *(["-untrusted", str(chain)] if chain else []),
            "-attime", str(int(gen_time.timestamp())),
            "-purpose", "timestampsign", str(signer_path),
        ])
        if verify_chain.returncode != 0 or not re.search(r": OK\s*$", _openssl_output(verify_chain).strip()):
            raise CustodyError("TSA_CERT_INVALID", _openssl_output(verify_chain).strip()[:400] or "certificate chain rejected")

    verify_ts = _openssl([
        "ts", "-verify", "-in", str(response_path), "-data", str(binding_path),
        "-CAfile", str(root), *(["-untrusted", str(chain)] if chain else []),
    ])
    if not _verification_ok(verify_ts):
        raise CustodyError("TSA_SIGNATURE_INVALID", _openssl_output(verify_ts).strip()[:400])

    request_meta = None
    if request_path is not None:
        request_path = Path(request_path)
        if not request_path.is_file():
            raise CustodyError("TSA_REQUEST_MISSING", f"request file is missing: {request_path}")
        query_proc = _openssl(["ts", "-query", "-in", str(request_path), "-text"])
        if query_proc.returncode != 0:
            raise CustodyError("TSA_REQUEST_INVALID", "cannot parse timestamp request")
        query = parse_ts_query_text(query_proc.stdout)
        if query["hash_algorithm"] != "sha256" or query["message_imprint"] != binding_sha:
            raise CustodyError("REQUEST_MISMATCH", "request does not commit to this binding SHA-256")
        if query["nonce"] is not None:
            if meta["nonce"] is None or meta["nonce"] != query["nonce"]:
                raise CustodyError("REQUEST_MISMATCH", "token nonce does not match request nonce")
        verify_query = _openssl([
            "ts", "-verify", "-in", str(response_path), "-queryfile", str(request_path),
            "-CAfile", str(root), *(["-untrusted", str(chain)] if chain else []),
        ])
        if not _verification_ok(verify_query):
            raise CustodyError("REQUEST_MISMATCH", _openssl_output(verify_query).strip()[:400])
        request_meta = {
            "request_sha256": sha256_file(request_path),
            "nonce": query["nonce"],
            "message_imprint": query["message_imprint"],
        }

    locked = parse_utc(binding["locked"], "binding.locked")
    cutoff = parse_utc(binding["cutoff"], "binding.cutoff")
    if gen_time < locked:
        raise CustodyError(
            "RECEIPT_BEFORE_LOCK",
            f"TSA time {iso_z_precise(gen_time)} is before lock {iso_z(locked)}",
        )
    if gen_time >= cutoff:
        raise CustodyError(
            "LATE_RECEIPT",
            f"TSA time {iso_z_precise(gen_time)} is at or after cutoff {iso_z(cutoff)}",
        )
    if gen_time > now + timedelta(seconds=max_future_skew_seconds):
        raise CustodyError(
            "RECEIPT_IN_FUTURE",
            f"TSA time {iso_z_precise(gen_time)} is in the future relative to {iso_z(now)}",
        )

    return {
        "status": "RFC3161_VERIFIED",
        "authority": authority,
        "url": cfg["url"],
        "response_sha256": sha256_file(Path(response_path)),
        "binding_sha256": binding_sha,
        "hash_algorithm": meta["hash_algorithm"],
        "message_imprint": meta["message_imprint"],
        "gen_time": iso_z_precise(gen_time),
        "gen_time_epoch": gen_time.timestamp(),
        "policy_oid": meta["policy_oid"],
        "serial": meta["serial"],
        "nonce": meta["nonce"],
        "tsa": meta["tsa"],
        "root_sha256": cfg["root_sha256"],
        "chain_sha256": cfg.get("chain_sha256"),
        "request": request_meta,
        "locked": iso_z(locked),
        "cutoff": iso_z(cutoff),
        "verified_at": iso_z(now),
    }


# ---------------------------------------------------------------------------
# OpenTimestamps: self-contained proof parser, calendar client and verifier
# ---------------------------------------------------------------------------

OTS_HEADER_MAGIC = b"\x00OpenTimestamps\x00\x00Proof\x00\xbf\x89\xe2\xe8\x84\xe8\x92\x94"
OTS_MAJOR_VERSION = 1
OTS_SHA256_TAG = b"\x08"
ATT_PENDING_TAG = bytes.fromhex("83dfe30d2ef90c8e")
ATT_BITCOIN_TAG = bytes.fromhex("0588960d73d71901")
OTS_MAX_MSG = 4096
OTS_MAX_RESULT = 4096
OTS_MAX_RECURSION = 256

DEFAULT_CALENDARS = (
    "https://a.pool.opentimestamps.org",
    "https://b.pool.opentimestamps.org",
    "https://a.pool.eternitywall.com",
    "https://ots.btc.catallaxy.com",
)
APPROVED_CALENDAR_EXACT = {
    "a.pool.opentimestamps.org", "b.pool.opentimestamps.org",
    "c.pool.opentimestamps.org", "a.pool.eternitywall.com",
    "b.pool.eternitywall.com", "ots.btc.catallaxy.com",
    "alice.btc.calendar.opentimestamps.org",
    "bob.btc.calendar.opentimestamps.org",
    "finney.calendar.eternitywall.com",
    "ots.btc.catallaxy.com",
}
APPROVED_CALENDAR_SUFFIXES = (
    ".calendar.opentimestamps.org",
    ".calendar.eternitywall.com",
    ".calendar.catallaxy.com",
)
BITCOIN_EXPLORERS = (
    ("blockstream", "https://blockstream.info/api"),
    ("mempool", "https://mempool.space/api"),
)


def validate_calendar_url(url: str) -> str:
    if not isinstance(url, str) or not url.strip():
        raise CustodyError("OTS_CALENDAR_INVALID", "calendar URL must be a non-empty string")
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https":
        raise CustodyError("OTS_CALENDAR_INVALID", f"calendar URL must use https: {url}")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise CustodyError("OTS_CALENDAR_INVALID", f"calendar URL has disallowed parts: {url}")
    if parts.port not in (None, 443):
        raise CustodyError("OTS_CALENDAR_INVALID", f"calendar URL uses a non-default port: {url}")
    host = (parts.hostname or "").lower()
    if not host or not (host in APPROVED_CALENDAR_EXACT or host.endswith(APPROVED_CALENDAR_SUFFIXES)):
        raise CustodyError("OTS_CALENDAR_INVALID", f"calendar host is not on the approved whitelist: {url}")
    if parts.path not in ("", "/") and url not in DEFAULT_CALENDARS:
        # Pending attestation URIs may carry a base path; reject traversal and odd paths.
        if ".." in parts.path or "//" in parts.path:
            raise CustodyError("OTS_CALENDAR_INVALID", f"unsafe calendar URL path: {url}")
    return url.rstrip("/")


class _ByteReader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0

    def __len__(self) -> int:
        return len(self.data)

    def read(self, size: int) -> bytes:
        if size < 0 or self.pos + size > len(self.data):
            raise CustodyError("OTS_INVALID", "truncated OpenTimestamps data")
        chunk = self.data[self.pos:self.pos + size]
        self.pos += size
        return chunk

    def read_varuint(self, max_bytes: int = 9) -> int:
        value = 0
        shift = 0
        for index in range(max_bytes):
            byte = self.read(1)[0]
            value |= (byte & 0x7F) << shift
            if not (byte & 0x80):
                if index > 0 and byte == 0:
                    raise CustodyError("OTS_INVALID", "non-canonical variable-length integer")
                return value
            shift += 7
        raise CustodyError("OTS_INVALID", "variable-length integer is too long")

    def read_varbytes(self, max_length: int) -> bytes:
        length = self.read_varuint()
        if length > max_length:
            raise CustodyError("OTS_INVALID", f"variable-length field exceeds {max_length} bytes")
        return self.read(length)

    def assert_eof(self) -> None:
        if self.pos != len(self.data):
            raise CustodyError("OTS_INVALID", "trailing bytes in OpenTimestamps data")


def _varuint(value: int) -> bytes:
    if value < 0 or value > 2**63 - 1:
        raise CustodyError("OTS_INVALID", "variable-length integer out of range")
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _varbytes(data: bytes) -> bytes:
    return _varuint(len(data)) + data


@dataclass(frozen=True)
class OtsOp:
    tag: bytes
    arg: Optional[bytes] = None

    def sort_key(self) -> Tuple[bytes, bytes]:
        return (self.tag, self.arg or b"")

    def serialize(self) -> bytes:
        return self.tag + (_varbytes(self.arg) if self.arg is not None else b"")

    def apply(self, msg: bytes) -> bytes:
        if not isinstance(msg, bytes) or not msg or len(msg) > OTS_MAX_MSG:
            raise CustodyError("OTS_INVALID", "message length out of range for op")
        try:
            if self.tag == b"\xf0":
                result = msg + (self.arg or b"")
            elif self.tag == b"\xf1":
                result = (self.arg or b"") + msg
            elif self.tag == b"\xf2":
                result = msg[::-1]
            elif self.tag == b"\xf3":
                result = msg.hex().encode("ascii")
            elif self.tag == b"\x02":
                result = hashlib.sha1(msg).digest()
            elif self.tag == b"\x03":
                try:
                    result = hashlib.new("ripemd160", msg).digest()
                except Exception as exc:
                    raise CustodyError("OTS_UNSUPPORTED_OP", "RIPEMD160 is not available") from exc
            elif self.tag == b"\x08":
                result = hashlib.sha256(msg).digest()
            else:
                raise CustodyError("OTS_UNSUPPORTED_OP", f"unsupported OpenTimestamps op tag 0x{self.tag.hex()}")
        except CustodyError:
            raise
        if not result or len(result) > OTS_MAX_RESULT:
            raise CustodyError("OTS_INVALID", "op result length out of range")
        return result


def _parse_op(reader: _ByteReader, tag: bytes) -> OtsOp:
    if tag in (b"\xf0", b"\xf1"):
        arg = reader.read_varbytes(OTS_MAX_RESULT)
        if not arg:
            raise CustodyError("OTS_INVALID", "append/prepend argument is empty")
        return OtsOp(tag, arg)
    if tag in (b"\xf2", b"\xf3", b"\x02", b"\x03", b"\x08"):
        return OtsOp(tag, None)
    raise CustodyError("OTS_UNSUPPORTED_OP", f"unsupported OpenTimestamps op tag 0x{tag.hex()}")


@dataclass(frozen=True)
class OtsAttestation:
    tag: bytes
    payload: bytes
    kind: str
    uri: Optional[str] = None
    height: Optional[int] = None

    def sort_key(self) -> Tuple[bytes, bytes]:
        return (self.tag, self.payload)

    def serialize(self) -> bytes:
        return self.tag + _varbytes(self.payload)


def _parse_attestation(reader: _ByteReader) -> OtsAttestation:
    tag = reader.read(8)
    payload = reader.read_varbytes(8192)
    sub = _ByteReader(payload)
    if tag == ATT_PENDING_TAG:
        raw_uri = sub.read_varbytes(1000)
        sub.assert_eof()
        try:
            uri = raw_uri.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise CustodyError("OTS_INVALID", "pending attestation URI is not UTF-8") from exc
        return OtsAttestation(tag, payload, "pending", uri=uri)
    if tag == ATT_BITCOIN_TAG:
        height = sub.read_varuint()
        if height > 2**32 - 1:
            raise CustodyError("OTS_INVALID", "Bitcoin attestation height is too large")
        sub.assert_eof()
        return OtsAttestation(tag, payload, "bitcoin", height=height)
    return OtsAttestation(tag, payload, "other")


class OtsTimestamp:
    def __init__(self, msg: bytes) -> None:
        self.msg = msg
        self.ops: Dict[OtsOp, "OtsTimestamp"] = {}
        self.attestations: List[OtsAttestation] = []

    def clone(self) -> "OtsTimestamp":
        copy = OtsTimestamp(self.msg)
        copy.attestations = list(self.attestations)
        copy.ops = {op: child.clone() for op, child in self.ops.items()}
        return copy

    def merge(self, other: "OtsTimestamp") -> "OtsTimestamp":
        if self.msg != other.msg:
            raise CustodyError("OTS_INVALID", "cannot merge timestamps for different messages")
        for attestation in other.attestations:
            if attestation not in self.attestations:
                self.attestations.append(attestation)
        for op, child in other.ops.items():
            if op in self.ops:
                self.ops[op].merge(child)
            else:
                self.ops[op] = child.clone()
        return self

    def walk(self) -> Iterator["OtsTimestamp"]:
        yield self
        for child in self.ops.values():
            yield from child.walk()

    def all_attestations(self) -> Iterator[Tuple[bytes, OtsAttestation]]:
        for attestation in self.attestations:
            yield (self.msg, attestation)
        for child in self.ops.values():
            yield from child.all_attestations()


def _parse_timestamp(reader: _ByteReader, msg: bytes, depth: int = 0) -> OtsTimestamp:
    if depth > OTS_MAX_RECURSION:
        raise CustodyError("OTS_INVALID", "OpenTimestamps recursion limit exceeded")
    ts = OtsTimestamp(msg)

    def process(tag: bytes) -> None:
        if tag == b"\x00":
            attestation = _parse_attestation(reader)
            if attestation in ts.attestations:
                raise CustodyError("OTS_INVALID", "duplicate attestation in timestamp")
            ts.attestations.append(attestation)
            return
        op = _parse_op(reader, tag)
        if op in ts.ops:
            raise CustodyError("OTS_INVALID", "repeated op in timestamp")
        child_msg = op.apply(msg)
        ts.ops[op] = _parse_timestamp(reader, child_msg, depth + 1)

    tag = reader.read(1)
    while tag == b"\xff":
        process(reader.read(1))
        tag = reader.read(1)
    process(tag)
    if not ts.ops and not ts.attestations:
        raise CustodyError("OTS_INVALID", "empty timestamp")
    return ts


def _serialize_timestamp(ts: OtsTimestamp) -> bytes:
    if not ts.ops and not ts.attestations:
        raise CustodyError("OTS_INVALID", "cannot serialize empty timestamp")
    out = bytearray()
    attestations = sorted(ts.attestations, key=lambda item: item.sort_key())
    ops = sorted(ts.ops.items(), key=lambda item: item[0].sort_key())
    if len(attestations) > 1:
        for attestation in attestations[:-1]:
            out += b"\xff\x00" + attestation.serialize()
    if not ops:
        out += b"\x00" + attestations[-1].serialize()
    else:
        if attestations:
            out += b"\xff\x00" + attestations[-1].serialize()
        for op, child in ops[:-1]:
            out += b"\xff" + op.serialize() + _serialize_timestamp(child)
        last_op, last_child = ops[-1]
        out += last_op.serialize() + _serialize_timestamp(last_child)
    return bytes(out)


@dataclass
class OtsProof:
    file_digest: bytes
    timestamp: OtsTimestamp


def parse_ots_bytes(data: bytes) -> OtsProof:
    if len(data) > 2 * 1024 * 1024:
        raise CustodyError("OTS_INVALID", "OpenTimestamps proof is too large")
    reader = _ByteReader(data)
    if reader.read(len(OTS_HEADER_MAGIC)) != OTS_HEADER_MAGIC:
        raise CustodyError("OTS_INVALID", "bad OpenTimestamps magic")
    version = reader.read(1)[0]
    if version != OTS_MAJOR_VERSION:
        raise CustodyError("OTS_INVALID", f"unsupported OpenTimestamps version {version}")
    hash_tag = reader.read(1)
    if hash_tag != OTS_SHA256_TAG:
        raise CustodyError("OTS_INVALID", "only SHA-256 OpenTimestamps proofs are supported")
    digest = reader.read(32)
    timestamp = _parse_timestamp(reader, digest)
    reader.assert_eof()
    return OtsProof(file_digest=digest, timestamp=timestamp)


def serialize_ots_proof(proof: OtsProof) -> bytes:
    if not isinstance(proof.file_digest, bytes) or len(proof.file_digest) != 32:
        raise CustodyError("OTS_INVALID", "proof file digest must be 32 bytes")
    if proof.timestamp.msg != proof.file_digest:
        raise CustodyError("OTS_INVALID", "proof root message differs from file digest")
    return (
        OTS_HEADER_MAGIC + bytes([OTS_MAJOR_VERSION]) + OTS_SHA256_TAG
        + proof.file_digest + _serialize_timestamp(proof.timestamp)
    )


def load_ots_proof(path: Path) -> OtsProof:
    path = Path(path)
    if not path.is_file():
        raise CustodyError("RECEIPT_MISSING", f"OpenTimestamps proof is missing: {path}")
    return parse_ots_bytes(path.read_bytes())


def write_ots_proof(path: Path, proof: OtsProof) -> None:
    write_once(Path(path), serialize_ots_proof(proof))


def submit_ots_digest(
    digest: bytes,
    *,
    calendars: Iterable[str] = DEFAULT_CALENDARS,
    timeout: int = 20,
    min_success: int = 2,
) -> Tuple[OtsTimestamp, List[Dict[str, Any]]]:
    if not isinstance(digest, bytes) or len(digest) != 32:
        raise CustodyError("OTS_INVALID", "digest must be 32 bytes")
    root: Optional[OtsTimestamp] = None
    results: List[Dict[str, Any]] = []
    successes = 0
    for calendar in calendars:
        calendar = validate_calendar_url(calendar)
        try:
            body = _http_request(
                calendar + "/digest",
                data=digest,
                headers={
                    "Accept": "application/vnd.opentimestamps.v1",
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                timeout=timeout,
                max_bytes=10000,
            )
            reader = _ByteReader(body)
            stamp = _parse_timestamp(reader, digest)
            reader.assert_eof()
            if root is None:
                root = stamp
            else:
                root.merge(stamp)
            successes += 1
            pending = [
                att.uri for _, att in stamp.all_attestations() if att.kind == "pending"
            ]
            results.append({
                "calendar": calendar, "ok": True, "response_bytes": len(body),
                "pending_uris": sorted(set(uri for uri in pending if uri)),
            })
        except CustodyError as exc:
            results.append({"calendar": calendar, "ok": False, "error": str(exc)})
    if root is None or successes < min_success:
        raise CustodyError(
            "OTS_CALENDAR_UNAVAILABLE",
            f"only {successes} OpenTimestamps calendars accepted the digest; need {min_success}",
        )
    return root, results


def stamp_ots_binding(
    binding_path: Path,
    proof_path: Path,
    *,
    calendars: Iterable[str] = DEFAULT_CALENDARS,
    timeout: int = 20,
    min_success: int = 2,
) -> Dict[str, Any]:
    load_binding(Path(binding_path))
    proof_path = Path(proof_path)
    if proof_path.exists():
        raise CustodyError("FILE_EXISTS", f"proof already exists: {proof_path}")
    digest = hashlib.sha256(Path(binding_path).read_bytes()).digest()
    root, results = submit_ots_digest(
        digest, calendars=calendars, timeout=timeout, min_success=min_success
    )
    proof = OtsProof(file_digest=digest, timestamp=root)
    write_ots_proof(proof_path, proof)
    return {
        "status": "OTS_SUBMITTED_PENDING",
        "binding_sha256": digest.hex(),
        "proof_path": str(proof_path),
        "proof_sha256": sha256_file(proof_path),
        "calendars": results,
        "confirmed": False,
    }


def upgrade_ots_proof(
    proof: OtsProof,
    *,
    calendars: Optional[Iterable[str]] = None,
    timeout: int = 20,
) -> Tuple[OtsProof, bool, List[Dict[str, Any]]]:
    """Ask approved calendars for upgrades of pending attestations."""
    before = serialize_ots_proof(proof)
    attempts: List[Dict[str, Any]] = []
    seen = set()
    candidates = [validate_calendar_url(url) for url in calendars] if calendars else None
    pending_targets = [
        node for node in proof.timestamp.walk()
        if any(att.kind == "pending" for att in node.attestations)
    ]
    for node in pending_targets:
        uris = sorted({att.uri for att in node.attestations if att.kind == "pending" and att.uri})
        for uri in uris:
            if candidates is not None:
                urls = candidates
            else:
                try:
                    urls = [validate_calendar_url(uri)]
                except CustodyError as exc:
                    attempts.append({"uri": uri, "ok": False, "error": str(exc)})
                    continue
            for calendar in urls:
                key = (node.msg.hex(), calendar)
                if key in seen:
                    continue
                seen.add(key)
                try:
                    body = _http_request(
                        calendar + "/timestamp/" + node.msg.hex(),
                        headers={"Accept": "application/vnd.opentimestamps.v1"},
                        timeout=timeout,
                        max_bytes=10000,
                    )
                    reader = _ByteReader(body)
                    upgraded = _parse_timestamp(reader, node.msg)
                    reader.assert_eof()
                    node.merge(upgraded)
                    attempts.append({
                        "uri": uri, "calendar": calendar, "ok": True,
                        "response_bytes": len(body),
                        "attestations": [att.kind for _, att in upgraded.all_attestations()],
                    })
                except CustodyError as exc:
                    attempts.append({"uri": uri, "calendar": calendar, "ok": False, "error": str(exc)})
    after = serialize_ots_proof(proof)
    return proof, before != after, attempts


def upgrade_ots_file(
    proof_path: Path,
    output_path: Optional[Path] = None,
    *,
    calendars: Optional[Iterable[str]] = None,
    timeout: int = 20,
) -> Dict[str, Any]:
    proof_path = Path(proof_path)
    if output_path is None:
        raise CustodyError("OUTPUT_REQUIRED", "an explicit new output path is required")
    output = Path(output_path)
    if output == proof_path or output.exists():
        raise CustodyError("FILE_EXISTS", f"upgrade output already exists or equals input: {output}")
    proof = load_ots_proof(proof_path)
    proof, changed, attempts = upgrade_ots_proof(proof, calendars=calendars, timeout=timeout)
    written = False
    if changed:
        write_once(output, serialize_ots_proof(proof))
        written = True
    return {
        "status": "OTS_UPGRADED" if changed else "OTS_UNCHANGED",
        "changed": changed,
        "written": written,
        "input_path": str(proof_path),
        "output_path": str(output) if written else None,
        "attempts": attempts,
        "proof_sha256": sha256_file(output if written else proof_path),
    }


# --- Bitcoin block header verification -------------------------------------

def _http_text(url: str, timeout: int = 15) -> str:
    return _http_request(url, timeout=timeout, max_bytes=20000).decode("utf-8").strip()


def parse_bitcoin_header(header: bytes) -> Dict[str, Any]:
    if len(header) != 80:
        raise CustodyError("OTS_HEADER_INVALID", "Bitcoin block header must be 80 bytes")
    version = int.from_bytes(header[0:4], "little")
    prev_hash = header[4:36][::-1].hex()
    merkle_root_raw = header[36:68]
    merkle_root_display = merkle_root_raw[::-1].hex()
    timestamp = int.from_bytes(header[68:72], "little")
    bits = int.from_bytes(header[72:76], "little")
    nonce = int.from_bytes(header[76:80], "little")
    digest = hashlib.sha256(hashlib.sha256(header).digest()).digest()
    block_hash = digest[::-1].hex()
    exponent = bits >> 24
    mantissa = bits & 0x007FFFFF
    if bits & 0x00800000:
        raise CustodyError("OTS_HEADER_INVALID", "negative Bitcoin difficulty target")
    if exponent <= 3:
        target = mantissa >> (8 * (3 - exponent))
    else:
        target = mantissa << (8 * (exponent - 3))
    if target <= 0 or target >= 1 << 256:
        raise CustodyError("OTS_HEADER_INVALID", "invalid Bitcoin difficulty target")
    pow_ok = int.from_bytes(digest, "little") <= target
    return {
        "version": version,
        "prev_hash": prev_hash,
        "merkle_root_raw": merkle_root_raw,
        "merkle_root_display": merkle_root_display,
        "timestamp": timestamp,
        "bits": f"{bits:08x}",
        "nonce": nonce,
        "block_hash": block_hash,
        "pow_ok": pow_ok,
    }


def fetch_bitcoin_header(height: int, timeout: int = 15) -> Dict[str, Any]:
    """Fetch one block header from two independent explorers and require agreement."""
    if type(height) is not int or not (1 <= height <= 20_000_000):
        raise CustodyError("OTS_HEADER_INVALID", f"invalid Bitcoin block height: {height!r}")
    fetched: Dict[str, Dict[str, Any]] = {}
    for name, base in BITCOIN_EXPLORERS:
        try:
            tip_text = _http_text(base + "/blocks/tip/height", timeout=timeout)
            tip = int(tip_text)
            if height > tip:
                raise CustodyError("OTS_HEADER_INVALID", f"height {height} is above {name} tip {tip}")
            block_hash = _http_text(base + f"/block-height/{height}", timeout=timeout).lower()
            header_hex = _http_text(base + f"/block/{block_hash}/header", timeout=timeout).lower()
        except CustodyError as exc:
            raise CustodyError("OTS_HEADER_UNAVAILABLE", f"{name}: {exc.detail}") from exc
        if not is_hex(block_hash, 64) or not is_hex(header_hex, 160):
            raise CustodyError("OTS_HEADER_INVALID", f"{name} returned malformed block data")
        fetched[name] = {"block_hash": block_hash, "header_hex": header_hex, "tip": tip}
    names = list(fetched)
    first = fetched[names[0]]
    second = fetched[names[1]]
    if first["block_hash"] != second["block_hash"]:
        raise CustodyError("OTS_SOURCES_DISAGREE", "Bitcoin explorers disagree on block hash at height")
    if first["header_hex"] != second["header_hex"]:
        raise CustodyError("OTS_SOURCES_DISAGREE", "Bitcoin explorers disagree on block header")
    header = bytes.fromhex(first["header_hex"])
    parsed = parse_bitcoin_header(header)
    if parsed["block_hash"] != first["block_hash"]:
        raise CustodyError("OTS_HEADER_INVALID", "block hash does not match header hash")
    return {
        "height": height,
        "block_hash": first["block_hash"],
        "header_hex": first["header_hex"],
        "sources": {
            name: {"block_hash": info["block_hash"], "header_sha256": sha256_bytes(bytes.fromhex(info["header_hex"])), "tip": info["tip"]}
            for name, info in fetched.items()
        },
    }


def verify_ots_digest(
    proof_path: Path,
    expected_digest: bytes,
    *,
    locked: datetime,
    cutoff: datetime,
    now: Optional[datetime] = None,
    header_provider: Optional[Callable[[int], Dict[str, Any]]] = None,
    require_confirmed: bool = True,
) -> Dict[str, Any]:
    now = now or utc_now()
    if now.tzinfo is None or locked.tzinfo is None or cutoff.tzinfo is None:
        raise CustodyError("INVALID_TIME", "times must be timezone-aware")
    now = now.astimezone(timezone.utc)
    if isinstance(expected_digest, str):
        if not is_hex(expected_digest, 64):
            raise CustodyError("OTS_DIGEST_MISMATCH", "expected digest must be 32-byte hex")
        expected_digest = bytes.fromhex(expected_digest)
    if not isinstance(expected_digest, bytes) or len(expected_digest) != 32:
        raise CustodyError("OTS_DIGEST_MISMATCH", "expected digest must be 32 bytes")
    proof = load_ots_proof(Path(proof_path))
    if proof.file_digest != expected_digest:
        raise CustodyError("OTS_DIGEST_MISMATCH", "proof file digest differs from binding SHA-256")
    attestations = list(proof.timestamp.all_attestations())
    pending = [(msg, att) for msg, att in attestations if att.kind == "pending"]
    bitcoin = [(msg, att) for msg, att in attestations if att.kind == "bitcoin"]
    other = [(msg, att) for msg, att in attestations if att.kind == "other"]
    base = {
        "proof_sha256": sha256_file(Path(proof_path)),
        "file_digest": proof.file_digest.hex(),
        "pending_count": len(pending),
        "bitcoin_attestation_count": len(bitcoin),
        "other_attestation_count": len(other),
    }
    if not bitcoin:
        if require_confirmed:
            raise CustodyError(
                "OTS_UNCONFIRMED",
                "OpenTimestamps proof has no confirmed Bitcoin block attestation"
                + (" (pending only)" if pending else ""),
            )
        return {"status": "OTS_PENDING", "confirmed": False, **base, "attestations": []}
    provider = header_provider or fetch_bitcoin_header
    verified: List[Dict[str, Any]] = []
    for msg, attestation in bitcoin:
        if len(msg) != 32:
            raise CustodyError("OTS_INVALID", "Bitcoin attestation digest length is not 32 bytes")
        if attestation.height is None:
            raise CustodyError("OTS_INVALID", "Bitcoin attestation has no block height")
        try:
            block = provider(attestation.height)
        except CustodyError:
            raise
        except Exception as exc:
            raise CustodyError("OTS_HEADER_UNAVAILABLE", f"block header provider failed: {exc}") from exc
        if not isinstance(block, dict) or not isinstance(block.get("header_hex"), str) or not isinstance(block.get("block_hash"), str):
            raise CustodyError("OTS_HEADER_INVALID", "block header provider returned malformed data")
        header = bytes.fromhex(block["header_hex"])
        parsed = parse_bitcoin_header(header)
        if parsed["block_hash"] != block["block_hash"].lower():
            raise CustodyError("OTS_HEADER_INVALID", "block hash does not match header hash")
        if parsed["merkle_root_raw"] != msg:
            raise CustodyError("OTS_MERKLE_MISMATCH", "proof commitment differs from block merkle root")
        if not parsed["pow_ok"]:
            raise CustodyError("OTS_POW_INVALID", "block header fails proof-of-work target")
        block_time = datetime.fromtimestamp(parsed["timestamp"], tz=timezone.utc)
        if block_time < locked:
            raise CustodyError(
                "OTS_BEFORE_LOCK",
                f"Bitcoin block time {iso_z(block_time)} is before lock {iso_z(locked)}",
            )
        if block_time >= cutoff:
            raise CustodyError(
                "OTS_LATE",
                f"Bitcoin block time {iso_z(block_time)} is at or after cutoff {iso_z(cutoff)}",
            )
        if block_time > now + timedelta(hours=2):
            raise CustodyError(
                "OTS_IN_FUTURE",
                f"Bitcoin block time {iso_z(block_time)} is beyond the allowed future bound",
            )
        verified.append({
            "height": attestation.height,
            "block_hash": parsed["block_hash"],
            "merkle_root": parsed["merkle_root_raw"].hex(),
            "block_time": iso_z(block_time),
            "block_time_epoch": parsed["timestamp"],
            "bits": parsed["bits"],
            "nonce": parsed["nonce"],
            "pow_ok": True,
            "sources": block.get("sources"),
            "header_sha256": sha256_bytes(header),
        })
    if require_confirmed and not verified:
        raise CustodyError("OTS_UNCONFIRMED", "no confirmed Bitcoin attestation verified")
    return {
        "status": "OTS_VERIFIED",
        "confirmed": True,
        **base,
        "attestations": verified,
    }


def verify_ots_receipt(
    proof_path: Path,
    binding_path: Path,
    *,
    now: Optional[datetime] = None,
    header_provider: Optional[Callable[[int], Dict[str, Any]]] = None,
    require_confirmed: bool = True,
) -> Dict[str, Any]:
    binding = load_binding(Path(binding_path))
    expected_digest = hashlib.sha256(Path(binding_path).read_bytes()).digest()
    locked = parse_utc(binding["locked"], "binding.locked")
    cutoff = parse_utc(binding["cutoff"], "binding.cutoff")
    result = verify_ots_digest(
        proof_path,
        expected_digest,
        locked=locked,
        cutoff=cutoff,
        now=now,
        header_provider=header_provider,
        require_confirmed=require_confirmed,
    )
    return {
        **result,
        "binding_sha256": expected_digest.hex(),
        "locked": iso_z(locked),
        "cutoff": iso_z(cutoff),
    }


# ---------------------------------------------------------------------------
# Complete timestamp custody verification
# ---------------------------------------------------------------------------

def verify_timestamp_bundle(
    binding_path: Path,
    *,
    rfc3161: Optional[List[Dict[str, Any]]] = None,
    ots_path: Optional[Path] = None,
    require_rfc3161: int = 1,
    require_ots: bool = False,
    allow_rehearsal: bool = False,
    trust_dir: Optional[Path] = None,
    trust_overrides: Optional[Dict[str, Dict[str, Any]]] = None,
    now: Optional[datetime] = None,
    handoff: Optional[Dict[str, Any]] = None,
    lock_path: Optional[Path] = None,
    model_b_path: Optional[Path] = None,
    manifest_path: Optional[Path] = None,
    snapshot_dir: Optional[Path] = None,
    header_provider: Optional[Callable[[int], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Verify one timestamp custody bundle against exact prediction/source hashes."""
    now = now or utc_now()
    if now.tzinfo is None:
        raise CustodyError("INVALID_TIME", "now must be timezone-aware")
    now = now.astimezone(timezone.utc)
    if type(require_rfc3161) is not int or not 0 <= require_rfc3161 <= len(PINNED_TSAS):
        raise CustodyError("POLICY_INVALID", "require_rfc3161 must be between 0 and the number of pinned TSAs")
    binding = load_binding(Path(binding_path))
    if binding["rehearsal"] and not allow_rehearsal:
        raise CustodyError(
            "REHEARSAL_BINDING",
            "synthetic rehearsal binding is rejected for official custody; pass explicit rehearsal policy only for tests",
        )
    materials = verify_binding_materials(
        binding, handoff=handoff, lock_path=lock_path, model_b_path=model_b_path,
        manifest_path=manifest_path, snapshot_dir=snapshot_dir, now=now,
    )
    binding_sha = sha256_file(Path(binding_path))

    receipts: List[Dict[str, Any]] = []
    verified_rfc: List[Dict[str, Any]] = []
    seen_authorities = set()
    for item in (rfc3161 or []):
        if not isinstance(item, dict) or "authority" not in item or "response" not in item:
            raise CustodyError("RECEIPT_INVALID", "each RFC 3161 receipt needs authority and response")
        authority = item["authority"]
        if authority in seen_authorities:
            raise CustodyError("RECEIPT_DUPLICATE_AUTHORITY", f"duplicate RFC 3161 authority: {authority}")
        seen_authorities.add(authority)
        result = verify_rfc3161_receipt(
            authority,
            Path(item["response"]),
            Path(binding_path),
            Path(item["request"]) if item.get("request") else None,
            now=now,
            trust_dir=trust_dir,
            trust_override=(trust_overrides or {}).get(authority),
        )
        verified_rfc.append(result)
        receipts.append({
            "authority": authority,
            "response_sha256": result["response_sha256"],
            "gen_time": result["gen_time"],
        })
    if len(verified_rfc) < require_rfc3161:
        raise CustodyError(
            "RECEIPT_MISSING",
            f"only {len(verified_rfc)} valid RFC 3161 receipts; policy requires {require_rfc3161}",
        )

    ots_result = None
    if ots_path is not None:
        ots_result = verify_ots_receipt(
            Path(ots_path), Path(binding_path), now=now,
            header_provider=header_provider, require_confirmed=True,
        )
    elif require_ots:
        raise CustodyError("OTS_UNCONFIRMED", "OpenTimestamps proof is required but missing")

    if require_rfc3161 == 0 and not require_ots and not verified_rfc and ots_result is None:
        raise CustodyError("RECEIPT_MISSING", "no timestamp receipt was supplied")
    if require_rfc3161 == 0 and not verified_rfc and ots_result is None:
        raise CustodyError("RECEIPT_MISSING", "policy requires OpenTimestamps confirmation but no verified proof exists")

    return {
        "status": "TIMESTAMP_CUSTODY_VERIFIED",
        "binding_sha256": binding_sha,
        "week": binding["week"],
        "locked": binding["locked"],
        "cutoff": binding["cutoff"],
        "rehearsal": binding["rehearsal"],
        "materials": materials,
        "rfc3161": verified_rfc,
        "ots": ots_result,
        "policy": {
            "require_rfc3161": require_rfc3161,
            "require_ots": require_ots,
            "trusted_authorities": sorted(PINNED_TSAS),
        },
        "verified_at": iso_z(now),
    }
