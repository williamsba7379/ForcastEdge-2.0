#!/usr/bin/env python3
"""Read-only check of existing free reviewer resources for Pareto 3.1.

Checks the connected GitHub identity, organizations, repository collaborators
and pending invitations. Never creates an account, invitation or receipt and
never writes a token anywhere. Research only. NO BET.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

import timestamp_custody as tc

COLLECTOR_OWNER = "williamsba7379"
COLLECTOR_REPO = "williamsba7379/ForcastEdge-2.0"
API = "https://api.github.com"


def github_get(token: Optional[str], path: str) -> Any:
    headers = {
        "User-Agent": "ForecastEdge-Pareto31-ReviewerCheck",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(API + path, headers=headers)
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read(2_000_000).decode("utf-8"))


def safe_call(fn) -> Dict[str, Any]:
    try:
        return {"ok": True, "data": fn()}
    except urllib.error.HTTPError as exc:
        return {"ok": False, "http_status": exc.code}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    token = os.environ.get("GH_PUSH_TOKEN") or os.environ.get("GH_RECEIPT_TOKEN") or None
    result: Dict[str, Any] = {
        "checked_utc": tc.iso_z(tc.utc_now()),
        "note": "Read-only reviewer availability check. No account, invitation or receipt was created. A timestamp authority is not an evidence reviewer.",
        "token_env": {
            "GH_PUSH_TOKEN_set": bool(os.environ.get("GH_PUSH_TOKEN")),
            "GH_RECEIPT_TOKEN_set": bool(os.environ.get("GH_RECEIPT_TOKEN")),
        },
        "queries": {},
    }
    if not token:
        result["conclusion"] = "No GitHub token is available, so the existing reviewer resources cannot be checked."
        tc.write_once(args.out, (json.dumps(result, sort_keys=True, indent=2) + "\n").encode("utf-8"))
        print(json.dumps(result, sort_keys=True, indent=2))
        return 0

    identity = safe_call(lambda: github_get(token, "/user"))
    orgs = safe_call(lambda: github_get(token, "/user/orgs?per_page=100"))
    repos = safe_call(lambda: github_get(token, "/user/repos?affiliation=owner,collaborator,organization_member&per_page=100"))
    collaborators = safe_call(lambda: github_get(token, f"/repos/{COLLECTOR_REPO}/collaborators?affiliation=all&per_page=100"))
    invitations = safe_call(lambda: github_get(token, f"/repos/{COLLECTOR_REPO}/invitations?per_page=100"))

    login = None
    user_id = None
    if identity["ok"] and isinstance(identity["data"], dict):
        login = identity["data"].get("login")
        user_id = identity["data"].get("id")
    org_logins: List[str] = []
    if orgs["ok"] and isinstance(orgs["data"], list):
        org_logins = sorted(o.get("login") for o in orgs["data"] if isinstance(o, dict) and o.get("login"))
    repo_list: List[Dict[str, Any]] = []
    if repos["ok"] and isinstance(repos["data"], list):
        for repo in repos["data"]:
            if isinstance(repo, dict):
                permissions = repo.get("permissions") or {}
                repo_list.append({
                    "full_name": repo.get("full_name"),
                    "owner": (repo.get("owner") or {}).get("login"),
                    "private": repo.get("private"),
                    "permissions": {k: v for k, v in permissions.items() if k in ("admin", "maintain", "push", "triage", "pull")},
                })
    collaborator_logins: List[Dict[str, Any]] = []
    if collaborators["ok"] and isinstance(collaborators["data"], list):
        for person in collaborators["data"]:
            if isinstance(person, dict):
                collaborator_logins.append({
                    "login": person.get("login"),
                    "type": person.get("type"),
                    "permissions": person.get("permissions"),
                    "role_name": person.get("role_name"),
                })
    inviter_list: List[Dict[str, Any]] = []
    if invitations["ok"] and isinstance(invitations["data"], list):
        for invite in invitations["data"]:
            if isinstance(invite, dict):
                inviter_list.append({
                    "id": invite.get("id"),
                    "invitee": (invite.get("invitee") or {}).get("login") or invite.get("email"),
                    "permissions": invite.get("permissions"),
                })

    other_collaborators = [
        c for c in collaborator_logins
        if c.get("login") and str(c["login"]).casefold() != str(login or "").casefold()
    ]
    other_invitees = [
        i for i in inviter_list
        if (i.get("invitee") or "").casefold() != str(login or "").casefold()
    ]
    result["identity"] = {"login": login, "id": user_id, "ok": identity["ok"]}
    result["organizations"] = {"ok": orgs["ok"], "logins": org_logins}
    result["repository_access"] = {
        "ok": repos["ok"],
        "only_collector_repo": len(repo_list) == 1 and repo_list[0].get("full_name", "").casefold() == COLLECTOR_REPO.casefold(),
        "repositories": repo_list,
    }
    result["collector_repo_collaborators"] = {
        "ok": collaborators["ok"],
        "collaborators": collaborator_logins,
        "other_collaborators": other_collaborators,
    }
    result["collector_repo_pending_invitations"] = {
        "ok": invitations["ok"],
        "http_status": invitations.get("http_status"),
        "invitations": inviter_list,
        "other_invitees": other_invitees,
    }
    result["existing_independent_reviewer_identity"] = bool(other_collaborators or other_invitees or org_logins)
    result["conclusion"] = (
        "No existing independent reviewer identity is available on the connected GitHub account. "
        "The collector account is the only owner, collaborator list has no other person, and no separate reviewer token exists. "
        "Free RFC 3161 timestamp authorities and OpenTimestamps calendars provide independent timestamps only; they do not review source evidence or prediction inputs."
        if not (other_collaborators or other_invitees or org_logins)
        else "At least one other GitHub identity or organization is present; it still must explicitly consent and be independent before use as a reviewer."
    )
    tc.write_once(args.out, (json.dumps(result, sort_keys=True, indent=2) + "\n").encode("utf-8"))
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
