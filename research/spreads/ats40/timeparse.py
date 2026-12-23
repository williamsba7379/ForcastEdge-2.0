"""Strict UTC timestamp parsing for ATS 4.0.

Every UTC timestamp must include an explicit UTC offset or trailing Z. Naive
timestamps are rejected instead of being interpreted in the host local zone.
"""
from __future__ import annotations

from datetime import datetime, timezone


class TimestampError(ValueError):
    """Raised when a timestamp is missing, malformed or timezone-naive."""


def parse_utc(value):
    """Parse an ISO-8601 timestamp that has an explicit timezone offset."""
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise TimestampError("timezone-naive datetime rejected")
        return value.astimezone(timezone.utc)
    if isinstance(value, bool) or not isinstance(value, str):
        raise TimestampError("UTC timestamp must be a string with timezone offset")
    text = value.strip()
    if not text:
        raise TimestampError("empty timestamp rejected")
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise TimestampError("invalid UTC timestamp: " + str(value)) from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise TimestampError("timezone-naive timestamp rejected: " + str(value))
    return dt.astimezone(timezone.utc)


def zulu(dt):
    """Format a timezone-aware datetime or timestamp as canonical UTC."""
    dt = parse_utc(dt)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def validate_utc_fields(obj, label="document"):
    """Recursively reject timezone-naive values in keys ending with _utc.

    None values are skipped here; gates that require a timing field reject
    None explicitly. Any string/datetime in a *_utc field must carry an offset.
    """
    if isinstance(obj, dict):
        for key, value in obj.items():
            if isinstance(key, str) and key.endswith("_utc"):
                if value is None:
                    continue
                if isinstance(value, (str, datetime)):
                    parse_utc(value)
                elif isinstance(value, (dict, list)):
                    validate_utc_fields(value, label + "." + key)
                else:
                    raise TimestampError(
                        f"{label}.{key} must be a timestamp string or null")
            else:
                validate_utc_fields(value, label + "." + str(key))
    elif isinstance(obj, list):
        for idx, value in enumerate(obj):
            validate_utc_fields(value, f"{label}[{idx}]")
    return True
