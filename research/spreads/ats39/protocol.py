"""Fixed constants, scope checks and UTC time helpers for ATS 3.9.2.

Research only. NO BET. Season 2026 Weeks 17-18 only. January 2027 calendar
kickoffs in 2026 Week 18 are allowed. Season 2027 and later are rejected.
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ATS_VERSION = "3.9.2"
BASE_AUDIT_COMMIT = "dba4db99c1c19fc6b2156dbd0914697096928c11"
WEEK16_COMPONENT_COMMIT = "28c007ac5ae9c0fb5e901fb0074e9e961581b441"
PIN_SOURCE_COMMIT = "56172bc365918d6ad22f077d93dd3721d8e86c8e"
SEASON = 2026
WEEKS = (17, 18)
MODELS = (
    "movement",
    "market_trenches",
    "market_disruption",
    "market_agreement_only",
)
PATH_MODEL = "path"
ALL_MODELS = MODELS + (PATH_MODEL,)
MODES = ("full", "select")
STATUS_NO_BET = "NO BET"
NO_2027 = True
RESEARCH_ONLY = True
PATH_SEPARATE = True
COMPLETION_BUFFER_MINUTES = 195

ET = ZoneInfo("America/New_York")
FREEZE_START = {2026: 9}

# Exact cutoffs from the ATS 3.8 observation protocol and ATS 3.7 Week 16 rule.
CUTOFFS_UTC = {
    17: "2026-12-30T16:00:00.000Z",
    18: "2027-01-06T16:00:00.000Z",
}

FROZEN_OUTPUT_VERSION = "ats391-frozen-output-1.1"
FROZEN_INPUT_VERSION = "ats391-frozen-model-outputs-input-1.1"
MARKET_VERSION = "ats391-market-snapshot-1.1"
FEATURE_VERSION = "ats391-feature-rows-1.1"
MODEL_RUNNER_VERSION = "ats391-model-runner-1.1"
CAPTURE_MANIFEST_VERSION = "ats391-capture-manifest-1.1"
GRADE_VERSION = "ats391-grade-1.1"
REPORT_VERSION = "ats391-report-1.1"
OBSERVATION_VERSION = "ats391-pressure-reversal-observation-1.0"
MARKET_ROLES = ("monday", "early", "late")
REQUIRED_MARKET_TIMESTAMP_FIELD = "captured_at_utc"


class ProtocolError(ValueError):
    """Raised when scope, timing or preservation rules fail closed."""


def parse_utc(value):
    """Parse an ISO-8601 timestamp that must include a UTC offset."""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ProtocolError("timestamp must include a UTC offset")
        return value.astimezone(timezone.utc)
    if not isinstance(value, str):
        raise ProtocolError("UTC timestamp must be a string or datetime")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ProtocolError("invalid ISO-8601 timestamp: " + str(value)) from exc
    if dt.tzinfo is None:
        raise ProtocolError("timestamp must include a UTC offset")
    return dt.astimezone(timezone.utc)


def zulu(dt):
    """Format a datetime as UTC with milliseconds and Z."""
    dt = parse_utc(dt)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def validate_scope(season, week):
    """Allow only season 2026 Weeks 17-18. Reject season 2027 or later."""
    if isinstance(season, bool) or not isinstance(season, int) or season != SEASON:
        raise ProtocolError("ATS 3.9 operates only on season 2026")
    if isinstance(week, bool) or not isinstance(week, int) or week not in WEEKS:
        raise ProtocolError("ATS 3.9 operates only on Weeks 17 and 18")
    return SEASON, week


def freeze_utc(season, week):
    """Return the original Wednesday 11:00 America/New_York cutoff in UTC."""
    validate_scope(season, week)
    # Recompute from the locked ATS freeze formula and compare with fixed string.
    # September 9, 2026 11:00 America/New_York plus (week - 1) weeks.
    freeze_local = datetime(
        season, 9, FREEZE_START[season], 11, tzinfo=ET
    ) + timedelta(weeks=week - 1)
    computed = freeze_local.astimezone(timezone.utc)
    fixed = parse_utc(CUTOFFS_UTC[week])
    if zulu(computed) != zulu(fixed):
        raise ProtocolError("freeze rule and fixed cutoff disagree")
    return fixed


def cutoff_utc(season, week):
    return freeze_utc(season, week)


def completion_ready_utc(last_kickoff_utc):
    """Earliest safe completion time: last kickoff plus 195 minutes."""
    return parse_utc(last_kickoff_utc) + timedelta(minutes=COMPLETION_BUFFER_MINUTES)
