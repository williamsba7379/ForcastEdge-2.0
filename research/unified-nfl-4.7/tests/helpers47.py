"""Shared test helpers for Unified NFL Research 4.7 local tests."""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import json
from typing import Any, Dict, List, Optional

JWT_SECRET = "unit-test-only-jwt-secret-not-a-production-secret-000000"
BASE_URL = "https://staging.example.supabase.co"
PUBLISHABLE_KEY = "sb_publishable_unit_test_public_key_0000000000"
OTHER_PUBLISHABLE_KEY = "sb_publishable_other_unit_test_public_key_00000"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def mint_jwt(role: str, secret: str = JWT_SECRET) -> str:
    header = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64url(json.dumps({"iss": "supabase", "role": role}, separators=(",", ":")).encode())
    signing_input = f"{header}.{payload}".encode("ascii")
    signature = _b64url(hmac.new(secret.encode(), signing_input, hashlib.sha256).digest())
    return f"{header}.{payload}.{signature}"


class CaptureTransport:
    """Fake urllib transport capturing headers and body. No network call."""

    def __init__(self, response: bytes = b"[]"):
        self.response = response
        self.requests: List[Dict[str, Any]] = []

    def __call__(self, request, timeout=30):
        self.requests.append({
            "url": request.full_url,
            "method": request.get_method(),
            "headers": {k.lower(): v for k, v in request.header_items()},
            "body": request.data,
        })
        transport = self

        class Response:
            status = 200

            def read(self):
                return transport.response

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        return Response()


class MutableClock:
    def __init__(self, start: str):
        self._now = dt.datetime.fromisoformat(start.replace("Z", "+00:00"))

    def set(self, value: str) -> None:
        self._now = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))

    def __call__(self) -> dt.datetime:
        return self._now


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
