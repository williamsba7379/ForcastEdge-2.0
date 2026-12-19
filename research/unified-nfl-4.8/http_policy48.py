#!/usr/bin/env python3
"""HTTP and RPC permission matrix for Unified NFL Research 4.8.

Research only. NO BET. Reuses the unchanged 4.7 gateway, header, route and
HMAC checks and adds only the worker-only 4.8 persisted-input and binding RPCs.
"""
from __future__ import annotations

from pathlib import Path
import sys
from typing import Any, Dict

PKG = Path(__file__).resolve().parent
BASE47 = PKG.parent / "unified-nfl-4.7"
if str(BASE47) not in sys.path:
    sys.path.insert(0, str(BASE47))

import http_policy as policy47  # noqa: E402
from archive_base import ArchiveError  # noqa: E402

WORKER_ROLE = policy47.WORKER_ROLE
ENQUEUER_ROLE = policy47.ENQUEUER_ROLE
WORKER_RPCS_48 = frozenset({
    "record_research_input",
    "seal_research_bundle",
    "get_research_bundle",
    "get_research_binding",
})
WORKER_RPCS = policy47.WORKER_RPCS | WORKER_RPCS_48
ENQUEUER_RPCS = policy47.ENQUEUER_RPCS
RPC_MATRIX: Dict[str, frozenset] = {
    WORKER_ROLE: WORKER_RPCS,
    ENQUEUER_ROLE: ENQUEUER_RPCS,
}
ALL_RPCS = WORKER_RPCS | ENQUEUER_RPCS

validate_research_jwt = policy47.validate_research_jwt
validate_publishable_key = policy47.validate_publishable_key
build_archive_headers = policy47.build_archive_headers
route_policy = policy47.route_policy
verify_tick_request = policy47.verify_tick_request
health_payload = policy47.health_payload
assert_health_safe = policy47.assert_health_safe


def rpc_allowed(role: str, rpc: str) -> bool:
    return rpc in RPC_MATRIX.get(role, frozenset())


def check_rpc_allowed(role: str, rpc: str) -> None:
    if role not in RPC_MATRIX:
        raise ArchiveError("HTTP_ROLE_FORBIDDEN", f"role {role} is not allowed")
    if rpc not in ALL_RPCS:
        raise ArchiveError("HTTP_RPC_UNKNOWN", f"RPC {rpc} is not in the research archive")
    if rpc not in RPC_MATRIX[role]:
        raise ArchiveError("HTTP_RPC_FORBIDDEN", f"role {role} cannot call {rpc}")
