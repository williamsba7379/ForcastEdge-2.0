#!/usr/bin/env python3
"""Real GitHub server-timestamped receipt rehearsal with synthetic data.

Posts a commit comment containing the exact synthetic receipt JSON (with the
computed source reference) on a real, clearly labeled rehearsal commit in the
collector repository, then reads it back through the GitHub API. It proves the
server timestamp/unedited-body mechanism works. It is NOT independent custody:
the repository is collector-owned, so the independent verifier must reject it.
Research only. NO BET. No official pilot lock or receipt is created.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from custody import (
    CustodyError, iso_z, make_comment_receipt, receipt_comment_body,
    verify_independent_receipt,
)

USER_AGENT = "ForecastEdge-Pareto3-ReceiptRehearsal"


def _request(url: str, token: Optional[str], *, method: str = "GET",
             accept: str = "application/vnd.github+json",
             payload: Optional[Dict[str, Any]] = None) -> tuple[int, Any, dict]:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": accept,
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = "Bearer " + token
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload, allow_nan=False).encode("utf-8")
    request = urllib.request.Request(url, headers=headers, data=data, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
            headers_out = dict(response.headers.items())
            if "application/json" in (response.headers.get("content-type") or ""):
                return response.status, json.loads(raw.decode("utf-8")), headers_out
            return response.status, raw, headers_out
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace"), dict(exc.headers.items())


def run_rehearsal(repo: str, commit_sha: str, receipt_path: str,
                  receipt_file: Path, handoff_file: Path, reviewer: str,
                  token: Optional[str], *, post_comment: bool = False) -> Dict[str, Any]:
    started = iso_z(datetime.now(timezone.utc))
    file_receipt = json.loads(receipt_file.read_text(encoding="utf-8"))
    handoff = json.loads(handoff_file.read_text(encoding="utf-8"))
    expected_source = f"github-receipt:{repo.lower()}@{commit_sha.lower()}:{receipt_path}"
    full_receipt = make_comment_receipt(file_receipt, repo, commit_sha, receipt_path)
    body = receipt_comment_body(full_receipt)
    result: Dict[str, Any] = {
        "status": "FAIL",
        "warning": "SYNTHETIC REHEARSAL ONLY. NOT AN OFFICIAL PILOT RECEIPT. NOT INDEPENDENT CUSTODY.",
        "started_at_utc": started,
        "repository": repo,
        "commit_sha": commit_sha,
        "receipt_path": receipt_path,
        "receipt_file_sha256": hashlib.sha256(receipt_file.read_bytes()).hexdigest(),
        "expected_source": expected_source,
        "full_receipt": full_receipt,
        "comment_body": body,
        "comment_posted": False,
        "post_response": None,
        "independent_verifier_rejected": False,
        "independent_verifier_reason": None,
    }
    if not token:
        result["reason"] = "GH_RECEIPT_TOKEN or GH_PUSH_TOKEN is not set"
        result["finished_at_utc"] = iso_z(datetime.now(timezone.utc))
        return result

    base = "https://api.github.com"
    if post_comment:
        status, posted, _ = _request(
            f"{base}/repos/{repo}/commits/{commit_sha}/comments", token,
            method="POST", payload={"body": body},
        )
        result["post_response"] = {
            "http_status": status,
            "id": posted.get("id") if isinstance(posted, dict) else None,
            "created_at": posted.get("created_at") if isinstance(posted, dict) else None,
            "html_url": posted.get("html_url") if isinstance(posted, dict) else None,
            "error": posted if not isinstance(posted, dict) and status >= 400 else None,
        }
        if status != 201:
            result["reason"] = f"commit comment POST failed with HTTP {status}"
            result["finished_at_utc"] = iso_z(datetime.now(timezone.utc))
            return result
        result["comment_posted"] = True

    commit_status, commit_doc, _ = _request(f"{base}/repos/{repo}/commits/{commit_sha}", token)
    comment_status, comments, _ = _request(
        f"{base}/repos/{repo}/commits/{commit_sha}/comments", token
    )
    raw_status, raw_file, _ = _request(
        f"{base}/repos/{repo}/contents/{urllib.parse.quote(receipt_path, safe='/')}?ref={commit_sha}",
        token, accept="application/vnd.github.raw+json",
    )
    result["readback"] = {
        "commit_http_status": commit_status,
        "comments_http_status": comment_status,
        "file_http_status": raw_status,
    }
    if commit_status == 200 and isinstance(commit_doc, dict):
        commit_obj = commit_doc.get("commit") or {}
        result["commit"] = {
            "sha": commit_doc.get("sha"),
            "author_login": (commit_doc.get("author") or {}).get("login"),
            "committer_login": (commit_doc.get("committer") or {}).get("login"),
            "committer_date": (commit_obj.get("committer") or {}).get("date"),
            "message": commit_obj.get("message"),
        }
    else:
        result["commit"] = {"error": commit_doc}
    matching = []
    if comment_status == 200 and isinstance(comments, list):
        for comment in comments:
            if isinstance(comment, dict) and comment.get("body") == body:
                matching.append({
                    "id": comment.get("id"),
                    "author_login": (comment.get("user") or {}).get("login"),
                    "created_at": comment.get("created_at"),
                    "updated_at": comment.get("updated_at"),
                    "html_url": comment.get("html_url"),
                    "unedited": comment.get("updated_at") == comment.get("created_at"),
                    "body_exact_match": True,
                })
    result["matching_server_comments"] = matching
    server = matching[0] if matching else None
    result["server_comment"] = server
    result["file_sha256"] = hashlib.sha256(raw_file).hexdigest() if raw_status == 200 and isinstance(raw_file, bytes) else None
    result["file_exact_match"] = (
        raw_status == 200 and isinstance(raw_file, bytes)
        and json.loads(raw_file.decode("utf-8")) == file_receipt
    )

    now = datetime.now(timezone.utc)
    try:
        verified = verify_independent_receipt(
            handoff, handoff["lock_sha256"], handoff["execution_commit"],
            repo, commit_sha, receipt_path, reviewer, now, api_base=base, token=token,
        )
        result["independent_verifier_status"] = verified.get("status")
        result["reason"] = "UNEXPECTED: collector-owned rehearsal receipt was accepted as independent"
    except Exception as exc:
        result["independent_verifier_status"] = "REJECTED"
        result["independent_verifier_rejected"] = True
        result["independent_verifier_reason"] = str(exc)

    server_ok = bool(
        commit_status == 200 and raw_status == 200 and result.get("file_exact_match")
        and server and server.get("body_exact_match") and server.get("unedited")
        and server.get("created_at") and server.get("author_login")
        and result.get("independent_verifier_rejected")
        and "collector" in str(result.get("independent_verifier_reason", "")).lower()
    )
    if server_ok:
        result["status"] = "SYNTHETIC_SERVER_RECEIPT_REHEARSED_REJECTED_FOR_INDEPENDENCE"
        result["reason"] = (
            "Real GitHub server timestamp and exact comment body were verified. "
            "The receipt is synthetic and collector-owned, so independent custody correctly rejects it."
        )
    else:
        result["reason"] = result.get("reason") or "required server readback checks did not all pass"
    result["finished_at_utc"] = iso_z(datetime.now(timezone.utc))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default="williamsba7379/ForcastEdge-2.0")
    parser.add_argument("--commit", required=True)
    parser.add_argument("--path", required=True)
    parser.add_argument("--receipt-file", type=Path, required=True)
    parser.add_argument("--handoff-file", type=Path, required=True)
    parser.add_argument("--reviewer", required=True)
    parser.add_argument("--post-comment", action="store_true")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    token = os.environ.get("GH_RECEIPT_TOKEN") or os.environ.get("GH_PUSH_TOKEN")
    result = run_rehearsal(
        args.repo, args.commit, args.path, args.receipt_file,
        args.handoff_file, args.reviewer, token, post_comment=args.post_comment,
    )
    text = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(json.dumps({
        "status": result["status"],
        "reason": result.get("reason"),
        "server_comment": result.get("server_comment"),
        "independent_verifier_reason": result.get("independent_verifier_reason"),
        "out": str(args.out) if args.out else None,
    }, indent=2, sort_keys=True))
    return 0 if result["status"].startswith("SYNTHETIC_SERVER_RECEIPT_REHEARSED") else 1


if __name__ == "__main__":
    raise SystemExit(main())
