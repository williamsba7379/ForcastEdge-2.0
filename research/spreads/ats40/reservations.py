"""Reservation registry requirements for ATS 4.0 official publication.

Official publication must use a shared remote atomic registry (create-only Git
ref push). A host-local filesystem registry is allowed only for explicitly
marked synthetic rehearsals and tests.
"""
from __future__ import annotations

from ats36 import reservation


class ReservationPolicyError(ValueError):
    """Raised when a publication reservation registry is not acceptable."""


def registry_kind(registry):
    if isinstance(registry, reservation.GitRefReservationRegistry):
        return "git-ref-remote-atomic"
    if isinstance(registry, reservation.LocalFileRegistry):
        return "local-file-not-remote"
    return "unknown-" + type(registry).__name__


def is_shared_remote_atomic(registry):
    return (isinstance(registry, reservation.GitRefReservationRegistry) and
            bool(getattr(registry, "remote", None)) and
            callable(getattr(registry, "reserve", None)))


def require_reservation_registry(registry, *, official, label="publication"):
    """Require a shared remote atomic registry for all official publication."""
    if registry is None:
        raise ReservationPolicyError(label + ": atomic reservation registry is required")
    kind = registry_kind(registry)
    if official and not is_shared_remote_atomic(registry):
        raise ReservationPolicyError(
            label + ": official publication requires a shared remote atomic "
            "reservation registry (GitRefReservationRegistry); got " + kind)
    remote = getattr(registry, "remote", None) if is_shared_remote_atomic(registry) else None
    return {
        "version": "ats40-reservation-policy-1.0",
        "official": bool(official),
        "registry_kind": kind,
        "shared_remote_atomic": bool(is_shared_remote_atomic(registry)),
        "remote": remote,
        "official_requires_shared_remote_atomic": True,
        "local_registry_allowed_for_synthetic_only": True,
    }
