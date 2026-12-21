#!/usr/bin/env python3
"""Tests for the pinned-integrity local launcher.

These tests use only the local git object store and a loopback HTTP server.
They make zero live Supabase requests, use zero credentials and write no
reservations.
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
import queue
import subprocess
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
LAUNCHER = HERE / "run_runner_login_verified.py"


def load_launcher():
    spec = importlib.util.spec_from_file_location("run_runner_login_verified", LAUNCHER)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def git_blob(commit: str, spec_path: str) -> bytes:
    env = os.environ.copy()
    env["GIT_NO_REPLACE_OBJECTS"] = "1"
    env["LC_ALL"] = "C"
    result = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "cat-file", "blob", f"{commit}:{spec_path}"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        env=env,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr.decode("utf-8", "replace"))
    return result.stdout


class VerifiedLauncherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_launcher()

    def test_pinned_hashes_match_approved_git_commit(self):
        resolved = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "rev-parse", f"{self.mod.APPROVED_COMMIT}^{{commit}}"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
        self.assertEqual(resolved.returncode, 0, resolved.stderr)
        self.assertEqual(resolved.stdout.strip(), self.mod.APPROVED_COMMIT)
        self.assertGreaterEqual(len(self.mod.APPROVED_FILES), 5)
        for name, expected in self.mod.APPROVED_FILES.items():
            data = git_blob(self.mod.APPROVED_COMMIT, f"{self.mod.PAGE_PATH}/{name}")
            self.assertEqual(hashlib.sha256(data).hexdigest(), expected, name)

    def test_verify_only_reports_all_pinned_files(self):
        result = subprocess.run(
            [sys.executable, "-I", str(LAUNCHER), "--verify-only"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
            cwd=str(REPO_ROOT),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"APPROVED_COMMIT={self.mod.APPROVED_COMMIT}", result.stdout)
        self.assertIn(
            f"VERIFY_RESULT=PASS FILES={len(self.mod.APPROVED_FILES)}",
            result.stdout,
        )
        for name, digest in self.mod.APPROVED_FILES.items():
            self.assertIn(
                f"VERIFIED_FILE={self.mod.PAGE_PATH}/{name} SHA256={digest}",
                result.stdout,
            )
        self.assertNotIn("sb_publishable_", result.stdout)
        self.assertNotIn("Bearer ", result.stdout)

    def test_hash_mismatch_fails_closed(self):
        with mock.patch.dict(self.mod.APPROVED_FILES, {"index.html": "0" * 64}):
            with self.assertRaises(self.mod.IntegrityError) as ctx:
                self.mod.verify_approved_tree(repo_root=REPO_ROOT)
        message = str(ctx.exception)
        self.assertIn("hash_mismatch", message)
        self.assertIn("index.html", message)

    def test_missing_approved_commit_fails_closed(self):
        original_commit = self.mod.APPROVED_COMMIT
        try:
            self.mod.APPROVED_COMMIT = "0" * 40
            with self.assertRaises(self.mod.IntegrityError) as ctx:
                self.mod.verify_approved_tree(repo_root=REPO_ROOT)
        finally:
            self.mod.APPROVED_COMMIT = original_commit
        self.assertIn("approved_blob_unavailable", str(ctx.exception))

    def test_host_override_is_not_accepted(self):
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                str(LAUNCHER),
                "--verify-only",
                "--host",
                "0.0.0.0",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
            cwd=str(REPO_ROOT),
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("unrecognized arguments", result.stderr)

    def test_serves_exact_verified_bytes_on_loopback_only(self):
        proc = subprocess.Popen(
            [sys.executable, "-I", str(LAUNCHER), "--port", "0"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=str(REPO_ROOT),
        )
        url = None
        lines: list[str] = []
        line_queue: queue.Queue[str] = queue.Queue()
        stderr_lines: list[str] = []

        def read_stdout() -> None:
            assert proc.stdout is not None
            for line in proc.stdout:
                line_queue.put(line.rstrip("\n"))

        def read_stderr() -> None:
            assert proc.stderr is not None
            stderr_lines.extend(line.rstrip("\n") for line in proc.stderr)

        stdout_thread = threading.Thread(target=read_stdout, daemon=True)
        stderr_thread = threading.Thread(target=read_stderr, daemon=True)
        stdout_thread.start()
        stderr_thread.start()
        try:
            for _ in range(40):
                try:
                    line = line_queue.get(timeout=10)
                except queue.Empty:
                    break
                lines.append(line)
                if line.startswith("RUNNER_LOGIN_URL="):
                    url = line.strip().split("=", 1)[1]
                    break
            if url is None:
                self.fail(f"launcher did not print URL: {lines!r} stderr={stderr_lines!r}")

            self.assertTrue(url.startswith("http://127.0.0.1:"), url)
            self.assertRegex(url, r"^http://127\.0\.0\.1:\d+/$")
            self.assertTrue(
                any(line.startswith("VERIFY_RESULT=PASS") for line in lines), lines
            )

            for file_name, route in (
                ("index.html", "/"),
                ("app.js", "/app.js"),
                ("style.css", "/style.css"),
                ("robots.txt", "/robots.txt"),
            ):
                with urllib.request.urlopen(f"{url.rstrip('/')}{route}", timeout=5) as response:
                    body = response.read()
                    self.assertEqual(response.status, 200, route)
                    self.assertEqual(
                        hashlib.sha256(body).hexdigest(),
                        self.mod.APPROVED_FILES[file_name],
                        route,
                    )
                    if route == "/":
                        csp = response.headers.get("Content-Security-Policy", "")
                        self.assertIn("default-src 'none'", csp)
                        self.assertIn("form-action 'none'", csp)
                        self.assertIn("no-store", response.headers.get("Cache-Control", ""))
                        self.assertEqual(response.headers.get("Referrer-Policy"), "no-referrer")
                        self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")

            with self.assertRaises(urllib.error.HTTPError) as post_ctx:
                request = urllib.request.Request(
                    url,
                    data=b"should=not-be-accepted",
                    method="POST",
                )
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(post_ctx.exception.code, 405)
            self.assertIsNone(post_ctx.exception.headers.get("Set-Cookie"))

            with self.assertRaises(urllib.error.HTTPError) as readme_ctx:
                urllib.request.urlopen(f"{url}README.md", timeout=5)
            self.assertEqual(readme_ctx.exception.code, 404)
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=10)
            stdout_thread.join(timeout=5)
            stderr_thread.join(timeout=5)
            if proc.stdout is not None:
                proc.stdout.close()
            if proc.stderr is not None:
                proc.stderr.close()

        self.assertNotIn("sb_publishable_", "".join(lines + stderr_lines))
        self.assertNotIn("Bearer ", "".join(lines + stderr_lines))


if __name__ == "__main__":
    unittest.main(verbosity=2)
