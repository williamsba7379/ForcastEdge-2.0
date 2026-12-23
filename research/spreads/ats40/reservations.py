"""Reservation registry requirements for ATS 4.0 official publication.

Official publication must use a shared remote atomic registry (create-only Git
ref push). A host-local filesystem registry is allowed only for explicitly
marked synthetic rehearsals and tests.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
import uuid
from pathlib import Path

from ats36 import reservation
from ats36.binding import canonical_json_bytes
from ats40.timeparse import TimestampError, parse_utc, validate_utc_fields

COMMITMENT_VERSION = "ats40-recovery-commitment-3.0"
COMMITMENT_RECORD_VERSION = "ats40-recovery-commitment-record-2.0"
ABORT_RECORD_VERSION = "ats40-recovery-abort-record-1.0"
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


class ReservationPolicyError(ValueError):
    """Raised when a publication reservation registry is not acceptable."""


def registry_kind(registry):
    if isinstance(registry, reservation.GitRefReservationRegistry):
        return "git-ref-remote-atomic"
    if isinstance(registry, reservation.LocalFileRegistry):
        return "local-file-not-remote"
    return "unknown-" + type(registry).__name__


def is_shared_remote_atomic(registry):
    return (isinstance(registry, reservation.GitRefReservationRegistry) and
            bool(getattr(registry, "remote", None)) and
            callable(getattr(registry, "reserve", None)))


def require_reservation_registry(registry, *, official, label="publication"):
    """Require a shared remote atomic registry for all official publication."""
    if registry is None:
        raise ReservationPolicyError(label + ": atomic reservation registry is required")
    kind = registry_kind(registry)
    if official and not is_shared_remote_atomic(registry):
        raise ReservationPolicyError(
            label + ": official publication requires a shared remote atomic "
            "reservation registry (GitRefReservationRegistry); got " + kind)
    remote = getattr(registry, "remote", None) if is_shared_remote_atomic(registry) else None
    return {
        "version": "ats40-reservation-policy-1.0",
        "official": bool(official),
        "registry_kind": kind,
        "shared_remote_atomic": bool(is_shared_remote_atomic(registry)),
        "remote": remote,
        "official_requires_shared_remote_atomic": True,
        "local_registry_allowed_for_synthetic_only": True,
    }


class CommitmentError(ValueError):
    """Base error for recovery commitment evidence."""


class CommitmentUncommitted(CommitmentError):
    pass


class CommitmentConflict(CommitmentError):
    pass


class CommitmentTampered(CommitmentError):
    pass


class CommitmentAborted(CommitmentError):
    pass


class CommitmentUnavailable(CommitmentError):
    pass


def _canon_sha(obj):
    return hashlib.sha256(canonical_json_bytes(obj)).hexdigest()


def normalize_remote(remote):
    if remote is None:
        raise CommitmentError("commitment remote is required")
    text = str(remote).strip()
    if not text:
        raise CommitmentError("commitment remote is required")
    if "://" in text or text.startswith("git@"):
        return text.rstrip("/")
    return str(Path(text).resolve())


def normalize_destination(path):
    if path is None:
        raise CommitmentError("commitment destination root is required")
    return str(Path(path).resolve())


def git_commitment_store_spec(remote, ref_prefix="refs/ats40-recovery-commitments"):
    return {
        "type": "git-ref-remote",
        "remote": normalize_remote(remote),
        "ref_prefix": str(ref_prefix).rstrip("/"),
        "pinned_shared_remote": True,
    }


def local_commitment_store_spec(root):
    return {
        "type": "local-file-synthetic",
        "root": normalize_destination(root),
        "pinned_shared_remote": False,
    }


def _check_hex(value, label):
    if not isinstance(value, str) or not HEX64_RE.match(value):
        raise CommitmentTampered(label + " must be a lowercase 64-character hex digest")
    return value


def _validate_commitment(commitment):
    if not isinstance(commitment, dict) or commitment.get("version") != COMMITMENT_VERSION:
        raise CommitmentTampered("recovery commitment missing or invalid version")
    body = {k: v for k, v in commitment.items() if k != "commitment_sha256"}
    if commitment.get("commitment_sha256") != _canon_sha(body):
        raise CommitmentTampered("recovery commitment digest mismatch")
    _check_hex(commitment.get("commitment_sha256"), "commitment_sha256")
    for key in ("journal_id", "kind", "season", "week", "publication_time_utc",
                "cutoff_utc", "locked_at_utc", "destination_root", "manifest_sha256",
                "lock_sha256", "path_shadow_sha256", "archive_sha256",
                "binding_sha256", "bundle_sha256", "receipts_sha256",
                "prediction_receipt_response_sha256s", "anchors_sha256",
                "commitment_store_sha256", "pinned_remote_destination",
                "commitment_ref", "reservation_registry_sha256",
                "reservation_identity_sha256", "schedule_games_sha256"):
        if key not in commitment:
            raise CommitmentTampered("recovery commitment missing " + key)
    for key in ("journal_id", "binding_sha256", "bundle_sha256", "receipts_sha256",
                "anchors_sha256", "commitment_store_sha256",
                "reservation_registry_sha256", "manifest_sha256",
                "reservation_identity_sha256", "schedule_games_sha256"):
        _check_hex(commitment.get(key), key)
    for key in ("lock_sha256", "path_shadow_sha256", "archive_sha256"):
        value = commitment.get(key)
        if value is not None:
            _check_hex(value, key)
    receipt_digests = commitment.get("prediction_receipt_response_sha256s")
    if not isinstance(receipt_digests, list) or not receipt_digests:
        raise CommitmentTampered(
            "recovery commitment prediction receipt digests missing")
    for idx, value in enumerate(receipt_digests):
        _check_hex(value, f"prediction_receipt_response_sha256s[{idx}]")
    if not isinstance(commitment.get("receipt_gen_times_utc"), list):
        raise CommitmentTampered("recovery commitment receipt gen times missing")
    pinned_remote = commitment.get("pinned_remote_destination")
    commitment_ref = commitment.get("commitment_ref")
    if pinned_remote is not None and (not isinstance(pinned_remote, str) or
                                      not pinned_remote.strip()):
        raise CommitmentTampered("recovery commitment pinned remote invalid")
    if commitment_ref is not None and (not isinstance(commitment_ref, str) or
                                       not commitment_ref.strip()):
        raise CommitmentTampered("recovery commitment ref invalid")
    try:
        validate_utc_fields(commitment, "recovery_commitment")
        pub = parse_utc(commitment["publication_time_utc"])
        cut = parse_utc(commitment["cutoff_utc"])
        locked = parse_utc(commitment.get("locked_at_utc"))
        if commitment.get("reservation_reserved_at_utc") is not None:
            parse_utc(commitment.get("reservation_reserved_at_utc"))
    except TimestampError as exc:
        raise CommitmentTampered("recovery commitment timestamp rejected: " + str(exc)) from exc
    if not (locked <= pub < cut):
        raise CommitmentTampered(
            "recovery commitment publication time must be at/after locked_at and before cutoff")
    if commitment.get("kind") not in ("primary", "path"):
        raise CommitmentTampered("recovery commitment kind invalid")
    return commitment


def _record_body(store_type, kind, season, week, journal_sha256, commitment):
    _validate_commitment(commitment)
    _check_hex(journal_sha256, "journal_sha256")
    body = {
        "version": COMMITMENT_RECORD_VERSION,
        "store_type": store_type,
        "kind": kind,
        "season": int(season),
        "week": int(week),
        "journal_id": commitment["journal_id"],
        "journal_sha256": journal_sha256,
        "commitment_sha256": commitment["commitment_sha256"],
        "commitment": commitment,
        "publication_time_utc": commitment["publication_time_utc"],
        "cutoff_utc": commitment["cutoff_utc"],
        "pinned_shared_remote": store_type == "git-ref-remote",
    }
    body["record_sha256"] = _canon_sha(body)
    return body


def _validate_record(record, *, expected_store_type, kind=None, season=None, week=None):
    if not isinstance(record, dict) or record.get("version") != COMMITMENT_RECORD_VERSION:
        raise CommitmentTampered("recovery commitment record version invalid")
    if record.get("store_type") != expected_store_type:
        raise CommitmentTampered("recovery commitment record store type mismatch")
    body = {k: v for k, v in record.items() if k != "record_sha256"}
    if record.get("record_sha256") != _canon_sha(body):
        raise CommitmentTampered("recovery commitment record digest mismatch")
    _check_hex(record.get("journal_id"), "record.journal_id")
    if kind is not None and record.get("kind") != kind:
        raise CommitmentTampered("recovery commitment record kind mismatch")
    if season is not None and int(record.get("season")) != int(season):
        raise CommitmentTampered("recovery commitment record season mismatch")
    if week is not None and int(record.get("week")) != int(week):
        raise CommitmentTampered("recovery commitment record week mismatch")
    commitment = _validate_commitment(record.get("commitment"))
    if (record.get("journal_id") != commitment.get("journal_id") or
            record.get("commitment_sha256") != commitment["commitment_sha256"] or
            record.get("publication_time_utc") != commitment["publication_time_utc"] or
            record.get("cutoff_utc") != commitment["cutoff_utc"] or
            record.get("kind") != commitment.get("kind") or
            int(record.get("season")) != int(commitment.get("season")) or
            int(record.get("week")) != int(commitment.get("week"))):
        raise CommitmentTampered("recovery commitment record fields differ from commitment")
    if bool(record.get("pinned_shared_remote")) != (expected_store_type == "git-ref-remote"):
        raise CommitmentTampered("recovery commitment record pinned remote flag invalid")
    try:
        validate_utc_fields(record, "recovery_commitment_record")
    except TimestampError as exc:
        raise CommitmentTampered("recovery commitment record timestamp rejected: " + str(exc)) from exc
    return record


def _record_equals(record, journal_sha256, commitment):
    return bool(
        record.get("journal_id") == commitment.get("journal_id") and
        record.get("commitment_sha256") == commitment.get("commitment_sha256") and
        record.get("commitment") == commitment)


def _abort_doc(store_type, kind, season, week, journal_sha256, reason, aborted_at_utc):
    _check_hex(journal_sha256, "journal_sha256")
    if not isinstance(reason, str) or not reason.strip():
        raise CommitmentError("abort reason is required")
    try:
        validate_utc_fields({"aborted_at_utc": aborted_at_utc}, "recovery_abort")
        parse_utc(aborted_at_utc)
    except TimestampError as exc:
        raise CommitmentError("abort timestamp rejected: " + str(exc)) from exc
    body = {
        "version": ABORT_RECORD_VERSION,
        "store_type": store_type,
        "kind": kind,
        "season": int(season),
        "week": int(week),
        "journal_sha256": journal_sha256,
        "reason": reason,
        "aborted_at_utc": aborted_at_utc,
    }
    body["abort_sha256"] = _canon_sha(body)
    return body


def _validate_abort(doc, *, expected_store_type, kind=None, season=None, week=None):
    if not isinstance(doc, dict) or doc.get("version") != ABORT_RECORD_VERSION:
        raise CommitmentTampered("recovery abort record version invalid")
    if doc.get("store_type") != expected_store_type:
        raise CommitmentTampered("recovery abort record store type mismatch")
    body = {k: v for k, v in doc.items() if k != "abort_sha256"}
    if doc.get("abort_sha256") != _canon_sha(body):
        raise CommitmentTampered("recovery abort record digest mismatch")
    if kind is not None and doc.get("kind") != kind:
        raise CommitmentTampered("recovery abort record kind mismatch")
    if season is not None and int(doc.get("season")) != int(season):
        raise CommitmentTampered("recovery abort record season mismatch")
    if week is not None and int(doc.get("week")) != int(week):
        raise CommitmentTampered("recovery abort record week mismatch")
    _check_hex(doc.get("journal_sha256"), "abort.journal_sha256")
    try:
        validate_utc_fields(doc, "recovery_abort")
        parse_utc(doc.get("aborted_at_utc"))
    except TimestampError as exc:
        raise CommitmentTampered("recovery abort record timestamp rejected: " + str(exc)) from exc
    return doc


class LocalFileCommitmentRegistry:
    """Atomic local synthetic-only commitment records and abort markers."""

    store_type = "local-file-synthetic"

    def __init__(self, root):
        self.root = Path(root)

    def _dir(self, season, week):
        return self.root / str(int(season)) / f"week-{int(week):02d}"

    def path(self, kind, season, week):
        return self._dir(season, week) / (kind + ".json")

    def abort_path(self, kind, season, week):
        return self._dir(season, week) / (kind + ".abort.json")

    def observed_head(self, kind, season, week):
        # Local synthetic commitment records have no cross-host remote ref.
        return None

    def read(self, kind, season, week):
        path = self.path(kind, season, week)
        if not path.exists():
            return None
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CommitmentTampered("cannot read recovery commitment: " + str(exc)) from exc
        return _validate_record(
            doc, expected_store_type=self.store_type,
            kind=kind, season=season, week=week)

    def read_abort(self, kind, season, week):
        path = self.abort_path(kind, season, week)
        if not path.exists():
            return None
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CommitmentTampered("cannot read recovery abort record: " + str(exc)) from exc
        return _validate_abort(
            doc, expected_store_type=self.store_type,
            kind=kind, season=season, week=week)

    def _write_new(self, path, doc):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.parent / (".commit-" + uuid.uuid4().hex + ".tmp")
        try:
            with tmp.open("x", encoding="utf-8") as f:
                f.write(json.dumps(doc, indent=2, sort_keys=True) + "\n")
                f.flush()
                os.fsync(f.fileno())
            try:
                os.link(tmp, path)
            except FileExistsError:
                return False
        finally:
            try:
                tmp.unlink()
            except FileNotFoundError:
                pass
        return True

    def record(self, kind, season, week, journal_sha256, commitment,
               *, publication_time_utc=None, cutoff_utc=None):
        existing = self.read(kind, season, week)
        if existing is not None:
            if _record_equals(existing, journal_sha256, commitment):
                return existing
            raise CommitmentConflict("existing local recovery commitment conflicts")
        doc = _record_body(self.store_type, kind, season, week,
                           journal_sha256, commitment)
        if not self._write_new(self.path(kind, season, week), doc):
            existing = self.read(kind, season, week)
            if existing is not None and _record_equals(existing, journal_sha256, commitment):
                return existing
            raise CommitmentConflict("concurrent local recovery commitment conflicts")
        return doc

    def abort(self, kind, season, week, journal_sha256, reason, aborted_at_utc):
        existing = self.read_abort(kind, season, week)
        if existing is not None:
            return existing
        doc = _abort_doc(self.store_type, kind, season, week,
                         journal_sha256, reason, aborted_at_utc)
        if not self._write_new(self.abort_path(kind, season, week), doc):
            existing = self.read_abort(kind, season, week)
            if existing is not None:
                return existing
            raise CommitmentUnavailable("cannot write local recovery abort marker")
        return doc


class GitRefCommitmentRegistry:
    """Atomic create-only commitment evidence on a pinned shared Git remote."""

    store_type = "git-ref-remote"

    def __init__(self, remote, ref_prefix="refs/ats40-recovery-commitments", git=None):
        self.remote = normalize_remote(remote)
        self.ref_prefix = str(ref_prefix).rstrip("/")
        self.git = git or "git"

    def ref(self, kind, season, week):
        return f"{self.ref_prefix}/{int(season)}/week-{int(week):02d}/{kind}"

    def abort_ref(self, kind, season, week):
        return self.ref(kind, season, week) + "-abort"

    def observed_head(self, kind, season, week):
        """Return the exact remote ref object id currently observed."""
        head = self._remote_head(self.ref(kind, season, week))
        if head is None:
            raise CommitmentUnavailable(
                "pinned remote commitment ref missing after durable record")
        return head

    def _run(self, args, cwd=None):
        env = dict(os.environ)
        env.setdefault("GIT_TERMINAL_PROMPT", "0")
        return subprocess.run([self.git] + args, cwd=cwd, capture_output=True,
                              text=True, timeout=60, env=env)

    def _remote_head(self, ref):
        p = self._run(["ls-remote", self.remote, ref])
        if p.returncode != 0:
            raise CommitmentUnavailable(
                "git ls-remote commitment remote failed: " + p.stderr.strip()[:200])
        for line in p.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[1] == ref:
                return parts[0]
        return None

    def _read_ref_json(self, ref, filename):
        with tempfile.TemporaryDirectory() as td:
            p = self._run(["init", "-q"], cwd=td)
            if p.returncode != 0:
                raise CommitmentUnavailable("cannot init temp Git repo")
            p = self._run(["fetch", "-q", self.remote, ref], cwd=td)
            if p.returncode != 0:
                raise CommitmentTampered(
                    "cannot fetch commitment ref: " + p.stderr.strip()[:200])
            p = self._run(["show", "FETCH_HEAD:" + filename], cwd=td)
            if p.returncode != 0:
                raise CommitmentTampered("commitment ref missing " + filename)
            try:
                return json.loads(p.stdout)
            except json.JSONDecodeError as exc:
                raise CommitmentTampered("invalid commitment JSON: " + str(exc)) from exc

    def read(self, kind, season, week):
        ref = self.ref(kind, season, week)
        if self._remote_head(ref) is None:
            return None
        doc = self._read_ref_json(ref, "commitment.json")
        return _validate_record(
            doc, expected_store_type=self.store_type,
            kind=kind, season=season, week=week)

    def read_abort(self, kind, season, week):
        ref = self.abort_ref(kind, season, week)
        if self._remote_head(ref) is None:
            return None
        doc = self._read_ref_json(ref, "abort.json")
        return _validate_abort(
            doc, expected_store_type=self.store_type,
            kind=kind, season=season, week=week)

    def _push_new_json(self, ref, filename, doc, subject):
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            p = self._run(["init", "-q"], cwd=td)
            if p.returncode != 0:
                raise CommitmentUnavailable("cannot init temp Git repo")
            (tdp / filename).write_text(
                json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            p = self._run(["add", filename], cwd=td)
            if p.returncode != 0:
                raise CommitmentUnavailable("cannot stage commitment record")
            p = self._run(["-c", "user.name=ForecastEdge ATS40 Registry",
                           "-c", "user.email=ats40-registry@local.invalid",
                           "commit", "-q", "-m", subject], cwd=td)
            if p.returncode != 0:
                raise CommitmentUnavailable(
                    "cannot commit commitment record: " + p.stderr.strip()[:200])
            commit = self._run(["rev-parse", "HEAD"], cwd=td).stdout.strip()
            p = self._run(["push", self.remote, f"{commit}:{ref}"], cwd=td)
            if p.returncode != 0:
                return False, (" ".join(p.stderr.split())[:300] or "remote push failed")
        return True, None

    def record(self, kind, season, week, journal_sha256, commitment,
               *, publication_time_utc=None, cutoff_utc=None):
        existing = self.read(kind, season, week)
        if existing is not None:
            if _record_equals(existing, journal_sha256, commitment):
                return existing
            raise CommitmentConflict("existing remote recovery commitment conflicts")
        doc = _record_body(self.store_type, kind, season, week,
                           journal_sha256, commitment)
        ref = self.ref(kind, season, week)
        ok, err = self._push_new_json(
            ref, "commitment.json", doc,
            "ATS40 recovery commitment " + str(kind) + " " +
            str(int(season)) + " week " + str(int(week)))
        if ok:
            return doc
        existing = self.read(kind, season, week)
        if existing is not None:
            if _record_equals(existing, journal_sha256, commitment):
                return existing
            raise CommitmentConflict("concurrent remote recovery commitment conflicts")
        raise CommitmentUnavailable("remote recovery commitment failed: " + str(err))

    def abort(self, kind, season, week, journal_sha256, reason, aborted_at_utc):
        existing = self.read_abort(kind, season, week)
        if existing is not None:
            return existing
        doc = _abort_doc(self.store_type, kind, season, week,
                         journal_sha256, reason, aborted_at_utc)
        ref = self.abort_ref(kind, season, week)
        ok, err = self._push_new_json(
            ref, "abort.json", doc,
            "ATS40 recovery abort " + str(kind) + " " +
            str(int(season)) + " week " + str(int(week)))
        if ok:
            return doc
        existing = self.read_abort(kind, season, week)
        if existing is not None:
            return existing
        raise CommitmentUnavailable("remote recovery abort failed: " + str(err))


def commitment_registry_for_spec(spec):
    if not isinstance(spec, dict):
        raise CommitmentError("recovery commitment destination spec is required")
    kind = spec.get("type")
    if kind == "git-ref-remote":
        return GitRefCommitmentRegistry(
            spec.get("remote"),
            ref_prefix=spec.get("ref_prefix") or "refs/ats40-recovery-commitments")
    if kind == "local-file-synthetic":
        return LocalFileCommitmentRegistry(spec.get("root"))
    raise CommitmentError("unsupported recovery commitment destination: " + str(kind))
