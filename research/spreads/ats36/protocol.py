"""ATS 3.6 fixed protocol constants.

Research only, NO BET. Preserves the locked ATS 3.1-3.5 algorithms, archive
format, grading and original 2027 validation protocol. Adds complete-archive
binding, TSA fallback, atomic first-lock reservations and Week 16 execution
readiness. No 2027 outcomes are created or accessed.
"""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from ats34.protocol import parse_utc, zulu

VERSION = "ats36-protocol-1.0"
NO_BET = "NO BET"
SEASON = 2026
WEEK = 16

# Official ATS Week 16 window (America/New_York, EST in December).
ET = ZoneInfo("America/New_York")
WINDOW_OPEN_ET = "2026-12-21T23:30:00-05:00"   # Dec 21 11:30 PM Eastern
CUTOFF_ET = "2026-12-23T11:00:00-05:00"        # Dec 23 11:00 AM Eastern
TARGET_COMPLETION_ET = "2026-12-23T10:30:00-05:00"  # Dec 23 10:30 AM Eastern
WINDOW_OPEN_UTC = "2026-12-22T04:30:00.000Z"
CUTOFF_UTC = "2026-12-23T16:00:00.000Z"
TARGET_COMPLETION_UTC = "2026-12-23T15:30:00.000Z"
FIRST_KICKOFF_UTC = "2026-12-25T01:15:00.000Z"
LAST_KICKOFF_UTC = "2026-12-29T01:15:00.000Z"
EARLIEST_SCORE_CAPTURE_UTC = "2026-12-29T04:30:00.000Z"

SECONDARY_MODELS = (
    "movement",
    "ats33_market_disruption",
    "ats33_market_agreement_only",
    "ats32_market_trenches",
)
PATH_MODEL = "path"
RESEARCH_MODELS = (PATH_MODEL,) + SECONDARY_MODELS
MODES = ("full", "select")


def _et_to_utc(value):
    return datetime.fromisoformat(value).astimezone(timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.") + "000Z"


# Cross-check fixed UTC constants against Eastern wall-clock rules.
assert _et_to_utc(WINDOW_OPEN_ET) == WINDOW_OPEN_UTC
assert _et_to_utc(CUTOFF_ET) == CUTOFF_UTC
assert _et_to_utc(TARGET_COMPLETION_ET) == TARGET_COMPLETION_UTC

BINDING_VERSION = "ats36-tsa-binding-1.0"
BUNDLE_VERSION = "ats36-custody-bundle-1.0"
PATH_SHADOW_VERSION = "ats36-path-shadow-1.0"
RESERVATION_VERSION = "ats36-reservation-1.0"
PROBE_BINDING_VERSION = "ats36-tsa-binding-1.0"
MIN_TSA_AUTHORITIES = 2
MIN_TSA_OPERATORS = 2
MAX_CLOCK_SKEW_SECONDS = 300

MODEL_SPECS = {
    "path": {
        "spec": ("movement", "path"),
        "required_feature_blocks": ("core", "movement", "path"),
        "source_files": ("ats31/models.py", "ats3/models.py"),
        "protocol_file": "ats31/protocol_2027.md",
        "role": "research_shadow_only_original_2027_protocol_preserved",
        "version": "ats31_path_locked",
    },
    "movement": {
        "spec": ("movement",),
        "required_feature_blocks": ("core", "movement"),
        "source_files": ("ats34/models.py", "ats33/models.py", "ats3/models.py"),
        "role": "secondary_baseline",
        "version": "ats34_fixed_secondary_set",
    },
    "ats33_market_disruption": {
        "spec": ("movement", "disruption"),
        "required_feature_blocks": ("core", "movement", "disruption"),
        "source_files": ("ats34/models.py", "ats33/models.py", "ats3/models.py"),
        "role": "secondary_challenger",
        "version": "ats33_fixed_preregistered",
    },
    "ats33_market_agreement_only": {
        "spec": ("movement", "agreement"),
        "required_feature_blocks": ("core", "movement", "agreement"),
        "source_files": ("ats34/models.py", "ats33/models.py", "ats3/models.py"),
        "role": "secondary_challenger",
        "version": "ats33_fixed_preregistered",
    },
    "ats32_market_trenches": {
        "spec": ("movement", "trenches"),
        "required_feature_blocks": ("core", "movement", "trenches"),
        "source_files": ("ats34/models.py", "ats32/models.py", "ats3/models.py"),
        "role": "secondary_challenger",
        "version": "ats32_fixed_locked",
    },
}
