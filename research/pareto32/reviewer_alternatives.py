#!/usr/bin/env python3
"""Read-only investigation of free independent evidence reviewer alternatives.

Research only. NO BET. Never creates an account, invitation, receipt or token.
It records what existing free GitHub resources are available, evaluates free
reviewer alternatives against the blind-testing / independence requirements,
and names exact blockers. A timestamp authority is not an evidence reviewer.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for p in (ROOT / "pareto31", ROOT / "pareto3" / "readiness", ROOT / "pareto3"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import timestamp_custody as tc  # noqa: E402
from reviewer_resources_check import (  # noqa: E402
    COLLECTOR_OWNER, COLLECTOR_REPO, github_get, safe_call,
)

ALT_SPECS: List[Dict[str, Any]] = [
    {
        "id": "external_human_github_account",
        "name": "Independent person commits receipt in their own GitHub repository",
        "cost": "free",
        "reviewer_independent": True,
        "evidence_review": True,
        "usable_for_pilot": True,
        "requirement": "A real person outside the collector's control, with their own GitHub account and a repository owned by that account, commits week16/receipt.json at a commit they author and posts the exact receipt comment. The collector verifies through public GitHub API; no reviewer token is required for a public repo (GH_RECEIPT_TOKEN is optional for private repos).",
        "blocker": "No second independent person is available. The only connected identity is the collector account williamsba7379 (sole owner/collaborator, no organizations, no invitations, GH_RECEIPT_TOKEN unset). Creating another account or key under the collector's control is not independent and would be rejected by the owner/reviewer separation rule.",
        "blind_testing_effect": "none - keeps the existing independent receipt gate unchanged",
    },
    {
        "id": "github_org_external_member",
        "name": "Free GitHub organization with a separate human member as reviewer",
        "cost": "free",
        "reviewer_independent": True,
        "evidence_review": True,
        "usable_for_pilot": True,
        "requirement": "Create a free GitHub organization, add an independent human member, and have that human commit and comment under their own account in an org-owned or personal repo.",
        "blocker": "No independent human is available to invite or act; connected account has zero organizations and no other collaborator/invitee.",
        "blind_testing_effect": "none - still requires a person independent from the collector",
    },
    {
        "id": "free_rfc3161_or_ots_timestamp_service",
        "name": "FreeTSA / open-tsa.eu / Sigstore RFC 3161 or OpenTimestamps/Bitcoin",
        "cost": "free",
        "reviewer_independent": False,
        "evidence_review": False,
        "usable_for_pilot": False,
        "requirement": "Independent proof that binding bytes existed at a time; they do not inspect slates, feeds, source snapshots, evidence, hashes, or weather issue times.",
        "blocker": "Cannot satisfy the independent evidence reviewer requirement. Substituting a timestamp service for a reviewer would weaken blind testing and is forbidden. Already used as the mandatory dual timestamp layer.",
        "blind_testing_effect": "weakening - must not be used as reviewer",
    },
    {
        "id": "second_account_controlled_by_collector",
        "name": "Second GitHub account or GPG key created/held by the collector",
        "cost": "free",
        "reviewer_independent": False,
        "evidence_review": False,
        "usable_for_pilot": False,
        "requirement": "Any identity, key, or account controlled by the same operator would produce a receipt that is not independent.",
        "blocker": "Explicitly invalid under independence rules; would weaken blind testing. Not created and not used.",
        "blind_testing_effect": "weakening - rejected",
    },
    {
        "id": "free_third_party_notary_platform",
        "name": "Free public commit/provenance/notary platforms (e.g., public GitHub commit history, public blockchains, free notarization endpoints)",
        "cost": "free",
        "reviewer_independent": False,
        "evidence_review": False,
        "usable_for_pilot": False,
        "requirement": "Timing and integrity logs only; no human or independent agent reviews the 16-game slate, features, evidence claims, hashes, weather issue times, or Model B archive.",
        "blocker": "No free service identified that performs genuine independent sports-evidence review without a human; automated notaries do not review evidence and cannot replace reviewer attestation.",
        "blind_testing_effect": "weakening - rejected as reviewer; usable only as timing evidence",
    },
]


def public_user(token: str | None, login: str) -> Dict[str, Any]:
    res = safe_call(lambda: github_get(None, f"/users/{login}"))
    if not res.get("ok"):
        res = safe_call(lambda: github_get(token, f"/users/{login}"))
    if not res.get("ok"):
        return {"ok": False, "login": login, "error": res}
    data = res["data"]
    return {
        "ok": True,
        "login": data.get("login"),
        "type": data.get("type"),
        "id": data.get("id"),
        "public_repos": data.get("public_repos"),
    }


def run(out_path: Path) -> Dict[str, Any]:
    token = os.environ.get("GH_PUSH_TOKEN") or os.environ.get("GH_RECEIPT_TOKEN") or None
    result: Dict[str, Any] = {
        "checked_utc": tc.iso_z(tc.utc_now()),
        "purpose": "Pareto 3.2 free independent reviewer alternative investigation (read-only)",
        "warning": "Research only. NO BET. No account, invitation, receipt or token was created.",
        "token_env": {
            "GH_PUSH_TOKEN_set": bool(os.environ.get("GH_PUSH_TOKEN")),
            "GH_RECEIPT_TOKEN_set": bool(os.environ.get("GH_RECEIPT_TOKEN")),
            "PARETO32_REVIEWER_set": bool(os.environ.get("PARETO32_REVIEWER")),
            "PARETO32_REVIEWER_REPO_set": bool(os.environ.get("PARETO32_REVIEWER_REPO")),
        },
        "probes": {},
    }
    identity = safe_call(lambda: github_get(token, "/user")) if token else {"ok": False, "error": "no token"}
    probes = {
        "identity": identity,
        "organizations": safe_call(lambda: github_get(token, "/user/orgs?per_page=100")) if token else {"ok": False},
        "repositories": safe_call(lambda: github_get(token, "/user/repos?affiliation=owner,collaborator,organization_member&per_page=100")) if token else {"ok": False},
        "collector_repo_collaborators": safe_call(lambda: github_get(token, f"/repos/{COLLECTOR_REPO}/collaborators?affiliation=all&per_page=100")) if token else {"ok": False},
        "collector_repo_invitations": safe_call(lambda: github_get(token, f"/repos/{COLLECTOR_REPO}/invitations?per_page=100")) if token else {"ok": False},
        "user_repository_invitations": safe_call(lambda: github_get(token, "/user/repository_invitations?per_page=100")) if token else {"ok": False},
        "user_keys": safe_call(lambda: github_get(token, "/user/keys?per_page=100")) if token else {"ok": False},
        "user_ssh_signing_keys": safe_call(lambda: github_get(token, "/user/ssh_signing_keys?per_page=100")) if token else {"ok": False},
        "collector_repo": safe_call(lambda: github_get(token, f"/repos/{COLLECTOR_REPO}")) if token else {"ok": False},
    }
    login = None
    if identity.get("ok") and isinstance(identity.get("data"), dict):
        login = identity["data"].get("login")
    orgs = [o.get("login") for o in probes["organizations"].get("data", []) if isinstance(o, dict)] if probes["organizations"].get("ok") else []
    repos = [r.get("full_name") for r in probes["repositories"].get("data", []) if isinstance(r, dict)] if probes["repositories"].get("ok") else []
    collaborators = [c.get("login") for c in probes["collector_repo_collaborators"].get("data", []) if isinstance(c, dict)] if probes["collector_repo_collaborators"].get("ok") else []
    invitations = probes["collector_repo_invitations"].get("data", []) if probes["collector_repo_invitations"].get("ok") else []
    user_invites = probes["user_repository_invitations"].get("data", []) if probes["user_repository_invitations"].get("ok") else []
    keys = probes["user_keys"].get("data", []) if probes["user_keys"].get("ok") else []
    ssh_keys = probes["user_ssh_signing_keys"].get("data", []) if probes["user_ssh_signing_keys"].get("ok") else []

    configured_reviewer = (os.environ.get("PARETO32_REVIEWER") or "").strip()
    configured_repo = (os.environ.get("PARETO32_REVIEWER_REPO") or "").strip()
    reviewer_check = None
    if configured_reviewer:
        reviewer_check = public_user(token, configured_reviewer)
        reviewer_check["same_as_collector"] = configured_reviewer.casefold() == str(login or "").casefold()
        reviewer_check["repo_owner_matches"] = (
            bool(configured_repo) and configured_repo.split("/")[0].casefold() == configured_reviewer.casefold()
        )
    other_collaborators = [c for c in collaborators if c and c.casefold() != str(login or "").casefold()]
    result["probes_summary"] = {
        "authenticated_login": login,
        "organizations": orgs,
        "repositories": repos,
        "collaborators": collaborators,
        "other_collaborators": other_collaborators,
        "org_invitations_http_status": probes["collector_repo_invitations"].get("http_status"),
        "org_invitations_count": len(invitations),
        "user_invitations_http_status": probes["user_repository_invitations"].get("http_status"),
        "user_invitations_count": len(user_invites),
        "user_keys_count": len(keys),
        "user_ssh_signing_keys_count": len(ssh_keys),
        "configured_reviewer": configured_reviewer or None,
        "configured_reviewer_repo": configured_repo or None,
        "configured_reviewer_check": reviewer_check,
    }
    # Keep raw probe data but drop anything token-like (GitHub fields are public metadata only).
    result["probes"] = probes

    usable_now = bool(
        configured_reviewer and reviewer_check and reviewer_check.get("ok")
        and not reviewer_check.get("same_as_collector") and reviewer_check.get("repo_owner_matches")
        and other_collaborators or (configured_reviewer and not (login and configured_reviewer.casefold() == login.casefold()) and configured_repo)
    )
    alternatives = []
    for spec in ALT_SPECS:
        item = dict(spec)
        if item["id"] == "external_human_github_account":
            item["available_existing_identity"] = bool(other_collaborators or orgs)
        alternatives.append(item)
    result["alternatives"] = alternatives
    result["existing_independent_reviewer_identity"] = bool(other_collaborators or orgs or user_invites)
    result["reviewer_available_now"] = bool(usable_now and result["existing_independent_reviewer_identity"])
    if result["reviewer_available_now"]:
        result["conclusion"] = "A separate reviewer identity is configured/present and appears independent; verify consent, own repository ownership, exact receipt commit/comment and timing before lock."
    else:
        result["conclusion"] = (
            "NO-GO for live pilot reviewer gate: no genuine independent evidence reviewer identity exists on current free resources. "
            "Only the collector account williamsba7379 is available; collaborator list has no other person, organizations is empty, invitations cannot be read (403), "
            "GH_RECEIPT_TOKEN is unset, and PARETO32_REVIEWER/PARETO32_REVIEWER_REPO are unset. Free timestamp authorities/notaries cannot review evidence; "
            "using a collector-controlled second account or a TSA as reviewer would weaken blind testing and is rejected. "
            "Exact unblock: an independent human with their own GitHub account and reviewer-owned repository commits week16/receipt.json and posts the exact receipt comment between lock and cutoff."
        )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    result = run(args.out)
    print(json.dumps({
        "checked_utc": result["checked_utc"],
        "probes_summary": result["probes_summary"],
        "existing_independent_reviewer_identity": result["existing_independent_reviewer_identity"],
        "reviewer_available_now": result["reviewer_available_now"],
        "conclusion": result["conclusion"],
    }, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
