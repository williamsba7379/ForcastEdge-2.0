"""Atomic first-lock reservation registries (research only, free resources).

Two implementations are provided:

* LocalFileRegistry: atomic create-only link of a fully written JSON record on
  a shared POSIX filesystem. It coordinates separate processes and worktrees
  on one host, not separate hosts without a shared filesystem.
* GitRefReservationRegistry: atomic create-only Git ref push to an existing
  free Git remote/bare repository (refs/ats36-reservations/...). Git creates
  the new ref atomically and rejects an existing ref without force. This is
  the cross-host-capable design using existing repository infrastructure; no
  paid service or production branch is modified by this module.

A reservation records season, week, lock digest, holder and optional metadata.
The same holder and same lock digest may retry (idempotent resume before the
lock is written). A different digest or different holder is a conflict.
"""
import json
import os
import subprocess
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

from ats36 import protocol as p36
from ats36.binding import canonical_json_bytes


class ReservationError(ValueError):
    pass


class ReservationConflict(ReservationError):
    pass


class ReservationUnavailable(ReservationError):
    pass


class ReservationCorrupt(ReservationError):
    pass


def _zulu(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _now(now_utc=None):
    if now_utc is None:
        return datetime.now(timezone.utc)
    return datetime.fromisoformat(str(now_utc).replace("Z", "+00:00")).astimezone(timezone.utc)


def _record(season, week, digest, holder, metadata, now):
    rec = dict(
        version=p36.RESERVATION_VERSION,
        season=int(season), week=int(week),
        key=f"{int(season)}/week-{int(week):02d}",
        lock_sha256=digest,
        holder=str(holder),
        reserved_at_utc=_zulu(now),
        metadata=metadata or {},
        research_only=True, no_bet=p36.NO_BET,
        note=("Atomic research-only first-lock reservation. The same holder and "
              "digest may retry; different digest or holder is rejected."),
    )
    rec["reservation_sha256"] = _digest(rec)
    return rec


def _digest(rec):
    import hashlib
    body = {k: v for k, v in rec.items() if k != "reservation_sha256"}
    return hashlib.sha256(canonical_json_bytes(body)).hexdigest()


def validate_record(record, season=None, week=None):
    if not isinstance(record, dict) or record.get("version") != p36.RESERVATION_VERSION:
        raise ReservationCorrupt("invalid reservation record version")
    if season is not None and int(record.get("season")) != int(season):
        raise ReservationCorrupt("reservation season mismatch")
    if week is not None and int(record.get("week")) != int(week):
        raise ReservationCorrupt("reservation week mismatch")
    if record.get("reservation_sha256") != _digest(record):
        raise ReservationCorrupt("reservation record hash mismatch")
    if record.get("research_only") is not True or record.get("no_bet") != p36.NO_BET:
        raise ReservationCorrupt("reservation must be research only NO BET")
    if not isinstance(record.get("lock_sha256"), str) or len(record["lock_sha256"]) != 64:
        raise ReservationCorrupt("reservation lock digest invalid")
    if not record.get("holder"):
        raise ReservationCorrupt("reservation holder missing")
    return record


def _outcome(existing, digest, holder):
    validate_record(existing)
    if existing["lock_sha256"] == digest and existing["holder"] == str(holder):
        return dict(created=False, retry=True, record=existing,
                    conflict=False, note="same holder and digest retry accepted")
    raise ReservationConflict(
        "first-lock reservation conflict: existing holder=%s digest=%s; requested holder=%s digest=%s"
        % (existing["holder"], existing["lock_sha256"][:12], holder, digest[:12]))


class LocalFileRegistry:
    """Atomic create-only reservation on a shared local filesystem."""

    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, season, week):
        return self.root / str(int(season)) / f"week-{int(week):02d}.json"

    def read(self, season, week):
        p = self.path(season, week)
        if not p.exists():
            return None
        try:
            rec = json.loads(p.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            raise ReservationCorrupt("cannot read reservation: " + str(exc))
        return validate_record(rec, season, week)

    def reserve(self, season, week, lock_sha256, holder, metadata=None, now_utc=None):
        p = self.path(season, week)
        p.parent.mkdir(parents=True, exist_ok=True)
        rec = _record(season, week, lock_sha256, holder, metadata, _now(now_utc))
        if p.exists():
            return _outcome(self.read(season, week), lock_sha256, holder)
        tmp = p.parent / (".tmp-" + uuid.uuid4().hex + ".json")
        try:
            with tmp.open("x", encoding="utf-8") as f:
                f.write(json.dumps(rec, indent=2, sort_keys=True) + "\n")
                f.flush()
                os.fsync(f.fileno())
            try:
                os.link(tmp, p)
            except FileExistsError:
                return _outcome(self.read(season, week), lock_sha256, holder)
        finally:
            try:
                tmp.unlink()
            except FileNotFoundError:
                pass
        return dict(created=True, retry=False, record=rec, conflict=False,
                    note="atomic create-only reservation created")

    def list_records(self):
        out = []
        for p in sorted(self.root.glob("*/week-*.json")):
            try:
                out.append(validate_record(json.loads(p.read_text())))
            except (OSError, json.JSONDecodeError, ReservationError):
                continue
        return out


class GitRefReservationRegistry:
    """Atomic create-only Git ref reservation on a free existing Git remote."""

    def __init__(self, remote, ref_prefix="refs/ats36-reservations", git=None):
        self.remote = str(remote)
        self.ref_prefix = ref_prefix.rstrip("/")
        self.git = git or "git"

    def ref(self, season, week):
        return f"{self.ref_prefix}/{int(season)}/week-{int(week):02d}"

    def _run(self, args, cwd=None, input_text=None):
        env = dict(os.environ)
        env.setdefault("GIT_TERMINAL_PROMPT", "0")
        return subprocess.run([self.git] + args, cwd=cwd, input=input_text,
                              capture_output=True, text=True, timeout=60, env=env)

    def _remote_head(self, ref):
        p = self._run(["ls-remote", self.remote, ref])
        if p.returncode != 0:
            raise ReservationUnavailable("git ls-remote failed: " + p.stderr.strip()[:200])
        for line in p.stdout.splitlines():
            if line.strip():
                parts = line.split()
                if len(parts) >= 2 and parts[1] == ref:
                    return parts[0]
        return None

    def _read_ref(self, ref, season, week):
        with tempfile.TemporaryDirectory() as td:
            p = self._run(["init", "-q"], cwd=td)
            if p.returncode != 0:
                raise ReservationCorrupt("cannot init temp git repo")
            p = self._run(["fetch", "-q", self.remote, ref], cwd=td)
            if p.returncode != 0:
                raise ReservationCorrupt("cannot fetch reservation ref: " + p.stderr.strip()[:200])
            p = self._run(["show", "FETCH_HEAD:reservation.json"], cwd=td)
            if p.returncode != 0:
                raise ReservationCorrupt("reservation ref has no reservation.json")
            try:
                rec = json.loads(p.stdout)
            except json.JSONDecodeError as exc:
                raise ReservationCorrupt("invalid reservation JSON: " + str(exc))
        return validate_record(rec, season, week)

    def read(self, season, week):
        ref = self.ref(season, week)
        head = self._remote_head(ref)
        if head is None:
            return None
        return self._read_ref(ref, season, week)

    def reserve(self, season, week, lock_sha256, holder, metadata=None, now_utc=None):
        ref = self.ref(season, week)
        existing = self.read(season, week)
        if existing is not None:
            return _outcome(existing, lock_sha256, holder)
        rec = _record(season, week, lock_sha256, holder, metadata, _now(now_utc))
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            p = self._run(["init", "-q"], cwd=td)
            if p.returncode != 0:
                raise ReservationUnavailable("cannot init temp git repo")
            (tdp / "reservation.json").write_text(
                json.dumps(rec, indent=2, sort_keys=True) + "\n")
            self._run(["add", "reservation.json"], cwd=td)
            p = self._run(["-c", "user.name=ForecastEdge ATS36 Registry",
                           "-c", "user.email=ats36-registry@local.invalid",
                           "commit", "-q", "-m",
                           "ATS36 reservation " + rec["key"]], cwd=td)
            if p.returncode != 0:
                raise ReservationUnavailable("cannot commit reservation: " + p.stderr.strip()[:200])
            commit = self._run(["rev-parse", "HEAD"], cwd=td).stdout.strip()
            # Plain create-only push: Git atomically creates the new ref and
            # rejects an existing ref without force (receive-pack ref lock).
            p = self._run(["push", self.remote, f"{commit}:{ref}"], cwd=td)
        if p.returncode == 0:
            return dict(created=True, retry=False, record=rec, conflict=False,
                        note="atomic Git ref reservation created")
        # Push failed (likely concurrent creation or outage). Re-read remote.
        try:
            existing = self.read(season, week)
        except ReservationUnavailable:
            raise
        except ReservationCorrupt:
            existing = None
        if existing is not None:
            return _outcome(existing, lock_sha256, holder)
        raise ReservationUnavailable("git push reservation failed: " +
                                     (" ".join(p.stderr.split())[:300] or
                                      "remote unavailable"))

    def list_records(self):
        p = self._run(["ls-remote", self.remote, self.ref_prefix + "/*"])
        if p.returncode != 0:
            raise ReservationUnavailable("git ls-remote failed")
        out = []
        for line in p.stdout.splitlines():
            parts = line.split()
            if len(parts) < 2:
                continue
            ref = parts[1]
            try:
                tail = ref[len(self.ref_prefix):].strip("/").split("/")
                season, week_s = tail[0], tail[1]
                week = int(week_s.replace("week-", ""))
                out.append(self.read(int(season), week))
            except Exception:
                continue
        return out
