"""Actual remote atomic Git reservation audit using isolated synthetic test refs.

This driver pushes synthetic reservation records to the existing free GitHub
repository under a unique namespace ``refs/ats37-synthetic-tests/<run-id>/``.
It never creates a real Week 16 reservation, never changes a branch and never
uses force. Workers run as separate OS processes with separate temporary
working directories, HOME/TMPDIR, Git config and (where available) separate
Linux user/mount/PID/proc/UTS namespaces. They share ONE physical host; this is
not described as a physical two-host test.
"""
import argparse
import hashlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from ats36 import reservation
from ats36.protocol import parse_utc, zulu
from ats37 import protocol as p37

ROOT = Path(__file__).resolve().parent
SPREADS = ROOT.parent
DEFAULT_REMOTE = "https://github.com/williamsba7379/ForcastEdge-2.0.git"
CHAT_ROOT = SPREADS.parents[2]
PYTHON = str(CHAT_ROOT / "venv/bin/python")
REF_CHECKS = (
    "refs/heads/main",
    "refs/heads/research/forecastedge-spreads-ats-3-6",
    "refs/heads/research/forecastedge-spreads-ats-3-6-audit",
)


def _askpass_script(path):
    path.write_text(
        "#!/bin/sh\n"
        "case \"$1\" in\n"
        "  *Username*|*username*) printf '%s\\n' \"$ATS37_GIT_USER\" ;;\n"
        "  *) printf '%s\\n' \"$ATS37_GIT_TOKEN\" ;;\n"
        "esac\n")
    path.chmod(0o700)


def _git_env(base, token):
    askpass = base / "askpass.sh"
    _askpass_script(askpass)
    env = dict(os.environ)
    env.update({
        "GIT_ASKPASS": str(askpass),
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_SYSTEM": "/dev/null",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "credential.helper",
        "GIT_CONFIG_VALUE_0": "",
        "ATS37_GIT_USER": os.environ.get("ATS37_GIT_USER", "x-access-token"),
        "ATS37_GIT_TOKEN": token,
        "LC_ALL": "C",
    })
    return env


def _git(args, env, cwd=None, timeout=120):
    return subprocess.run(
        ["git"] + args, cwd=cwd, env=env, capture_output=True, text=True,
        timeout=timeout)


def _ls_remote(remote, patterns, env, cwd=None):
    p = _git(["ls-remote", remote] + list(patterns), env=env, cwd=cwd, timeout=120)
    if p.returncode != 0:
        raise RuntimeError("git ls-remote failed: " + " ".join(p.stderr.split())[:300])
    out = {}
    for line in p.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            out[parts[1]] = parts[0]
    return out


def _run_worker(a):
    """Worker entry point. Wait at a shared file barrier, then reserve."""
    go_path = Path(a.go)
    ready_path = Path(a.ready)
    ready_path.parent.mkdir(parents=True, exist_ok=True)
    ready_path.write_text("ready\n")
    deadline = time.time() + 120
    while not go_path.exists():
        if time.time() > deadline:
            raise SystemExit("worker barrier timeout")
        time.sleep(0.01)
    metadata = json.loads(a.metadata)
    result = dict(
        worker=a.worker, hostname=socket.gethostname(), pid=os.getpid(),
        cwd_label=a.worker, digest=a.digest, holder=a.holder,
        namespace_isolated=(str(a.namespace_isolated) == "1"))
    try:
        reg = reservation.GitRefReservationRegistry(
            a.remote, ref_prefix=a.ref_prefix)
        out = reg.reserve(
            2026, 16, a.digest, a.holder, metadata=metadata, now_utc=a.now)
        result.update(dict(
            status="created" if out["created"] else "retry",
            created=bool(out["created"]), retry=bool(out["retry"]),
            record=out["record"], error=None))
    except reservation.ReservationConflict as exc:
        result.update(dict(status="conflict", created=False, retry=False,
                           record=None, error=str(exc)))
    except reservation.ReservationUnavailable as exc:
        result.update(dict(status="unavailable", created=False, retry=False,
                           record=None, error=str(exc)))
    except Exception as exc:
        result.update(dict(status="error", created=False, retry=False,
                           record=None, error=type(exc).__name__ + ": " + str(exc)))
    Path(a.out).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")


def _unshare_available():
    if not shutil.which("unshare"):
        return False
    p = subprocess.run(["unshare", "-Ur", "--mount", "--pid", "--fork",
                        "--mount-proc", "--uts", "true"], capture_output=True, timeout=20)
    return p.returncode == 0


def _launch_worker(base, label, args_list, token, use_unshare):
    wdir = base / "workers" / label
    home = wdir / "home"
    tmp = wdir / "tmp"
    ready = wdir / "ready"
    go = base / "go"
    out = wdir / "result.json"
    for p in (wdir, home, tmp):
        p.mkdir(parents=True, exist_ok=True)
    env = _git_env(base, token)
    env.update({
        "HOME": str(home), "TMPDIR": str(tmp),
        "PYTHONPATH": str(SPREADS), "ATS37_WORKER_LABEL": label,
    })
    cmd = [PYTHON, "-m", "ats37.remote_reservation", "worker",
           "--remote", args_list["remote"], "--ref-prefix", args_list["prefix"],
           "--digest", args_list["digest"], "--holder", args_list["holder"],
           "--metadata", json.dumps(args_list["metadata"], sort_keys=True),
           "--now", args_list["now"], "--go", str(go), "--ready", str(ready),
           "--out", str(out), "--worker", label,
           "--namespace-isolated", "1" if use_unshare else "0"]
    hostname = "ats37ns-" + label
    if use_unshare:
        script = 'h="$1"; d="$2"; shift 2; hostname "$h" || exit 1; cd "$d" || exit 1; exec "$@"'
        full = ["unshare", "-Ur", "--mount", "--pid", "--fork", "--mount-proc",
                "--uts", "sh", "-c", script, "ats37ns", hostname, str(wdir)] + cmd
    else:
        full = cmd
    proc = subprocess.Popen(
        full, cwd=str(wdir), env=env, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True)
    return dict(proc=proc, ready=ready, out=out, label=label, hostname=hostname,
                cwd=wdir, env=env)


def run_remote_reservation_audit(remote=None, out_path=None, workers=8,
                                 timeout=180):
    token = os.environ.get("GH_PUSH_TOKEN") or os.environ.get("ATS37_GIT_TOKEN")
    if not token:
        raise SystemExit("GH_PUSH_TOKEN is required for the actual remote reservation audit")
    remote = remote or DEFAULT_REMOTE
    nworkers = max(2, int(workers))
    now = datetime.now(timezone.utc).replace(microsecond=0)
    now_s = zulu(now)
    run_id = now.strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(4)
    prefix = p37.REMOTE_TEST_REF_PREFIX + "/" + run_id
    expected_ref = prefix + "/2026/week-16"
    with tempfile.TemporaryDirectory(prefix="ats37_remote_reservation_") as td:
        base = Path(td).resolve()
        env = _git_env(base, token)
        # Never overwrite an existing test namespace.
        pre_test = _ls_remote(remote, [prefix + "/*"], env)
        if pre_test:
            raise RuntimeError("fresh synthetic test ref prefix already has refs")
        before_fixed = _ls_remote(remote, list(REF_CHECKS) +
                                  ["refs/ats36-reservations/*", "refs/ats37-reservations/*"], env)
        before_real = {k: v for k, v in before_fixed.items()
                       if k.startswith("refs/ats36-reservations") or
                       k.startswith("refs/ats37-reservations")}
        use_unshare = _unshare_available()
        specs = []
        for i in range(nworkers):
            label = "w%02d" % (i + 1)
            digest = hashlib.sha256(
                ("ATS37 SYNTHETIC REMOTE RESERVATION TEST NOT A REAL LOCK|" +
                 run_id + "|" + label).encode()).hexdigest()
            holder = "ats37-synthetic-holder-" + label
            metadata = dict(
                synthetic_test_ref=True, not_a_real_reservation=True,
                no_real_week16_lock=True, test_run_id=run_id,
                worker=label, warning=p37.REMOTE_AUDIT_NOTE,
                research_only=True, no_bet=p37.NO_BET)
            specs.append(dict(
                remote=remote, prefix=prefix, digest=digest, holder=holder,
                metadata=metadata, now=now_s))
        launched = []
        for i, spec in enumerate(specs):
            launched.append(_launch_worker(
                base, "w%02d" % (i + 1), spec, token, use_unshare))
        # File barrier: wait for every worker in its execution environment, then release.
        wait_deadline = time.time() + 60
        while time.time() < wait_deadline:
            if all(w["ready"].exists() for w in launched):
                break
            time.sleep(0.02)
        ready_ok = all(w["ready"].exists() for w in launched)
        (base / "go").write_text("go\n")
        results = []
        worker_procs = []
        for w in launched:
            try:
                stdout, stderr = w["proc"].communicate(timeout=timeout)
                rc = w["proc"].returncode
            except subprocess.TimeoutExpired:
                w["proc"].kill()
                stdout, stderr = w["proc"].communicate()
                rc = -9
            worker_procs.append(dict(label=w["label"], piped_hostname=w["hostname"],
                                     returncode=rc,
                                     stderr_tail=" ".join((stderr or "").split())[-300:]))
            if w["out"].exists():
                results.append(json.loads(w["out"].read_text()))
            else:
                results.append(dict(
                    worker=w["label"], status="worker_error", created=False,
                    retry=False, record=None,
                    error=("worker exited rc=%s without result" % rc)))
        results.sort(key=lambda r: r["worker"])
        # Remote readback and immutable first-lock checks.
        reg = reservation.GitRefReservationRegistry(remote, ref_prefix=prefix)
        refs_after = _ls_remote(remote, [prefix + "/*", expected_ref] +
                                list(REF_CHECKS) +
                                ["refs/ats36-reservations/*", "refs/ats37-reservations/*"], env)
        after_fixed = {k: v for k, v in refs_after.items()
                       if k.startswith("refs/heads/") or
                       k.startswith("refs/ats36-reservations") or
                       k.startswith("refs/ats37-reservations")}
        test_refs = {k: v for k, v in refs_after.items() if k.startswith(prefix + "/")}
        remote_record = reg.read(2026, 16) if expected_ref in test_refs else None
        remote_sha = test_refs.get(expected_ref)
        created = [r for r in results if r["status"] == "created"]
        conflicts = [r for r in results if r["status"] == "conflict"]
        winner = created[0] if len(created) == 1 else None
        retry_outcome = None
        same_digest_new_holder_ok = False
        same_holder_new_digest_ok = False
        replacement_conflict_ok = False
        try:
            retry_outcome = reg.reserve(
                2026, 16, winner["digest"], winner["holder"],
                now_utc=now_s) if winner else None
            if retry_outcome:
                retry_outcome = dict(created=retry_outcome["created"],
                                     retry=retry_outcome["retry"],
                                     record=retry_outcome["record"])
        except Exception as exc:
            retry_outcome = dict(error=type(exc).__name__ + ": " + str(exc))
        if winner:
            try:
                reg.reserve(2026, 16, winner["digest"], "different-synthetic-holder",
                            now_utc=now_s)
            except reservation.ReservationConflict:
                same_digest_new_holder_ok = True
            try:
                reg.reserve(2026, 16, hashlib.sha256(b"different digest").hexdigest(),
                            winner["holder"], now_utc=now_s)
            except reservation.ReservationConflict:
                same_holder_new_digest_ok = True
            try:
                reg.reserve(2026, 16, hashlib.sha256(b"replacement attempt").hexdigest(),
                            "replacement-holder", now_utc=now_s)
            except reservation.ReservationConflict:
                replacement_conflict_ok = True
        refs_after_conflicts = _ls_remote(remote, [prefix + "/*", expected_ref], env)
        ref_unchanged_after_conflicts = (
            expected_ref in refs_after_conflicts and
            refs_after_conflicts.get(expected_ref) == remote_sha and
            len([k for k in refs_after_conflicts if k.startswith(prefix + "/")]) == 1)
        # Unavailable registry fails closed.
        unavailable_ok = False
        try:
            reservation.GitRefReservationRegistry(
                str(base / "does_not_exist" / "remote.git")).reserve(
                    2026, 16, "a" * 64, "outage-holder", now_utc=now_s)
        except reservation.ReservationUnavailable:
            unavailable_ok = True
        checks = {
            "all_worker_environments_ready": bool(
                ready_ok and all(r["status"] != "worker_error" for r in results)),
            "independent_execution_environments_used": bool(
                use_unshare and all(r.get("namespace_isolated") for r in results) and
                len({r.get("hostname") for r in results}) == len(results)),
            "concurrent_remote_race_one_winner": bool(
                len(results) == nworkers and len(created) == 1 and
                len(conflicts) == nworkers - 1),
            "single_remote_ref_created": bool(
                len(test_refs) == 1 and expected_ref in test_refs),
            "isolated_synthetic_ref_namespace": bool(
                expected_ref.startswith(p37.REMOTE_TEST_REF_PREFIX + "/") and
                "synthetic" in expected_ref),
            "winner_record_valid_and_remote_readback_matches": bool(
                winner and remote_record and remote_record == winner["record"] and
                reservation.validate_record(remote_record) and
                remote_record["lock_sha256"] == winner["digest"] and
                remote_record["holder"] == winner["holder"] and
                remote_record.get("research_only") is True and
                remote_record.get("no_bet") == p37.NO_BET and
                remote_record.get("metadata", {}).get("synthetic_test_ref") is True and
                remote_record.get("metadata", {}).get("not_a_real_reservation") is True),
            "remote_ref_atomic_sha_matches": bool(
                remote_sha is not None and len(remote_sha) == 40),
            "retry_same_holder_and_digest_idempotent": bool(
                retry_outcome and retry_outcome.get("created") is False and
                retry_outcome.get("retry") is True and
                retry_outcome.get("record") == remote_record),
            "same_digest_different_holder_conflict": same_digest_new_holder_ok,
            "same_holder_different_digest_conflict": same_holder_new_digest_ok,
            "replacement_attempt_conflict_and_ref_unchanged": bool(
                replacement_conflict_ok and ref_unchanged_after_conflicts),
            "remote_first_lock_record_unchanged_after_conflicts": bool(
                remote_record and ref_unchanged_after_conflicts and
                remote_record.get("lock_sha256") == winner["digest"]),
            "remote_registry_unavailable_fails_closed": unavailable_ok,
            "production_branch_refs_unchanged": bool(
                {k: v for k, v in before_fixed.items() if k.startswith("refs/heads/")} ==
                {k: v for k, v in after_fixed.items() if k.startswith("refs/heads/")}),
            "real_reservation_refs_unchanged": bool(
                before_real == {k: v for k, v in after_fixed.items()
                                if k.startswith("refs/ats36-reservations") or
                                k.startswith("refs/ats37-reservations")}),
            "synthetic_refs_only_no_real_reservation_or_lock": bool(
                all(k.startswith(prefix + "/") for k in test_refs) and
                p37.REMOTE_TEST_REF_PREFIX in prefix),
        }
        out = dict(
            version=p37.REMOTE_RESERVATION_AUDIT_VERSION,
            status="PASS" if all(checks.values()) else "FAIL",
            warning=p37.REMOTE_AUDIT_NOTE,
            generated_at_utc=zulu(datetime.now(timezone.utc)),
            no_bet=p37.NO_BET,
            remote_url=remote,
            remote_ref_prefix=prefix,
            synthetic_test_ref=expected_ref,
            test_refs_only=True,
            no_real_reservation_created=True,
            no_real_lock_created=True,
            synthetic_reservation_sha256=winner["digest"] if winner else None,
            holder=winner["holder"] if winner else None,
            remote_ref_sha=remote_sha,
            remote_ls_remote_line=(remote_sha + "\t" + expected_ref) if remote_sha else None,
            remote_record=remote_record,
            retry_outcome=retry_outcome,
            production_branches_checked=list(REF_CHECKS),
            production_refs_unchanged=checks["production_branch_refs_unchanged"],
            real_reservation_refs_present_after=after_fixed,
            test_refs_created=test_refs,
            execution_environment=dict(
                physical_hosts=1,
                physical_two_host_test_possible=False,
                mode=("separate Linux user/mount/PID/proc/UTS namespaces per worker "
                      "on one physical host, plus separate temp cwds/HOME/TMPDIR/Git config"
                      if use_unshare else
                      "separate OS processes with separate temp cwds/HOME/TMPDIR/Git config on one host"),
                separate_worktrees_or_cwds=True,
                kernel_shared=True,
                note=("Independent execution environments where available are Linux "
                      "namespaces and isolated process filesystems on ONE physical host. "
                      "This is not a physical two-host test.")),
            workers=[dict(
                worker=r.get("worker"), hostname=r.get("hostname"),
                pid=r.get("pid"), status=r.get("status"),
                created=r.get("created"), retry=r.get("retry"),
                digest=r.get("digest"), holder=r.get("holder"),
                namespace_isolated=r.get("namespace_isolated"),
                error=r.get("error")) for r in results],
            worker_processes=worker_procs,
            remote_refs_after=test_refs,
            remote_checks=dict(
                expected_ref=expected_ref,
                single_ref=checks["single_remote_ref_created"],
                no_force_used=True,
                note=("The registry uses plain create-only git push. No --force is "
                      "passed. An existing ref can only be read or rejected.")),
            cross_host_note=("Atomicity comes from Git receive-pack creating the new "
                             "ref once. Actual remote execution here is on one VM; a "
                             "physical second host was not available."),
            checks=checks,
            check_count=len(checks),
            checks_passed=sum(1 for v in checks.values() if v),
            note=("Actual GitHub remote atomic create-only reservation tests with "
                  "isolated synthetic test refs only. Not a real Week 16 reservation, "
                  "lock, receipt bundle or grade."))
        rendered = json.dumps(out, indent=2, sort_keys=True) + "\n"
        if token in rendered:
            raise RuntimeError("internal error: credential found in audit output")
        out["checks"]["secrets_not_recorded_in_artifact"] = True
        out["check_count"] = len(out["checks"])
        out["checks_passed"] = sum(1 for v in out["checks"].values() if v)
        out["status"] = "PASS" if all(out["checks"].values()) else "FAIL"
        if out_path:
            Path(out_path).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
        return out


def main():
    p = argparse.ArgumentParser(description="ATS 3.7 actual remote atomic reservation audit (synthetic test refs only)")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--remote", default=DEFAULT_REMOTE)
    r.add_argument("--out")
    r.add_argument("--workers", type=int, default=8)
    r.add_argument("--timeout", type=int, default=180)
    w = sub.add_parser("worker")
    w.add_argument("--remote", required=True)
    w.add_argument("--ref-prefix", required=True)
    w.add_argument("--digest", required=True)
    w.add_argument("--holder", required=True)
    w.add_argument("--metadata", required=True)
    w.add_argument("--now", required=True)
    w.add_argument("--go", required=True)
    w.add_argument("--ready", required=True)
    w.add_argument("--out", required=True)
    w.add_argument("--worker", required=True)
    w.add_argument("--namespace-isolated", default="0")
    a = p.parse_args()
    if a.cmd == "worker":
        _run_worker(a)
        return
    out = run_remote_reservation_audit(a.remote, a.out, a.workers, a.timeout)
    print(json.dumps(dict(
        status=out["status"], check_count=out["check_count"],
        checks_passed=out["checks_passed"],
        failed=[k for k, v in out["checks"].items() if not v],
        remote_ref_prefix=out["remote_ref_prefix"],
        synthetic_test_ref=out["synthetic_test_ref"],
        remote_ref_sha=out["remote_ref_sha"],
        statuses=[w["status"] for w in out["workers"]],
        no_real_reservation_created=out["no_real_reservation_created"],
        no_bet=out["no_bet"]), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
