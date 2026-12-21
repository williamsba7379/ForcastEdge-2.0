#!/usr/bin/env python3
"""Serve the approved Pareto 3.2 runner sign-in page with pinned integrity.

Research only. NO BET. This launcher reads the exact approved blobs from the
local git object store, checks their SHA-256 digests, and starts the approved
static server on loopback only. It never reads credentials, never changes the
page source, and never contacts Supabase.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

APPROVED_COMMIT = "7dae54fdbc0c022a223c30ab461c6f5e85ba7ae3"
PAGE_PATH = "research/pareto32/runner_login"
LOOPBACK_HOST = "127.0.0.1"
DEFAULT_PORT = 3000

# Pinned from the approved commit. Keep these values in git history so the
# launcher never trusts the current working tree for what it serves.
APPROVED_FILES = {
    "index.html": "5860e0e379bd4019e6644347bedb06ca10c053dee2ef70786068642c7a1469ed",
    "app.js": "b47a5761dd215f1b77a702736457306b48a5edb8627e5ba55af36bac03df219a",
    "style.css": "cc7ec33fc3a80f48bcc5efd3a41098f3bbf4f365c6a85e206c6b56869fdfde80",
    "serve.py": "0c650c588fa6064b9262740919b01e44178bfa19bd937fb8607aa9164739a531",
    "robots.txt": "331ea9090db0c9f6f597bd9840fd5b171830f6e0b3ba1cb24dfa91f0c95aedc1",
    "README.md": "9cd06225150267b8c3db33fc7a53f1d74c5ea087d1356257678659447cde019b",
}

REPO_ROOT = Path(__file__).resolve().parents[3]


class IntegrityError(RuntimeError):
    """Raised when the approved commit or any pinned file cannot be verified."""


def read_approved_blob(repo_root: Path, name: str) -> bytes:
    """Read one blob directly from the pinned commit, not the working tree."""
    spec = f"{APPROVED_COMMIT}:{PAGE_PATH}/{name}"
    env = os.environ.copy()
    env["GIT_NO_REPLACE_OBJECTS"] = "1"
    env["LC_ALL"] = "C"
    try:
        result = subprocess.run(
            ["git", "-C", str(repo_root), "cat-file", "blob", spec],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            env=env,
        )
    except FileNotFoundError as exc:
        raise IntegrityError("git_not_found") from exc
    if result.returncode != 0:
        raise IntegrityError(
            f"approved_blob_unavailable path={PAGE_PATH}/{name} commit={APPROVED_COMMIT}"
        )
    return result.stdout


def verify_approved_tree(
    repo_root: Path = REPO_ROOT,
    approved_files: dict[str, str] | None = None,
) -> list[tuple[str, str, bytes]]:
    """Return verified (name, sha256, bytes) tuples, or fail closed."""
    expected_map = APPROVED_FILES if approved_files is None else approved_files
    verified: list[tuple[str, str, bytes]] = []
    for name, expected_hash in expected_map.items():
        if Path(name).name != name:
            raise IntegrityError(f"invalid_filename name={name!r}")
        data = read_approved_blob(repo_root, name)
        actual_hash = hashlib.sha256(data).hexdigest()
        if actual_hash != expected_hash:
            raise IntegrityError(
                f"hash_mismatch path={PAGE_PATH}/{name} "
                f"expected={expected_hash} actual={actual_hash}"
            )
        verified.append((name, actual_hash, data))
    if not verified:
        raise IntegrityError("no_files_configured")
    return verified


def write_verified_tree(dest: Path, verified: list[tuple[str, str, bytes]]) -> None:
    """Write only verified bytes to a fresh private directory."""
    if dest.exists():
        if not dest.is_dir():
            raise IntegrityError("temporary_path_not_directory")
        os.chmod(dest, 0o700)
    else:
        dest.mkdir(mode=0o700, parents=True)
    for name, _digest, data in verified:
        target = dest / name
        if target.parent != dest:
            raise IntegrityError(f"invalid_filename name={name!r}")
        with open(target, "xb") as handle:
            handle.write(data)
        os.chmod(target, 0o600)


def print_receipt(verified: list[tuple[str, str, bytes]]) -> None:
    print(f"APPROVED_COMMIT={APPROVED_COMMIT}", flush=True)
    for name, digest, data in verified:
        print(
            f"VERIFIED_FILE={PAGE_PATH}/{name} SHA256={digest} BYTES={len(data)}",
            flush=True,
        )
    print(f"VERIFY_RESULT=PASS FILES={len(verified)}", flush=True)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Verify the pinned files and exit without starting the server.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help="Loopback port. Use 0 to pick a free port. Default: 3000.",
    )
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    return args


def run_server(verified: list[tuple[str, str, bytes]], port: int) -> int:
    """Serve the verified tree on loopback and wait for the operator to stop."""
    with tempfile.TemporaryDirectory(prefix="pareto32-runner-login-") as tmp:
        tmp_path = Path(tmp)
        write_verified_tree(tmp_path, verified)
        command = [
            sys.executable,
            "-I",
            "-B",
            str(tmp_path / "serve.py"),
            "--host",
            LOOPBACK_HOST,
            "--port",
            str(port),
        ]
        child = subprocess.Popen(command, stdout=subprocess.PIPE, text=True)

        def request_stop(_signum: int, _frame: object) -> None:
            raise KeyboardInterrupt

        previous_handlers: dict[int, object] = {}
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                previous_handlers[sig] = signal.signal(sig, request_stop)
            except (OSError, ValueError):
                pass
        try:
            first_line = child.stdout.readline() if child.stdout is not None else ""
            if not first_line.startswith("RUNNER_LOGIN_PORT="):
                child.wait()
                print("SERVER_ERROR=START_FAILED", file=sys.stderr, flush=True)
                return 1
            try:
                actual_port = int(first_line.strip().split("=", 1)[1])
            except (IndexError, ValueError):
                print("SERVER_ERROR=PORT_PARSE_FAILED", file=sys.stderr, flush=True)
                return 1
            print(f"RUNNER_LOGIN_PORT={actual_port}", flush=True)
            print(f"RUNNER_LOGIN_URL=http://{LOOPBACK_HOST}:{actual_port}/", flush=True)
            print("STOP_HINT=PRESS_CTRL_C_TO_STOP_AND_DELETE_TEMP_FILES", flush=True)
            return child.wait()
        except KeyboardInterrupt:
            return 130
        finally:
            for sig, handler in previous_handlers.items():
                signal.signal(sig, handler)
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        verified = verify_approved_tree()
    except IntegrityError as exc:
        print(f"INTEGRITY_ERROR {exc}", file=sys.stderr, flush=True)
        print("VERIFY_RESULT=FAIL SERVER_NOT_STARTED", file=sys.stderr, flush=True)
        return 2

    print_receipt(verified)
    if args.verify_only:
        return 0
    return run_server(verified, args.port)


if __name__ == "__main__":
    raise SystemExit(main())
