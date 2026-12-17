#!/usr/bin/env python3
"""Preservation pins for Unified NFL Research Integration 4.2.

Checks exact calibrated engine, Select 2.4, Unified 4.0 scenario guard and
publication gate, Injury Intelligence 1.1 artifacts, and protected production
files. Nothing is changed by these checks.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict

REPO_ROOT = Path(__file__).resolve().parents[2]
PKG_ROOT = Path(__file__).resolve().parent
for rel in (
    "research/bfo-select-2.6",
    "research/bfo-engine-1.0",
    "scripts",
    "research/independent-audit",
    "research/selective-cohort-2.1",
    "research/causal-factor-attribution-2.3",
):
    path = str(REPO_ROOT / rel)
    if path not in sys.path:
        sys.path.insert(0, path)

from archive_base import ArchiveError, sha256_file  # noqa: E402

SOURCE_COMMITS = {
    "injury_intelligence_1_1": "18a013a3eac0b1cf87f32ccdebf817a5504e716c",
    "unified_research_4_0": "d2a3e400a928c6cb05db85c8e2668021c55c1d4c",
    "injury_base": "b5897ee21cb6bea4f7282cdafcd5ea0dc09c2784",
}
EXPECTED_CALIBRATION_PIN = "e29c296c8073b8ed20264070b249a3cb2f8f7b82449589844ce46a38bb38ca11"
EXPECTED_SELECT_2_4_SHA256 = "618e657e98978de15e7d82e63440547f15a8408c39e51c3b976ca8e087e63394"
EXPECTED_FILES = {
    "research/bfo-engine-1.0/live_predict.py": "b7ed2b1a97b0d61050fb9597c31b985b798563b5d6f75f7be2cdd0fae1c08e6a",
    "research/bfo-select-2.4/select.mjs": EXPECTED_SELECT_2_4_SHA256,
    "research/bfo-select-2.4/SHADOW.md": "62f7c8119f90771fac374de110736dd8756c916fa0764e4f37cf2882bd3c50f4",
    "research/bfo-select-2.4/validation.json": "816331bf1ad332cc1cdfc37642c144cb36b58f7bab936dbbede5dd7a0cdd85e7",
    "research/bfo-select-2.6/select_bridge.mjs": "f47f5030d72f8b86d372a3b03c4a1dc5bca664654bcb66b973929cdd078555d0",
    "research/unified-nfl-4.0/scenario.mjs": "87cf7dc94ba8fab8c550991abd47610c42735a7ae721ab8a7fd9195a9a5630f4",
    "research/unified-nfl-4.0/verification.json": "615f2b073c08ab4282754811bccd729aa3b8e2728f01eca4428ba33f21b2866d",
    "research/bfo-select-3.0/gate.mjs": "c2ddc39de301307c7fbcd0767210523d5dddfe23223515437887b48dd2986f3e",
    "research/bfo-select-3.0/gate-results.json": "b70767ae8d035a3d2e201f9c53d7471013022df2a2f9069316e5dca4eb5538d3",
    "research/injury-intelligence-1.1/data/week15_official_evidence.json": "de3cb5b38c4d2ce6793f635a6920832895dccfe604aa34f8d2576e36fa61979d",
    "research/injury-intelligence-1.1/inputs/bfo_week15_source.json": "0c23e8caa0b72fd333d655eda254fd41501f279fccd48d62f2159a863d907156",
    "research/injury-intelligence-1.1/inputs/bfo_week15_integrated.json": "3a936d4199404cac3bbda955394b8c92b7bf0d7f7c2d80482d66b11adf9c41dd",
}
PROTECTED_FILES = {
    "data/nfl-draft-picks.json": "677341b032e6191363327a7222953330cb673c35fe1c6efaebda9998164b3779",
    "data/model-c-qb-shadow.json": "0190ca82574b834efa0c10510f205c85b41d9393b99a0280b7dff6f7343e3061",
    "data/model-c-automated-draft.json": "eaebc0f868da2402025860be45eb1bc492a4706dd19415cd7792f7c7634a87bf",
    "data/four-model-head-to-head/2026-week-8.json": "c2c048593834e48a98435242400ccd51531bdb4f1582975e3d18e4d090653d5c",
    "data/model-c-week7-2026.json": "e76040b4fa2967a40f5541f67903c3852c75a487d09b717ffeae69960b2f1520",
    "data/original-forecastedge-week6-2026.json": "3e3af84025f6ce5b099a17e2ed54f0b68caac16fb8b32ae5b0ec743b2baf910f",
}
EXPECTED_ENGINE_MANIFEST_FILES = 33
EXPECTED_SELECTOR_FILES = {
    "research/bfo-select-2.4/select.mjs",
    "research/bfo-select-2.4/SHADOW.md",
    "research/bfo-select-2.4/validation.json",
}


def _check_map(mapping: Dict[str, str], errors: list[str], label: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for rel, expected in mapping.items():
        path = REPO_ROOT / rel
        actual = sha256_file(path) if path.exists() else None
        out[rel] = {"expected": expected, "actual": actual, "match": actual == expected}
        if actual != expected:
            errors.append(f"{label} hash mismatch: {rel}")
    return out


def verify_runtime_pins() -> Dict[str, Any]:
    """Verify every preservation pin. Raise ArchiveError on any mismatch."""
    import run_wednesday_bfo
    import audit_spec

    errors: list[str] = []
    files = _check_map(EXPECTED_FILES, errors, "preserved")
    protected = _check_map(PROTECTED_FILES, errors, "protected")

    # Verify calibration pin using the unchanged entry point and calibration artifact.
    calibration = run_wednesday_bfo.verify_calibration()
    if calibration.get("pin_sha256") != EXPECTED_CALIBRATION_PIN:
        errors.append("calibration pin mismatch")
    artifact = audit_spec.load_calibration(
        REPO_ROOT / "research" / "independent-audit" / "provenance" / "calibration.json"
    )
    canonical = audit_spec.canonical_calibration_hash(artifact)
    if canonical != EXPECTED_CALIBRATION_PIN:
        errors.append("calibration canonical hash mismatch")
    if artifact.get("fit_rows") != 0 or artifact.get("outcome_data_used_for_calibration") is not False:
        errors.append("calibration artifact lost zero-fit/no-outcome provenance")

    # Verify every engine manifest file exactly.
    manifest_path = REPO_ROOT / "research" / "bfo-engine-1.0" / "engine_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if len(manifest.get("files", [])) != EXPECTED_ENGINE_MANIFEST_FILES:
        errors.append("engine manifest file count changed")
    for entry in manifest.get("files", []):
        path = REPO_ROOT / entry["path"]
        actual = sha256_file(path) if path.exists() else None
        if actual != entry["sha256"]:
            errors.append(f"engine manifest hash mismatch: {entry['path']}")

    selector_meta = run_wednesday_bfo.select_2_4_metadata()
    if selector_meta.get("sha256") != EXPECTED_SELECT_2_4_SHA256:
        errors.append("Select 2.4 registered hash mismatch")

    if errors:
        raise ArchiveError("PRESERVATION_PIN_FAILED", "; ".join(errors[:8]))
    return {
        "verified": True,
        "source_commits": SOURCE_COMMITS,
        "calibration_pin_sha256": EXPECTED_CALIBRATION_PIN,
        "select_2_4_sha256": EXPECTED_SELECT_2_4_SHA256,
        "engine_manifest_files_verified": len(manifest.get("files", [])),
        "preserved_files": files,
        "protected_files": protected,
        "research_only": True,
        "wager": "NO BET",
    }


def verify_no_production_changes() -> Dict[str, Any]:
    """Verify protected files only; used by fast tests."""
    errors: list[str] = []
    protected = _check_map(PROTECTED_FILES, errors, "protected")
    if errors:
        raise ArchiveError("PROTECTED_FILE_CHANGED", "; ".join(errors))
    return {"verified": True, "protected_files": protected}
