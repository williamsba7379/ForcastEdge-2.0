"""Fixed constants and time helpers for ATS 3.4 prospective infrastructure."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

VERSION = "ats34-1.0"
ET = ZoneInfo("America/New_York")
START = {2023: 6, 2024: 4, 2025: 3, 2026: 9}

SECONDARY_MODELS = (
    "movement",
    "ats33_market_disruption",
    "ats33_market_agreement_only",
    "ats32_market_trenches",
)
BASELINE_MODEL = "movement"
SECONDARY_CHALLENGERS = (
    "ats33_market_disruption",
    "ats33_market_agreement_only",
    "ats32_market_trenches",
)
MODES = ("full", "select")
EVIDENCE_CLASSES = (
    "qb",
    "injury",
    "offensive_line",
    "defensive_disruption",
    "weather",
    "market",
)
DEFAULT_COMPLETION_BUFFER_MINUTES = 195


def parse_utc(value):
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError("timestamp must include UTC offset")
        return value.astimezone(timezone.utc)
    if not isinstance(value, str):
        raise ValueError("UTC timestamp must be a string or datetime")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        raise ValueError("timestamp must include UTC offset")
    return dt.astimezone(timezone.utc)


def zulu(dt):
    dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def freeze_utc(season, week):
    season, week = int(season), int(week)
    if season >= 2027:
        raise ValueError("ATS 3.4 does not operate on 2027 or later")
    if season not in START:
        raise ValueError("unknown season freeze rule")
    if not 1 <= week <= 18:
        raise ValueError("week outside regular season")
    freeze = datetime(season, 9, START[season], 11, tzinfo=ET) + timedelta(weeks=week - 1)
    return freeze.astimezone(timezone.utc)
