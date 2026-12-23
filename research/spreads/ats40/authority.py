"""Shared pinned-authority checks for ATS 4.0 primary and Path publication.

Primary publication and Path publication must enforce the identical authority
set, operator, endpoint and pinned root rules. No endpoint override is allowed
for a pinned authority.
"""
from __future__ import annotations

import re

from ats40.timeparse import TimestampError

HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
ANCHOR_FIELDS = ("authority_id", "operator", "endpoint", "root_der_sha256")


class AuthorityError(ValueError):
    """Raised when pinned authority or anchor metadata fail closed."""


def _hex64(value):
    return isinstance(value, str) and bool(HEX64_RE.match(value))


def validate_anchor_map(anchors, label="authority"):
    """Validate the complete anchor shape used by both publication paths."""
    if not isinstance(anchors, dict) or not anchors:
        raise AuthorityError(label + ": pinned anchors mapping is required")
    out = {}
    for aid, anchor in anchors.items():
        if not isinstance(aid, str) or not aid:
            raise AuthorityError(label + ": anchor authority id must be non-empty")
        if not isinstance(anchor, dict):
            raise AuthorityError(label + ": anchor must be an object for " + str(aid))
        if anchor.get("authority_id") != aid:
            raise AuthorityError(
                label + ": anchor authority_id mismatch for " + str(aid))
        if not isinstance(anchor.get("operator"), str) or not anchor["operator"].strip():
            raise AuthorityError(label + ": anchor operator missing for " + str(aid))
        endpoint = anchor.get("endpoint")
        if not isinstance(endpoint, str) or not endpoint.startswith(("https://", "http://")):
            raise AuthorityError(label + ": anchor endpoint invalid for " + str(aid))
        if not _hex64(anchor.get("root_der_sha256")):
            raise AuthorityError(label + ": anchor root_der_sha256 invalid for " + str(aid))
        out[aid] = {field: anchor[field] for field in ANCHOR_FIELDS}
    return out


def validate_endpoint_overrides(endpoints, anchors, label="authority"):
    """Reject any endpoint override that differs from the pinned endpoint."""
    if endpoints is None:
        return {}
    if not isinstance(endpoints, dict):
        raise AuthorityError(label + ": endpoints override must be an object")
    validated = validate_anchor_map(anchors, label)
    for aid, endpoint in endpoints.items():
        if aid not in validated:
            raise AuthorityError(label + ": endpoint override for unpinned authority " + str(aid))
        if endpoint != validated[aid]["endpoint"]:
            raise AuthorityError(
                label + ": endpoint override rejected for pinned authority " + str(aid))
    return dict(endpoints)


def validate_production_anchors(anchors, production_anchors, label="authority"):
    """Require exact pinned authority, operator, endpoint and root matches."""
    provided = validate_anchor_map(anchors, label)
    production = validate_anchor_map(production_anchors, label + ".production")
    if set(provided) != set(production):
        raise AuthorityError(
            label + ": pinned authority set mismatch; required exactly " +
            ",".join(sorted(production)))
    for aid in sorted(production):
        for field in ANCHOR_FIELDS:
            if provided[aid][field] != production[aid][field]:
                raise AuthorityError(
                    f"{label}: pinned anchor mismatch for {aid}: {field}")
    return provided


def validate_pinned_anchors(anchors, *, official, production_anchors=None,
                            endpoints=None, label="publication"):
    """Single shared anchor gate for primary and Path publication."""
    validated = validate_anchor_map(anchors, label)
    validate_endpoint_overrides(endpoints, anchors, label)
    if official:
        if production_anchors is None:
            raise AuthorityError(
                label + ": official publication requires pinned production anchors")
        validated = validate_production_anchors(
            anchors, production_anchors, label)
    return {
        "version": "ats40-pinned-authority-check-1.0",
        "official": bool(official),
        "authorities": sorted(validated),
        "operators": {aid: validated[aid]["operator"] for aid in sorted(validated)},
        "endpoints": {aid: validated[aid]["endpoint"] for aid in sorted(validated)},
        "roots": {aid: validated[aid]["root_der_sha256"] for aid in sorted(validated)},
        "identical_primary_and_path_checks": True,
        "endpoint_override_allowed": False,
        "human_review_implied": False,
    }
