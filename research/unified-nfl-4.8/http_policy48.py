#!/usr/bin/env python3
"""HTTP and RPC permission matrix for Unified NFL Research 4.8.

Research only. NO BET. Reuses the unchanged 4.7 gateway, header, route and
HMAC checks and splits acquisition/signing (intake) from publication:

  * bfo_research_intake    - claims, records signed pre-freeze inputs/evidence
                             and seals bundles. It cannot archive cards.
  * bfo_research_publisher - publication-only: claims, reads bundles/bindings,
                             archives cards and reads evidence. It cannot record
                             inputs, record evidence or seal bundles.
  * bfo_research_worker    - legacy name treated as publication-only.
  * bfo_research_enqueuer  - unchanged 4.5/4.7 enqueue role.
"""
from __future__ import annotations

from pathlib import Path
import sys
from typing import Any, Dict, Optional, Sequence

PKG = Path(__file__).resolve().parent
BASE47 = PKG.parent / "unified-nfl-4.7"
if str(BASE47) not in sys.path:
    sys.path.insert(0, str(BASE47))

import http_policy as policy47  # noqa: E402
from archive_base import ArchiveError  # noqa: E402

PUBLISHER_ROLE = "bfo_research_publisher"
INTAKE_ROLE = "bfo_research_intake"
LEGACY_WORKER_ROLE = policy47.WORKER_ROLE
WORKER_ROLE = PUBLISHER_ROLE
ENQUEUER_ROLE = policy47.ENQUEUER_ROLE
SCHEMA_DEFAULT = policy47.SCHEMA_DEFAULT

INTAKE_RPCS_48 = frozenset({
    "record_research_input",
    "seal_research_bundle",
    "get_research_bundle",
    "get_research_binding",
})
INTAKE_RPCS = frozenset({
    "claim_research_job", "claim_research_job_by_id",
    "record_research_evidence", "record_research_input",
    "seal_research_bundle", "get_research_bundle", "get_research_binding",
    "get_research_evidence", "research_server_time",
    "staging_selfcheck", "scheduler_selfcheck", "block_research_job",
})
PUBLISHER_RPCS = frozenset({
    "archive_research_card", "block_research_job",
    "claim_research_job", "claim_research_job_by_id",
    "get_research_binding", "get_research_bundle", "get_research_evidence",
    "get_research_receipt", "record_research_supplement",
    "research_server_time", "scheduler_selfcheck", "staging_selfcheck",
})
PUBLICATION_RPCS = PUBLISHER_RPCS
WORKER_RPCS = PUBLICATION_RPCS
WORKER_RPCS_48 = INTAKE_RPCS_48
ENQUEUER_RPCS = policy47.ENQUEUER_RPCS
RPC_MATRIX: Dict[str, frozenset] = {
    PUBLISHER_ROLE: PUBLISHER_RPCS,
    INTAKE_ROLE: INTAKE_RPCS,
    LEGACY_WORKER_ROLE: PUBLISHER_RPCS,
    ENQUEUER_ROLE: ENQUEUER_RPCS,
}
ALL_RPCS = PUBLISHER_RPCS | INTAKE_RPCS | ENQUEUER_RPCS

validate_publishable_key = policy47.validate_publishable_key
route_policy = policy47.route_policy
verify_tick_request = policy47.verify_tick_request
health_payload = policy47.health_payload
assert_health_safe = policy47.assert_health_safe


def normalize_role(role: Optional[str]) -> Optional[str]:
    if role is None:
        return None
    value = str(role).strip()
    aliases = {
        "publisher": PUBLISHER_ROLE,
        "publication": PUBLISHER_ROLE,
        "intake": INTAKE_ROLE,
        "signer": INTAKE_ROLE,
    }
    return aliases.get(value, value)


def validate_research_jwt(token: str, expected_role: str) -> str:
    """Require a restricted JWT whose role exactly matches the split 4.8 role."""
    expected = normalize_role(expected_role)
    if expected not in RPC_MATRIX:
        raise ArchiveError("HTTP_ROLE_UNKNOWN", f"unknown research role {expected}")
    role = policy47.decode_jwt_role(token)
    if role in policy47.FORBIDDEN_ROLES:
        raise ArchiveError(
            "HTTP_ROLE_FORBIDDEN",
            f"role {role} is not allowed; restricted role {expected} required",
        )
    if role != expected:
        raise ArchiveError(
            "HTTP_ROLE_FORBIDDEN",
            f"JWT role {role} cannot act as {expected}",
        )
    return role


def build_archive_headers(publishable_key: str, token: str, expected_role: str, *,
                          restricted_keys: Sequence[str] = (),
                          schema: str = SCHEMA_DEFAULT) -> Dict[str, str]:
    if schema != SCHEMA_DEFAULT:
        raise ArchiveError("ARCHIVE_CONFIG", f"archive schema must be {SCHEMA_DEFAULT}")
    validate_research_jwt(token, expected_role)
    public_key = validate_publishable_key(
        publishable_key, restricted_keys=tuple(restricted_keys) + (token,),
    )
    return {
        "apikey": public_key,
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Accept-Profile": schema,
        "Content-Profile": schema,
        "User-Agent": "ForecastEdge-Unified-Research-4.8",
    }


def rpc_allowed(role: str, rpc: str) -> bool:
    return rpc in RPC_MATRIX.get(normalize_role(role), frozenset())


def check_rpc_allowed(role: str, rpc: str) -> None:
    role = normalize_role(role)
    if role not in RPC_MATRIX:
        raise ArchiveError("HTTP_ROLE_FORBIDDEN", f"role {role} is not allowed")
    if rpc not in ALL_RPCS:
        raise ArchiveError("HTTP_RPC_UNKNOWN", f"RPC {rpc} is not in the research archive")
    if rpc not in RPC_MATRIX[role]:
        raise ArchiveError("HTTP_RPC_FORBIDDEN", f"role {role} cannot call {rpc}")
