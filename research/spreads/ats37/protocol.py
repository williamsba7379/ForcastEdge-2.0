"""Fixed ATS 3.7 protocol constants.

Research only, NO BET. Preserves the locked ATS 3.1-3.6 algorithms, archive
format, grading, historical benchmarks and the original 2027 validation
protocol. ATS 3.7 adds strict operational gates, remote atomic reservation
testing, live remote timestamp verification and a separate Path research
archive. No 2027 outcomes are created or accessed.
"""
from ats36 import protocol as p36

VERSION = "ats37-protocol-1.0"
NO_BET = p36.NO_BET
SEASON = p36.SEASON
WEEK = p36.WEEK

ET = p36.ET
WINDOW_OPEN_ET = p36.WINDOW_OPEN_ET
CUTOFF_ET = p36.CUTOFF_ET
TARGET_COMPLETION_ET = p36.TARGET_COMPLETION_ET
WINDOW_OPEN_UTC = p36.WINDOW_OPEN_UTC
CUTOFF_UTC = p36.CUTOFF_UTC
TARGET_COMPLETION_UTC = p36.TARGET_COMPLETION_UTC
FIRST_KICKOFF_UTC = p36.FIRST_KICKOFF_UTC
LAST_KICKOFF_UTC = p36.LAST_KICKOFF_UTC
EARLIEST_SCORE_CAPTURE_UTC = p36.EARLIEST_SCORE_CAPTURE_UTC

SECONDARY_MODELS = p36.SECONDARY_MODELS
PATH_MODEL = p36.PATH_MODEL
RESEARCH_MODELS = p36.RESEARCH_MODELS
MODES = p36.MODES

MAX_CLOCK_SKEW_SECONDS = p36.MAX_CLOCK_SKEW_SECONDS
MIN_TSA_AUTHORITIES = p36.MIN_TSA_AUTHORITIES
MIN_TSA_OPERATORS = p36.MIN_TSA_OPERATORS

PATH_SHADOW_VERSION = p36.PATH_SHADOW_VERSION
PATH_ARCHIVE_VERSION = "ats37-path-research-archive-1.0"
PATH_BINDING_VERSION = "ats37-path-archive-binding-1.0"
PATH_TIMESTAMP_PURPOSE = "PATH_RESEARCH_ARCHIVE_TIMESTAMP_PROOF_NOT_A_LOCK"
REMOTE_TEST_REF_PREFIX = "refs/ats37-synthetic-tests"
REMOTE_RESERVATION_AUDIT_VERSION = "ats37-remote-reservation-audit-1.0"
REMOTE_AUDIT_NOTE = (
    "Synthetic isolated Git test refs only. Not a real Week 16 reservation, "
    "prediction lock, receipt bundle or grade. NO BET."
)
