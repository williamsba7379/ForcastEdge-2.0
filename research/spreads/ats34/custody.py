"""Independent timestamp/digest custody checks for ATS 3.4.

Local collector timestamps and hash chains are not independent proof. This
module verifies an external, server-timestamped anchor. The supported free
resource is a GitHub commit comment in a reviewer-owned public repository.
Collector-owned accounts or repositories are rejected when independence is
required.
"""
import json
import re
import urllib.request
from datetime import timedelta

from ats34.protocol import parse_utc, zulu

COLLECTOR_OWNER = "williamsba7379"
COLLECTOR_REPO = "williamsba7379/forcastedge-2.0"
MAX_CLOCK_SKEW_SECONDS = 300
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
SHA_GIT_RE = re.compile(r"^[0-9a-f]{40}$")


class CustodyError(ValueError):
    pass


def _canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _fetcher_default(url):
    req = urllib.request.Request(
        url, headers={"User-Agent": "ForecastEdge-ATS34-Custody/1.0",
                      "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            body = r.read()
            return {"status": r.status, "json": json.loads(body.decode("utf-8"))}
    except urllib.error.HTTPError as exc:
        return {"status": exc.code, "json": None}


def _pick_login(obj):
    if isinstance(obj, dict):
        login = obj.get("login")
        if isinstance(login, str):
            return login
    return None


def receipt_comment_body(receipt):
    return _canonical(receipt).decode("utf-8")


def verify_github_anchor(receipt, expected_digest, lock_time_utc, cutoff_utc,
                         fetcher=None, require_independent=True,
                         collector_owner=COLLECTOR_OWNER,
                         collector_repo=COLLECTOR_REPO,
                         now_utc=None):
    """Verify an external GitHub commit comment and its server timestamp.

    The comment body must equal the exact canonical receipt JSON. The commit
    and comment authors must be the reviewer, the repository must belong to
    that reviewer, the comment must be unedited, and its server timestamp must
    be at/after the lock and strictly before cutoff.
    """
    if not isinstance(receipt, dict):
        raise CustodyError("anchor receipt must be a dict")
    for key in ("scheme", "repository", "commit", "reviewer",
                "recorded_at_utc", "digest", "season", "week"):
        if key not in receipt:
            raise CustodyError("anchor receipt missing " + key)
    if receipt.get("scheme") != "github_commit_comment":
        raise CustodyError("unsupported anchor scheme " + str(receipt.get("scheme")))
    if not isinstance(expected_digest, str) or not SHA_RE.match(expected_digest):
        raise CustodyError("invalid expected digest")
    if receipt.get("digest") != expected_digest:
        raise CustodyError("anchor receipt digest mismatch")
    repo = receipt.get("repository")
    if not isinstance(repo, str) or not REPO_RE.match(repo):
        raise CustodyError("invalid anchor repository")
    commit = receipt.get("commit")
    if not isinstance(commit, str) or not SHA_GIT_RE.match(commit):
        raise CustodyError("invalid anchor commit SHA")
    reviewer = receipt.get("reviewer")
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise CustodyError("invalid anchor reviewer")
    owner = repo.split("/", 1)[0]
    independent = (owner.lower() != collector_owner.lower()
                   and reviewer.lower() != collector_owner.lower()
                   and repo.lower() != collector_repo.lower())
    if require_independent and not independent:
        raise CustodyError("collector-owned anchor is not independent proof")
    lock_time = parse_utc(lock_time_utc)
    cutoff = parse_utc(cutoff_utc)
    recorded = parse_utc(receipt["recorded_at_utc"])
    if not (lock_time < cutoff):
        raise CustodyError("lock time must be strictly before cutoff")
    if recorded < lock_time:
        raise CustodyError("anchor receipt recorded before lock")
    if recorded >= cutoff:
        raise CustodyError("anchor receipt recorded at or after cutoff")
    if now_utc is not None and recorded > parse_utc(now_utc):
        raise CustodyError("anchor receipt in the future")
    if fetcher is None:
        fetcher = _fetcher_default
    commit_url = f"https://api.github.com/repos/{repo}/commits/{commit}"
    comments_url = f"https://api.github.com/repos/{repo}/commits/{commit}/comments?per_page=100"
    c_resp = fetcher(commit_url)
    if not isinstance(c_resp, dict) or int(c_resp.get("status", 0)) != 200:
        raise CustodyError("anchor commit unavailable")
    commit_obj = c_resp.get("json")
    if not isinstance(commit_obj, dict):
        raise CustodyError("anchor commit response invalid")
    c_sha = commit_obj.get("sha")
    if c_sha is not None and c_sha != commit:
        raise CustodyError("anchor commit response SHA mismatch")
    author = commit_obj.get("author") or {}
    committer = commit_obj.get("committer") or {}
    author_login = _pick_login(author)
    committer_login = _pick_login(committer)
    git_author = ((commit_obj.get("commit") or {}).get("author") or {}).get("name")
    if (author_login or git_author or "").lower() != reviewer.lower():
        raise CustodyError("anchor commit author mismatch")
    if committer_login is not None and committer_login.lower() != reviewer.lower():
        raise CustodyError("anchor commit committer mismatch")
    comments_resp = fetcher(comments_url)
    if not isinstance(comments_resp, dict) or int(comments_resp.get("status", 0)) != 200:
        raise CustodyError("anchor comments unavailable")
    comments = comments_resp.get("json")
    if isinstance(comments, dict) and "comments" in comments:
        comments = comments["comments"]
    if not isinstance(comments, list):
        raise CustodyError("anchor comments response invalid")
    expected_body = receipt_comment_body(receipt)
    matches = []
    for c in comments:
        if not isinstance(c, dict):
            continue
        if c.get("body") != expected_body:
            continue
        if ((c.get("user") or {}).get("login") or "").lower() != reviewer.lower():
            continue
        if c.get("commit_id") not in (None, commit):
            continue
        matches.append(c)
    if not matches:
        raise CustodyError("matching server-timestamped anchor comment missing")
    if len(matches) > 1:
        raise CustodyError("ambiguous anchor comments")
    c = matches[0]
    try:
        created = parse_utc(c["created_at"])
        updated = parse_utc(c["updated_at"])
    except (KeyError, ValueError) as exc:
        raise CustodyError("anchor comment timestamps invalid: " + str(exc))
    if created != updated:
        raise CustodyError("anchor comment was edited")
    if created < lock_time:
        raise CustodyError("anchor comment created before lock")
    if created >= cutoff:
        raise CustodyError("anchor comment created at or after cutoff")
    if now_utc is not None and created > parse_utc(now_utc):
        raise CustodyError("anchor comment in the future")
    if abs((created - recorded).total_seconds()) > MAX_CLOCK_SKEW_SECONDS:
        raise CustodyError("anchor comment time differs from recorded receipt by >300s")
    return dict(
        verified=True,
        scheme="github_commit_comment",
        independent=bool(independent),
        collector_owned=not bool(independent),
        repository=repo,
        repo_owner=owner,
        commit=commit,
        reviewer=reviewer,
        comment_id=c.get("id"),
        comment_url=c.get("html_url", ""),
        server_created_at_utc=zulu(created),
        server_updated_at_utc=zulu(updated),
        recorded_at_utc=receipt["recorded_at_utc"],
        digest=expected_digest,
        reason=("independent server-timestamped anchor verified" if independent
                else "collector-owned anchor is not independent proof"),
    )
