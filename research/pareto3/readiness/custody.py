#!/usr/bin/env python3
"""Independent first-lock digest custody for the Pareto 3.0 pilot.

The collector writes a local lock and a handoff document. An independent
reviewer commits a receipt to a reviewer-owned GitHub repository. The collector
later verifies that receipt through the GitHub API (commit date, reviewer
identity, exact lock digest, lock hash, execution commit, source manifest hash
and snapshot bundle hash) before trial.grade is allowed to run.

No local self-attestation is accepted. Mock HTTP servers are used only for
synthetic rehearsals and fail-closed tests. Research only. NO BET.
"""
from __future__ import annotations

import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from live_adapter import REPO_ROOT, P3  # noqa: E402
import trial  # noqa: E402

COLLECTOR_REPO = "williamsba7379/ForcastEdge-2.0"
HANDOFF_STATUS = "AWAITING_INDEPENDENT_RECEIPT"
RECEIPT_FILE_KEYS = (
    "digest", "lock_sha256", "execution_commit", "source_manifest_sha256",
    "snapshot_bundle_sha256", "week", "reviewer", "recorded",
)
RECEIPT_KEYS = RECEIPT_FILE_KEYS + ("source",)
COMMIT_WINDOW_SECONDS = 300


class CustodyError(ValueError):
    """Fail-closed custody error."""


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_time(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise CustodyError(f"{field} is missing")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise CustodyError(f"{field} is not an ISO timestamp") from exc
    if parsed.tzinfo is None:
        raise CustodyError(f"{field} requires a timezone")
    return parsed.astimezone(timezone.utc)


def iso_z(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_json_unique(path: Path, label: str) -> Any:
    if not path.is_file():
        raise CustodyError(f"{label} is missing: {path}")
    def unique(items):
        out = {}
        for key, value in items:
            if key in out:
                raise CustodyError(f"{label} has duplicate JSON key: {key!r}")
            out[key] = value
        return out
    try:
        return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    except CustodyError:
        raise
    except Exception as exc:
        raise CustodyError(f"{label} is not valid JSON: {exc}") from exc


def _api_request(url: str, token: Optional[str], accept: str = "application/vnd.github+json") -> bytes:
    headers = {
        "User-Agent": "ForecastEdge-Pareto3-Custody",
        "Accept": accept,
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise CustodyError("RECEIPT_MISSING: independent receipt commit or file was not found (HTTP 404)") from exc
        raise CustodyError(f"REVIEWER_UNAVAILABLE: GitHub receipt channel returned HTTP {exc.code}") from exc
    except Exception as exc:
        raise CustodyError(f"REVIEWER_UNAVAILABLE: independent receipt channel is unreachable: {exc}") from exc


def github_get_json(api_base: str, path: str, token: Optional[str] = None) -> Any:
    raw = _api_request(api_base.rstrip("/") + path, token)
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise CustodyError(f"REVIEWER_UNAVAILABLE: invalid JSON from receipt channel: {exc}") from exc


def github_get_raw(api_base: str, path: str, token: Optional[str] = None) -> bytes:
    return _api_request(api_base.rstrip("/") + path, token, accept="application/vnd.github.raw+json")


def _validate_repo(repo: Any) -> str:
    if not isinstance(repo, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise CustodyError("receipt repository must be owner/name")
    return repo


def _validate_commit_sha(value: Any) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", value):
        raise CustodyError("receipt commit SHA must be 40 hexadecimal characters")
    return value.lower()


def _validate_rel_path(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CustodyError("receipt path is missing")
    rel = value.strip()
    parts = Path(rel).parts
    if Path(rel).is_absolute() or not parts or any(p in ("", ".", "..") for p in parts) or "\\" in rel:
        raise CustodyError(f"receipt path must be a safe relative path: {rel!r}")
    return rel


def make_handoff(lock_path: Path, lock: Dict[str, Any], execution_commit: str,
                 manifest_info: Dict[str, Any], collector: str, reviewer: str) -> Dict[str, Any]:
    if not isinstance(execution_commit, str) or not re.fullmatch(r"[0-9a-f]{40}", execution_commit):
        raise CustodyError("execution commit must be a lowercase 40-character SHA")
    if not isinstance(collector, str) or not collector.strip():
        raise CustodyError("collector identity is required")
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise CustodyError("independent reviewer identity is required")
    if collector.strip().casefold() == reviewer.strip().casefold():
        raise CustodyError("reviewer must be independent from the collector")
    serialized_lock = json.dumps(lock, sort_keys=True, indent=2, allow_nan=False) + "\n"
    return {
        "version": "1",
        "status": HANDOFF_STATUS,
        "week": int(lock["week"]),
        "locked": lock["locked"],
        "cutoff": lock["cut"],
        "lock_file": lock_path.name,
        "lock_sha256": hashlib.sha256(serialized_lock.encode("utf-8")).hexdigest(),
        "canonical_digest": trial.digest(lock),
        "execution_commit": execution_commit,
        "source_manifest_file": Path(manifest_info.get("manifest_file", "")).name,
        "source_manifest_sha256": manifest_info["manifest_sha256"],
        "snapshot_dir": Path(manifest_info.get("snapshot_dir", "")).name,
        "snapshot_bundle_sha256": manifest_info["bundle_sha256"],
        "collector": collector.strip(),
        "reviewer": reviewer.strip(),
    }


def verify_lock_against_handoff(lock_path: Path, handoff: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(handoff, dict) or handoff.get("version") != "1" or handoff.get("status") != HANDOFF_STATUS:
        raise CustodyError("handoff document is missing or has wrong status")
    for key in (
        "week", "locked", "cutoff", "lock_file", "lock_sha256", "canonical_digest",
        "execution_commit", "source_manifest_file", "source_manifest_sha256",
        "snapshot_dir", "snapshot_bundle_sha256", "collector", "reviewer",
    ):
        if key not in handoff:
            raise CustodyError(f"handoff is missing {key}")
    if lock_path.name != handoff["lock_file"]:
        raise CustodyError("lock filename does not match handoff")
    if not lock_path.is_file():
        raise CustodyError("lock file is missing")
    actual_hash = sha256_file(lock_path)
    if actual_hash != handoff["lock_sha256"]:
        raise CustodyError("LOCK_REPLACED_OR_TAMPERED: lock file hash differs from handoff")
    lock = load_json_unique(lock_path, "pilot lock")
    if trial.digest(lock) != handoff["canonical_digest"]:
        raise CustodyError("LOCK_REPLACED_OR_TAMPERED: canonical lock digest differs from handoff")
    if int(lock.get("week", -1)) != int(handoff["week"]):
        raise CustodyError("lock week differs from handoff")
    if lock.get("locked") != handoff["locked"] or lock.get("cut") != handoff["cutoff"]:
        raise CustodyError("lock timestamp or cutoff differs from handoff")
    return lock


def make_receipt_document(handoff: Dict[str, Any], recorded: str) -> Dict[str, Any]:
    """Exact receipt file a reviewer commits (reference helper; not collector-run).

    The file cannot contain the SHA of the commit that contains it. The reviewer
    posts the commit comment with the same fields plus the verified ``source``
    reference computed from the receipt repository, commit SHA and path.
    """
    return {
        "digest": handoff["canonical_digest"],
        "lock_sha256": handoff["lock_sha256"],
        "execution_commit": handoff["execution_commit"],
        "source_manifest_sha256": handoff["source_manifest_sha256"],
        "snapshot_bundle_sha256": handoff["snapshot_bundle_sha256"],
        "week": int(handoff["week"]),
        "reviewer": handoff["reviewer"],
        "recorded": recorded,
    }


def make_comment_receipt(file_receipt: Dict[str, Any], repo: str, commit_sha: str,
                         path: str) -> Dict[str, Any]:
    """Add the verified source reference for the commit comment body."""
    if set(file_receipt) != set(RECEIPT_FILE_KEYS):
        raise CustodyError("receipt file has wrong or missing keys")
    repo = _validate_repo(repo)
    sha = _validate_commit_sha(commit_sha)
    rel = _validate_rel_path(path)
    return dict(file_receipt, source=f"github-receipt:{repo.lower()}@{sha}:{rel}")


def receipt_comment_body(receipt: Dict[str, Any]) -> str:
    """Exact JSON body the reviewer posts as a GitHub commit comment."""
    return json.dumps(receipt, sort_keys=True, separators=(",", ":"), allow_nan=False)


def verify_independent_receipt(handoff: Dict[str, Any], lock_sha256_actual: str,
                               execution_commit: str, repo: str, commit_sha: str, path: str,
                               expected_reviewer: str, now: datetime, *,
                               api_base: str = "https://api.github.com",
                               token: Optional[str] = None,
                               get_json=None, get_raw=None) -> Dict[str, Any]:
    """Verify a reviewer-owned GitHub receipt before trial.grade may see it."""
    repo = _validate_repo(repo)
    sha = _validate_commit_sha(commit_sha)
    rel = _validate_rel_path(path)
    reviewer = str(expected_reviewer or "").strip()
    collector = str(handoff.get("collector", "")).strip()
    if not reviewer or reviewer.casefold() == collector.casefold():
        raise CustodyError("reviewer must be a named independent identity")
    if reviewer != handoff.get("reviewer"):
        raise CustodyError("reviewer identity does not match the handoff")
    if repo.casefold() == COLLECTOR_REPO.casefold():
        raise CustodyError("receipt repository must be outside collector control; collector repo rejected")
    if repo.casefold() == collector.casefold():
        raise CustodyError("receipt repository must be reviewer-owned, not collector")
    repo_owner = repo.split("/", 1)[0]
    if repo_owner.casefold() == COLLECTOR_REPO.split("/", 1)[0].casefold():
        raise CustodyError("receipt repository is under the collector account; reviewer-owned repository required")
    if collector and (repo_owner.casefold() == collector.casefold()
                      or collector.split("/", 1)[0].casefold() == repo_owner.casefold()):
        raise CustodyError("receipt repository owner is the collector; reviewer-owned repository required")
    if repo_owner.casefold() != reviewer.casefold():
        raise CustodyError("receipt repository owner must match the independent reviewer account")
    if execution_commit != handoff.get("execution_commit"):
        raise CustodyError("execution commit does not match the handoff")
    if lock_sha256_actual != handoff.get("lock_sha256"):
        raise CustodyError("lock hash does not match the handoff")
    if now.tzinfo is None:
        raise CustodyError("now must be timezone-aware")
    now_utc = now.astimezone(timezone.utc)
    locked = parse_time(handoff.get("locked"), "handoff.locked")
    cutoff = parse_time(handoff.get("cutoff"), "handoff.cutoff")
    if not (locked < cutoff):
        raise CustodyError("handoff lock time is not before cutoff")

    get_json = get_json or (lambda p: github_get_json(api_base, p, token))
    get_raw = get_raw or (lambda p: github_get_raw(api_base, p, token))

    commit_path = f"/repos/{repo}/commits/{sha}"
    commit_doc = get_json(commit_path)
    if not isinstance(commit_doc, dict):
        raise CustodyError("REVIEWER_UNAVAILABLE: commit response is malformed")
    author = (commit_doc.get("author") or {}).get("login")
    committer = (commit_doc.get("committer") or {}).get("login")
    if (not isinstance(author, str) or not isinstance(committer, str)
            or author.casefold() != reviewer.casefold()
            or committer.casefold() != reviewer.casefold()):
        raise CustodyError("receipt commit author/committer is not the independent reviewer")
    if collector and (str(author).casefold() == collector.casefold()
                      or str(committer).casefold() == collector.casefold()):
        raise CustodyError("receipt commit is controlled by the collector")
    commit_obj = commit_doc.get("commit") or {}
    committer_meta = commit_obj.get("committer") or {}
    commit_date_raw = committer_meta.get("date")
    commit_date = parse_time(commit_date_raw, "commit.committer.date")
    if commit_date > now_utc:
        raise CustodyError("receipt commit date is in the future")
    if commit_date >= cutoff:
        raise CustodyError("LATE_RECEIPT: receipt commit date is at or after cutoff")
    if commit_date < locked:
        raise CustodyError("receipt commit date precedes the lock")
    message = str(commit_obj.get("message", ""))
    if not message.strip():
        raise CustodyError("receipt commit message is missing")
    comments = get_json(f"/repos/{repo}/commits/{sha}/comments")
    if not isinstance(comments, list):
        raise CustodyError("REVIEWER_UNAVAILABLE: commit comments response is malformed")

    raw = get_raw(f"/repos/{repo}/contents/{urllib.parse.quote(rel, safe='/')}?ref={sha}")
    try:
        receipt = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise CustodyError(f"receipt file is not valid JSON: {exc}") from exc
    if not isinstance(receipt, dict) or set(receipt) != set(RECEIPT_FILE_KEYS):
        raise CustodyError("receipt file has wrong or missing keys")
    if not isinstance(receipt["digest"], str) or receipt["digest"] != handoff.get("canonical_digest"):
        raise CustodyError("FORGED_RECEIPT: digest does not match the first canonical lock digest")
    if receipt["lock_sha256"] != handoff.get("lock_sha256") or receipt["lock_sha256"] != lock_sha256_actual:
        raise CustodyError("receipt lock hash does not match the retained lock")
    if receipt["execution_commit"] != execution_commit:
        raise CustodyError("receipt execution commit does not match")
    if receipt["source_manifest_sha256"] != handoff.get("source_manifest_sha256"):
        raise CustodyError("receipt source manifest hash does not match the retained manifest")
    if receipt["snapshot_bundle_sha256"] != handoff.get("snapshot_bundle_sha256"):
        raise CustodyError("receipt snapshot bundle hash does not match")
    if type(receipt["week"]) is not int or receipt["week"] != int(handoff.get("week", -1)):
        raise CustodyError("receipt week does not match")
    if receipt["reviewer"] != reviewer:
        raise CustodyError("receipt reviewer does not match")
    recorded = parse_time(receipt["recorded"], "receipt.recorded")
    if recorded < locked:
        raise CustodyError("receipt recorded time precedes the lock")
    if recorded >= cutoff:
        raise CustodyError("LATE_RECEIPT: receipt recorded time is at or after cutoff")
    if recorded > now_utc:
        raise CustodyError("receipt recorded time is in the future")
    if abs((commit_date - recorded).total_seconds()) > COMMIT_WINDOW_SECONDS:
        raise CustodyError("receipt recorded time disagrees with GitHub commit timestamp")
    expected_source = f"github-receipt:{repo.lower()}@{sha}:{rel}"
    expected_comment_receipt = dict(receipt, source=expected_source)

    matching_comments = []
    for comment in comments:
        if not isinstance(comment, dict):
            continue
        user = (comment.get("user") or {}).get("login")
        if not isinstance(user, str) or user.casefold() != reviewer.casefold():
            continue
        if comment.get("commit_id") not in (None, sha):
            continue
        body = comment.get("body")
        if not isinstance(body, str):
            continue
        try:
            parsed_body = json.loads(body)
        except Exception:
            continue
        if parsed_body == expected_comment_receipt:
            matching_comments.append(comment)
    if not matching_comments:
        raise CustodyError(
            "RECEIPT_COMMENT_MISSING: no reviewer commit comment contains the exact receipt JSON"
        )
    server_comment = None
    comment_errors = []
    for comment in matching_comments:
        try:
            created = parse_time(comment.get("created_at"), "comment.created_at")
            updated = parse_time(comment.get("updated_at") or comment.get("created_at"),
                                 "comment.updated_at")
            if updated != created:
                raise CustodyError("receipt comment was edited after creation")
            if created < locked:
                raise CustodyError("receipt comment server time precedes the lock")
            if created >= cutoff:
                raise CustodyError("LATE_RECEIPT: receipt comment server time is at or after cutoff")
            if created > now_utc:
                raise CustodyError("receipt comment server time is in the future")
            if abs((created - recorded).total_seconds()) > COMMIT_WINDOW_SECONDS:
                raise CustodyError("receipt recorded time disagrees with server comment time")
            server_comment = comment
            server_time = created
            break
        except CustodyError as exc:
            comment_errors.append(str(exc))
    if server_comment is None:
        detail = comment_errors[0] if comment_errors else "no valid server-timestamped comment"
        raise CustodyError("RECEIPT_COMMENT_INVALID: " + detail)
    return {
        "status": "INDEPENDENT_RECEIPT_VERIFIED",
        "receipt_for_trial": {
            "digest": receipt["digest"],
            "recorded": receipt["recorded"],
            "source": expected_source,
        },
        "metadata": {
            "repository": repo,
            "commit_sha": sha,
            "path": rel,
            "reviewer": reviewer,
            "commit_date": iso_z(commit_date),
            "server_comment_id": server_comment.get("id"),
            "server_comment_created_at": iso_z(server_time),
            "recorded": receipt["recorded"],
            "lock_sha256": receipt["lock_sha256"],
            "execution_commit": receipt["execution_commit"],
            "source_manifest_sha256": receipt["source_manifest_sha256"],
            "snapshot_bundle_sha256": receipt["snapshot_bundle_sha256"],
            "commit_message": message,
        },
    }
