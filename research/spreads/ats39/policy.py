"""Prospective ATS 3.9 human-review policy evaluator (Option B).

Approved wording: human review absence is permitted only when every
bundle/document explicitly discloses independent_human_evidence_review=false
and human_evidence_review_status=NOT_PERFORMED. It must never be described as
human review or imply human review. Independent RFC 3161 timestamp proof
remains mandatory and separate. Contradictory, missing, non-boolean or unknown
claims fail closed. This policy applies prospectively to ATS 3.9 only.
"""
from ats39 import protocol as p39


class HumanReviewPolicyError(ValueError):
    """Raised when an ATS 3.9 policy or disclosure is missing/inconsistent."""


def evaluate_human_review(subject, policy=None):
    """Evaluate human-review claims under the approved prospective policy.

    ATS 3.9 fixes DISCLOSED_ABSENCE_ALLOWED. Passing any other policy fails
    closed; there is no permissive fallback. Omitted policy means the approved
    ATS 3.9 policy because that choice is part of the prospective protocol.
    """
    approved = p39.HUMAN_REVIEW_POLICY
    if policy is None:
        policy = approved
    if policy != approved:
        raise HumanReviewPolicyError(
            "ATS 3.9 protocol fixes the approved prospective policy "
            + approved + "; unsupported policy: " + repr(policy))
    if not isinstance(subject, dict):
        raise HumanReviewPolicyError("human-review subject must be an object")
    if "independent_human_evidence_review" not in subject:
        raise HumanReviewPolicyError("independent_human_evidence_review is missing")
    if "human_evidence_review_status" not in subject:
        raise HumanReviewPolicyError("human_evidence_review_status is missing")
    flag = subject.get("independent_human_evidence_review")
    status = subject.get("human_evidence_review_status")
    if type(flag) is not bool:
        raise HumanReviewPolicyError("independent_human_evidence_review must be boolean")
    if status not in (p39.HUMAN_REVIEW_STATUS_PERFORMED,
                      p39.HUMAN_REVIEW_STATUS_NOT_PERFORMED):
        raise HumanReviewPolicyError("unsupported human_evidence_review_status: " + repr(status))
    if (flag, status) not in p39.ALLOWED_HUMAN_REVIEW_CLAIMS:
        raise HumanReviewPolicyError(
            "contradictory human-review claim: " + repr(flag) + " with status " + repr(status))
    if flag is True:
        return {
            "version": p39.HUMAN_REVIEW_POLICY_VERSION,
            "policy": approved,
            "approval": p39.HUMAN_REVIEW_POLICY_APPROVAL,
            "approved_date_utc": p39.HUMAN_REVIEW_POLICY_APPROVED_DATE_UTC,
            "prospective_only": True,
            "retroactive_application": False,
            "allowed": True,
            "human_evidence_review_performed": True,
            "human_evidence_review_status": status,
            "disclosure_required": False,
            "note": "Consistent performed human-review claim under approved ATS 3.9 policy.",
        }
    return {
        "version": p39.HUMAN_REVIEW_POLICY_VERSION,
        "policy": approved,
        "approval": p39.HUMAN_REVIEW_POLICY_APPROVAL,
        "approved_date_utc": p39.HUMAN_REVIEW_POLICY_APPROVED_DATE_UTC,
        "prospective_only": True,
        "retroactive_application": False,
        "allowed": True,
        "human_evidence_review_performed": False,
        "human_evidence_review_status": status,
        "disclosure_required": True,
        "note": (
            "Human-review absence is explicitly disclosed and permitted only by "
            "the approved prospective ATS 3.9 policy. This is not human review "
            "and must not be described as human review."
        ),
    }
