"""Trusted current-time sampling and publication deadline rechecks.

Publication must not rely only on a caller-supplied timestamp captured before
network work. The operational path re-samples the trusted clock after
reservation and after TSA network issuance, and again immediately before any
immutable file is written.
"""
from __future__ import annotations

from datetime import datetime, timezone

from ats40.timeparse import TimestampError, parse_utc, zulu


class TrustedTimeError(ValueError):
    """Raised when a trusted time sample is missing, naive or out of window."""


def system_clock():
    """Return the system UTC clock as a timezone-aware datetime."""
    return datetime.now(timezone.utc)


def sample_trusted_time(clock=None, label="trusted_clock"):
    """Sample a trusted clock and return a timezone-aware UTC datetime."""
    source = clock if clock is not None else system_clock
    if not callable(source):
        raise TrustedTimeError(label + ": trusted clock must be callable")
    try:
        raw = source()
    except Exception as exc:
        raise TrustedTimeError(label + ": trusted clock failed: " + str(exc)) from exc
    try:
        return parse_utc(raw)
    except TimestampError as exc:
        raise TrustedTimeError(label + ": " + str(exc)) from exc


def validate_publication_instant(now_dt, *, locked_at_utc, window_open_utc,
                                 cutoff_utc, label="publication"):
    """Fail closed unless a fresh trusted time is inside the fixed window."""
    try:
        now = parse_utc(now_dt)
        locked = parse_utc(locked_at_utc)
        open_dt = parse_utc(window_open_utc)
        cutoff = parse_utc(cutoff_utc)
    except TimestampError as exc:
        raise TrustedTimeError(label + " trusted time rejected: " + str(exc)) from exc
    if now < open_dt:
        raise TrustedTimeError(label + ": trusted time is before window open")
    if now < locked:
        raise TrustedTimeError(label + ": trusted time is before locked_at_utc")
    if now >= cutoff:
        raise TrustedTimeError(
            label + ": trusted time crossed the hard cutoff; deadline expired")
    return zulu(now)
