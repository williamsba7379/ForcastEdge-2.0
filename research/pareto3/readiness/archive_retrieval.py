#!/usr/bin/env python3
"""Research-only retrieval and validation of an original frozen Model B archive.

Fetches the oldest commit that added a production Week 16 archive from the
remote GitHub branch, reads the original file bytes at that commit, and runs
the strict adapter validator (`load_frozen_model_b`) without creating any lock
or modifying any cache or production file.

This verifies the Tuesday 04:30 ET and Wednesday 10:15 ET four-model archive
paths. The prospective Wednesday 16:00Z freeze equals the Pareto cutoff and is
still rejected by the validator. Research only. NO BET.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from live_adapter import (
    AdapterError, iso_z, load_frozen_model_b, parse_utc, pilot_window,
)
from schedule_verify import verify_schedule

PRODUCTION_BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"
TUESDAY_SLOT = "2026-12-22T09:30:00Z"
WEDNESDAY_SLOT = "2026-12-23T15:15:00Z"
SCHEMAS = {
    "four-model": "data/four-model-head-to-head/2026-week-16.json",
    "prospective": "data/prospective-head-to-head/2026-12-24.json",
}


class ArchiveRetrievalError(ValueError):
    """Fail-closed archive retrieval error."""


def _request(url: str, token: Optional[str], accept: str = "application/vnd.github+json") -> bytes:
    headers = {
        "User-Agent": "ForecastEdge-Pareto3-ArchiveRetrieval",
        "Accept": accept,
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        raise ArchiveRetrievalError(f"GitHub API HTTP {exc.code} for {url}") from exc
    except Exception as exc:
        raise ArchiveRetrievalError(f"GitHub API unreachable for {url}: {exc}") from exc


def _api_json(api_base: str, path: str, token: Optional[str]) -> Any:
    raw = _request(api_base.rstrip("/") + path, token)
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise ArchiveRetrievalError(f"invalid JSON from GitHub API: {exc}") from exc


def _api_raw(api_base: str, path: str, token: Optional[str]) -> bytes:
    return _request(api_base.rstrip("/") + path, token, accept="application/vnd.github.raw+json")


def _build_schedule(schedule_path: Path, independent_schedule_path: Path,
                    year: int, week: int) -> Dict[str, Dict[str, Any]]:
    doc = verify_schedule(schedule_path, independent_schedule_path, year, week)
    if doc["status"] != "VERIFIED":
        raise ArchiveRetrievalError("independent schedule verification failed")
    schedule = {}
    for game in doc["games"]:
        item = dict(game)
        item["kickoff"] = parse_utc(item["kickoff_utc"])
        schedule[item["game_id"]] = item
    return schedule


def classify_slot(frozen_at: datetime, commit_date: datetime) -> Dict[str, Any]:
    """Classify the archive against the two production four-model slots."""
    tuesday = parse_utc(TUESDAY_SLOT)
    wednesday = parse_utc(WEDNESDAY_SLOT)
    if frozen_at < tuesday:
        slot = "before_tuesday_slot"
    elif frozen_at < parse_utc("2026-12-23T00:00:00Z"):
        slot = "tuesday_0430_et"
    elif frozen_at < wednesday:
        slot = "between_slots"
    elif frozen_at < parse_utc("2026-12-23T16:00:00Z"):
        slot = "wednesday_1015_et"
    else:
        slot = "at_or_after_cutoff"
    return {
        "slot": slot,
        "tuesday_scheduled_utc": TUESDAY_SLOT,
        "wednesday_scheduled_utc": WEDNESDAY_SLOT,
        "commit_date_utc": iso_z(commit_date),
        "frozen_at_utc": iso_z(frozen_at),
    }


def retrieve_original_archive(
    *,
    repo: str,
    branch: str,
    schema: str,
    now: datetime,
    schedule_path: Optional[Path] = None,
    independent_schedule_path: Optional[Path] = None,
    schedule_map: Optional[Dict[str, Dict[str, Any]]] = None,
    save_archive: Optional[Path] = None,
    api_base: str = "https://api.github.com",
    token: Optional[str] = None,
    get_json=None,
    get_raw=None,
    year: int = 2026,
    week: int = 16,
) -> Dict[str, Any]:
    if now.tzinfo is None:
        raise ArchiveRetrievalError("now must be timezone-aware")
    if schema not in SCHEMAS:
        raise ArchiveRetrievalError("schema must be four-model or prospective")
    _, cutoff = pilot_window(week)
    path = SCHEMAS[schema]
    if schedule_map is None:
        if schedule_path is None or independent_schedule_path is None:
            raise ArchiveRetrievalError("schedule paths are required when schedule_map is not supplied")
        schedule_map = _build_schedule(schedule_path, independent_schedule_path, year, week)
    get_json = get_json or (lambda p: _api_json(api_base, p, token))
    get_raw = get_raw or (lambda p: _api_raw(api_base, p, token))

    checked_at = iso_z(now)
    base_result: Dict[str, Any] = {
        "status": "MISSING",
        "checked_at_utc": checked_at,
        "repository": repo,
        "branch": branch,
        "schema": schema,
        "archive_path": path,
        "cutoff_utc": iso_z(cutoff),
        "eligible_before_cutoff": False,
        "written_path": None,
        "warning": "Research only. NO BET. No real Week 16 lock was created.",
    }
    query = urllib.parse.urlencode({"path": path, "sha": branch, "per_page": 100})
    try:
        commits = get_json(f"/repos/{repo}/commits?{query}")
    except Exception as exc:
        return {**base_result, "status": "REJECTED", "reason": f"commit history lookup failed: {exc}"}
    if not isinstance(commits, list):
        return {**base_result, "status": "REJECTED", "reason": "unexpected commit history response"}
    if not commits:
        return {**base_result, "reason": "archive file has no commit on this branch"}
    if len(commits) >= 100:
        return {
            **base_result,
            "status": "REJECTED",
            "reason": "commit history has 100 or more entries; manual pagination required",
        }
    oldest = commits[-1]
    sha = str(oldest.get("sha") or "").lower()
    if len(sha) != 40 or any(c not in "0123456789abcdef" for c in sha):
        return {**base_result, "status": "REJECTED", "reason": "oldest commit has an invalid SHA"}
    base_result.update({
        "commit_history_count": len(commits),
        "selected_commit": sha,
        "selected_commit_is_oldest_for_path": True,
    })
    try:
        commit_obj = oldest.get("commit") or {}
        commit_date = parse_utc(str((commit_obj.get("committer") or {}).get("date")))
        author_login = (oldest.get("author") or {}).get("login")
        committer_login = (oldest.get("committer") or {}).get("login")
        committer_email = str((commit_obj.get("committer") or {}).get("email") or "")
        commit_message = str(commit_obj.get("message") or "")
        base_result.update({
            "commit_date_utc": iso_z(commit_date),
            "commit_author_login": author_login,
            "commit_committer_login": committer_login,
            "commit_committer_email": committer_email,
            "commit_message": commit_message,
        })
        if commit_date > now:
            return {**base_result, "status": "REJECTED", "reason": "oldest archive commit date is in the future"}
        if commit_date >= cutoff:
            return {**base_result, "status": "REJECTED", "reason": "LATE_ARCHIVE_COMMIT: commit date is at or after cutoff"}
        if committer_email != PRODUCTION_BOT_EMAIL:
            return {
                **base_result,
                "status": "REJECTED",
                "reason": "archive commit is not from the production GitHub Actions bot identity",
            }
        raw = get_raw(f"/repos/{repo}/contents/{urllib.parse.quote(path, safe='/')}?ref={sha}")
        file_sha = hashlib.sha256(raw).hexdigest()
        base_result["file_sha256"] = file_sha
        try:
            doc = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            return {**base_result, "status": "REJECTED", "reason": f"archive is not valid JSON: {exc}"}
        if not isinstance(doc, dict):
            return {**base_result, "status": "REJECTED", "reason": "archive must be a JSON object"}
        frozen_raw = doc.get("frozenAt")
        try:
            frozen_at = parse_utc(str(frozen_raw))
        except Exception as exc:
            return {**base_result, "status": "REJECTED", "reason": f"archive frozenAt is invalid: {exc}"}
        base_result["frozen_at_utc"] = iso_z(frozen_at)
        base_result["slot_classification"] = classify_slot(frozen_at, commit_date)
        with tempfile.TemporaryDirectory(prefix="pareto3-archive-check-") as tmp:
            temp_path = Path(tmp) / "model_b_original.json"
            temp_path.write_bytes(raw)
            try:
                loaded = load_frozen_model_b(temp_path, schedule_map, week, cutoff, now)
            except AdapterError as exc:
                return {**base_result, "status": "REJECTED", "reason": str(exc)}
        base_result.update({
            "status": "ELIGIBLE_ORIGINAL_ARCHIVE",
            "eligible_before_cutoff": True,
            "frozen_model_b_kind": loaded["kind"],
            "frozen_model_b_status": loaded["status"],
            "picks_count": len(loaded["picks"]),
            "archive_sha256_matches_file": loaded["sha256"] == file_sha,
        })
        if save_archive is not None:
            save_path = Path(save_archive)
            save_path.parent.mkdir(parents=True, exist_ok=True)
            with save_path.open("xb") as handle:
                handle.write(raw)
            base_result["written_path"] = str(save_path)
            base_result["written_sha256"] = hashlib.sha256(save_path.read_bytes()).hexdigest()
        return base_result
    except Exception as exc:
        return {**base_result, "status": "REJECTED", "reason": str(exc)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default="williamsba7379/ForcastEdge-2.0")
    parser.add_argument("--branch", default="main")
    parser.add_argument("--schema", choices=sorted(SCHEMAS), default="four-model")
    parser.add_argument("--schedule", type=Path, default=None)
    parser.add_argument("--independent-schedule", type=Path, default=None)
    parser.add_argument("--save-archive", type=Path, default=None)
    parser.add_argument("--now", default=None, help="ISO timestamp override for tests only")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    schedule_path = args.schedule or (Path(__file__).resolve().parents[3] / "data" / "nfl-schedule.json")
    independent = args.independent_schedule
    if independent is None:
        independent = Path(__file__).resolve().parents[5] / "modelb_work" / "cache_r2_6" / "games.csv.gz"
    now = parse_utc(args.now) if args.now else datetime.now(timezone.utc)
    token = os.environ.get("GH_RECEIPT_TOKEN") or os.environ.get("GH_PUSH_TOKEN")
    result = retrieve_original_archive(
        repo=args.repo, branch=args.branch, schema=args.schema, now=now,
        schedule_path=schedule_path, independent_schedule_path=independent,
        save_archive=args.save_archive, token=token,
    )
    text = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0 if result["status"] == "ELIGIBLE_ORIGINAL_ARCHIVE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
