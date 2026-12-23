"""Fixed ATS 3.8 hardening constants.

Research only, NO BET. Preserves the ATS 3.1-3.7 archive and 2027 protocol.
The human-review policy values are prospective verification-policy names for
a draft clarification; no default policy is assumed by the evaluator.
"""
from ats36 import protocol as p36

VERSION = "ats38-protocol-1.0"
NO_BET = p36.NO_BET
SEASON = p36.SEASON
WEEK = p36.WEEK

WINDOW_OPEN_UTC = p36.WINDOW_OPEN_UTC
CUTOFF_UTC = p36.CUTOFF_UTC
TARGET_COMPLETION_UTC = p36.TARGET_COMPLETION_UTC
FIRST_KICKOFF_UTC = p36.FIRST_KICKOFF_UTC
LAST_KICKOFF_UTC = p36.LAST_KICKOFF_UTC
EARLIEST_SCORE_CAPTURE_UTC = p36.EARLIEST_SCORE_CAPTURE_UTC
NO_2027 = True

PRIMARY_TIMESTAMP_PURPOSE = "PROSPECTIVE_PREDICTION_LOCK"
PATH_TIMESTAMP_PURPOSE = "PATH_RESEARCH_ARCHIVE_TIMESTAMP_PROOF_NOT_A_LOCK"
PATH_ARCHIVE_VERSION = "ats37-path-research-archive-1.0"
PATH_BINDING_VERSION = "ats37-path-archive-binding-1.0"
PATH_SHADOW_VERSION = "ats36-path-shadow-1.0"
PATH_BUNDLE_VERSION = "ats37-path-timestamp-bundle-1.0"
SECONDARY_BINDING_VERSION = "ats36-tsa-binding-1.0"
SECONDARY_BUNDLE_VERSION = "ats36-custody-bundle-1.0"
RESERVATION_VERSION = "ats36-reservation-1.0"

PATH_WARNING = (
    "SEPARATE PATH RESEARCH ARCHIVE ONLY. NO BET. NOT THE LOCKED ATS 3.4 "
    "SECONDARY ARCHIVE AND NOT INCLUDED IN GRADING. PRIMARY 2027 PROTOCOL "
    "PRESERVED AND NOT EVALUATED."
)
PATH_NOTE = (
    "Path research shadow archive only. Separate from the locked ATS 3.4 "
    "secondary archive. Path is not graded. Original 2027 protocol preserved."
)

# Human-review policy names. No implicit default: callers must choose one.
HUMAN_REVIEW_POLICY_REQUIRED = "HUMAN_REVIEW_REQUIRED"
HUMAN_REVIEW_POLICY_DISCLOSED_ABSENCE = "DISCLOSED_ABSENCE_ALLOWED"
HUMAN_REVIEW_POLICIES = (
    HUMAN_REVIEW_POLICY_REQUIRED,
    HUMAN_REVIEW_POLICY_DISCLOSED_ABSENCE,
)
HUMAN_REVIEW_POLICY_VERSION = "ats38-human-review-policy-1.0"
HUMAN_REVIEW_STATUS_PERFORMED = "PERFORMED"
HUMAN_REVIEW_STATUS_NOT_PERFORMED = "NOT_PERFORMED"

# Independent copy of the fixed locked model specification table from ATS 3.6.
# Source/protocol hashes are computed from source bytes, never taken from an
# evidence package's stored custody summary.
MODEL_SPECS = [
    {
        "model": "path",
        "spec": ["movement", "path"],
        "required_feature_blocks": ["core", "movement", "path"],
        "role": "research_shadow_only_original_2027_protocol_preserved",
        "version": "ats31_path_locked",
        "source_files": ["ats31/models.py", "ats3/models.py"],
        "protocol_file": "ats31/protocol_2027.md",
    },
    {
        "model": "movement",
        "spec": ["movement"],
        "required_feature_blocks": ["core", "movement"],
        "role": "secondary_baseline",
        "version": "ats34_fixed_secondary_set",
        "source_files": ["ats34/models.py", "ats33/models.py", "ats3/models.py"],
        "protocol_file": None,
    },
    {
        "model": "ats33_market_disruption",
        "spec": ["movement", "disruption"],
        "required_feature_blocks": ["core", "movement", "disruption"],
        "role": "secondary_challenger",
        "version": "ats33_fixed_preregistered",
        "source_files": ["ats34/models.py", "ats33/models.py", "ats3/models.py"],
        "protocol_file": None,
    },
    {
        "model": "ats33_market_agreement_only",
        "spec": ["movement", "agreement"],
        "required_feature_blocks": ["core", "movement", "agreement"],
        "role": "secondary_challenger",
        "version": "ats33_fixed_preregistered",
        "source_files": ["ats34/models.py", "ats33/models.py", "ats3/models.py"],
        "protocol_file": None,
    },
    {
        "model": "ats32_market_trenches",
        "spec": ["movement", "trenches"],
        "required_feature_blocks": ["core", "movement", "trenches"],
        "role": "secondary_challenger",
        "version": "ats32_fixed_locked",
        "source_files": ["ats34/models.py", "ats32/models.py", "ats3/models.py"],
        "protocol_file": None,
    },
]

LOCKED_PIPELINE_FILES = [
    "ats3/models.py",
    "ats31/models.py",
    "ats32/build_features.py",
    "ats33/build_features.py",
    "ats33/models.py",
    "ats34/models.py",
    "ats37/week16_build.py",
]

EXPECTED_LOCK_VERSION = "ats34-lock-1.0"
EXPECTED_PRIMARY_MODELS = [
    "movement",
    "ats33_market_disruption",
    "ats33_market_agreement_only",
    "ats32_market_trenches",
]
EXPECTED_EVIDENCE_CLASSES = [
    "defensive_disruption",
    "injury",
    "market",
    "offensive_line",
    "qb",
    "weather",
]
EXPECTED_MODES = ["full", "select"]
