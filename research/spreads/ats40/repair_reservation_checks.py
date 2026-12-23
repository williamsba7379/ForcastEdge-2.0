"""ATS40-03 shared remote atomic reservation checks and multi-worker races."""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from ats36 import reservation
from ats40 import operational, reservations

PACKAGE_DIR = Path(__file__).resolve().parent
SPREADS = PACKAGE_DIR.parent

WORKER_SCRIPT = r'''
import json, os, sys, time
from pathlib import Path
from ats36 import reservation
remote, week_s, digest, holder, go, ready = sys.argv[1:7]
Path(ready).write_text("ready")
deadline = time.time() + 30
while not os.path.exists(go):
    if time.time() > deadline:
        print(json.dumps({"ok": False, "error_type": "Timeout"}))
        sys.exit(2)
    time.sleep(0.002)
reg = reservation.GitRefReservationRegistry(
    remote, ref_prefix="refs/ats40-test-reservations")
try:
    out = reg.reserve(2026, int(week_s), digest, holder,
                      now_utc="2026-12-23T12:00:00.000Z")
    print(json.dumps({
        "ok": True, "created": out["created"], "retry": out["retry"],
        "holder": out["record"]["holder"],
        "lock_sha256": out["record"]["lock_sha256"],
        "reservation_sha256": out["record"]["reservation_sha256"],
    }))
except reservation.ReservationConflict as exc:
    print(json.dumps({"ok": False, "error_type": "ReservationConflict",
                      "error": str(exc)}))
'''


def _git(args, cwd=None):
    return subprocess.run(["git"] + args, cwd=cwd, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, timeout=60)


def _race(base, bare, week, digest, holders, tag):
    work = Path(base) / tag
    work.mkdir(parents=True, exist_ok=True)
    go = work / "go"
    procs = []
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SPREADS)
    code = "import sys\n" + WORKER_SCRIPT
    for i, holder in enumerate(holders):
        ready = work / f"ready-{i}"
        proc = subprocess.Popen(
            [sys.executable, "-c", code, str(bare), str(week), digest,
             holder, str(go), str(ready)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, text=True)
        procs.append((proc, ready, holder))
    deadline = time.time() + 15
    while time.time() < deadline and not all(r.exists() for _, r, _ in procs):
        time.sleep(0.01)
    go.write_text("go")
    results = []
    for proc, _ready, holder in procs:
        out, err = proc.communicate(timeout=60)
        parsed = None
        for line in reversed(out.splitlines()):
            try:
                parsed = json.loads(line)
                break
            except json.JSONDecodeError:
                continue
        results.append({
            "holder": holder, "returncode": proc.returncode,
            "result": parsed, "stderr_tail": err[-300:],
        })
    return results


def _remote_refs(bare):
    proc = _git(["ls-remote", str(bare), "refs/ats40-test-reservations/*"])
    if proc.returncode != 0:
        raise RuntimeError("ls-remote failed: " + proc.stderr)
    return [line.split()[1] for line in proc.stdout.splitlines() if line.strip()]


def run_remote_reservation_checks():
    checks = {}
    details = {}
    with tempfile.TemporaryDirectory(prefix="ats40_remote_res_") as td:
        base = Path(td)
        # Policy unit checks.
        local = reservation.LocalFileRegistry(base / "local")
        bare = base / "bare.git"
        init = _git(["init", "--bare", "-q", str(bare)])
        checks["bare_remote_initialized"] = init.returncode == 0
        gitreg = reservation.GitRefReservationRegistry(
            str(bare), ref_prefix="refs/ats40-test-reservations")
        checks["local_registry_not_shared_remote"] = not reservations.is_shared_remote_atomic(local)
        checks["git_ref_registry_is_shared_remote"] = reservations.is_shared_remote_atomic(gitreg)
        try:
            reservations.require_reservation_registry(
                local, official=True, label="probe")
            local_rejected = False
            local_err = None
        except reservations.ReservationPolicyError as exc:
            local_rejected = True
            local_err = str(exc)
        checks["official_local_registry_rejected_by_policy"] = bool(
            local_rejected and "shared remote atomic" in (local_err or ""))
        policy_ok = reservations.require_reservation_registry(
            gitreg, official=True, label="probe")
        checks["official_git_registry_accepted_by_policy"] = bool(
            policy_ok["shared_remote_atomic"] is True and
            policy_ok["registry_kind"] == "git-ref-remote-atomic")

        # Actual operational publication rejects local registry for official.
        for tag, fn in (
                ("primary", operational.publish_strict),
                ("path", operational.publish_path_strict)):
            try:
                if tag == "primary":
                    fn(None, {"synthetic_rehearsal": True}, {}, {},
                       "2026-12-30T16:00:00.000Z", [],
                       {}, local, "holder", season=2026, week=17,
                       now_utc="2026-12-29T05:00:00.000Z",
                       window_open_utc="2026-12-29T04:30:00.000Z", official=True)
                else:
                    fn(None, {}, {"synthetic_rehearsal": True}, {},
                       "2026-12-30T16:00:00.000Z", {},
                       local, "holder", season=2026, week=17,
                       now_utc="2026-12-29T05:00:00.000Z",
                       window_open_utc="2026-12-29T04:30:00.000Z", official=True)
                rejected = False
                err = None
            except Exception as exc:
                rejected = True
                err = type(exc).__name__ + ": " + str(exc)
            checks[f"operational_{tag}_official_local_registry_rejected"] = bool(
                rejected and "shared remote atomic" in (err or ""))
            # With GitRef registry the policy passes, then synthetic official
            # payload fails closed before any network or reservation call.
            try:
                if tag == "primary":
                    fn(None, {"synthetic_rehearsal": True}, {}, {},
                       "2026-12-30T16:00:00.000Z", [],
                       {}, gitreg, "holder", season=2026, week=17,
                       now_utc="2026-12-29T05:00:00.000Z",
                       window_open_utc="2026-12-29T04:30:00.000Z", official=True)
                else:
                    fn(None, {}, {"synthetic_rehearsal": True}, {},
                       "2026-12-30T16:00:00.000Z", {},
                       gitreg, "holder", season=2026, week=17,
                       now_utc="2026-12-29T05:00:00.000Z",
                       window_open_utc="2026-12-29T04:30:00.000Z", official=True)
                rejected2 = False
                err2 = None
            except Exception as exc:
                rejected2 = True
                err2 = type(exc).__name__ + ": " + str(exc)
            checks[f"operational_{tag}_official_git_registry_passes_registry_gate"] = bool(
                rejected2 and "shared remote atomic" not in (err2 or "") and
                "synthetic" in (err2 or "").lower() and
                _remote_refs(bare) == [])
            details[f"operational_{tag}_git_registry_probe"] = {
                "error_type": type(err2).__name__ if err2 else None,
                "error": err2,
            }

        # Multi-worker race with different holders: exactly one winner.
        digest = "a" * 64
        holders = [f"worker-{i}" for i in range(6)]
        race = _race(base, bare, 17, digest, holders, "race_w17")
        parsed = [r["result"] or {} for r in race]
        created = [p for p in parsed if p.get("ok") and p.get("created")]
        conflicts = [p for p in parsed if p.get("error_type") == "ReservationConflict"]
        refs = _remote_refs(bare)
        winner = created[0] if len(created) == 1 else {}
        checks["multiworker_six_process_remote_race_one_winner"] = bool(
            all(r["returncode"] == 0 for r in race) and
            len(created) == 1 and len(conflicts) == 5 and
            len(refs) == 1 and refs[0].endswith("/2026/week-17") and
            winner.get("lock_sha256") == digest and
            winner.get("holder") in holders)
        details["week17_race"] = {
            "results": race, "created": len(created),
            "conflicts": len(conflicts), "refs": refs,
        }
        # Same winner holder and digest retry is idempotent.
        try:
            retry = gitreg.reserve(2026, 17, digest, winner.get("holder"),
                                   now_utc="2026-12-23T12:01:00.000Z")
            retry_ok = (retry["created"] is False and retry["retry"] is True and
                        retry["record"]["holder"] == winner.get("holder"))
            retry_err = None
        except Exception as exc:
            retry_ok = False
            retry_err = str(exc)
        checks["remote_same_holder_same_digest_retry_idempotent"] = bool(
            retry_ok and len(_remote_refs(bare)) == 1)
        # Different holder or different digest conflicts.
        try:
            gitreg.reserve(2026, 17, digest, "another-holder",
                           now_utc="2026-12-23T12:02:00.000Z")
            other_rejected = False
        except reservation.ReservationConflict:
            other_rejected = True
        except Exception:
            other_rejected = False
        try:
            gitreg.reserve(2026, 17, "b" * 64, winner.get("holder"),
                           now_utc="2026-12-23T12:03:00.000Z")
            digest_rejected = False
        except reservation.ReservationConflict:
            digest_rejected = True
        except Exception:
            digest_rejected = False
        checks["remote_different_holder_conflict"] = bool(
            other_rejected and len(_remote_refs(bare)) == 1)
        checks["remote_different_digest_same_holder_conflict"] = bool(
            digest_rejected and len(_remote_refs(bare)) == 1)
        checks["remote_single_ref_not_overwritten"] = bool(len(_remote_refs(bare)) == 1)

        # Multi-worker same-holder race: all workers may report success because
        # the identical reservation commit is idempotent on Git; there must be
        # zero conflicts, one identical reservation digest and exactly one ref.
        race2 = _race(base, bare, 18, "c" * 64,
                      ["same-holder"] * 4, "race_w18_same")
        parsed2 = [r["result"] or {} for r in race2]
        ok2 = [p for p in parsed2 if p.get("ok")]
        created2 = [p for p in parsed2 if p.get("ok") and p.get("created")]
        retries2 = [p for p in parsed2 if p.get("ok") and p.get("retry")]
        shas2 = {p.get("reservation_sha256") for p in ok2}
        refs2 = _remote_refs(bare)
        conflict2 = [p for p in parsed2 if p.get("error_type") == "ReservationConflict"]
        checks["multiworker_same_holder_race_all_idempotent_one_ref"] = bool(
            all(r["returncode"] == 0 for r in race2) and
            len(ok2) == 4 and len(conflict2) == 0 and
            len(created2) >= 1 and len(created2) + len(retries2) == 4 and
            len(shas2) == 1 and None not in shas2 and
            all(p.get("holder") == "same-holder" and
                p.get("lock_sha256") == "c" * 64 for p in ok2) and
            len(refs2) == 2 and
            any(r.endswith("/2026/week-18") for r in refs2))
        details["week18_same_holder_race"] = {
            "results": race2, "created": len(created2),
            "retries": len(retries2), "conflicts": len(conflict2),
            "unique_reservation_sha256": sorted(shas2), "refs": refs2,
        }
        details["policy"] = {
            "local_rejected": local_rejected, "local_error": local_err,
            "git_policy": policy_ok, "retry_error": retry_err,
        }
    passed = sum(1 for v in checks.values() if v)
    return {
        "version": "ats40-repair-remote-reservation-checks-1.0",
        "status": "PASS" if passed == len(checks) else "FAIL",
        "check_count": len(checks), "checks_passed": passed,
        "failed_checks": [k for k, v in checks.items() if not v],
        "checks": checks, "details": details,
    }
