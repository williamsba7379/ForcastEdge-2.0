#!/usr/bin/env python3
"""Mint one 30-day restricted research JWT on iPhone with a-Shell (offline).

Usage inside the free a-Shell app on iPhone/iPad:

  pbpaste | python3 mint.py bfo_research_worker | pbcopy
  pbpaste | python3 mint.py bfo_research_enqueuer | pbcopy

Before each command, copy the staging legacy JWT secret with the Copy button
on the Supabase dashboard JWT Keys > Legacy JWT Secret page. The shell reads
the clipboard with `pbpaste` and sends it to this helper on standard input.
The helper writes only the token to standard output, and the shell sends that
to `pbcopy`. On bad input the helper writes no standard output, so `pbcopy`
replaces the clipboard with empty text. This avoids Python subprocess calls,
which fail with `pbpaste` in a-Shell. No prompt and no network call are used.

Tokens are HS256 JWTs signed with the legacy JWT secret. Their payload is
{"iss":"supabase","role":<role>,"iat":<now>,"exp":<now + 30 days>} and matches
tools/mint_research_jwt.py --days 30.

Paste the copied token only into Freebuff Project Secrets
(RESEARCH45_WORKER_KEY or RESEARCH45_ENQUEUER_KEY) or the Render staging
service environment. After saving the token, clear the clipboard with:

  pbcopy < /dev/null

Never paste a token in chat, Git, or logs.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import sys
import time

TOKEN_DAYS = 30
ROLES = {
    "bfo_research_worker": "RESEARCH45_WORKER_KEY",
    "bfo_research_enqueuer": "RESEARCH45_ENQUEUER_KEY",
}


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def mint(role: str, secret: str, now: int | None = None) -> str:
    if role not in ROLES:
        raise ValueError("role is not an allowed restricted research role")
    if not secret or len(secret) < 16:
        raise ValueError("clipboard does not contain the staging legacy JWT secret")
    issued_at = int(time.time() if now is None else now)
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "iss": "supabase",
        "role": role,
        "iat": issued_at,
        "exp": issued_at + TOKEN_DAYS * 86400,
    }
    signing_input = (
        f"{b64url(json.dumps(header, separators=(',', ':')).encode())}."
        f"{b64url(json.dumps(payload, separators=(',', ':')).encode())}"
    )
    signature = b64url(hmac.new(secret.encode("utf-8"), signing_input.encode("ascii"), hashlib.sha256).digest())
    return f"{signing_input}.{signature}"


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1 or args[0] not in ROLES:
        print("ERROR: usage: pbpaste | python3 mint.py bfo_research_worker|bfo_research_enqueuer | pbcopy", file=sys.stderr)
        return 2
    try:
        if sys.stdin.isatty():
            print("ERROR: pipe the clipboard into this helper: pbpaste | python3 mint.py ROLE | pbcopy", file=sys.stderr)
            return 2
    except Exception:
        pass
    role = args[0]
    try:
        secret = sys.stdin.read().strip()
    except UnicodeError:
        print("ERROR: clipboard is not valid UTF-8 text", file=sys.stderr)
        return 2
    if len(secret) < 16 or secret.startswith("sb_"):
        print("ERROR: clipboard does not hold the legacy JWT secret. Copy it from Supabase JWT Keys > Legacy JWT Secret first.", file=sys.stderr)
        return 2
    try:
        token = mint(role, secret)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    finally:
        secret = ""
    sys.stdout.write(token)
    sys.stdout.flush()
    token = ""
    env_name = ROLES[role]
    print(f"Copied the {role} token (30-day expiry) to the clipboard.", file=sys.stderr)
    print(f"Paste it into {env_name}. It is not shown here on purpose.", file=sys.stderr)
    print("After saving it, clear the clipboard with: pbcopy < /dev/null", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
