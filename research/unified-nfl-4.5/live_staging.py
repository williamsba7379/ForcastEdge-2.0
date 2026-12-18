#!/usr/bin/env python3
"""Live staging harness for ForecastEdge Unified NFL Research 4.5.

Research only. NO BET. Never targets production or main. Runs real checks
against the restricted staging Supabase project when credentials are present.
When credentials are missing it writes a blocked evidence log and exits 2.

4.5 security hardening: the harness uses restricted research JWTs instead of
service_role. It never accepts or sends SUPABASE_SERVICE_ROLE_KEY.

Environment variables (presence is checked, values are never printed):
  SUPABASE_URL                             - restricted staging project API
  SUPABASE_PUBLISHABLE_KEY                 - public API key (sb_publishable_... or legacy anon JWT) for the apikey header
  RESEARCH45_WORKER_KEY                    - JWT with role bfo_research_worker (Authorization only)
  RESEARCH45_ENQUEUER_KEY                  - JWT with role bfo_research_enqueuer
  RESEARCH42_RECEIPT_KEY (or RESEARCH44_RECEIPT_KEY) - receipt HMAC key
  RESEARCH42_RECEIPT_KEY_ID                - optional key label
  SUPABASE_ACCESS_TOKEN + SUPABASE_PROJECT_REF - Supabase Management API DDL
  SUPABASE_DB_URL                          - optional direct Postgres URL
  RESEARCH42_WORKER_HMAC                   - /tick HMAC key (same as Vault scheduler secret)
  RENDER_STAGING_URL                       - optional live Render worker URL
  RENDER_API_KEY                           - optional Render deploy credential

Independent scheduling uses Supabase pg_cron + pg_net (migration 005). No
Cloudflare account and no GitHub scheduler are required.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PKG = Path(__file__).resolve().parent
for extra in (str(PKG),):
    if extra not in sys.path:
        sys.path.insert(0, extra)

from archive_base import ArchiveError, canonical_json, iso_us, parse_utc, sha256_text  # noqa: E402
from evidence import committed_staging_evidence  # noqa: E402
from supabase_archive import (  # noqa: E402
    WORKER_ROLE_DEFAULT,
    SupabaseArchive,
    validate_publishable_key,
    validate_research_jwt,
)
from worker import ResearchWorker, WorkerConfig  # noqa: E402

SECRET_NAMES = (
    "SUPABASE_SERVICE_ROLE_KEY", "SUPABASE_ANON_KEY", "SUPABASE_ACCESS_TOKEN",
    "SUPABASE_DB_URL", "RESEARCH45_WORKER_KEY", "RESEARCH45_ENQUEUER_KEY",
    "RESEARCH42_RECEIPT_KEY", "RESEARCH44_RECEIPT_KEY", "RESEARCH42_WORKER_HMAC",
    "RENDER_API_KEY", "CLOUDFLARE_API_TOKEN", "GH_PUSH_TOKEN",
)
INTERESTING_NAMES = (
    "SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "SUPABASE_DB_URL", "SUPABASE_ACCESS_TOKEN", "SUPABASE_PROJECT_REF",
    "RESEARCH45_WORKER_KEY", "RESEARCH45_ENQUEUER_KEY",
    "RESEARCH42_RECEIPT_KEY", "RESEARCH44_RECEIPT_KEY", "RESEARCH42_RECEIPT_KEY_ID",
    "RESEARCH42_WORKER_HMAC", "RENDER_API_KEY", "RENDER_STAGING_URL",
    "RENDER_SERVICE_ID",
)


def redact(text: Any) -> str:
    out = str(text)
    for name in SECRET_NAMES:
        val = os.environ.get(name, "")
        if val and len(val) >= 6:
            out = out.replace(val, "[REDACTED]")
    return out


def env_presence() -> Dict[str, bool]:
    return {name: bool(os.environ.get(name)) for name in INTERESTING_NAMES}


@dataclass
class StagingEnv:
    supabase_url: str
    publishable_key: str
    worker_key: str
    enqueuer_key: str
    receipt_key: str
    key_id: str
    tick_key: str
    access_token: str
    project_ref: str
    db_url: str
    render_url: str

    @classmethod
    def from_env(cls) -> "StagingEnv":
        return cls(
            supabase_url=os.environ.get("SUPABASE_URL", "").strip(),
            publishable_key=os.environ.get("SUPABASE_PUBLISHABLE_KEY", "").strip(),
            worker_key=os.environ.get("RESEARCH45_WORKER_KEY", "").strip(),
            enqueuer_key=os.environ.get("RESEARCH45_ENQUEUER_KEY", "").strip(),
            receipt_key=(os.environ.get("RESEARCH44_RECEIPT_KEY") or os.environ.get("RESEARCH42_RECEIPT_KEY") or "").strip(),
            key_id=os.environ.get("RESEARCH42_RECEIPT_KEY_ID", "bfo_research26-v1").strip() or "bfo_research26-v1",
            tick_key=os.environ.get("RESEARCH42_WORKER_HMAC", "").strip(),
            access_token=os.environ.get("SUPABASE_ACCESS_TOKEN", "").strip(),
            project_ref=os.environ.get("SUPABASE_PROJECT_REF", "").strip(),
            db_url=os.environ.get("SUPABASE_DB_URL", "").strip(),
            render_url=os.environ.get("RENDER_STAGING_URL", "").strip().rstrip("/"),
        )

    def core_blockers(self) -> List[Dict[str, str]]:
        out: List[Dict[str, str]] = []
        def need(ok: bool, name: str, why: str, action: str):
            if not ok:
                out.append({"env": name, "needed_for": why, "action": action})
        need(bool(self.supabase_url), "SUPABASE_URL", "live Supabase staging connection",
             "Add the restricted staging project URL to Project Secrets.")
        need(bool(self.publishable_key), "SUPABASE_PUBLISHABLE_KEY", "public Supabase API key for the PostgREST apikey header",
             "Add the staging project public key (sb_publishable_... or legacy anon JWT, not a secret key and not a restricted JWT) to Project Secrets and Render.")
        need(bool(self.worker_key), "RESEARCH45_WORKER_KEY", "restricted worker RPC authentication (role bfo_research_worker)",
             "Mint a JWT with role bfo_research_worker signed by the staging project JWT secret and add it to Project Secrets.")
        need(bool(self.enqueuer_key), "RESEARCH45_ENQUEUER_KEY", "restricted enqueue RPC authentication (role bfo_research_enqueuer)",
             "Mint a JWT with role bfo_research_enqueuer signed by the staging project JWT secret and add it to Project Secrets.")
        need(bool(self.receipt_key), "RESEARCH42_RECEIPT_KEY", "authenticated receipt HMAC verification",
             "Set the same random >=32 char key as Vault bfo_research26_receipt_key in Project Secrets.")
        return out

    def additional_gaps(self) -> List[Dict[str, str]]:
        out: List[Dict[str, str]] = []
        def need(ok: bool, name: str, why: str, action: str):
            if not ok:
                out.append({"env": name, "needed_for": why, "action": action})
        need(bool((self.access_token and self.project_ref) or self.db_url),
             "SUPABASE_ACCESS_TOKEN + SUPABASE_PROJECT_REF (or SUPABASE_DB_URL)",
             "apply migrations 001-005 on staging PostgreSQL",
             "Add a Supabase personal access token and project ref, or a staging direct DB URL to Project Secrets.")
        need(bool(self.tick_key), "RESEARCH42_WORKER_HMAC", "signed /tick verification and pg_cron scheduler HMAC secret",
             "Add a random >=32 char HMAC key to Project Secrets and set the same value as Vault secret bfo_research26_worker_hmac.")
        need(bool(self.render_url), "RENDER_STAGING_URL", "live Render /health and /tick check",
             "After creating the free staging web service, add its https URL to Project Secrets and set Vault secret bfo_research26_worker_tick_url to <url>/tick.")
        need(bool(os.environ.get("RENDER_API_KEY")), "RENDER_API_KEY", "deploying the free Render staging worker via API (optional if created in dashboard)",
             "Add a Render API key with access to the free staging service to Project Secrets, or create the Blueprint in the Render dashboard.")
        return out


def http_request(method: str, url: str, headers: Optional[Dict[str, str]] = None,
                 body: Optional[bytes] = None, timeout: int = 45) -> Tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(getattr(resp, "status", 200)), resp.read()
    except urllib.error.HTTPError as exc:
        detail = b""
        try:
            detail = exc.read(1200)
        except Exception:
            pass
        raise ArchiveError("HTTP_ERROR", redact(f"{exc.code} {detail.decode('utf-8', 'replace')[:500]}")) from None
    except Exception as exc:
        raise ArchiveError("HTTP_UNAVAILABLE", redact(type(exc).__name__)) from None


def build_archive(cfg: StagingEnv) -> SupabaseArchive:
    if not cfg.supabase_url or not cfg.worker_key:
        raise ArchiveError("ARCHIVE_CONFIG", "SUPABASE_URL and RESEARCH45_WORKER_KEY required")
    if not cfg.publishable_key:
        raise ArchiveError("ARCHIVE_CONFIG", "SUPABASE_PUBLISHABLE_KEY required (public sb_publishable_... key or legacy anon JWT)")
    if len(cfg.receipt_key) < 32:
        raise ArchiveError("ARCHIVE_CONFIG", "RESEARCH42_RECEIPT_KEY must be at least 32 characters")
    return SupabaseArchive(
        cfg.supabase_url, cfg.worker_key,
        publishable_key=cfg.publishable_key,
        enqueuer_key=cfg.enqueuer_key or None,
        schema="bfo_research26", receipt_key=cfg.receipt_key, key_id=cfg.key_id,
    )


def preflight(cfg: StagingEnv, archive: Optional[SupabaseArchive] = None) -> Dict[str, Any]:
    presence = env_presence()
    blockers = cfg.core_blockers()
    checks: List[Dict[str, Any]] = []
    checks.append({"check": "env_presence_checked", "ok": True, "present": [k for k, v in presence.items() if v]})
    publishable_ok = False
    if cfg.publishable_key:
        try:
            validate_publishable_key(cfg.publishable_key, restricted_keys=(cfg.worker_key, cfg.enqueuer_key))
            publishable_ok = True
            key_type = "sb_publishable" if cfg.publishable_key.startswith("sb_publishable_") else "legacy_anon_jwt"
            checks.append({"check": "supabase_publishable_key_valid", "ok": True, "key_type": key_type})
        except ArchiveError as exc:
            checks.append({"check": "supabase_publishable_key_valid", "ok": False, "error": redact(exc)})
    if cfg.supabase_url and cfg.worker_key and publishable_ok:
        detail = "research_server_time RPC accepted the public gateway API key (SUPABASE_PUBLISHABLE_KEY) and the restricted worker JWT Authorization together"
        try:
            validate_research_jwt(cfg.worker_key, WORKER_ROLE_DEFAULT)
        except ArchiveError as exc:
            checks.append({"check": "supabase_restricted_rpc_auth", "ok": False,
                           "rpc": "research_server_time", "error": redact(exc)})
        else:
            try:
                base = cfg.supabase_url.rstrip("/")
                body = json.dumps({}).encode("utf-8")
                status, raw = http_request("POST", f"{base}/rest/v1/rpc/research_server_time", headers={
                    "apikey": cfg.publishable_key,
                    "Authorization": f"Bearer {cfg.worker_key}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "Accept-Profile": "bfo_research26",
                    "Content-Profile": "bfo_research26",
                    "User-Agent": "ForecastEdge-Unified-Research-4.5",
                }, body=body)
                payload = json.loads(raw.decode("utf-8")) if raw else None
                if isinstance(payload, list):
                    payload = payload[0] if payload else None
                server_time = payload.get("now") if isinstance(payload, dict) else None
                ok = status == 200 and bool(server_time)
                checks.append({"check": "supabase_restricted_rpc_auth", "ok": ok,
                               "http_status": status, "rpc": "research_server_time",
                               "server_time": server_time, "gateway_apikey_accepted": ok,
                               "restricted_jwt_accepted": ok,
                               "detail": detail if ok else detail + ": response missing server_time"})
            except Exception as exc:
                checks.append({"check": "supabase_restricted_rpc_auth", "ok": False,
                               "rpc": "research_server_time", "error": redact(exc)})
        if archive is not None and len(cfg.receipt_key) >= 32:
            try:
                now = archive.now()
                checks.append({"check": "research_server_time_rpc", "ok": True, "server_time": now})
            except ArchiveError as exc:
                checks.append({"check": "research_server_time_rpc", "ok": False, "error": redact(exc)})
            try:
                sc = archive.selfcheck()
                checks.append({"check": "staging_selfcheck_rpc", "ok": True, "migration_version": sc.get("migration_version"),
                               "receipt_key_available": sc.get("receipt_key_available"),
                               "vault_available": sc.get("vault_available")})
            except ArchiveError as exc:
                checks.append({"check": "staging_selfcheck_rpc", "ok": False, "error": redact(exc)})
    return {
        "status": "OK" if not blockers else "BLOCKED",
        "checks": checks,
        "blockers": blockers,
        "additional_gaps": cfg.additional_gaps(),
        "live_supabase_connected": any(c["check"] in ("supabase_restricted_rpc_auth", "research_server_time_rpc") and c["ok"] for c in checks),
    }


MIGRATION_FILES = (
    "001_bfo_research26_schema.sql",
    "002_bfo_research26_functions.sql",
    "003_bfo_research26_smoke_test.sql",
    "004_bfo_research26_restricted_roles.sql",
    "005_bfo_research26_scheduler_pg_cron.sql",
)
BROAD_ROLES = ("service_role", "anon", "authenticated")

# Read-only verification run after the atomic migration transaction commits.
# Confirms service_role, anon, and authenticated have no access to bfo_research26.
POST_MIGRATION_CHECK_SQL = """
select jsonb_build_object(
    'schema', 'bfo_research26',
    'roles_present', jsonb_build_object(
        'service_role', exists(select 1 from pg_roles where rolname = 'service_role'),
        'anon', exists(select 1 from pg_roles where rolname = 'anon'),
        'authenticated', exists(select 1 from pg_roles where rolname = 'authenticated')
    ),
    'schema_usage', jsonb_build_object(
        'service_role', coalesce((select has_schema_privilege('service_role', 'bfo_research26', 'USAGE') from pg_roles where rolname = 'service_role'), false),
        'anon', coalesce((select has_schema_privilege('anon', 'bfo_research26', 'USAGE') from pg_roles where rolname = 'anon'), false),
        'authenticated', coalesce((select has_schema_privilege('authenticated', 'bfo_research26', 'USAGE') from pg_roles where rolname = 'authenticated'), false)
    ),
    'schema_create', jsonb_build_object(
        'service_role', coalesce((select has_schema_privilege('service_role', 'bfo_research26', 'CREATE') from pg_roles where rolname = 'service_role'), false),
        'anon', coalesce((select has_schema_privilege('anon', 'bfo_research26', 'CREATE') from pg_roles where rolname = 'anon'), false),
        'authenticated', coalesce((select has_schema_privilege('authenticated', 'bfo_research26', 'CREATE') from pg_roles where rolname = 'authenticated'), false)
    ),
    'table_privileges', jsonb_build_object(
        'service_role', coalesce((select exists(
            select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace
            where n.nspname = 'bfo_research26' and (
                (c.relkind = 'r' and has_table_privilege('service_role', c.oid, 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER'))
                or (c.relkind = 'S' and has_table_privilege('service_role', c.oid, 'USAGE, SELECT, UPDATE'))
            )
        ) from pg_roles where rolname = 'service_role'), false),
        'anon', coalesce((select exists(
            select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace
            where n.nspname = 'bfo_research26' and (
                (c.relkind = 'r' and has_table_privilege('anon', c.oid, 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER'))
                or (c.relkind = 'S' and has_table_privilege('anon', c.oid, 'USAGE, SELECT, UPDATE'))
            )
        ) from pg_roles where rolname = 'anon'), false),
        'authenticated', coalesce((select exists(
            select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace
            where n.nspname = 'bfo_research26' and (
                (c.relkind = 'r' and has_table_privilege('authenticated', c.oid, 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER'))
                or (c.relkind = 'S' and has_table_privilege('authenticated', c.oid, 'USAGE, SELECT, UPDATE'))
            )
        ) from pg_roles where rolname = 'authenticated'), false)
    ),
    'function_execute', jsonb_build_object(
        'service_role', coalesce((select exists(
            select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
            where n.nspname = 'bfo_research26' and has_function_privilege('service_role', p.oid, 'EXECUTE')
        ) from pg_roles where rolname = 'service_role'), false),
        'anon', coalesce((select exists(
            select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
            where n.nspname = 'bfo_research26' and has_function_privilege('anon', p.oid, 'EXECUTE')
        ) from pg_roles where rolname = 'anon'), false),
        'authenticated', coalesce((select exists(
            select 1 from pg_proc p join pg_namespace n on n.oid = p.pronamespace
            where n.nspname = 'bfo_research26' and has_function_privilege('authenticated', p.oid, 'EXECUTE')
        ) from pg_roles where rolname = 'authenticated'), false)
    )
) as post_migration_check
"""


def build_atomic_migration_sql(migrations_dir: Optional[Path] = None) -> str:
    """Build the 001-005 migration set as one PostgreSQL transaction.

    Migration 001/002 grant service_role access and migration 004 revokes it.
    Applying the files separately leaves a window where service_role has
    privileges. This script wraps all files in BEGIN/COMMIT so no intermediate
    grant state is ever committed, and any error rolls back the whole set.

    Migration 003 is copied unchanged from 4.4 and has its own BEGIN/ROLLBACK
    around the smoke test. Inside the atomic transaction those two standalone
    statements are removed and the 003 smoke block runs in a savepoint that is
    rolled back immediately, so its probe rows never persist.
    """
    root = Path(migrations_dir) if migrations_dir is not None else (PKG / "migrations")
    parts = [
        "-- ForecastEdge Unified NFL Research 4.5 atomic migration set (001-005).",
        "-- One transaction: no committed state where service_role/anon/authenticated hold access.",
        "begin;",
    ]
    for name in MIGRATION_FILES:
        sql = (root / name).read_text(encoding="utf-8")
        if name.startswith("003_"):
            sql = re.sub(r"(?im)^[ \t]*begin[ \t]*;[ \t]*$", "", sql)
            sql = re.sub(r"(?im)^[ \t]*rollback[ \t]*;[ \t]*$", "", sql)
            parts.append(f"-- {name} (read-only checks plus smoke block in a rolled-back savepoint)")
            parts.append("savepoint bfo_research26_smoke;")
            parts.append(sql)
            parts.append("rollback to savepoint bfo_research26_smoke;")
            parts.append("release savepoint bfo_research26_smoke;")
        else:
            parts.append(f"-- {name}")
            parts.append(sql)
    parts.append("commit;")
    return "\n".join(parts) + "\n"


def _extract_check_doc(payload: Any) -> Dict[str, Any]:
    if isinstance(payload, list) and payload:
        payload = payload[0]
    if isinstance(payload, dict):
        if "post_migration_check" in payload:
            value = payload["post_migration_check"]
            if isinstance(value, str):
                value = json.loads(value)
            if isinstance(value, dict):
                return value
        if len(payload) == 1:
            value = next(iter(payload.values()))
            if isinstance(value, str):
                try:
                    value = json.loads(value)
                except Exception:
                    value = None
            if isinstance(value, dict):
                return value
        return payload
    if isinstance(payload, str):
        return json.loads(payload)
    raise ArchiveError("POST_MIGRATION_CHECK_INVALID", "verification query returned no object")


def check_broad_roles_revoked(doc: Dict[str, Any]) -> Dict[str, Any]:
    roles_present = doc.get("roles_present") or {}
    maps = {
        "schema_usage": doc.get("schema_usage") or {},
        "schema_create": doc.get("schema_create") or {},
        "table_privileges": doc.get("table_privileges") or {},
        "function_execute": doc.get("function_execute") or {},
    }
    problems: List[str] = []
    for role in BROAD_ROLES:
        if roles_present.get(role) is not True:
            problems.append(f"{role} role not found")
        for label, mapping in maps.items():
            if mapping.get(role) is not False:
                problems.append(f"{role} {label}={mapping.get(role)!r}")
    return {
        "ok": not problems,
        "problems": problems,
        "checked_roles": list(BROAD_ROLES),
        "schema": doc.get("schema"),
        "roles_present": roles_present,
        **maps,
    }


def apply_migrations(cfg: StagingEnv) -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "action": "apply-migrations", "migrations": [], "atomic_transaction": True,
        "migration_files": list(MIGRATION_FILES), "ok": False,
    }
    try:
        atomic_sql = build_atomic_migration_sql()
    except Exception as exc:
        result["error"] = redact(f"{type(exc).__name__}: {exc}")
        return result
    if cfg.access_token and cfg.project_ref:
        base = f"https://api.supabase.com/v1/projects/{urllib.parse.quote(cfg.project_ref)}/database/query"
        headers = {
            "Authorization": f"Bearer {cfg.access_token}",
            "Content-Type": "application/json",
            "User-Agent": "ForecastEdge-Unified-Research-4.5",
        }
        try:
            body = json.dumps({"query": atomic_sql, "read_only": False}).encode("utf-8")
            status, raw = http_request("POST", base, headers=headers, body=body, timeout=120)
            entry = {"file": "001-005 (atomic)", "files": list(MIGRATION_FILES),
                     "atomic_transaction": True, "ok": 200 <= status < 300, "http_status": status}
            result["migrations"].append(entry)
            if entry["ok"]:
                try:
                    vbody = json.dumps({"query": POST_MIGRATION_CHECK_SQL, "read_only": True}).encode("utf-8")
                    vstatus, vraw = http_request("POST", base, headers=headers, body=vbody, timeout=45)
                    payload = json.loads(vraw.decode("utf-8")) if vraw else None
                    verified = check_broad_roles_revoked(_extract_check_doc(payload))
                    verified["http_status"] = vstatus
                    result["post_migration_verification"] = verified
                except Exception as exc:
                    result["post_migration_verification"] = {
                        "ok": False, "error": redact(f"{type(exc).__name__}: {exc}"),
                    }
        except ArchiveError as exc:
            result["migrations"].append({"file": "001-005 (atomic)", "files": list(MIGRATION_FILES),
                                         "atomic_transaction": True, "ok": False, "error": redact(exc)})
            result["post_migration_verification"] = {"ok": False, "error": "not run: migration transaction failed"}
        result["ok"] = (bool(result["migrations"]) and all(m.get("ok") for m in result["migrations"])
                        and bool((result.get("post_migration_verification") or {}).get("ok")))
        result["method"] = "supabase_management_api_atomic"
        if not result["ok"]:
            result["next_step"] = (
                "The Management API rejected the single-transaction script or the post-check failed. "
                "Do not apply files one by one: that leaves a service_role access window. "
                "Set SUPABASE_DB_URL and rerun apply-migrations with psycopg installed to run one PostgreSQL transaction."
            )
        return result
    if cfg.db_url:
        try:
            import psycopg  # type: ignore
            conn = psycopg.connect(cfg.db_url, autocommit=True)
        except Exception as exc:
            result["error"] = redact(f"{type(exc).__name__}: {exc}")
            return result
        try:
            res = conn.pgconn.exec_(atomic_sql.encode("utf-8"))
            error_text = ""
            try:
                error_text = conn.pgconn.error_message.decode("utf-8", "replace") if conn.pgconn.error_message else ""
            except Exception:
                error_text = ""
            if res is None or res.status != 1:
                raise ArchiveError("MIGRATION_FAILED", "atomic migration transaction failed: " + (error_text[:500] or "DB error"))
            result["migrations"].append({"file": "001-005 (atomic)", "files": list(MIGRATION_FILES),
                                         "atomic_transaction": True, "ok": True})
            try:
                cur = conn.execute(POST_MIGRATION_CHECK_SQL)
                row = cur.fetchone()
                doc = _extract_check_doc(row[0] if row else None)
                result["post_migration_verification"] = check_broad_roles_revoked(doc)
                result["ok"] = bool(result["post_migration_verification"].get("ok"))
            except Exception as exc:
                result["post_migration_verification"] = {
                    "ok": False, "error": redact(f"{type(exc).__name__}: {exc}"),
                }
                result["ok"] = False
        except Exception as exc:
            result["migrations"].append({"file": "001-005 (atomic)", "files": list(MIGRATION_FILES),
                                         "atomic_transaction": True, "ok": False,
                                         "error": redact(f"{type(exc).__name__}: {exc}")})
            result["post_migration_verification"] = {"ok": False, "error": "not run: migration transaction failed"}
            result["ok"] = False
        finally:
            try:
                conn.close()
            except Exception:
                pass
        result["method"] = "psycopg_direct_atomic"
        return result
    result["error"] = "No migration credential: set SUPABASE_ACCESS_TOKEN + SUPABASE_PROJECT_REF or SUPABASE_DB_URL."
    return result


def verify_schema(archive: SupabaseArchive) -> Dict[str, Any]:
    checks: List[Dict[str, Any]] = []
    try:
        sc = archive.selfcheck()
    except ArchiveError as exc:
        return {"action": "verify-schema", "ok": False, "checks": [{"check": "staging_selfcheck_rpc", "ok": False, "error": redact(exc)}]}
    expected_tables = {"jobs", "evidence", "archive_cards", "archive_receipts", "supplements", "audit_events", "runtime_config", "scheduler_config"}
    tables = sc.get("tables") or {}
    checks.append({"check": "migration_version_4_5", "ok": sc.get("migration_version") == "4.5", "value": sc.get("migration_version")})
    checks.append({"check": "all_expected_tables_present", "ok": expected_tables <= set(tables), "found": sorted(tables)})
    checks.append({"check": "all_tables_rls_enabled", "ok": bool(tables) and all(t.get("rls_enabled") for t in tables.values())})
    checks.append({"check": "no_direct_table_grants", "ok": bool(tables) and all(
        not t.get("anon_select") and not t.get("authenticated_select") and not t.get("service_role_select")
        and not t.get("worker_select") and not t.get("enqueuer_select")
        for t in tables.values())})
    checks.append({"check": "broad_roles_schema_usage_revoked",
                   "ok": sc.get("service_role_schema_usage") is False
                   and sc.get("anon_schema_usage") is False
                   and sc.get("authenticated_schema_usage") is False,
                   "service_role": sc.get("service_role_schema_usage"),
                   "anon": sc.get("anon_schema_usage"),
                   "authenticated": sc.get("authenticated_schema_usage")})
    funcs = sc.get("functions") or {}
    expected_rpcs = {"enqueue_research_job", "claim_research_job", "claim_research_job_by_id", "record_research_evidence",
                     "record_research_supplement", "archive_research_card", "block_research_job",
                     "research_server_time", "get_research_receipt", "staging_selfcheck", "scheduler_selfcheck"}
    checks.append({"check": "expected_rpcs_present", "ok": expected_rpcs <= set(funcs), "found": sorted(funcs)})
    worker_rpcs = {"claim_research_job", "claim_research_job_by_id", "record_research_evidence",
                   "record_research_supplement", "archive_research_card", "block_research_job",
                   "research_server_time", "get_research_receipt", "staging_selfcheck", "scheduler_selfcheck"}
    enqueuer_rpcs = {"enqueue_research_job", "research_server_time"}
    checks.append({"check": "no_anon_authenticated_service_role_execute", "ok": bool(funcs) and all(
        not f.get("anon_execute") and not f.get("authenticated_execute") and not f.get("service_role_execute")
        for f in funcs.values())})
    checks.append({"check": "worker_rpcs_least_privilege", "ok": bool(funcs) and all(
        (f.get("worker_execute") is True) == (name in worker_rpcs)
        and (f.get("enqueuer_execute") is True) == (name in enqueuer_rpcs)
        for name, f in funcs.items() if name in worker_rpcs | enqueuer_rpcs)})
    checks.append({"check": "private_helpers_not_granted", "ok": all(
        not f.get("worker_execute") and not f.get("enqueuer_execute")
        for name, f in funcs.items() if name in ("receipt_key_value", "hmac_sha256_hex"))})
    checks.append({"check": "receipt_key_available", "ok": bool(sc.get("receipt_key_available")),
                   "vault_available": bool(sc.get("vault_available")), "pgcrypto_schema": sc.get("pgcrypto_schema")})
    try:
        sched = archive.scheduler_selfcheck()
        job = sched.get("job") or {}
        checks.append({"check": "scheduler_pg_cron_pg_net_available", "ok": bool(sched.get("pg_cron_available") and sched.get("pg_net_available"))})
        checks.append({"check": "scheduler_job_scheduled_every_5_min", "ok": bool(job.get("job_scheduled") and job.get("active") and job.get("command_ok") and job.get("schedule") == "*/5 * * * *"), "schedule": job.get("schedule")})
        checks.append({"check": "scheduler_secrets_configured", "ok": bool(sched.get("tick_url_configured") and sched.get("hmac_configured"))})
    except ArchiveError as exc:
        checks.append({"check": "scheduler_selfcheck_rpc", "ok": False, "error": redact(exc)})
    try:
        now = archive.now()
        checks.append({"check": "database_clock_rpc", "ok": bool(now), "server_time": now})
    except ArchiveError as exc:
        checks.append({"check": "database_clock_rpc", "ok": False, "error": redact(exc)})
    return {"action": "verify-schema", "ok": all(c["ok"] for c in checks), "checks": checks,
            "live_supabase_connected": True, "selfcheck": sc}


def _card(slot: str, probe: Optional[str] = None) -> Tuple[str, str]:
    card: Dict[str, Any] = {
        "analysis": "ForecastEdge Unified NFL Research 4.5 live staging probe",
        "research_only": True, "wager": "NO BET", "bet": "NO BET", "status": "RESEARCH_ONLY",
        "slot": slot, "count": 1, "selected_count": 1, "blocked_count": 0,
        "games": [{
            "game_id": "live-staging-game", "selected_status": "RESEARCH_ONLY",
            "selected_winner": "HOME", "research_only": True, "wager": "NO BET",
        }],
    }
    if probe:
        card["probe"] = probe
    text = canonical_json(card)
    return text, sha256_text(text)


def contract_tests(archive: SupabaseArchive, cfg: StagingEnv) -> Dict[str, Any]:
    run_id = uuid.uuid4().hex[:8]
    checks: List[Dict[str, Any]] = []
    results: Dict[str, Any] = {"action": "contract-tests", "run_id": run_id, "checks": checks,
                               "live_supabase_connected": True, "note": "Rows use unique staging slots and are retained by the append-only archive."}
    worker_id = f"live-contract-{run_id}"

    def record(name: str, ok: bool, detail: Any = ""):
        checks.append({"check": name, "ok": bool(ok), "detail": redact(detail)[:500] if detail is not None else ""})

    def expect_error(fn, substring: str) -> Tuple[bool, str]:
        try:
            fn()
            return False, "no error raised"
        except ArchiveError as exc:
            msg = redact(str(exc))
            return substring in msg, msg

    def make_job(tag: str, freeze: dt.datetime, deadline: dt.datetime, kickoff: dt.datetime):
        slot = f"u44stg-{run_id}-{tag}"[:80]
        key = f"u44stg-{run_id}-{tag}"
        spec = {
            "analysis": "live staging contract probe", "research_only": True, "wager": "NO BET",
            "season": 2026, "week": 15, "slot": slot,
            "freeze_utc": iso_us(freeze), "deadline_utc": iso_us(deadline),
            "kickoffs": [iso_us(kickoff)], "staging_only": True,
        }
        job = archive.enqueue_job(key, 2026, 15, slot, freeze, deadline, kickoff, spec)
        return job, slot, key, spec

    # Read database clock first.
    now = parse_utc(archive.now())
    freeze = now - dt.timedelta(seconds=5)
    deadline = freeze + dt.timedelta(minutes=10)
    kickoff = freeze + dt.timedelta(days=1)

    # 1) enqueue idempotency + duplicate conflict.
    try:
        job, slot, key, spec = make_job("ok", freeze, deadline, kickoff)
        record("enqueue_creates_queued_job", job.get("status") == "QUEUED" and job.get("duplicate") is False, job.get("status"))
        dup = archive.enqueue_job(key, 2026, 15, slot, freeze, deadline, kickoff, spec)
        record("identical_enqueue_is_idempotent", dup.get("duplicate") is True and dup.get("id") == job.get("id"))
        conflict_spec = dict(spec); conflict_spec["conflict_probe"] = "different"
        ok, msg = expect_error(lambda: archive.enqueue_job(key, 2026, 15, slot, freeze, deadline, kickoff, conflict_spec), "DUPLICATE_CONFLICT")
        record("conflicting_enqueue_rejected", ok, msg)
        # 2) targeted claim.
        claimed = archive.claim_job_by_id(job["id"], worker_id, 300)
        record("claim_job_by_id_succeeds", bool(claimed and claimed.get("status") == "CLAIMED" and claimed.get("claimed_by") == worker_id),
               (claimed or {}).get("status"))
        # 3) seal before deadline + authenticated receipt.
        card_text, card_sha = _card(slot)
        receipt = archive.archive_card(job["id"], worker_id, key, card_text, card_sha, freeze, deadline)
        verified = archive.verify_receipt(receipt)
        record("archive_seals_before_deadline", bool(receipt.get("verified") is True and receipt.get("signature")), receipt.get("receipt_id"))
        record("database_hmac_receipt_verifies", verified.get("verified") is True)
        stored = archive.get_receipt(job["id"]) or {}
        record("stored_receipt_matches_returned", stored.get("receipt_id") == receipt.get("receipt_id") and stored.get("signature") == receipt.get("signature"))
        sealed = parse_utc(receipt["sealed_at"])
        record("sealed_timestamp_inside_datetime_window", freeze <= sealed < deadline, receipt.get("sealed_at"))
        # 4) duplicate replay and conflict.
        replay = archive.archive_card(job["id"], worker_id, key, card_text, card_sha, freeze, deadline)
        record("identical_archive_replay_is_idempotent",
               replay.get("duplicate") is True and replay.get("receipt_id") == receipt.get("receipt_id")
               and replay.get("signature") == receipt.get("signature"))
        altered_text, altered_sha = _card(slot, probe="conflict")
        ok, msg = expect_error(lambda: archive.archive_card(job["id"], worker_id, key, altered_text, altered_sha, freeze, deadline), "DUPLICATE_CONFLICT")
        record("conflicting_archive_replay_rejected", ok, msg)
    except ArchiveError as exc:
        record("archive_success_flow", False, exc)

    # 5) Too early (future freeze).
    try:
        now = parse_utc(archive.now())
        f1 = now + dt.timedelta(minutes=5)
        d1 = f1 + dt.timedelta(minutes=5)
        k1 = f1 + dt.timedelta(days=1)
        job, slot, key, _ = make_job("early", f1, d1, k1)
        archive.claim_job_by_id(job["id"], worker_id, 300)
        card_text, card_sha = _card(slot)
        ok, msg = expect_error(lambda: archive.archive_card(job["id"], worker_id, key, card_text, card_sha, f1, d1), "TOO_EARLY")
        record("archive_before_freeze_rejected_TOO_EARLY", ok, msg)
    except ArchiveError as exc:
        record("too_early_test", False, exc)

    # 6) Exact deadline rejection using real database clock wait.
    try:
        now = parse_utc(archive.now())
        f2 = now
        d2 = dt.datetime.fromtimestamp((int(now.timestamp()) + 2) + 1, tz=dt.timezone.utc)  # ~2-3s ahead, whole second
        k2 = f2 + dt.timedelta(days=1)
        job, slot, key, _ = make_job("deadline", f2, d2, k2)
        claimed = archive.claim_job_by_id(job["id"], worker_id, 300)
        record("short_deadline_job_claimed", bool(claimed and claimed.get("status") == "CLAIMED"))
        while True:
            server_now = parse_utc(archive.now())
            if server_now >= d2:
                break
            time.sleep(0.25)
        card_text, card_sha = _card(slot)
        ok, msg = expect_error(lambda: archive.archive_card(job["id"], worker_id, key, card_text, card_sha, f2, d2), "DEADLINE_EXCEEDED")
        record("archive_at_or_after_exact_deadline_rejected", ok, msg)
    except ArchiveError as exc:
        record("deadline_test", False, exc)

    # 7) Claim lease expiry.
    try:
        now = parse_utc(archive.now())
        f3 = now - dt.timedelta(seconds=5)
        d3 = f3 + dt.timedelta(minutes=10)
        k3 = f3 + dt.timedelta(days=1)
        job, slot, key, _ = make_job("lease", f3, d3, k3)
        archive.claim_job_by_id(job["id"], worker_id, 1)
        time.sleep(2.2)
        card_text, card_sha = _card(slot)
        ok, msg = expect_error(lambda: archive.archive_card(job["id"], worker_id, key, card_text, card_sha, f3, d3), "CLAIM_EXPIRED")
        record("expired_claim_rejected", ok, msg)
    except ArchiveError as exc:
        record("lease_test", False, exc)

    results["ok"] = bool(checks) and all(c["ok"] for c in checks)
    return results


def delivery(archive: SupabaseArchive, cfg: StagingEnv) -> Dict[str, Any]:
    """Unattended live staging delivery through the real worker and database.

    Uses the exact committed Week 15 authentic fixture and exact engine. The
    staging-only envelope places the archive job in the live database clock
    window [now-5s, now+30m) without changing production freeze windows.
    """
    run_id = uuid.uuid4().hex[:8]
    checks: List[Dict[str, Any]] = []

    def record(name: str, ok: bool, detail: Any = ""):
        checks.append({"check": name, "ok": bool(ok), "detail": redact(detail)[:500] if detail is not None else ""})

    try:
        built = committed_staging_evidence()
        games = built["document"]["games"]
        now = parse_utc(archive.now())
        freeze = now - dt.timedelta(seconds=5)
        synthetic_kickoff = freeze + dt.timedelta(hours=2)
        deadline = min(freeze + dt.timedelta(minutes=30), synthetic_kickoff)
        slot = f"u44stage-delivery-w15-{run_id}"[:80]
        key = f"u44stage-delivery-{run_id}"
        kickoffs = [iso_us(synthetic_kickoff) for _ in games]
        slate = [
            {"game_id": g["game_id"], "home": g.get("home"), "away": g.get("away"), "kickoff": iso_us(synthetic_kickoff)}
            for g in games
        ]
        spec = {
            "analysis": "Unattended live staging delivery for Unified NFL Research 4.5",
            "research_only": True, "wager": "NO BET", "bet": "NO BET",
            "season": 2026, "week": 15, "slot": slot, "staging_only": True,
            "staging_envelope": "live database clock; committed Week 15 evidence freeze remains 2026-12-16T16:00:00Z",
            "freeze_utc": iso_us(freeze), "deadline_utc": iso_us(deadline),
            "kickoffs": kickoffs, "slate": slate,
            "evidence": {"mode": "committed_authentic_staging", "snapshots_sha256": built["snapshots_sha256"]},
            "hypothetical_qb_scenarios": [{"game_id": "2026_15_JAX_HOU", "side": "away", "delta": -2.39}],
        }
        job = archive.enqueue_job(key, 2026, 15, slot, freeze, deadline, synthetic_kickoff, spec)
        record("staging_job_enqueued", job.get("status") == "QUEUED", job.get("id"))
        config = WorkerConfig(
            worker_id=f"live-delivery-{run_id}", receipt_key=cfg.receipt_key, key_id=cfg.key_id,
            staging_mode=True, revision="staging-live-44",
            tick_hmac_key=cfg.tick_key or None,
        )
        worker = ResearchWorker(archive, config)
        result = worker.run_once(job_id=job["id"])
        record("worker_status_research_only", result.get("status") == "RESEARCH_ONLY", result.get("reason") or result.get("status"))
        record("research_only_and_no_bet", result.get("research_only") is True and result.get("wager") == "NO BET")
        record("staging_only_marked", result.get("staging_only") is True)
        record("16_games_selected", result.get("count") == 16 and result.get("selected_count") == 16 and result.get("blocked_count") == 0,
               {"count": result.get("count"), "selected": result.get("selected_count"), "blocked": result.get("blocked_count")})
        receipt = result.get("receipt") or {}
        verified = archive.verify_receipt(receipt) if receipt else {}
        record("worker_receipt_hmac_verified", verified.get("verified") is True)
        stored = archive.get_receipt(job["id"]) or {}
        record("worker_receipt_stored_in_database", stored.get("receipt_id") == receipt.get("receipt_id") and stored.get("signature") == receipt.get("signature"))
        jax = next((g for g in result.get("selected_winners", []) if g.get("game_id") == "2026_15_JAX_HOU"), None)
        record("jax_hou_matches_recorded_compat", bool(jax and jax.get("selected_winner") == "JAX"), jax)
        out = {
            "action": "delivery", "run_id": run_id, "ok": bool(checks) and all(c["ok"] for c in checks),
            "checks": checks, "job_id": job.get("id"), "slot": slot, "receipt": receipt,
            "result_summary": {
                "status": result.get("status"), "research_only": result.get("research_only"),
                "wager": result.get("wager"), "count": result.get("count"),
                "selected_count": result.get("selected_count"), "blocked_count": result.get("blocked_count"),
                "staging_only": result.get("staging_only"),
                "hypothetical_qb_scenarios_separate": result.get("hypothetical_qb_scenarios_separate"),
            },
            "live_supabase_connected": True, "production_changes": False,
            "evidence_freeze_utc": built["meta"]["freeze_utc"],
        }
        return out
    except Exception as exc:
        record("live_delivery_execution", False, f"{type(exc).__name__}: {exc}")
        return {"action": "delivery", "run_id": run_id, "ok": False, "checks": checks,
                "live_supabase_connected": True, "production_changes": False}


def signed_tick(url: str, tick_key: str, archive: Optional[SupabaseArchive]) -> Tuple[int, bytes]:
    issued = int(time.time())
    if archive is not None:
        try:
            issued = int(parse_utc(archive.now()).timestamp())
        except Exception:
            pass
    body = canonical_json({"issued": issued, "nonce": uuid.uuid4().hex}).encode("utf-8")
    import hashlib
    import hmac as _hmac
    signature = _hmac.new(tick_key.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return http_request("POST", f"{url}/tick", headers={
        "Content-Type": "application/json",
        "X-Research42-Signature": signature,
        "User-Agent": "ForecastEdge-Unified-Research-4.5",
    }, body=body)


def render_and_scheduler_check(cfg: StagingEnv, archive: Optional[SupabaseArchive]) -> Dict[str, Any]:
    out: Dict[str, Any] = {"action": "render-scheduler-check", "checks": [], "ok": False}
    checks = out["checks"]
    if not cfg.render_url:
        checks.append({"check": "render_staging_url_present", "ok": False, "detail": "RENDER_STAGING_URL absent"})
        return out
    try:
        status, raw = http_request("GET", f"{cfg.render_url}/health", headers={"User-Agent": "ForecastEdge-Unified-Research-4.5"})
        health = json.loads(raw.decode("utf-8"))
        checks.append({"check": "render_health", "ok": status == 200 and health.get("status") == "ok",
                       "staging_mode": health.get("staging_mode"), "tick_configured": health.get("tick_configured")})
    except Exception as exc:
        checks.append({"check": "render_health", "ok": False, "detail": redact(exc)})
    if len(cfg.tick_key) >= 32:
        try:
            status, raw = signed_tick(cfg.render_url, cfg.tick_key, archive)
            payload = json.loads(raw.decode("utf-8"))
            checks.append({"check": "signed_tick_accepted", "ok": status == 200 and payload.get("research_only") is True,
                           "http_status": status, "status": payload.get("status")})
        except Exception as exc:
            checks.append({"check": "signed_tick_accepted", "ok": False, "detail": redact(exc)})
    else:
        checks.append({"check": "signed_tick_accepted", "ok": False, "detail": "RESEARCH42_WORKER_HMAC absent or too short"})
    out["ok"] = bool(checks) and all(c["ok"] for c in checks)
    return out


def write_evidence(log_dir: Path, report: Dict[str, Any]) -> Path:
    log_dir.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = log_dir / f"live_staging_{stamp}.json"
    text = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    path.write_text(text, encoding="utf-8")
    (log_dir / "live_staging_last.json").write_text(text, encoding="utf-8")
    (log_dir / f"live_staging_{stamp}.log").write_text(redact(text), encoding="utf-8")
    return path


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="?", default="run-all",
                        choices=["preflight", "apply-migrations", "verify-schema", "contract-tests", "delivery", "run-all"])
    parser.add_argument("--log-dir", default=str(PKG / "logs"))
    args = parser.parse_args(argv)
    cfg = StagingEnv.from_env()
    report: Dict[str, Any] = {
        "analysis": "ForecastEdge Unified NFL Research 4.5 live staging evidence",
        "timestamp_utc": iso_us(dt.datetime.now(dt.timezone.utc)),
        "command": args.command, "research_only": True, "wager": "NO BET", "bet": "NO BET",
        "production_changes": False, "env_presence": env_presence(),
    }
    archive: Optional[SupabaseArchive] = None

    if args.command == "apply-migrations":
        report["apply_migrations"] = apply_migrations(cfg)
        report["ok"] = bool(report["apply_migrations"].get("ok"))
        report["status"] = "OK" if report["ok"] else "FAILED"
        path = write_evidence(Path(args.log_dir), report)
        print(f"evidence={path}")
        return 0 if report["ok"] else 1

    pre = preflight(cfg)
    report["preflight"] = pre
    if cfg.supabase_url and cfg.worker_key and cfg.publishable_key and len(cfg.receipt_key) >= 32:
        try:
            archive = build_archive(cfg)
        except ArchiveError as exc:
            report["archive_init_error"] = redact(exc)

    if args.command == "preflight":
        report["ok"] = pre["status"] == "OK"
        report["status"] = pre["status"]
        report["blockers"] = pre["blockers"]
        report["additional_gaps"] = pre["additional_gaps"]
        report["live_staging_ran"] = bool(pre.get("live_supabase_connected"))
        if not report["ok"]:
            report["reason"] = "Required staging credentials are not in the command environment. No live Supabase write or Render call was made."
        path = write_evidence(Path(args.log_dir), report)
        print(f"evidence={path}")
        return 0 if report["ok"] else 2

    if pre["status"] != "OK" or archive is None:
        report["status"] = "BLOCKED"
        report["ok"] = False
        report["blockers"] = pre["blockers"]
        report["additional_gaps"] = pre["additional_gaps"]
        report["reason"] = "Required staging credentials are not in the command environment. No live Supabase write or Render call was made."
        report["live_staging_ran"] = False
        path = write_evidence(Path(args.log_dir), report)
        print(f"evidence={path}")
        return 2

    overall = True
    if args.command == "run-all":
        if (cfg.access_token and cfg.project_ref) or cfg.db_url:
            report["apply_migrations"] = apply_migrations(cfg)
            overall = overall and bool(report["apply_migrations"].get("ok"))
        else:
            report["apply_migrations"] = {"ok": False, "error": "No migration credential in environment."}
            overall = False
    if args.command in ("run-all", "verify-schema"):
        report["verify_schema"] = verify_schema(archive)
        overall = overall and bool(report["verify_schema"].get("ok"))
    if args.command in ("run-all", "contract-tests"):
        report["contract_tests"] = contract_tests(archive, cfg)
        overall = overall and bool(report["contract_tests"].get("ok"))
    if args.command in ("run-all", "delivery"):
        report["delivery"] = delivery(archive, cfg)
        overall = overall and bool(report["delivery"].get("ok"))
    if args.command == "run-all":
        report["render_scheduler_check"] = render_and_scheduler_check(cfg, archive)
        overall = overall and bool(report["render_scheduler_check"].get("ok"))
    report["ok"] = overall
    report["status"] = "OK" if overall else "FAILED"
    report["live_staging_ran"] = True
    path = write_evidence(Path(args.log_dir), report)
    print(f"evidence={path}")
    return 0 if overall else 1


if __name__ == "__main__":
    raise SystemExit(main())
