"""Pinned implementation hashes, model identity and locked decision thresholds.

ATS 3.9 never imports or runs upstream model fitting. It verifies exact source
snapshot hashes and applies the locked side-selection thresholds only to
validate captured frozen outputs.
"""
import hashlib
import json
import math
from pathlib import Path

from .protocol import ALL_MODELS, MODELS, MODES, PATH_MODEL, PIN_SOURCE_COMMIT

PACKAGE = Path(__file__).resolve().parent
MANIFEST_PATH = PACKAGE / "pinned" / "manifest.json"

MODEL_SPECS = {
    "movement": {
        "aliases": ("movement",),
        "blocks": ("movement",),
        "family": "locked ATS 3.1/3.2/3.3 Movement baseline",
        "source_paths": ("ats3/models.py", "ats31/models.py", "ats2/quotes.py"),
    },
    "market_trenches": {
        "aliases": ("market_trenches", "ats32_market_trenches"),
        "blocks": ("movement", "trenches"),
        "family": "ATS 3.2 market_trenches",
        "source_paths": ("ats32/models.py", "ats32/build_features.py", "ats3/models.py", "ats2/quotes.py"),
    },
    "market_disruption": {
        "aliases": ("market_disruption", "ats33_market_disruption"),
        "blocks": ("movement", "disruption"),
        "family": "ATS 3.3 T1 market_disruption",
        "source_paths": ("ats33/models.py", "ats33/build_features.py", "ats3/models.py", "ats2/quotes.py"),
    },
    "market_agreement_only": {
        "aliases": ("market_agreement_only", "ats33_market_agreement_only"),
        "blocks": ("movement", "agreement"),
        "family": "ATS 3.3 T2 market_agreement_only",
        "source_paths": ("ats33/models.py", "ats3/models.py", "ats2/quotes.py"),
    },
    "path": {
        "aliases": ("path",),
        "blocks": ("movement", "path"),
        "family": "locked ATS 3.1 Path model (separate research only)",
        "source_paths": ("ats31/models.py", "ats3/models.py", "ats2/quotes.py"),
    },
}
ALIAS_TO_CANONICAL = {
    alias: canonical
    for canonical, spec in MODEL_SPECS.items()
    for alias in spec["aliases"]
}
LOCKED_THRESHOLDS = {
    "full_home_min": 0.5,
    "full_away_max": 0.5,
    "select_home_min": 0.55,
    "select_away_max": 0.45,
}


class PinError(ValueError):
    """Raised when a pinned source snapshot does not match its manifest."""


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_manifest():
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def verify_pin_manifest():
    """Verify every pinned snapshot and reference copy against manifest hashes."""
    manifest = load_manifest()
    failures = []
    checked = 0
    entries = []
    for section in (
        "upstream_entries",
        "week16_component_entries",
        "week16_reference_entries",
        "raw_team_stats_entries",
        "raw_player_stats_entries",
        "upstream_data_entries",
    ):
        entries.extend(manifest.get(section, []))
    for entry in entries:
        path = PACKAGE / entry["snapshot_path"]
        checked += 1
        if not path.is_file():
            failures.append({"id": entry.get("id", entry["snapshot_path"]), "error": "missing"})
            continue
        digest = sha256_file(path)
        size = path.stat().st_size
        if digest != entry["sha256"] or size != entry["bytes"]:
            failures.append({
                "id": entry.get("id", entry["snapshot_path"]),
                "error": "hash_or_size_mismatch",
                "expected_sha256": entry["sha256"],
                "actual_sha256": digest,
                "expected_bytes": entry["bytes"],
                "actual_bytes": size,
            })
    for key in ("historical_fixture",):
        ref = manifest[key]
        path = PACKAGE / ref["snapshot_path"]
        checked += 1
        if not path.is_file() or sha256_file(path) != ref["sha256"]:
            failures.append({"id": key, "error": "hash_mismatch_or_missing"})
    sched = manifest["schedule_reference"]
    path = PACKAGE / sched["snapshot_path"]
    checked += 1
    if not path.is_file() or sha256_file(path) != sched["sha256"]:
        failures.append({"id": "schedule_reference", "error": "hash_mismatch_or_missing"})
    return {
        "version": "ats391-pin-verification-1.1",
        "manifest_path": "pinned/manifest.json",
        "manifest_sha256": sha256_file(MANIFEST_PATH),
        "source_commit": manifest.get("source_commit", PIN_SOURCE_COMMIT),
        "checked": checked,
        "failures": failures,
        "all_ok": not failures,
        "models": list(MODELS),
        "path_model": PATH_MODEL,
        "modes": list(MODES),
        "all_models": list(ALL_MODELS),
        "thresholds": LOCKED_THRESHOLDS,
    }


def price_value(value):
    if isinstance(value, bool):
        raise ValueError("invalid American price")
    try:
        a = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid American price") from exc
    if not math.isfinite(a) or not a.is_integer() or abs(a) < 100:
        raise ValueError("invalid American price")
    return a


def breakeven(value):
    """Locked breakeven probability copied from ATS 2 quotes.py."""
    a = price_value(value)
    return -a / (100.0 - a) if a < 0 else 100.0 / (100.0 + a)


def candidate(p, home, away):
    """Locked ATS 2/3.3 selective rule. Strict inequalities are unchanged."""
    if p is None:
        return "PASS"
    home_price, away_price = price_value(home), price_value(away)
    if p > LOCKED_THRESHOLDS["select_home_min"] and p > breakeven(home_price):
        return "HOME"
    if p < LOCKED_THRESHOLDS["select_away_max"] and p < 1.0 - breakeven(away_price):
        return "AWAY"
    return "PASS"


def choose_side(p, mode, q):
    """Locked ATS 3.4/3.7 side rule. q=(market_line, home_price, away_price)."""
    if p is None:
        return "PASS"
    if mode == "full":
        if p > LOCKED_THRESHOLDS["full_home_min"]:
            return "HOME"
        if p < LOCKED_THRESHOLDS["full_away_max"]:
            return "AWAY"
        return "PASS"
    if mode != "select":
        raise ValueError("unknown mode " + str(mode))
    if q is None:
        return "PASS"
    return candidate(p, q[1], q[2])
