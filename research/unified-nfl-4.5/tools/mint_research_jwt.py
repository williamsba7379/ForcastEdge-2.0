#!/usr/bin/env python3
"""Mint a restricted research JWT (HS256) for a dedicated bfo_research role.

Usage:
  SUPABASE_JWT_SECRET='<staging project JWT secret>' \
    python3 tools/mint_research_jwt.py bfo_research_worker [--days N]

The helper prints only the token. It never prints or logs the JWT secret.
Treat the printed token as a credential: save it only in Freebuff Project
Secrets (RESEARCH45_WORKER_KEY / RESEARCH45_ENQUEUER_KEY). Use the JWT only
in Authorization: Bearer, with SUPABASE_PUBLISHABLE_KEY in apikey. Or the Render
staging service environment. Do not commit it, paste it in chat, or put it
in logs.

The token has no expiry unless --days is given. Rotate it by minting a new
token and replacing the secret; no database change is needed.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import sys
import time

ALLOWED_ROLES = ("bfo_research_worker", "bfo_research_enqueuer")


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def mint(role: str, secret: str, days: int | None = None) -> str:
    if role not in ALLOWED_ROLES:
        raise ValueError(f"role must be one of {ALLOWED_ROLES}")
    if not secret or len(secret) < 16:
        raise ValueError("SUPABASE_JWT_SECRET is missing or too short")
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {"iss": "supabase", "role": role}
    if days is not None:
        payload["iat"] = int(time.time())
        payload["exp"] = int(time.time()) + days * 86400
    signing_input = f"{b64url(json.dumps(header, separators=(',', ':')).encode())}." \
                    f"{b64url(json.dumps(payload, separators=(',', ':')).encode())}"
    signature = b64url(hmac.new(secret.encode("utf-8"), signing_input.encode("ascii"), hashlib.sha256).digest())
    return f"{signing_input}.{signature}"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=ALLOWED_ROLES)
    parser.add_argument("--days", type=int, default=None)
    args = parser.parse_args(argv)
    secret = os.environ.get("SUPABASE_JWT_SECRET", "")
    try:
        token = mint(args.role, secret, args.days)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(token)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
