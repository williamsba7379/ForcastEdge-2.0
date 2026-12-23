"""Fixed ATS 4.0 constants and week-specific protocol windows (NO BET).

Week 16 keeps the fixed ATS 3.6 values. Week 17 and Week 18 use the same
fixed ATS 3.4 freeze rule for publication cutoffs (Wednesday 11:00 America/
New_York), with the same 35h30m window and 30 minute target completion rule.
Their game kickoffs and grading deadlines come from the verified raw 2026
season Weeks 17-18 schedule captured in the Week 16 evidence package. Calendar
dates in 2027 are still season 2026 games; no 2027 season outcomes exist.
"""
from datetime import timedelta, timezone
from zoneinfo import ZoneInfo

from ats36 import protocol as p36
from ats39 import protocol as p39

VERSION = "ats40-protocol-1.0"
NO_BET = p39.NO_BET
SEASON = 2026
WEEK = 16
WEEKS = (16, 17, 18)
NO_2027 = True
NO_2027_SEASON_OUTCOMES = True
ORIGINAL_2027_PROTOCOL_PRESERVED = True

ET = ZoneInfo("America/New_York")
PRIMARY_TIMESTAMP_PURPOSE = p39.PRIMARY_TIMESTAMP_PURPOSE
PATH_TIMESTAMP_PURPOSE = p39.PATH_TIMESTAMP_PURPOSE
PATH_MODEL = p36.PATH_MODEL
SECONDARY_MODELS = p36.SECONDARY_MODELS
RESEARCH_MODELS = p36.RESEARCH_MODELS
MODES = p36.MODES
PATH_ARCHIVE_VERSION = p39.PATH_ARCHIVE_VERSION
PATH_BINDING_VERSION = p39.PATH_BINDING_VERSION
PATH_SHADOW_VERSION = p39.PATH_SHADOW_VERSION
PATH_BUNDLE_VERSION = p39.PATH_BUNDLE_VERSION
SECONDARY_BINDING_VERSION = p39.SECONDARY_BINDING_VERSION
SECONDARY_BUNDLE_VERSION = p39.SECONDARY_BUNDLE_VERSION
RESERVATION_VERSION = p39.RESERVATION_VERSION
PATH_WARNING = p39.PATH_WARNING
PATH_NOTE = p39.PATH_NOTE

HUMAN_REVIEW_POLICY = p39.HUMAN_REVIEW_POLICY
HUMAN_REVIEW_POLICY_VERSION = p39.HUMAN_REVIEW_POLICY_VERSION
HUMAN_REVIEW_POLICY_APPROVAL = p39.HUMAN_REVIEW_POLICY_APPROVAL
HUMAN_REVIEW_POLICY_APPROVED_DATE_UTC = p39.HUMAN_REVIEW_POLICY_APPROVED_DATE_UTC
APPLIES_PROSPECTIVELY_ONLY = True
RETROACTIVE_POLICY_APPLICATION = False
HUMAN_REVIEW_STATUS_PERFORMED = p39.HUMAN_REVIEW_STATUS_PERFORMED
HUMAN_REVIEW_STATUS_NOT_PERFORMED = p39.HUMAN_REVIEW_STATUS_NOT_PERFORMED

DEFAULT_COMPLETION_BUFFER_MINUTES = 195

# Fixed ATS 3.6 Week 16 values must remain unchanged.
_WEEK16 = {
    "season": 2026,
    "week": 16,
    "window_open_utc": "2026-12-22T04:30:00.000Z",
    "cutoff_utc": "2026-12-23T16:00:00.000Z",
    "target_completion_utc": "2026-12-23T15:30:00.000Z",
    "first_kickoff_utc": "2026-12-25T01:15:00.000Z",
    "last_kickoff_utc": "2026-12-29T01:15:00.000Z",
    "earliest_score_capture_utc": "2026-12-29T04:30:00.000Z",
    "schedule_source": "ATS 3.6 fixed Week 16 constants",
}

# Week 17-18 schedule facts from the verified raw 2026 season late snapshot:
# raw snapshot SHA-256 1c39c370bbccc067995f96afff6c0c52c4b9938c02fcf67de0bb5b4be8e696a8
# capture record SHA-256 41345320e91cdf438039e0e5c158b07df7a08c081371b9990607bb94d700b2b5
_WEEK17 = {
    "season": 2026,
    "week": 17,
    "window_open_utc": "2026-12-29T04:30:00.000Z",
    "cutoff_utc": "2026-12-30T16:00:00.000Z",
    "target_completion_utc": "2026-12-30T15:30:00.000Z",
    "first_kickoff_utc": "2027-01-01T01:15:00.000Z",
    "last_kickoff_utc": "2027-01-05T01:15:00.000Z",
    "earliest_score_capture_utc": "2027-01-05T04:30:00.000Z",
    "schedule_source": "verified raw 2026 season Week 17 snapshot",
    "gamedays": ("2026-12-31", "2027-01-03", "2027-01-04"),
}

_WEEK18 = {
    "season": 2026,
    "week": 18,
    "window_open_utc": "2027-01-05T04:30:00.000Z",
    "cutoff_utc": "2027-01-06T16:00:00.000Z",
    "target_completion_utc": "2027-01-06T15:30:00.000Z",
    "first_kickoff_utc": "2027-01-10T18:00:00.000Z",
    "last_kickoff_utc": "2027-01-10T18:00:00.000Z",
    "earliest_score_capture_utc": "2027-01-10T21:15:00.000Z",
    "schedule_source": "verified raw 2026 season Week 18 snapshot",
    "gamedays": ("2027-01-10",),
}

WEEK_CONFIGS = {16: _WEEK16, 17: _WEEK17, 18: _WEEK18}

# Week 16 compatibility aliases.
WINDOW_OPEN_UTC = _WEEK16["window_open_utc"]
CUTOFF_UTC = _WEEK16["cutoff_utc"]
TARGET_COMPLETION_UTC = _WEEK16["target_completion_utc"]
FIRST_KICKOFF_UTC = _WEEK16["first_kickoff_utc"]
LAST_KICKOFF_UTC = _WEEK16["last_kickoff_utc"]
EARLIEST_SCORE_CAPTURE_UTC = _WEEK16["earliest_score_capture_utc"]

MODEL_SPECS = p39.MODEL_SPECS
LOCKED_PIPELINE_FILES = p39.LOCKED_PIPELINE_FILES
EXPECTED_LOCK_VERSION = p39.EXPECTED_LOCK_VERSION
EXPECTED_PRIMARY_MODELS = p39.EXPECTED_PRIMARY_MODELS
EXPECTED_EVIDENCE_CLASSES = p39.EXPECTED_EVIDENCE_CLASSES
EXPECTED_MODES = p39.EXPECTED_MODES
FINDING_IDS = (
    "ATS39-01", "ATS39-02", "ATS39-03",
    "ATS39-04", "ATS39-05", "ATS39-06",
)


def _et_to_utc(text):
    from datetime import datetime
    return datetime.fromisoformat(text).astimezone(timezone.utc)


def week_config(season, week):
    """Return the fixed official config for 2026 Weeks 16-18 only."""
    if isinstance(season, bool) or isinstance(week, bool):
        raise ValueError("season and week must be integers")
    try:
        season, week = int(season), int(week)
    except (TypeError, ValueError) as exc:
        raise ValueError("season and week must be integers") from exc
    if season >= 2027:
        raise ValueError("ATS 4.0 must not operate on 2027 or later seasons")
    if season != SEASON:
        raise ValueError("ATS 4.0 only has fixed 2026 week configs")
    if week not in WEEK_CONFIGS:
        raise ValueError("no ATS 4.0 week config for week " + str(week))
    return dict(WEEK_CONFIGS[week])


def week_deadlines(season, week):
    """Return publication bounds and grading deadline for a fixed week."""
    cfg = week_config(season, week)
    return {
        "window_open_utc": cfg["window_open_utc"],
        "cutoff_utc": cfg["cutoff_utc"],
        "target_completion_utc": cfg["target_completion_utc"],
        "first_kickoff_utc": cfg["first_kickoff_utc"],
        "last_kickoff_utc": cfg["last_kickoff_utc"],
        "earliest_score_capture_utc": cfg["earliest_score_capture_utc"],
        "completion_buffer_minutes": DEFAULT_COMPLETION_BUFFER_MINUTES,
    }


def expected_week_game_prefix(season, week):
    cfg = week_config(season, week)
    return f"{int(cfg['season'])}_{int(cfg['week']):02d}_"


def _validate_configs():
    from ats40.timeparse import parse_utc, zulu
    for week, cfg in WEEK_CONFIGS.items():
        open_dt = parse_utc(cfg["window_open_utc"])
        cut_dt = parse_utc(cfg["cutoff_utc"])
        target_dt = parse_utc(cfg["target_completion_utc"])
        first_dt = parse_utc(cfg["first_kickoff_utc"])
        last_dt = parse_utc(cfg["last_kickoff_utc"])
        earliest = parse_utc(cfg["earliest_score_capture_utc"])
        assert target_dt < cut_dt and open_dt < target_dt
        assert cut_dt < first_dt <= last_dt
        assert earliest == last_dt + timedelta(
            minutes=DEFAULT_COMPLETION_BUFFER_MINUTES)
        assert zulu(target_dt) == cfg["target_completion_utc"]


_validate_configs()
