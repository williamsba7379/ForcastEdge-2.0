#!/usr/bin/env python3
"""Mint one 30-day restricted research JWT on iPhone with a-Shell (offline).

This helper uses files only. It does not use the clipboard, a prompt, or the
network.

Usage inside the free a-Shell app on iPhone/iPad:

  python3 mint.py bfo_research_worker --secret-file secret.txt --token-file "$SHORTCUTS/token.txt"
  python3 mint.py bfo_research_enqueuer --secret-file secret.txt --token-file "$SHORTCUTS/token.txt"

The secret file must contain only the staging legacy JWT secret. The helper
writes only the token to the token file, with owner-only permissions. It
prints status and errors to standard error and prints no secret or token to
standard output. Delete the secret file after minting and delete the token
file after saving the token.

Tokens are HS256 JWTs signed with the legacy JWT secret. Their payload is
{"iss":"supabase","role":<role>,"iat":<now>,"exp":<now + 30 days>} and matches
tools/mint_research_jwt.py --days 30.

Save the token only in Freebuff Project Secrets
(RESEARCH45_WORKER_KEY or RESEARCH45_ENQUEUER_KEY) or the Render staging
service environment. Never paste a token in chat, Git, or logs.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import sys
import tempfile
import time
from pathlib import Path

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
        raise ValueError("secret file does not contain the staging legacy JWT secret")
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


def read_secret(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = handle.read(8193)
    except FileNotFoundError:
        raise ValueError(f"secret file not found: {path}") from None
    except IsADirectoryError:
        raise ValueError(f"secret path is a directory: {path}") from None
    except PermissionError:
        raise ValueError(f"secret file is not readable: {path}") from None
    except UnicodeError:
        raise ValueError("secret file is not valid UTF-8 text") from None
    except OSError as exc:
        raise ValueError(f"cannot read secret file: {exc.strerror or exc}") from None
    if len(raw) > 8192:
        raise ValueError("secret file is too large")
    secret = raw.strip()
    if len(secret) < 16:
        raise ValueError("secret file does not contain the staging legacy JWT secret")
    if secret.startswith("sb_"):
        raise ValueError("secret file contains a Supabase API key, not the legacy JWT secret")
    if any(char.isspace() for char in secret):
        raise ValueError("secret file must contain one value with no spaces")
    return secret


def write_token(path: str, token: str) -> None:
    token_path = Path(path).expanduser()
    parent = token_path.parent
    if not parent.is_dir():
        raise ValueError(f"token folder does not exist: {parent}")
    if token_path.exists() and token_path.is_dir():
        raise ValueError(f"token path is a directory: {path}")
    temp_path = None
    try:
        fd, temp_path = tempfile.mkstemp(prefix=".mint-", dir=str(parent))
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(token)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp_path, 0o600)
        os.replace(temp_path, token_path)
        temp_path = None
    except OSError as exc:
        raise ValueError(f"cannot write token file: {exc.strerror or exc}") from None
    finally:
        if temp_path is not None:
            try:
                os.unlink(temp_path)
            except OSError:
                pass


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="mint.py",
        description="Mint one 30-day restricted research JWT from a secret file.",
    )
    parser.add_argument("role", choices=tuple(ROLES))
    parser.add_argument("--secret-file", required=True, help="file that contains only the legacy JWT secret")
    parser.add_argument("--token-file", required=True, help="file to write the token to")
    args = parser.parse_args(argv)

    secret_path = os.path.realpath(os.path.expanduser(args.secret_file))
    token_path = os.path.realpath(os.path.expanduser(args.token_file))
    if secret_path == token_path:
        print("ERROR: secret file and token file must be different files", file=sys.stderr)
        return 2

    try:
        secret = read_secret(args.secret_file)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    try:
        token = mint(args.role, secret)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    finally:
        secret = ""

    try:
        write_token(args.token_file, token)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    finally:
        token = ""

    env_name = ROLES[args.role]
    print(
        f"Wrote the {args.role} token (30-day expiry) to {args.token_file}.",
        file=sys.stderr,
    )
    print(f"Copy it with the iPhone shortcut, then save it as {env_name}.", file=sys.stderr)
    print(f"Delete the token file after saving: rm -f \"{args.token_file}\"", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
