"""Fixed ATS 3.5 constants. ATS 3.4 protocol and models remain unchanged."""
from ats34.protocol import (
    BASELINE_MODEL,
    DEFAULT_COMPLETION_BUFFER_MINUTES,
    ET,
    EVIDENCE_CLASSES,
    MODES,
    SECONDARY_CHALLENGERS,
    SECONDARY_MODELS,
    START,
    freeze_utc,
    parse_utc,
    zulu,
)

VERSION = "ats35-1.0"
TSA_BINDING_VERSION = "ats35-tsa-binding-1.0"
CUSTODY_BUNDLE_VERSION = "ats35-custody-1.0"
TSA_SCHEME = "rfc3161"
MIN_TSA_AUTHORITIES = 2
MIN_TSA_OPERATORS = 2
MAX_CLOCK_SKEW_SECONDS = 300
WEEK16_SEASON = 2026
WEEK16 = 16
NO_BET = "NO BET"
