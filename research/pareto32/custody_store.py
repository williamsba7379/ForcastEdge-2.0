#!/usr/bin/env python3
"""Restricted Supabase RPC store for Pareto 3.2 first-lock custody.

Standard library only. Calls only the isolated ``pareto32_custody`` RPCs in the
ForecastEdge NFL Staging 3.1 Supabase project. It never uses a service_role
key, never writes tables directly and never falls back to local files.

Required environment variables (names only are ever printed):
  SUPABASE_URL              https://lsedvcyicbsjtehtnqox.supabase.co
  SUPABASE_PUBLISHABLE_KEY  public project key (sb_publishable_... or legacy anon JWT)
  PARETO32_CUSTODY_JWT      JWT with role pareto32_custody_runner

Research only. NO BET. No ATS work, paid services or production writes.
"""
from __future__ import annotations

import base64
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, Optional

STAGING_PROJECT_REF = "lsedvcyicbsjtehtnqox"
STAGING_HOST = STAGING_PROJECT_REF + ".supabase.co"
RUNNER_ROLE = "pareto32_custody_runner"
PROTOCOL = "pareto32-custody-v1"
ENV_NAMES = ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "PARETO32_CUSTODY_JWT")
RESERVATION_TEXT_FIELDS = (
    "attempt_id", "binding_sha256", "canonical_digest", "lock_sha256",
    "execution_commit", "source_manifest_sha256", "snapshot_bundle_sha256",
    "collector",
)
RESERVATION_TIME_FIELDS = ("locked_at", "cutoff_at", "reserved_at")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_HEX40 = re.compile(r"^[0-9a-f]{40}$")


class CustodyStoreError(ValueError):
    """Fail-closed store error with a stable code."""

    def __init__(self, code: str, message: str):
        self.code = code
        self.detail = message
        super().__init__(f"{code}: {message}")


def _parse_time(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise CustodyStoreError("STORE_RESPONSE_INVALID", f"{field} is missing")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise CustodyStoreError("STORE_RESPONSE_INVALID", f"{field} is not an ISO timestamp") from exc
    if parsed.tzinfo is None:
        raise CustodyStoreError("STORE_RESPONSE_INVALID", f"{field} requires a timezone")
    return parsed.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    value = value.astimezone(timezone.utc)
    if value.microsecond:
        return value.isoformat(timespec="microseconds").replace("+00:00", "Z")
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def _jwt_payload(token: Any, label: str) -> Dict[str, Any]:
    if not isinstance(token, str) or token.count(".") != 2:
        raise CustodyStoreError("CONFIG_INVALID", f"{label} must be a JWT")
    parts = token.split(".")
    if not parts[0] or not parts[1] or not parts[2]:
        raise CustodyStoreError("CONFIG_INVALID", f"{label} must be a JWT")
    try:
        pad = "=" * ((4 - len(parts[1]) % 4) % 4)
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + pad).decode("utf-8"))
    except Exception as exc:
        raise CustodyStoreError("CONFIG_INVALID", f"{label} has an invalid JWT payload") from exc
    if not isinstance(payload, dict):
        raise CustodyStoreError("CONFIG_INVALID", f"{label} JWT payload must be an object")
    return payload


def _validate_jwt(token: Any) -> Dict[str, Any]:
    payload = _jwt_payload(token, "PARETO32_CUSTODY_JWT")
    if payload.get("role") != RUNNER_ROLE:
        raise CustodyStoreError(
            "CONFIG_INVALID",
            f"PARETO32_CUSTODY_JWT role must be {RUNNER_ROLE}; service_role and anonymous roles are rejected",
        )
    exp = payload.get("exp")
    import math
    try:
        valid_exp = type(exp) in (int, float) and math.isfinite(exp) and exp > time.time()
    except (OverflowError, ValueError):
        valid_exp = False
    if not valid_exp:
        raise CustodyStoreError("CONFIG_INVALID", "PARETO32_CUSTODY_JWT requires a finite future exp")
    return payload


def _validate_publishable_key(key: Any) -> str:
    if not isinstance(key, str) or not key.strip():
        raise CustodyStoreError("CONFIG_INVALID", "SUPABASE_PUBLISHABLE_KEY is empty")
    key = key.strip()
    if key.startswith("sb_secret_"):
        raise CustodyStoreError("CONFIG_INVALID", "SUPABASE_PUBLISHABLE_KEY must not be a secret key")
    if key.startswith("sb_publishable_"):
        return key
    payload = _jwt_payload(key, "SUPABASE_PUBLISHABLE_KEY")
    if payload.get("role") != "anon":
        raise CustodyStoreError(
            "CONFIG_INVALID",
            "SUPABASE_PUBLISHABLE_KEY must be a publishable key or legacy anon JWT; service_role is rejected",
        )
    return key


def _validate_url(url: Any) -> str:
    if not isinstance(url, str) or not url.strip():
        raise CustodyStoreError("CONFIG_INVALID", "SUPABASE_URL is empty")
    url = url.strip().rstrip("/")
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError as exc:
        raise CustodyStoreError("CONFIG_INVALID", "SUPABASE_URL is invalid") from exc
    if parsed.scheme != "https" or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise CustodyStoreError("CONFIG_INVALID", "SUPABASE_URL must be a plain https URL without credentials or query")
    if parsed.hostname != STAGING_HOST:
        raise CustodyStoreError(
            "CONFIG_INVALID",
            f"SUPABASE_URL must be the pinned ForecastEdge NFL Staging 3.1 project host {STAGING_HOST}",
        )
    if parsed.port not in (None, 443):
        raise CustodyStoreError("CONFIG_INVALID", "SUPABASE_URL must not specify a non-default port")
    if parsed.path not in ("", "/"):
        raise CustodyStoreError("CONFIG_INVALID", "SUPABASE_URL must not contain a path")
    return url


class SupabaseCustodyStore:
    """Minimal PostgREST RPC client for the isolated pareto32_custody schema."""

    def __init__(self, url: str, publishable_key: str, jwt: str, *, timeout: int = 30, opener=None):
        self.url = _validate_url(url)
        self._publishable_key = _validate_publishable_key(publishable_key)
        self._jwt = jwt
        _validate_jwt(jwt)
        self.timeout = timeout
        self._opener = opener or urllib.request.build_opener()
        if not isinstance(self.timeout, int) or not 1 <= self.timeout <= 120:
            raise CustodyStoreError("CONFIG_INVALID", "timeout must be an integer from 1 to 120 seconds")

    def __repr__(self) -> str:  # never expose credentials
        return f"SupabaseCustodyStore(url={self.url!r}, role={RUNNER_ROLE!r})"

    @classmethod
    def from_env(cls, env: Optional[Dict[str, str]] = None) -> "SupabaseCustodyStore":
        source = os.environ if env is None else env
        missing = [name for name in ENV_NAMES if not str(source.get(name, "") or "").strip()]
        if missing:
            raise CustodyStoreError(
                "CONFIG_MISSING",
                "missing required environment variable(s): " + ", ".join(missing),
            )
        pinned_ref = str(source.get("PARETO32_PROJECT_REF", "") or "").strip()
        if pinned_ref and pinned_ref != STAGING_PROJECT_REF:
            raise CustodyStoreError(
                "CONFIG_INVALID",
                f"PARETO32_PROJECT_REF differs from pinned staging project {STAGING_PROJECT_REF}",
            )
        return cls(
            source["SUPABASE_URL"],
            source["SUPABASE_PUBLISHABLE_KEY"],
            source["PARETO32_CUSTODY_JWT"],
            timeout=int(source.get("PARETO32_CUSTODY_TIMEOUT", "30") or "30"),
        )

    def _headers(self) -> Dict[str, str]:
        return {
            "User-Agent": "ForecastEdge-Pareto32-Custody",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "apikey": self._publishable_key,
            "Authorization": "Bearer " + self._jwt,
            "X-Client-Info": "forecastedge-pareto32-custody/1",
        }

    @staticmethod
    def _error_code(message: str) -> str:
        if isinstance(message, str) and ":" in message:
            prefix = message.split(":", 1)[0].strip()
            if re.fullmatch(r"[A-Z][A-Z0-9_]{2,63}", prefix):
                return prefix
        return "STORE_REJECTED"

    def _rpc(self, name: str, payload: Dict[str, Any]) -> Any:
        body = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        request = urllib.request.Request(
            self.url + "/rest/v1/rpc/" + urllib.parse.quote(name, safe=""),
            data=body,
            headers=self._headers(),
            method="POST",
        )
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                raw = response.read(2_000_000 + 1)
                if len(raw) > 2_000_000:
                    raise CustodyStoreError("STORE_RESPONSE_INVALID", "RPC response is too large")
                status = getattr(response, "status", 200)
        except urllib.error.HTTPError as exc:
            raw = exc.read(500_000)
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except Exception:
                parsed = {}
            message = parsed.get("message") if isinstance(parsed, dict) else ""
            message = str(message or "")[:500]
            if exc.code in (401, 403):
                raise CustodyStoreError(
                    "STORE_AUTH_DENIED",
                    f"RPC {name} denied by the staging project (HTTP {exc.code}); check the runner JWT and schema grants",
                ) from exc
            if exc.code == 404:
                raise CustodyStoreError(
                    "STORE_RPC_MISSING",
                    f"RPC {name} not found (HTTP 404); apply the migration and expose the pareto32_custody schema to the API",
                ) from exc
            code = self._error_code(message)
            if code == "STORE_REJECTED" and exc.code >= 500:
                code = "STORE_UNAVAILABLE"
            raise CustodyStoreError(code, message or f"RPC {name} failed with HTTP {exc.code}") from exc
        except CustodyStoreError:
            raise
        except Exception as exc:
            raise CustodyStoreError("STORE_UNAVAILABLE", f"RPC {name} is unreachable: {type(exc).__name__}") from exc
        if status not in (200, 201):
            raise CustodyStoreError("STORE_RESPONSE_INVALID", f"RPC {name} returned HTTP {status}")
        if not raw:
            return None
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise CustodyStoreError("STORE_RESPONSE_INVALID", f"RPC {name} returned invalid JSON") from exc

    @staticmethod
    def _validate_common(
        *, season: int, week: int, attempt_id: str, binding_sha256: str,
        canonical_digest: str, lock_sha256: str, execution_commit: str,
        source_manifest_sha256: str, snapshot_bundle_sha256: str,
        locked_at: str, cutoff_at: str, collector: str,
    ) -> Dict[str, Any]:
        if type(season) is not int or season != 2026:
            raise CustodyStoreError("INVALID_SEASON_WEEK", "season must be 2026")
        if type(week) is not int or not 16 <= week <= 18:
            raise CustodyStoreError("INVALID_SEASON_WEEK", "week must be 16, 17 or 18")
        for field, value in (
            ("attempt_id", attempt_id), ("binding_sha256", binding_sha256),
            ("canonical_digest", canonical_digest), ("lock_sha256", lock_sha256),
            ("source_manifest_sha256", source_manifest_sha256),
            ("snapshot_bundle_sha256", snapshot_bundle_sha256),
        ):
            if not isinstance(value, str) or not _HEX64.fullmatch(value):
                raise CustodyStoreError("INVALID_ARGUMENT", f"{field} must be lowercase 64-character hex")
        if not isinstance(execution_commit, str) or not _HEX40.fullmatch(execution_commit):
            raise CustodyStoreError("INVALID_ARGUMENT", "execution_commit must be lowercase 40-character hex")
        if not isinstance(collector, str) or not collector.strip() or len(collector.strip()) > 200:
            raise CustodyStoreError("INVALID_ARGUMENT", "collector must be a nonblank string up to 200 characters")
        locked = _parse_time(locked_at, "locked_at")
        cutoff = _parse_time(cutoff_at, "cutoff_at")
        return {
            "p_season": season,
            "p_week": week,
            "p_attempt_id": attempt_id,
            "p_binding_sha256": binding_sha256,
            "p_canonical_digest": canonical_digest,
            "p_lock_sha256": lock_sha256,
            "p_execution_commit": execution_commit,
            "p_source_manifest_sha256": source_manifest_sha256,
            "p_snapshot_bundle_sha256": snapshot_bundle_sha256,
            "p_locked_at": _iso(locked),
            "p_cutoff_at": _iso(cutoff),
            "p_collector": collector.strip(),
        }

    @staticmethod
    def _normalize_record(data: Any, expected: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if not isinstance(data, dict):
            raise CustodyStoreError("STORE_RESPONSE_INVALID", "RPC response must be an object")
        record: Dict[str, Any] = {}
        if "season" in data or "week" in data:
            if type(data.get("season")) is not int or type(data.get("week")) is not int:
                raise CustodyStoreError("STORE_RESPONSE_INVALID", "reservation season/week are missing")
            record["season"] = data["season"]
            record["week"] = data["week"]
        for field in RESERVATION_TEXT_FIELDS:
            if field in data or expected is not None:
                value = data.get(field)
                if not isinstance(value, str) or not value:
                    raise CustodyStoreError("STORE_RESPONSE_INVALID", f"reservation {field} is missing")
                record[field] = value
        for field in RESERVATION_TIME_FIELDS:
            if field in data:
                record[field] = _iso(_parse_time(data.get(field), field))
        if expected is not None:
            for key, expected_value in expected.items():
                if key in ("p_season", "p_week", "p_collector", "p_phase"):
                    continue
                out_key = key[2:]
                if out_key not in record:
                    raise CustodyStoreError("STORE_RESPONSE_INVALID", f"reservation {out_key} is missing")
                if record[out_key] != expected_value:
                    raise CustodyStoreError(
                        "STORE_RESPONSE_INVALID",
                        f"RPC response {out_key} does not match the submitted value",
                    )
        if "server_now" in data:
            record["server_now"] = _iso(_parse_time(data.get("server_now"), "server_now"))
        if "window_start" in data:
            record["window_start"] = _iso(_parse_time(data.get("window_start"), "window_start"))
        if "phase" in data:
            record["phase"] = data.get("phase")
        return record

    def server_time(self) -> str:
        data = self._rpc("pareto32_server_time", {})
        if not isinstance(data, dict) or "server_now" not in data:
            raise CustodyStoreError("STORE_RESPONSE_INVALID", "server time RPC response is malformed")
        if data.get("protocol") != PROTOCOL:
            raise CustodyStoreError("STORE_RESPONSE_INVALID", "server protocol differs from pareto32-custody-v1")
        return _iso(_parse_time(data.get("server_now"), "server_now"))

    def reserve(
        self, *, season: int, week: int, attempt_id: str, binding_sha256: str,
        canonical_digest: str, lock_sha256: str, execution_commit: str,
        source_manifest_sha256: str, snapshot_bundle_sha256: str,
        locked_at: str, cutoff_at: str, collector: str,
    ) -> Dict[str, Any]:
        params = self._validate_common(
            season=season, week=week, attempt_id=attempt_id, binding_sha256=binding_sha256,
            canonical_digest=canonical_digest, lock_sha256=lock_sha256,
            execution_commit=execution_commit, source_manifest_sha256=source_manifest_sha256,
            snapshot_bundle_sha256=snapshot_bundle_sha256, locked_at=locked_at,
            cutoff_at=cutoff_at, collector=collector,
        )
        data = self._rpc("pareto32_reserve_first_lock", params)
        record = self._normalize_record(data, expected=params)
        record["season"] = season
        record["week"] = week
        if "server_now" not in record or record.get("phase") != "RESERVE":
            raise CustodyStoreError("STORE_RESPONSE_INVALID", "reservation response lacks server time or phase")
        return record

    def require_binding(
        self, *, season: int, week: int, attempt_id: str, binding_sha256: str,
        canonical_digest: str, lock_sha256: str, execution_commit: str,
        source_manifest_sha256: str, snapshot_bundle_sha256: str,
        locked_at: str, cutoff_at: str, collector: str, phase: str = "VERIFY",
    ) -> Dict[str, Any]:
        if phase not in ("VERIFY", "GRADE"):
            raise CustodyStoreError("INVALID_PHASE", "phase must be VERIFY or GRADE")
        params = self._validate_common(
            season=season, week=week, attempt_id=attempt_id, binding_sha256=binding_sha256,
            canonical_digest=canonical_digest, lock_sha256=lock_sha256,
            execution_commit=execution_commit, source_manifest_sha256=source_manifest_sha256,
            snapshot_bundle_sha256=snapshot_bundle_sha256, locked_at=locked_at,
            cutoff_at=cutoff_at, collector=collector,
        )
        params["p_phase"] = phase
        data = self._rpc("pareto32_require_binding", params)
        record = self._normalize_record(data, expected=params)
        record["season"] = season
        record["week"] = week
        if "server_now" not in record or record.get("phase") != phase:
            raise CustodyStoreError("STORE_RESPONSE_INVALID", "binding response lacks server time or phase")
        return record

    def get_reservation(self, *, season: int, week: int) -> Optional[Dict[str, Any]]:
        if type(season) is not int or season != 2026 or type(week) is not int or not 16 <= week <= 18:
            raise CustodyStoreError("INVALID_SEASON_WEEK", "season 2026 and week 16-18 are required")
        data = self._rpc("pareto32_get_reservation", {"p_season": season, "p_week": week})
        if data is None:
            return None
        record = self._normalize_record(data)
        record["season"] = season
        record["week"] = week
        return record
