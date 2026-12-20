#!/usr/bin/env python3
"""First-lock reservation fields for Pareto 3.2.

The old local filesystem reservation primitive is disabled. Production
first-lock protection is the atomic unique (season, week) insert in the
isolated Supabase pareto32_custody schema through SupabaseCustodyStore.
This module only derives deterministic attempt IDs and RPC reservation fields.

Research only. NO BET.
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from typing import Any, Dict

_ROOT = Path(__file__).resolve().parents[1]
_PARETO31 = _ROOT / "pareto31"
if str(_PARETO31) not in sys.path:
    sys.path.insert(0, str(_PARETO31))

import timestamp_custody as tc

PROTOCOL = "pareto32-first-lock-v1"


class LegacyLocalFirstLockDisabled(ValueError):
    """Raised if any caller tries to use a local-only reservation."""

    code = "LEGACY_LOCAL_FIRST_LOCK_DISABLED"


def _legacy_disabled(*_args, **_kwargs):
    raise LegacyLocalFirstLockDisabled(
        f"{LegacyLocalFirstLockDisabled.code}: local filesystem reservations are disabled; "
        "use SupabaseCustodyStore against the pareto32_custody schema"
    )


# Explicit compatibility names: none of these may create a local reservation.
reserve = _legacy_disabled
require = _legacy_disabled
reserve_binding = _legacy_disabled
require_binding = _legacy_disabled


def attempt_id(binding_sha256: str, execution_commit: str) -> str:
    """Stable attempt ID over the exact binding SHA and execution commit."""
    if not isinstance(binding_sha256, str) or not tc.is_hex(binding_sha256, 64):
        raise ValueError("binding_sha256 must be lowercase 64-character hex")
    if not isinstance(execution_commit, str) or not tc.is_hex(execution_commit, 40):
        raise ValueError("execution_commit must be lowercase 40-character hex")
    return hashlib.sha256(
        f"{PROTOCOL}:{binding_sha256}:{execution_commit}".encode("utf-8")
    ).hexdigest()


def reservation_fields(binding: Dict[str, Any], binding_sha256: str,
                       execution_commit: str) -> Dict[str, Any]:
    """Return exact RPC fields for a validated Pareto 3.1 binding."""
    tc.validate_binding(binding)
    if binding["execution_commit"] != execution_commit:
        raise ValueError("execution commit differs from binding")
    return {
        "season": binding["season"],
        "week": binding["week"],
        "attempt_id": attempt_id(binding_sha256, execution_commit),
        "binding_sha256": binding_sha256,
        "canonical_digest": binding["canonical_digest"],
        "lock_sha256": binding["lock_sha256"],
        "execution_commit": binding["execution_commit"],
        "source_manifest_sha256": binding["source_manifest_sha256"],
        "snapshot_bundle_sha256": binding["snapshot_bundle_sha256"],
        "locked_at": binding["locked"],
        "cutoff_at": binding["cutoff"],
        "collector": binding["collector"],
    }
