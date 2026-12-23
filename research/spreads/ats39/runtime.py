"""Prospective ATS 3.9 runtime gates (research only, NO BET).

These gates use the same approved Option B evaluator as ATS 3.9 verification.
Disclosed human-review absence is accepted without implying human review;
independent timestamp proof, NO BET, no-2027 handling and no retrospective or
early grading remain mandatory. They do not change ATS 3.7 Week 16 history.
"""
from datetime import datetime, timezone

from ats39 import policy
from ats39 import protocol as p39


class RuntimeGateError(ValueError):
    """Raised when an ATS 3.9 runtime gate fails closed."""


def parse_utc(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone.utc)
    except (TypeError, ValueError) as exc:
        raise RuntimeGateError("invalid UTC timestamp: " + str(value)) from exc


def require(condition, message):
    if not condition:
        raise RuntimeGateError(str(message))


def human_review_gate(subject, label="document"):
    try:
        return policy.evaluate_human_review(subject)
    except policy.HumanReviewPolicyError as exc:
        raise RuntimeGateError(label + ": " + str(exc)) from exc


def publication_gate(document, *, season=None, now_utc=None, locked_at_utc=None,
                     window_open_utc=None, cutoff_utc=None, label="publication"):
    """Gate new ATS 3.9 publication bundles; fail closed on policy/window issues."""
    require(isinstance(document, dict), label + " must be an object")
    require(document.get("no_bet") == p39.NO_BET, label + " must be NO BET")
    require(document.get("research_only") is True, label + " must be research_only")
    require(document.get("no_2027") is True, label + " must preserve no_2027")
    require(document.get("independent_timestamp_proof") is True,
            label + " requires independent timestamp proof")
    require(document.get("retrospective_policy_application") is not True,
            label + " must not apply policy retrospectively")
    require(document.get("deadline_extension") is not True,
            label + " must not extend deadlines")
    if season is not None:
        require(int(season) < 2027, label + " must not create or grade 2027 outcomes")
    disclosure = human_review_gate(document, label)
    now = parse_utc(now_utc) if now_utc is not None else None
    open_dt = parse_utc(window_open_utc) if window_open_utc is not None else None
    cut_dt = parse_utc(cutoff_utc) if cutoff_utc is not None else None
    if locked_at_utc is not None:
        locked = parse_utc(locked_at_utc)
        if open_dt is not None:
            require(locked >= open_dt, label + " locked_at_utc is before window open")
        if cut_dt is not None:
            require(locked < cut_dt, label + " locked_at_utc is at/after cutoff")
        if now is not None:
            require(now >= locked, label + " publication time is before locked_at_utc")
    if now is not None:
        if open_dt is not None:
            require(now >= open_dt, label + " is before window open")
        if cut_dt is not None:
            require(now < cut_dt, label + " is at/after hard cutoff")
    return {
        "label": label,
        "human_review": disclosure,
        "independent_timestamp_proof": True,
        "no_bet": p39.NO_BET,
        "no_2027": True,
        "retrospective_policy_application": False,
        "deadline_extension_allowed": False,
    }


def verification_gate(subject, *, label="document", require_timestamp_proof=False):
    """Gate verification subjects using the approved prospective policy."""
    require(isinstance(subject, dict), label + " must be an object")
    if require_timestamp_proof:
        require(subject.get("independent_timestamp_proof") is True,
                label + " requires independent timestamp proof")
    if subject.get("no_bet") is not None:
        require(subject.get("no_bet") == p39.NO_BET, label + " must be NO BET")
    if subject.get("research_only") is not None:
        require(subject.get("research_only") is True, label + " must be research_only")
    if subject.get("no_2027") is not None:
        require(subject.get("no_2027") is True, label + " must preserve no_2027")
    if subject.get("graded") is not None or subject.get("included_in_grading") is not None:
        require(subject.get("included_in_grading") is not True,
                label + " Path separate archive must not be included in grading")
    return human_review_gate(subject, label)


def grade_gate(season, graded_at_utc, earliest_score_capture_utc=p39.EARLIEST_SCORE_CAPTURE_UTC):
    """Fail closed on 2027 grading or early grading before the fixed time."""
    require(int(season) < 2027, "ATS 3.9 must not grade 2027 or later outcomes")
    graded = parse_utc(graded_at_utc)
    earliest = parse_utc(earliest_score_capture_utc)
    require(graded >= earliest,
            "refusing early grading before " + earliest_score_capture_utc)
    return {
        "season": int(season),
        "graded_at_utc": graded.strftime("%Y-%m-%dT%H:%M:%S.") +
        f"{graded.microsecond // 1000:03d}Z",
        "earliest_score_capture_utc": earliest_score_capture_utc,
        "early_grading_allowed": False,
        "no_2027": True,
        "no_bet": p39.NO_BET,
    }
