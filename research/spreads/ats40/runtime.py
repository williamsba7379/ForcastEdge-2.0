"""Fail-closed ATS 4.0 runtime gates (research only, NO BET).

Repairs ATS39-01 .. ATS39-05:
* complete season, week and publication timing are mandatory;
* actual OpenSSL RFC 3161 receipt verification is bound to publication and
  verification (a Boolean timestamp claim is never enough);
* grading deadlines and final-game completion are week-specific (Weeks 16-18);
* any unauthorized Path grading claim is rejected explicitly;
* timezone-naive timestamps are rejected everywhere.
"""
from __future__ import annotations

from datetime import timedelta

from ats34 import collector, evidence
from ats34.protocol import EVIDENCE_CLASSES
from ats39 import policy as policy39
from ats40 import crypto
from ats40 import protocol as p40
from ats40.timeparse import TimestampError, parse_utc, validate_utc_fields, zulu

GRADING_CLAIM_KEYS = (
    "graded",
    "included_in_grading",
    "included_in_locked_ats34_archive_rows",
    "path_shadow_graded",
    "path_graded",
    "path_in_grading",
    "graded_in_archive",
)


class RuntimeGateError(ValueError):
    """Raised when an ATS 4.0 runtime gate fails closed."""


class PublicationGateError(RuntimeGateError):
    """Raised when publication timing, season, evidence or crypto fails."""


def require(condition, message):
    if not condition:
        raise RuntimeGateError(str(message))


def _strict_parse(value, label):
    try:
        return parse_utc(value)
    except TimestampError as exc:
        raise RuntimeGateError(label + ": " + str(exc)) from exc


def _strict_scan(obj, label):
    try:
        validate_utc_fields(obj, label)
    except TimestampError as exc:
        raise RuntimeGateError(str(exc)) from exc


def human_review_gate(subject, label="document"):
    try:
        return policy39.evaluate_human_review(subject)
    except policy39.HumanReviewPolicyError as exc:
        raise RuntimeGateError(label + ": " + str(exc)) from exc


def reject_unauthorized_grading(subject, label="document", require_explicit_false=False):
    """Reject any non-false Path/grading claim anywhere in a document."""
    found = {}

    def walk(obj, path):
        if isinstance(obj, dict):
            for key, value in obj.items():
                if key in GRADING_CLAIM_KEYS:
                    found.setdefault(path + "." + key, value)
                    if value is not False:
                        raise RuntimeGateError(
                            f"{label}: unauthorized grading claim {path}.{key}={value!r}; "
                            "Path must never be graded or included in grading")
                walk(value, path + "." + str(key))
        elif isinstance(obj, list):
            for idx, value in enumerate(obj):
                walk(value, f"{path}[{idx}]")

    walk(subject, label)
    if require_explicit_false and isinstance(subject, dict):
        for key in ("graded", "included_in_grading",
                    "included_in_locked_ats34_archive_rows"):
            if subject.get(key) is not False:
                raise RuntimeGateError(
                    f"{label}: Path document must explicitly set {key}=false")
    return {"unauthorized_grading_claims": False,
            "explicit_false_required": bool(require_explicit_false),
            "grading_claim_keys_checked": list(GRADING_CLAIM_KEYS),
            "found_false_claims": sorted(found)}


def _require_complete_identity_season(season, week, label="document"):
    if isinstance(season, bool) or isinstance(week, bool):
        raise RuntimeGateError(label + ": season/week must be integers")
    try:
        season, week = int(season), int(week)
    except (TypeError, ValueError) as exc:
        raise RuntimeGateError(label + ": complete season/week information required") from exc
    if season >= 2027:
        raise RuntimeGateError(label + ": must not create, publish or grade 2027 outcomes")
    try:
        p40.week_config(season, week)
    except ValueError as exc:
        raise RuntimeGateError(label + ": " + str(exc)) from exc
    return season, week


def _is_synthetic_document(document):
    return (document.get("synthetic_only") is True or
            document.get("synthetic_rehearsal") is True)


def publication_preflight_gate(document, *, season, week, now_utc,
                               locked_at_utc, window_open_utc, cutoff_utc,
                               official=False, label="publication"):
    """Require complete publication timing and season information."""
    if not isinstance(document, dict):
        raise RuntimeGateError(label + " must be an object")
    if any(v is None or v == "" for v in
           (season, week, now_utc, locked_at_utc, window_open_utc, cutoff_utc)):
        raise RuntimeGateError(
            label + ": complete season, week, now, locked_at, window_open and cutoff are required")
    season, week = _require_complete_identity_season(season, week, label)
    if document.get("season") != season or document.get("week") != week:
        raise RuntimeGateError(
            label + ": document season/week must explicitly match " +
            f"{season}/week-{week:02d}")
    _strict_scan(document, label)
    now = _strict_parse(now_utc, label + " now_utc")
    locked = _strict_parse(locked_at_utc, label + " locked_at_utc")
    open_dt = _strict_parse(window_open_utc, label + " window_open_utc")
    cut_dt = _strict_parse(cutoff_utc, label + " cutoff_utc")
    try:
        cfg = p40.week_config(season, week)
    except ValueError as exc:
        raise RuntimeGateError(label + ": " + str(exc)) from exc
    synthetic = _is_synthetic_document(document)
    if official:
        if synthetic:
            raise RuntimeGateError(label + ": official publication must not use synthetic flags")
        if open_dt != parse_utc(cfg["window_open_utc"]) or cut_dt != parse_utc(cfg["cutoff_utc"]):
            raise RuntimeGateError(
                f"{label}: official Week {week} must use the fixed window "
                f"{cfg['window_open_utc']} .. {cfg['cutoff_utc']}")
    else:
        if not synthetic:
            raise RuntimeGateError(
                label + ": non-official publication requires an explicit synthetic_only "
                "or synthetic_rehearsal marker")
    if not open_dt < cut_dt:
        raise RuntimeGateError(label + ": window open must be before cutoff")
    if not locked < cut_dt:
        raise RuntimeGateError(label + ": locked_at_utc must be strictly before cutoff")
    if locked < open_dt:
        raise RuntimeGateError(label + ": locked_at_utc is before window open")
    if now < open_dt:
        raise RuntimeGateError(label + ": publication time is before window open")
    if now >= cut_dt:
        raise RuntimeGateError(label + ": publication deadline expired; at/after hard cutoff")
    if now < locked:
        raise RuntimeGateError(label + ": publication time is before locked_at_utc")
    for key, expected in (("locked_at_utc", locked), ("cutoff_utc", cut_dt)):
        if key in document:
            if _strict_parse(document[key], label + " " + key) != expected:
                raise RuntimeGateError(label + ": document " + key + " differs from gate timing")
    if "no_bet" in document:
        require(document.get("no_bet") == p40.NO_BET, label + " must be NO BET")
    if "status" in document:
        require(document.get("status") == p40.NO_BET, label + " status must be NO BET")
    if "no_bet" not in document and "status" not in document:
        raise RuntimeGateError(label + " must explicitly state NO BET")
    require(document.get("research_only") is True, label + " must be research_only")
    require(document.get("no_2027") is True, label + " must preserve no_2027")
    if "retrospective_policy_application" in document:
        require(document["retrospective_policy_application"] is False,
                label + " must not apply policy retrospectively")
    if "deadline_extension" in document:
        require(document["deadline_extension"] is False,
                label + " must not request extension of an expired deadline")
    if "independent_timestamp_proof" in document:
        require(type(document["independent_timestamp_proof"]) is bool,
                label + " independent_timestamp_proof must be boolean")
    reject_unauthorized_grading(document, label)
    disclosure = human_review_gate(document, label)
    return {
        "label": label,
        "season": season,
        "week": week,
        "official": bool(official),
        "synthetic": synthetic,
        "timing": {
            "window_open_utc": zulu(open_dt),
            "locked_at_utc": zulu(locked),
            "now_utc": zulu(now),
            "cutoff_utc": zulu(cut_dt),
        },
        "window_open_utc": zulu(open_dt),
        "locked_at_utc": zulu(locked),
        "now_utc": zulu(now),
        "cutoff_utc": zulu(cut_dt),
        "week_config": p40.week_deadlines(season, week),
        "human_review": disclosure,
        "no_bet": p40.NO_BET,
        "no_2027": True,
        "deadline_extension_allowed": False,
        "retrospective_policy_application": False,
    }


def validate_evidence_in_window(manifest, payload, *, season, week,
                                locked_at_utc, window_open_utc, cutoff_utc,
                                official=False, evidence_store=None,
                                label="evidence"):
    """Require complete evidence captured inside the mandatory window."""
    if any(v is None or v == "" for v in
           (season, week, locked_at_utc, window_open_utc, cutoff_utc)):
        raise RuntimeGateError(
            label + ": complete season, week, locked_at, window_open and cutoff are required")
    season, week = _require_complete_identity_season(season, week, label)
    if not isinstance(payload, dict):
        raise RuntimeGateError(label + ": publication payload must be an object")
    if payload.get("season") != season or payload.get("week") != week:
        raise RuntimeGateError(label + ": payload season/week must match gate")
    _strict_scan(payload, label + ".payload")
    _strict_scan(manifest, label + ".manifest")
    lock_dt = _strict_parse(locked_at_utc, label + " locked_at")
    open_dt = _strict_parse(window_open_utc, label + " window_open")
    cut_dt = _strict_parse(cutoff_utc, label + " cutoff")
    if not isinstance(manifest, dict):
        raise RuntimeGateError(label + ": mandatory evidence manifest missing")
    cfg = p40.week_config(season, week)
    synthetic = _is_synthetic_document(payload)
    if official:
        if synthetic:
            raise RuntimeGateError(label + ": official evidence must not use synthetic payload")
        if open_dt != parse_utc(cfg["window_open_utc"]) or cut_dt != parse_utc(cfg["cutoff_utc"]):
            raise RuntimeGateError(label + ": official evidence must use fixed week window")
    elif not synthetic:
        raise RuntimeGateError(
            label + ": non-official evidence requires explicit synthetic marker")
    if not open_dt < cut_dt:
        raise RuntimeGateError(label + ": window open must be before cutoff")
    if lock_dt < open_dt or lock_dt >= cut_dt:
        raise RuntimeGateError(label + ": locked_at_utc is outside the mandatory window")
    payload_cut = _strict_parse(payload.get("cutoff_utc"),
                                label + ".payload.cutoff_utc")
    if payload_cut != cut_dt:
        raise RuntimeGateError(label + ": payload cutoff does not match hard cutoff")
    payload_lock = _strict_parse(payload.get("locked_at_utc"),
                                 label + ".payload.locked_at_utc")
    if payload_lock != lock_dt:
        raise RuntimeGateError(label + ": payload locked_at differs from gate timing")
    try:
        evidence.validate_manifest(
            manifest, cutoff_utc=zulu(cut_dt), lock_time_utc=zulu(lock_dt),
            required=(), expected_classes=EVIDENCE_CLASSES,
            require_all_available=True)
    except ValueError as exc:
        raise RuntimeGateError(label + ": evidence manifest failed: " + str(exc)) from exc
    if _strict_parse(manifest.get("cutoff_utc"), label + ".manifest.cutoff_utc") != cut_dt:
        raise RuntimeGateError(label + ": manifest cutoff does not match hard cutoff")
    as_of = _strict_parse(manifest.get("as_of_utc"), label + ".manifest.as_of_utc")
    if as_of < open_dt:
        raise RuntimeGateError(label + ": manifest as_of_utc is before window opens")
    if as_of > lock_dt or as_of >= cut_dt:
        raise RuntimeGateError(label + ": manifest as_of_utc is not before lock/cutoff")
    classes = set()
    entries = manifest.get("entries")
    if not isinstance(entries, list):
        raise RuntimeGateError(label + ": evidence entries missing")
    for entry in entries:
        if not isinstance(entry, dict):
            raise RuntimeGateError(label + ": invalid evidence entry")
        try:
            retrieved = parse_utc(entry.get("retrieved_at_utc"))
        except TimestampError as exc:
            raise RuntimeGateError(label + ": evidence retrieved_at_utc rejected: " +
                                   str(exc)) from exc
        if retrieved < open_dt:
            raise RuntimeGateError(
                "pre-window evidence is not eligible: " + str(entry.get("source_id")))
        if retrieved >= lock_dt:
            raise RuntimeGateError(
                "evidence at or after lock time: " + str(entry.get("source_id")))
        if retrieved >= cut_dt:
            raise RuntimeGateError(
                "evidence at or after cutoff: " + str(entry.get("source_id")))
        classes.update(entry.get("evidence_classes", []))
    missing = sorted(set(manifest.get("missing_classes", [])) |
                     (set(EVIDENCE_CLASSES) - classes))
    if missing:
        raise RuntimeGateError(label + ": missing evidence classes: " + str(missing))
    if len(entries) < len(collector.DEFAULT_CAPTURE_ORDER):
        raise RuntimeGateError(label + ": not all required evidence sources are present")
    if evidence_store is not None:
        try:
            evidence.verify_manifest_against_store(
                evidence_store, manifest, cutoff_utc=zulu(cut_dt))
        except ValueError as exc:
            raise RuntimeGateError(label + ": evidence does not match collector store: " +
                                   str(exc)) from exc
    return {
        "captured_classes": sorted(classes),
        "missing_classes": missing,
        "sources": len(entries),
        "manifest_sha256": manifest.get("manifest_sha256"),
        "all_evidence_in_window": True,
        "all_evidence_before_lock": True,
        "all_evidence_before_cutoff": True,
        "season": season,
        "week": week,
        "window_open_utc": zulu(open_dt),
        "locked_at_utc": zulu(lock_dt),
        "cutoff_utc": zulu(cut_dt),
        "evidence_in_window_verified": True,
    }


def publication_gate(document, *, season, week, now_utc, locked_at_utc,
                     window_open_utc, cutoff_utc, binding_sha256=None,
                     receipts=None, anchors=None, purpose=None, root_pems=None,
                     official=False, receipt_dir_base=None, label="publication"):
    """Complete publication gate including actual cryptographic receipt proof."""
    preflight = publication_preflight_gate(
        document, season=season, week=week, now_utc=now_utc,
        locked_at_utc=locked_at_utc, window_open_utc=window_open_utc,
        cutoff_utc=cutoff_utc, official=official, label=label)
    require(document.get("independent_timestamp_proof") is True,
            label + ": independent_timestamp_proof must be supported by actual receipts, "
            "not a Boolean claim")
    if not receipts or binding_sha256 is None or anchors is None or purpose is None:
        raise RuntimeGateError(
            label + ": actual cryptographic timestamp receipts, binding digest, purpose "
            "and pinned anchors are required; Boolean timestamp proof is insufficient")
    proof = crypto.verify_receipt_set(
        receipts, binding_sha256, purpose, anchors,
        locked_at_utc=preflight["locked_at_utc"],
        cutoff_utc=preflight["cutoff_utc"], root_pems=root_pems,
        receipt_dir_base=receipt_dir_base)
    preflight["cryptographic_timestamp_proof"] = proof
    preflight["independent_timestamp_proof"] = True
    preflight["boolean_only_rejected"] = True
    return preflight


def verification_gate(subject, *, label="document", require_timestamp_proof=False,
                      binding_sha256=None, receipts=None, anchors=None,
                      purpose=None, root_pems=None, locked_at_utc=None,
                      cutoff_utc=None):
    """Gate verification subjects using Option B, strict time and crypto proof."""
    require(isinstance(subject, dict), label + " must be an object")
    _strict_scan(subject, label)
    reject_unauthorized_grading(subject, label)
    if subject.get("no_bet") is not None:
        require(subject.get("no_bet") == p40.NO_BET, label + " must be NO BET")
    if subject.get("research_only") is not None:
        require(subject.get("research_only") is True, label + " must be research_only")
    if subject.get("no_2027") is not None:
        require(subject.get("no_2027") is True, label + " must preserve no_2027")
    if "independent_timestamp_proof" in subject:
        require(type(subject["independent_timestamp_proof"]) is bool,
                label + " independent_timestamp_proof must be boolean")
    claimed = subject.get("independent_timestamp_proof")
    disclosure = human_review_gate(subject, label)
    proof = None
    if require_timestamp_proof:
        require(claimed is True,
                label + " must claim independent_timestamp_proof=true with actual proof")
    if claimed is True or require_timestamp_proof:
        if not receipts or binding_sha256 is None or anchors is None or purpose is None:
            raise RuntimeGateError(
                label + ": actual cryptographic timestamp receipts are required; "
                "a Boolean independent_timestamp_proof claim is insufficient")
        if locked_at_utc is None or cutoff_utc is None:
            raise RuntimeGateError(
                label + ": locked_at_utc and cutoff_utc are required for receipt verification")
        proof = crypto.verify_receipt_set(
            receipts, binding_sha256, purpose, anchors,
            locked_at_utc=_strict_parse(locked_at_utc, label + ".locked_at_utc"),
            cutoff_utc=_strict_parse(cutoff_utc, label + ".cutoff_utc"),
            root_pems=root_pems)
    elif claimed is False and receipts:
        require(binding_sha256 is not None and anchors is not None and purpose is not None
                and locked_at_utc is not None and cutoff_utc is not None,
                label + ": receipts require complete verification parameters")
        proof = crypto.verify_receipt_set(
            receipts, binding_sha256, purpose, anchors,
            locked_at_utc=_strict_parse(locked_at_utc, label + ".locked_at_utc"),
            cutoff_utc=_strict_parse(cutoff_utc, label + ".cutoff_utc"),
            root_pems=root_pems)
    out = dict(disclosure)
    if proof is not None:
        out["cryptographic_timestamp_proof"] = proof
        out["timestamp_proof_verified"] = True
        out["boolean_only_rejected"] = True
    return out


def grade_gate(season, week, graded_at_utc, *, scores_retrieved_at_utc,
               last_kickoff_utc, total_games, final_scores_present,
               completion_buffer_minutes=195, official=False,
               earliest_score_capture_utc=None, label="grading"):
    """Fail closed on 2027/early/missing/completion-incomplete grading."""
    if any(v is None or v == "" for v in
           (season, week, graded_at_utc, scores_retrieved_at_utc,
            last_kickoff_utc, total_games, final_scores_present)):
        raise RuntimeGateError(
            label + ": complete season, week, grade, score, completion and game data required")
    season, week = _require_complete_identity_season(season, week, label)
    try:
        cfg = p40.week_config(season, week)
    except ValueError as exc:
        raise RuntimeGateError(label + ": " + str(exc)) from exc
    if isinstance(total_games, bool) or not isinstance(total_games, int) or total_games != 16:
        raise RuntimeGateError(label + ": verified final-game completion requires 16 games")
    if isinstance(final_scores_present, bool) or not isinstance(final_scores_present, int):
        raise RuntimeGateError(label + ": final_scores_present must be an integer")
    if final_scores_present != total_games:
        raise RuntimeGateError(
            label + ": incomplete final scores; verified final-game completion requires 16/16")
    if isinstance(completion_buffer_minutes, bool) or not isinstance(completion_buffer_minutes, int):
        raise RuntimeGateError(label + ": completion buffer must be an integer")
    if completion_buffer_minutes < p40.DEFAULT_COMPLETION_BUFFER_MINUTES:
        raise RuntimeGateError(
            label + ": completion buffer cannot be reduced below 195 minutes")
    graded = _strict_parse(graded_at_utc, label + " graded_at_utc")
    retrieved = _strict_parse(scores_retrieved_at_utc, label + " scores_retrieved_at_utc")
    last_kick = _strict_parse(last_kickoff_utc, label + " last_kickoff_utc")
    cfg_last = parse_utc(cfg["last_kickoff_utc"])
    cfg_earliest = parse_utc(cfg["earliest_score_capture_utc"])
    completion_floor = last_kick + timedelta(minutes=completion_buffer_minutes)
    if official:
        if last_kick != cfg_last:
            raise RuntimeGateError(
                f"{label}: official Week {week} final kickoff must match verified schedule "
                f"{cfg['last_kickoff_utc']}")
        if earliest_score_capture_utc is not None:
            override = _strict_parse(earliest_score_capture_utc,
                                     label + " earliest_score_capture_utc")
            if override != cfg_earliest:
                raise RuntimeGateError(
                    label + ": official week grading deadline cannot be changed")
        earliest = cfg_earliest
    else:
        earliest = max(cfg_earliest, completion_floor)
        if earliest_score_capture_utc is not None:
            override = _strict_parse(earliest_score_capture_utc,
                                     label + " earliest_score_capture_utc")
            if override < cfg_earliest or override < completion_floor:
                raise RuntimeGateError(
                    label + ": synthetic grading deadline cannot be earlier than the "
                    "verified final-game completion or week deadline")
            earliest = max(earliest, override)
    if retrieved < completion_floor:
        raise RuntimeGateError(
            "final scores captured before all games complete with completion buffer")
    if retrieved < earliest:
        raise RuntimeGateError(
            f"refusing early Week {week} grading: scores captured before week deadline " +
            zulu(earliest))
    if graded < retrieved:
        raise RuntimeGateError("grading time is before score capture time")
    return {
        "label": label,
        "season": season,
        "week": week,
        "official": bool(official),
        "week_config": p40.week_deadlines(season, week),
        "graded_at_utc": zulu(graded),
        "scores_retrieved_at_utc": zulu(retrieved),
        "last_kickoff_utc": zulu(last_kick),
        "expected_last_kickoff_utc": cfg["last_kickoff_utc"],
        "completion_buffer_minutes": completion_buffer_minutes,
        "completion_floor_utc": zulu(completion_floor),
        "earliest_score_capture_utc": zulu(earliest),
        "verified_final_game_completion": True,
        "total_games": total_games,
        "final_scores_present": final_scores_present,
        "week_deadline_used": True,
        "early_grading_allowed": False,
        "deadline_extension_allowed": False,
        "no_2027": True,
        "no_bet": p40.NO_BET,
    }
