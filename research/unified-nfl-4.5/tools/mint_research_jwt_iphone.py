#!/usr/bin/env python3
"""Mint both restricted research JWTs on iPhone with a-Shell (offline).

Run inside the free a-Shell app on iPhone/iPad after copying the staging
legacy JWT secret with the Supabase dashboard Copy button:

  python3 mint_research_jwt_iphone.py

The helper reads the secret from the iOS clipboard with `pbpaste`, never prints
or logs the secret or the tokens, clears the clipboard, then copies the worker
token (role bfo_research_worker) to the clipboard. After a Enter press it
copies the enqueuer token (role bfo_research_enqueuer). Paste each token only
into Freebuff Project Secrets (RESEARCH45_WORKER_KEY / RESEARCH45_ENQUEUER_KEY)
or the Render staging service environment. Never paste a token in chat, Git,
or logs.

The tokens are HS256 JWTs signed with the legacy JWT secret and match
tools/mint_research_jwt.py (header {"alg":"HS256","typ":"JWT"}, payload
{"iss":"supabase","role":<role>}, no expiry). No network call is made.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import subprocess
import sys

ROLES = (
    ("bfo_research_worker", "RESEARCH45_WORKER_KEY"),
    ("bfo_research_enqueuer", "RESEARCH45_ENQUEUER_KEY"),
)


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def mint(role: str, secret: str) -> str:
    if role not in {name for name, _ in ROLES}:
        raise ValueError("role is not an allowed restricted research role")
    if not secret or len(secret) < 16:
        raise ValueError("clipboard does not contain the staging legacy JWT secret")
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {"iss": "supabase", "role": role}
    signing_input = (
        f"{b64url(json.dumps(header, separators=(',', ':')).encode())}."
        f"{b64url(json.dumps(payload, separators=(',', ':')).encode())}"
    )
    signature = b64url(hmac.new(secret.encode("utf-8"), signing_input.encode("ascii"), hashlib.sha256).digest())
    return f"{signing_input}.{signature}"


def paste_clipboard() -> str:
    proc = subprocess.run(["pbpaste"], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError("pbpaste failed; run this helper inside a-Shell on iPhone")
    return proc.stdout.strip()


def copy_clipboard(text: str) -> None:
    proc = subprocess.run(["pbcopy"], input=text, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError("pbcopy failed; run this helper inside a-Shell on iPhone")


def main() -> int:
    try:
        secret = paste_clipboard()
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if len(secret) < 16 or secret.startswith("sb_"):
        print("ERROR: clipboard does not hold the legacy JWT secret. Copy it from Supabase JWT Keys > Legacy JWT Secret first.", file=sys.stderr)
        return 2
    try:
        tokens = {role: mint(role, secret) for role, _ in ROLES}
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    finally:
        # Remove the secret from the clipboard before copying any token.
        try:
            copy_clipboard("")
        except RuntimeError:
            pass
    secret = ""
    first = True
    for role, env_name in ROLES:
        if not first:
            input("Press Enter to replace the clipboard with the enqueuer token... ")
        first = False
        try:
            copy_clipboard(tokens[role])
        except RuntimeError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        tokens[role] = ""
        print(f"Copied the {role} token to the clipboard.")
        print(f"Paste it into {env_name}. It is not shown here on purpose.")
        if role == "bfo_research_worker":
            print("Save it in Freebuff Secrets and in the Render staging service, then return here.")
    print("Done. Both tokens were copied without displaying the secret or tokens.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
