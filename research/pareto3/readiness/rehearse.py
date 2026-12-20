#!/usr/bin/env python3
"""Synthetic end-to-end Week 16 rehearsal and fail-closed matrix.

All synthetic inputs live in a temporary directory. No real Week 16 data,
snapshot, lock, receipt, or grade is written into the repository. The real
production Model B archive is never used or replaced here.

Research only. NO BET.
"""
from __future__ import annotations

import argparse
import copy
import csv
import gzip
import hashlib
import json
import math
import shutil
import tempfile
import threading
import urllib.parse
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from live_adapter import (  # noqa: E402
    REPO_ROOT, AdapterError, build_live_inputs, iso_z, load_frozen_model_b,
    load_json_unique, load_player_sack_totals, parse_utc, pilot_window,
    sha256_file, validate_weather_document, verify_cache_manifest, write_json_once,
)
from schedule_verify import verify_schedule  # noqa: E402
from snapshot_manifest import build_manifest, write_manifest_csv, verify_manifest  # noqa: E402
from custody import (  # noqa: E402
    COLLECTOR_REPO, CustodyError, make_comment_receipt, make_receipt_document,
    receipt_comment_body, verify_independent_receipt, verify_lock_against_handoff,
)
from pilot_procedure import (  # noqa: E402
    build_pilot_lock, record_missing, repo_head, verify_local_bundle, verify_receipt_pilot,
)
import trial  # noqa: E402
import study  # noqa: E402


def lock_pilot(directory: Path, repo: Path, execution_commit: str, collector: str,
               reviewer: str, week: int = 16, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Local rehearsal-only lock harness.

    Production ``pilot_procedure.lock_pilot`` is disabled on Pareto 3.2. This
    helper lets rehearse.py exercise the synthetic 3.0 receipt/deadline matrix
    without Supabase; it is never an authoritative lock and cannot pass the
    Pareto 3.2 integrated gate without an immutable database reservation.
    """
    built = build_pilot_lock(directory, repo, execution_commit, collector, reviewer, week, now)
    handoff = built["handoff"]
    trial.write_once(built["lock_path"], built["lock"])
    if sha256_file(built["lock_path"]) != handoff["lock_sha256"]:
        raise CustodyError("written lock hash differs from handoff lock hash")
    trial.write_once(built["handoff_path"], handoff)
    return {
        "status": "LOCKED",
        "week": week,
        "locked": built["lock"]["locked"],
        "cutoff": built["lock"]["cut"],
        "lock_file": str(built["lock_path"]),
        "lock_sha256": handoff["lock_sha256"],
        "canonical_digest": handoff["canonical_digest"],
        "handoff_file": str(built["handoff_path"]),
        "source_manifest_sha256": handoff["source_manifest_sha256"],
        "snapshot_bundle_sha256": handoff["snapshot_bundle_sha256"],
        "execution_commit": execution_commit,
    }


def grade_pilot(directory: Path, finals_path: Path, repo: Path, week: int,
                expected_commit: str, receipt_repo: str, receipt_commit: str,
                receipt_path: str, expected_reviewer: str,
                now: Optional[datetime] = None,
                api_base: str = "https://api.github.com",
                token: Optional[str] = None) -> Dict[str, Any]:
    """Local rehearsal harness for the 3.0 receipt matrix only.

    Production grading is disabled in pilot_procedure on Pareto 3.2. This
    harness exercises the custody rejections and synthetic grade inside
    rehearse.py; it is not an importable production entry point.
    """
    directory = Path(directory)
    if now is None:
        now = datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise CustodyError("now must be timezone-aware")
    grade_path = directory / f"grade-{week}.json"
    if (directory / "missing-week.json").exists() or grade_path.exists():
        raise CustodyError("duplicate or missing-week grade refused by rehearsal harness")
    if not (directory / "handoff.json").is_file():
        raise CustodyError("handoff.json is missing; no independent custody record")
    if not Path(finals_path).is_file():
        raise CustodyError("finals file is missing")
    lock, handoff, bundle = verify_local_bundle(directory, week, expected_commit, now, Path(repo))
    verified = verify_independent_receipt(
        handoff, bundle["lock_sha256"], expected_commit, receipt_repo, receipt_commit,
        receipt_path, expected_reviewer, now, api_base=api_base, token=token,
    )
    finals = load_json_unique(Path(finals_path), "finals")
    if not isinstance(finals, dict):
        raise CustodyError("finals must be an object")
    result = trial.grade(lock, verified["receipt_for_trial"], finals, now)
    trial.write_once(grade_path, result)
    return {
        "status": "GRADED",
        "grade_file": str(grade_path),
        "grade": result,
        "receipt_metadata": verified["metadata"],
        "source_manifest_sha256": handoff["source_manifest_sha256"],
        "snapshot_bundle_sha256": handoff["snapshot_bundle_sha256"],
    }

CAPTURE_NOW = datetime(2026, 12, 23, 15, 0, tzinfo=timezone.utc)
RECEIPT_RECORDED = datetime(2026, 12, 23, 15, 30, tzinfo=timezone.utc)
GRADE_NOW = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)
COLLECTOR = "collector-synthetic"
REVIEWER = "reviewer-synthetic"
RECEIPT_REPO = "reviewer-synthetic/pareto3-receipts"
RECEIPT_PATH = "week16/receipt.json"
SYNTHETIC_CAPTURE = "2026-12-23T14:30:00Z"


class MockGitHub:
    """Tiny local GitHub commit/contents API mock for synthetic custody tests."""

    def __init__(self):
        self.commits: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self.files: Dict[Tuple[str, str, str], bytes] = {}
        self.comments: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
        self.mode = "normal"
        mock = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def _send(self, status: int, body: bytes, content_type: str = "application/json"):
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if mock.mode == "503":
                    self._send(503, b'{"message":"reviewer channel unavailable"}')
                    return
                parsed = urllib.parse.urlparse(self.path)
                path = parsed.path
                if mock.mode == "connection_error":
                    self._send(502, b'{"message":"upstream failure"}')
                    return
                import re
                m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/commits/([0-9a-fA-F]{40})/comments", path)
                if m:
                    key = (f"{m.group(1)}/{m.group(2)}".lower(), m.group(3).lower())
                    body = json.dumps(mock.comments.get(key, [])).encode("utf-8")
                    self._send(200, body)
                    return
                m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/commits/([0-9a-fA-F]{40})", path)
                if m:
                    key = (f"{m.group(1)}/{m.group(2)}".lower(), m.group(3).lower())
                    doc = mock.commits.get(key)
                    if doc is None:
                        self._send(404, b'{"message":"Not Found"}')
                    else:
                        self._send(200, json.dumps(doc).encode("utf-8"))
                    return
                m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/contents/(.+)$", path)
                if m:
                    query = urllib.parse.parse_qs(parsed.query)
                    ref = (query.get("ref") or [""])[0].lower()
                    rel = urllib.parse.unquote(m.group(3))
                    key = (f"{m.group(1)}/{m.group(2)}".lower(), ref, rel)
                    body = mock.files.get(key)
                    if body is None:
                        self._send(404, b'{"message":"Not Found"}')
                    else:
                        self._send(200, body, "application/vnd.github.raw+json")
                    return
                self._send(404, b'{"message":"Not Found"}')

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def register(self, repo: str, sha: str, path: str, receipt: Dict[str, Any],
                 reviewer: str, date_iso: str, message: str,
                 author: Optional[str] = None, committer: Optional[str] = None,
                 comment_date: Optional[str] = None, comment_body: Optional[str] = None,
                 comment_author: Optional[str] = None, comment_updated: Optional[str] = None,
                 omit_comment: bool = False, comment_id: int = 1) -> None:
        sha = sha.lower()
        author = author or reviewer
        committer = committer or reviewer
        commit_doc = {
            "sha": sha,
            "author": {"login": author},
            "committer": {"login": committer},
            "commit": {
                "author": {"name": author, "email": "synthetic@example.invalid", "date": date_iso},
                "committer": {"name": committer, "email": "synthetic@example.invalid", "date": date_iso},
                "message": message,
            },
            "files": [{"filename": path}],
        }
        self.commits[(repo.lower(), sha)] = commit_doc
        self.files[(repo.lower(), sha, path)] = (
            json.dumps(receipt, sort_keys=True, indent=2) + "\n"
        ).encode("utf-8")
        key = (repo.lower(), sha)
        if omit_comment:
            self.comments[key] = []
        else:
            created = comment_date or date_iso
            full_receipt = make_comment_receipt(receipt, repo, sha, path)
            self.comments[key] = [{
                "id": comment_id,
                "commit_id": sha,
                "body": comment_body if comment_body is not None else receipt_comment_body(full_receipt),
                "user": {"login": comment_author or reviewer},
                "created_at": created,
                "updated_at": comment_updated or created,
            }]

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def _sha(seed: str) -> str:
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:40]


def _make_synthetic_cache(source: Path, dest: Path) -> None:
    if not source.is_dir():
        raise RuntimeError(f"source cache directory not found: {source}")
    shutil.copytree(source, dest)
    games_path = dest / "games.csv.gz"
    with gzip.open(games_path, "rt", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        fields = reader.fieldnames
        rows = list(reader)
    if not fields or "home_score" not in fields or "away_score" not in fields:
        raise RuntimeError("games.csv.gz lacks score columns")
    week15 = sorted(
        (r for r in rows if str(r.get("season")) == "2026" and str(r.get("week")) == "15"
         and r.get("game_type") == "REG"),
        key=lambda r: str(r.get("game_id")),
    )
    if len(week15) != 16:
        raise RuntimeError(f"expected 16 synthetic Week 15 rows, got {len(week15)}")
    for index, row in enumerate(week15):
        home = 17 + ((index * 5) % 15)
        away = 14 + ((index * 3) % 13)
        if home == away:
            home += 3
        row["home_score"] = str(home)
        row["away_score"] = str(away)
    tmp = dest / "games.csv.gz.tmp"
    with gzip.open(tmp, "wb") as raw:
        import io
        text = io.TextIOWrapper(raw, encoding="utf-8", newline="")
        writer = csv.DictWriter(text, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        text.flush()
        text.detach()
    tmp.replace(games_path)
    manifest_path = dest / "input_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    data = games_path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    for entry in manifest.get("files", []):
        if entry.get("name") == "games.csv.gz":
            entry["bytes"] = len(data)
            entry["sha256"] = digest
            entry["published_digest"] = "sha256:" + digest
            entry["published_size_match"] = True
    manifest["generated_at_utc"] = "2026-12-23T14:30:00+00:00"
    manifest["retrieved_at_utc"] = "2026-12-23T14:30:00+00:00"
    manifest["note"] = "SYNTHETIC REHEARSAL COPY - not real cache data; Week 15 scores are synthetic."
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def _make_synthetic_weather(schedule: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    games = {}
    for gid, info in sorted(schedule.items()):
        kickoff = info["kickoff"]
        valid = kickoff.replace(minute=0, second=0, microsecond=0)
        # Six-day lead time is before the Wednesday cutoff for the latest kickoff.
        available = valid - timedelta(hours=144)
        games[gid] = {
            "forecast_hour_utc": iso_z(valid),
            "available_at_utc": iso_z(available),
            "lead_time_hours": 144,
            "lead_days": 6,
            "temp_f": 57.0,
            "wind_mph": 6.0,
            "precip_mm": 0.0,
            "home": info["home"],
            "model": "synthetic-rehearsal",
            "source": "SYNTHETIC REHEARSAL ONLY - not a real weather forecast",
        }
    return {
        "source": "SYNTHETIC REHEARSAL ONLY",
        "model": "synthetic-rehearsal",
        "generated_at_utc": SYNTHETIC_CAPTURE,
        "games": games,
    }


def _install_synthetic_weather(cache_dir: Path, weather_doc: Dict[str, Any]) -> Path:
    weather_path = cache_dir / "weather_pregame.json"
    weather_text = json.dumps(weather_doc, indent=2) + "\n"
    weather_path.write_text(weather_text, encoding="utf-8")
    manifest_path = cache_dir / "input_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    data = weather_path.read_bytes()
    canonical = json.dumps(
        weather_doc["games"], sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    manifest["weather_file"] = weather_path.name
    manifest["weather_file_bytes"] = len(data)
    manifest["weather_file_sha256"] = hashlib.sha256(data).hexdigest()
    manifest["weather_canonical_sha256"] = hashlib.sha256(canonical).hexdigest()
    manifest["weather_games"] = len(weather_doc["games"])
    manifest["weather_source"] = weather_doc.get("source")
    manifest["weather_model"] = weather_doc.get("model")
    manifest["weather_lead_time_hours"] = 144
    manifest["weather_captured_at_utc"] = SYNTHETIC_CAPTURE
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return weather_path


def _make_frozen_card(cache_dir: Path, schedule: Dict[str, Dict[str, Any]],
                      cutoff: datetime) -> Dict[str, Any]:
    import analyze_selective_cohort as r21
    from model_b_research2 import game_kickoff, model_b_baseline
    from live_adapter import build_history, load_player_sack_totals  # noqa: F401

    games = r21.load_research_games(cache_dir)
    completed = [
        g for g in games
        if g.get("home_score") not in (None, "") and g.get("away_score") not in (None, "")
    ]
    targets = [
        g for g in games if int(g["season"]) == 2026 and int(g["week"]) == 16
    ]
    by_gid = {str(g["game_id"]): g for g in targets}
    card_games = []
    for gid, info in sorted(schedule.items()):
        target = by_gid.get(gid)
        if target is None or parse_utc(str(target["date"])) != info["kickoff"]:
            raise RuntimeError(f"synthetic cache target mismatch for {gid}")
        prior = sorted(
            [
                g for g in completed
                if int(g["season"]) == 2026
                and game_kickoff(g) + timedelta(minutes=195) < cutoff
            ],
            key=lambda g: (game_kickoff(g), str(g["game_id"])),
        )
        home, away = info["home"], info["away"]
        base = model_b_baseline(prior, home, away, prior)
        margin = round(float(base["home_edge"]), 4)
        b_pick = info["home_name"] if margin >= 0 else info["away_name"]
        card_games.append({
            "id": info["espn_id"],
            "date": info["kickoff_utc"],
            "home": info["home_name"],
            "away": info["away_name"],
            "picks": {
                "A": info["home_name"] if margin + 0.5 >= 0 else info["away_name"],
                "B": b_pick,
                "C": info["home_name"] if margin >= 0 else info["away_name"],
                "C-QB": info["home_name"],
            },
            "qbHomeEdgeAdjustment": 0.0,
            "qbAdjustments": {},
            "winner": None,
            "correct": None,
        })
    return {
        "season": 2026,
        "week": 16,
        "status": "FROZEN_PREKICKOFF",
        "frozenAt": "2026-12-23T14:00:00Z",
        "modelCGeneratedAt": "2026-12-23T13:30:00Z",
        "modelCQBGeneratedAt": "2026-12-23T13:30:00Z",
        "models": {
            "A": "SYNTHETIC 30% recent differential",
            "B": "SYNTHETIC 0% recent differential (rehearsal only)",
            "C": "SYNTHETIC baseline",
            "C-QB": "SYNTHETIC shadow",
        },
        "warning": "SYNTHETIC REHEARSAL ONLY - NOT A REAL MODEL B ARCHIVE",
        "games": card_games,
    }


def _build_source_snapshots(pilot_dir: Path, files: List[Tuple[str, Path, str, str]],
                            now: datetime) -> Dict[str, Any]:
    snapshot_dir = pilot_dir / "source_snapshots"
    snapshot_dir.mkdir()
    entries = []
    for source_id, source_path, evidence_type, published in files:
        rel = source_path.name
        shutil.copyfile(source_path, snapshot_dir / rel)
        entries.append({
            "source_id": source_id,
            "team": "",
            "game": "",
            "evidence_type": evidence_type,
            "source_url": "https://example.invalid/pareto3-synthetic/" + source_id,
            "source_published_utc": published,
            "captured_utc": SYNTHETIC_CAPTURE,
            "snapshot_file": rel,
            "sha256": "",
            "reviewer_id": REVIEWER,
            "reviewed_official": "false",
            "notes": "SYNTHETIC REHEARSAL ONLY - NOT REAL EVIDENCE",
        })
    rows = build_manifest(snapshot_dir, entries)
    manifest_path = pilot_dir / "source_snapshot_manifest.csv"
    write_manifest_csv(manifest_path, rows)
    return verify_manifest(manifest_path, snapshot_dir, now=now)


def _write_finals(path: Path, schedule: Dict[str, Dict[str, Any]]) -> None:
    finals = {}
    for index, (gid, info) in enumerate(sorted(schedule.items())):
        kickoff = info["kickoff"]
        home = 21 + (index % 7)
        away = 17 + ((index * 3) % 7)
        if home == away:
            home += 3
        finals[gid] = {
            "home": home,
            "away": away,
            "final_at": iso_z(kickoff + timedelta(hours=3)),
            "source": "SYNTHETIC REHEARSAL ONLY - not an official final",
        }
    write_json_once(path, finals)


def _expect_reject(checks: List[Dict[str, Any]], category: str, name: str,
                   function) -> None:
    try:
        function()
    except Exception as exc:
        checks.append({
            "category": category,
            "name": name,
            "expected": "REJECT",
            "observed": "REJECTED",
            "pass": True,
            "error_type": type(exc).__name__,
            "message": str(exc),
        })
        return
    checks.append({
        "category": category,
        "name": name,
        "expected": "REJECT",
        "observed": "ACCEPTED",
        "pass": False,
        "message": "unexpected acceptance",
    })


def _expect_accept(checks: List[Dict[str, Any]], category: str, name: str,
                   function, validator=None) -> Any:
    try:
        result = function()
        if validator is not None:
            validator(result)
    except Exception as exc:
        checks.append({
            "category": category,
            "name": name,
            "expected": "ACCEPT",
            "observed": "REJECTED",
            "pass": False,
            "error_type": type(exc).__name__,
            "message": str(exc),
        })
        return None
    checks.append({
        "category": category,
        "name": name,
        "expected": "ACCEPT",
        "observed": "ACCEPTED",
        "pass": True,
    })
    return result


def rehearse(cache_source: Path) -> Dict[str, Any]:
    checks: List[Dict[str, Any]] = []
    window_start, cutoff = pilot_window(16)
    execution_commit = repo_head(REPO_ROOT)
    mock = MockGitHub()
    try:
        with tempfile.TemporaryDirectory(prefix="pareto3-week16-rehearsal-") as tmp:
            root = Path(tmp)
            cache_dir = root / "synthetic_cache"
            _make_synthetic_cache(cache_source, cache_dir)
            schedule_path = REPO_ROOT / "data" / "nfl-schedule.json"
            independent = cache_dir / "games.csv.gz"
            schedule_doc = verify_schedule(schedule_path, independent, 2026, 16)
            if schedule_doc["status"] != "VERIFIED":
                raise RuntimeError("synthetic schedule verification failed")
            schedule = {g["game_id"]: g for g in schedule_doc["games"]}
            for info in schedule.values():
                info["kickoff"] = parse_utc(info["kickoff_utc"])
            weather_doc = _make_synthetic_weather(schedule)
            weather_path = _install_synthetic_weather(cache_dir, weather_doc)
            frozen = _make_frozen_card(cache_dir, schedule, cutoff)
            frozen_path = root / "synthetic_model_b_week16.json"
            frozen_path.write_text(json.dumps(frozen, indent=2) + "\n", encoding="utf-8")

            inputs = build_live_inputs(
                schedule_path, independent, frozen_path, cache_dir, weather_path,
                now=CAPTURE_NOW, week=16,
            )
            pilot_dir = root / "pilot"
            pilot_dir.mkdir()
            write_json_once(pilot_dir / "slate.json", inputs["slate"])
            write_json_once(pilot_dir / "feed.json", inputs["feed"])
            snapshot_files = [
                ("synthetic_schedule", schedule_path, "schedule_snapshot", "2026-12-23T13:00:00Z"),
                ("synthetic_nflverse_schedule", independent, "independent_schedule", ""),
                ("synthetic_frozen_model_b", frozen_path, "frozen_model_b_archive", "2026-12-23T14:00:00Z"),
                ("synthetic_weather", weather_path, "weather_snapshot", ""),
                ("synthetic_cache_manifest", cache_dir / "input_manifest.json", "input_manifest", ""),
            ]
            snapshot_info = _build_source_snapshots(pilot_dir, snapshot_files, CAPTURE_NOW)

            lock_result = lock_pilot(
                pilot_dir, REPO_ROOT, execution_commit, COLLECTOR, REVIEWER,
                week=16, now=CAPTURE_NOW,
            )
            handoff = load_json_unique(pilot_dir / "handoff.json", "handoff")
            receipt_sha = _sha("synthetic-week16-receipt-commit")
            expected_source = f"github-receipt:{RECEIPT_REPO.lower()}@{receipt_sha}:{RECEIPT_PATH}"
            receipt_doc = make_receipt_document(handoff, iso_z(RECEIPT_RECORDED))
            comment_doc = make_comment_receipt(receipt_doc, RECEIPT_REPO, receipt_sha, RECEIPT_PATH)
            mock.register(
                RECEIPT_REPO, receipt_sha, RECEIPT_PATH, receipt_doc, REVIEWER,
                iso_z(RECEIPT_RECORDED + timedelta(seconds=5)),
                "Synthetic Week 16 independent receipt (REHEARSAL ONLY)",
            )
            _write_finals(pilot_dir / "finals.json", schedule)

            # Valid receipt verification and grading.
            verified = verify_receipt_pilot(
                pilot_dir, REPO_ROOT, 16, execution_commit, RECEIPT_REPO, receipt_sha,
                RECEIPT_PATH, REVIEWER, now=GRADE_NOW, api_base=mock.base_url,
            )
            checks.append({
                "category": "complete_procedure",
                "name": "independent_receipt_verified",
                "expected": "ACCEPT",
                "observed": verified["status"],
                "pass": verified["status"] == "INDEPENDENT_RECEIPT_VERIFIED",
            })
            base_dir = root / "base_locked"
            shutil.copytree(pilot_dir, base_dir)

            grade_result = grade_pilot(
                pilot_dir, pilot_dir / "finals.json", REPO_ROOT, 16, execution_commit,
                RECEIPT_REPO, receipt_sha, RECEIPT_PATH, REVIEWER,
                now=GRADE_NOW, api_base=mock.base_url,
            )
            checks.append({
                "category": "complete_procedure",
                "name": "synthetic_grade_completed",
                "expected": "ACCEPT",
                "observed": grade_result["status"],
                "pass": grade_result["status"] == "GRADED" and (pilot_dir / "grade-16.json").is_file(),
                "wins": grade_result["grade"]["wins"],
                "ties": grade_result["grade"]["ties"],
            })
            grade_path = pilot_dir / "grade-16.json"
            grade_summary = {
                "status": grade_result["status"],
                "grade_sha256": sha256_file(grade_path),
                "wins": grade_result["grade"]["wins"],
                "ties": grade_result["grade"]["ties"],
                "gains": grade_result["grade"]["gains"],
                "losses": grade_result["grade"]["losses"],
                "digest": grade_result["grade"]["digest"],
            }

            def fresh_case(name: str) -> Path:
                dest = root / name
                shutil.copytree(base_dir, dest)
                return dest

            # Failure matrix: complete operational procedure.
            case = fresh_case("case_forged")
            forged = dict(receipt_doc, digest="0" * 64)
            forged_sha = _sha("forged-receipt-commit")
            mock.register(RECEIPT_REPO, forged_sha, RECEIPT_PATH, forged, REVIEWER,
                          iso_z(RECEIPT_RECORDED + timedelta(seconds=5)), "forged synthetic receipt")
            _expect_reject(checks, "receipt_forged", "forged_digest_rejected", lambda: grade_pilot(
                case, case / "finals.json", REPO_ROOT, 16, execution_commit,
                RECEIPT_REPO, forged_sha, RECEIPT_PATH, REVIEWER,
                now=GRADE_NOW, api_base=mock.base_url,
            ))
            checks[-1]["pass"] = checks[-1]["pass"] and not (case / "grade-16.json").exists()

            case = fresh_case("case_replaced_lock")
            lock_file = case / "pilot-16.json"
            altered = json.loads(lock_file.read_text(encoding="utf-8"))
            first_gid = sorted(altered["picks"])[0]
            altered["picks"][first_gid]["B"] = 1 - int(altered["picks"][first_gid]["B"])
            lock_file.write_text(json.dumps(altered, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            _expect_reject(checks, "receipt_replaced", "replaced_lock_rejected", lambda: grade_pilot(
                case, case / "finals.json", REPO_ROOT, 16, execution_commit,
                RECEIPT_REPO, receipt_sha, RECEIPT_PATH, REVIEWER,
                now=GRADE_NOW, api_base=mock.base_url,
            ))
            checks[-1]["pass"] = checks[-1]["pass"] and not (case / "grade-16.json").exists()

            case = fresh_case("case_late_receipt")
            late_sha = _sha("late-receipt-commit")
            late_doc = make_receipt_document(handoff, iso_z(cutoff))
            mock.register(RECEIPT_REPO, late_sha, RECEIPT_PATH, late_doc, REVIEWER,
                          iso_z(cutoff - timedelta(seconds=5)), "late synthetic receipt")
            _expect_reject(checks, "receipt_late", "late_recorded_receipt_rejected", lambda: grade_pilot(
                case, case / "finals.json", REPO_ROOT, 16, execution_commit,
                RECEIPT_REPO, late_sha, RECEIPT_PATH, REVIEWER,
                now=GRADE_NOW, api_base=mock.base_url,
            ))
            checks[-1]["pass"] = checks[-1]["pass"] and not (case / "grade-16.json").exists()

            case = fresh_case("case_missing_receipt")
            missing_sha = _sha("receipt-not-created")
            _expect_reject(checks, "receipt_missing", "missing_commit_or_file_rejected", lambda: grade_pilot(
                case, case / "finals.json", REPO_ROOT, 16, execution_commit,
                RECEIPT_REPO, missing_sha, RECEIPT_PATH, REVIEWER,
                now=GRADE_NOW, api_base=mock.base_url,
            ))
            checks[-1]["pass"] = checks[-1]["pass"] and not (case / "grade-16.json").exists()

            case = fresh_case("case_wrong_author")
            wrong_author_sha = _sha("wrong-author-commit")
            wrong_author_doc = make_receipt_document(handoff, iso_z(RECEIPT_RECORDED))
            mock.register(RECEIPT_REPO, wrong_author_sha, RECEIPT_PATH, wrong_author_doc,
                          REVIEWER, iso_z(RECEIPT_RECORDED + timedelta(seconds=5)),
                          "synthetic commit by wrong author", author="someone-else", committer="someone-else")
            _expect_reject(checks, "receipt_forged", "wrong_reviewer_identity_rejected", lambda: grade_pilot(
                case, case / "finals.json", REPO_ROOT, 16, execution_commit,
                RECEIPT_REPO, wrong_author_sha, RECEIPT_PATH, REVIEWER,
                now=GRADE_NOW, api_base=mock.base_url,
            ))
            checks[-1]["pass"] = checks[-1]["pass"] and not (case / "grade-16.json").exists()

            case = fresh_case("case_backdated_commit")
            backdated_sha = _sha("backdated-receipt-commit")
            backdated_doc = make_receipt_document(handoff, iso_z(RECEIPT_RECORDED))
            mock.register(
                RECEIPT_REPO, backdated_sha, RECEIPT_PATH, backdated_doc, REVIEWER,
                iso_z(RECEIPT_RECORDED + timedelta(seconds=5)), "backdated synthetic receipt commit",
                comment_date=iso_z(cutoff), comment_id=2,
            )
            _expect_reject(checks, "custody_timestamp", "backdated_commit_with_late_server_comment_rejected",
                           lambda: grade_pilot(
                case, case / "finals.json", REPO_ROOT, 16, execution_commit,
                RECEIPT_REPO, backdated_sha, RECEIPT_PATH, REVIEWER,
                now=GRADE_NOW, api_base=mock.base_url,
            ))
            checks[-1]["pass"] = checks[-1]["pass"] and not (case / "grade-16.json").exists()

            case = fresh_case("case_missing_comment")
            no_comment_sha = _sha("missing-comment-receipt-commit")
            no_comment_doc = make_receipt_document(handoff, iso_z(RECEIPT_RECORDED))
            mock.register(
                RECEIPT_REPO, no_comment_sha, RECEIPT_PATH, no_comment_doc, REVIEWER,
                iso_z(RECEIPT_RECORDED + timedelta(seconds=5)), "receipt commit without server comment",
                omit_comment=True,
            )
            _expect_reject(checks, "custody_timestamp", "missing_server_timestamp_comment_rejected",
                           lambda: grade_pilot(
                case, case / "finals.json", REPO_ROOT, 16, execution_commit,
                RECEIPT_REPO, no_comment_sha, RECEIPT_PATH, REVIEWER,
                now=GRADE_NOW, api_base=mock.base_url,
            ))
            checks[-1]["pass"] = checks[-1]["pass"] and not (case / "grade-16.json").exists()

            case = fresh_case("case_wrong_comment_body")
            wrong_comment_sha = _sha("wrong-comment-body-commit")
            wrong_comment_doc = make_receipt_document(handoff, iso_z(RECEIPT_RECORDED))
            wrong_full = make_comment_receipt(
                wrong_comment_doc, RECEIPT_REPO, wrong_comment_sha, RECEIPT_PATH
            )
            wrong_comment_body = receipt_comment_body(dict(wrong_full, digest="0" * 64))
            mock.register(
                RECEIPT_REPO, wrong_comment_sha, RECEIPT_PATH, wrong_comment_doc, REVIEWER,
                iso_z(RECEIPT_RECORDED + timedelta(seconds=5)), "receipt commit with wrong comment body",
                comment_body=wrong_comment_body, comment_id=3,
            )
            _expect_reject(checks, "custody_timestamp", "comment_body_mismatch_rejected",
                           lambda: grade_pilot(
                case, case / "finals.json", REPO_ROOT, 16, execution_commit,
                RECEIPT_REPO, wrong_comment_sha, RECEIPT_PATH, REVIEWER,
                now=GRADE_NOW, api_base=mock.base_url,
            ))
            checks[-1]["pass"] = checks[-1]["pass"] and not (case / "grade-16.json").exists()

            case = fresh_case("case_collector_repo")
            collector_sha = _sha("collector-receipt-commit")
            collector_doc = make_receipt_document(handoff, iso_z(RECEIPT_RECORDED))
            mock.register(COLLECTOR_REPO, collector_sha, RECEIPT_PATH, collector_doc,
                          REVIEWER, iso_z(RECEIPT_RECORDED + timedelta(seconds=5)),
                          "synthetic receipt in collector repository")
            _expect_reject(checks, "receipt_replaced", "collector_controlled_repository_rejected", lambda: grade_pilot(
                case, case / "finals.json", REPO_ROOT, 16, execution_commit,
                COLLECTOR_REPO, collector_sha, RECEIPT_PATH, REVIEWER,
                now=GRADE_NOW, api_base=mock.base_url,
            ))
            checks[-1]["pass"] = checks[-1]["pass"] and not (case / "grade-16.json").exists()

            case = fresh_case("case_unavailable_reviewer")
            mock.mode = "503"
            _expect_reject(checks, "reviewer_unavailable", "unavailable_reviewer_channel_rejected", lambda: grade_pilot(
                case, case / "finals.json", REPO_ROOT, 16, execution_commit,
                RECEIPT_REPO, receipt_sha, RECEIPT_PATH, REVIEWER,
                now=GRADE_NOW, api_base=mock.base_url,
            ))
            mock.mode = "normal"
            checks[-1]["pass"] = checks[-1]["pass"] and not (case / "grade-16.json").exists()

            missing_week_dir = root / "case_missing_week"
            missing_week_dir.mkdir()
            missing_result = _expect_accept(
                checks, "reviewer_unavailable", "missing_week_recorded_without_lock",
                lambda: record_missing(
                    missing_week_dir, 16,
                    "Synthetic rehearsal: independent reviewer channel unavailable before cutoff.",
                    now=GRADE_NOW,
                ),
                validator=lambda r: (
                    (_ for _ in ()).throw(ValueError("bad missing record"))
                    if r.get("status") != "MISSING_WEEK" or (missing_week_dir / "pilot-16.json").exists()
                    else None
                ),
            )
            if missing_result is not None:
                checks[-1]["missing_file"] = str(missing_week_dir / "missing-week.json")
                checks[-1]["no_lock_created"] = not (missing_week_dir / "pilot-16.json").exists()
                checks[-1]["duplicate_missing_rejected"] = False
                try:
                    record_missing(missing_week_dir, 16, "duplicate", now=GRADE_NOW)
                except Exception as exc:
                    checks[-1]["duplicate_missing_rejected"] = True
                    checks[-1]["duplicate_message"] = str(exc)

            case = fresh_case("case_tampered_snapshot")
            with (case / "source_snapshots" / "synthetic_model_b_week16.json").open("ab") as handle:
                handle.write(b"\n")
            _expect_reject(checks, "tampered_snapshot", "modified_source_snapshot_rejected", lambda: grade_pilot(
                case, case / "finals.json", REPO_ROOT, 16, execution_commit,
                RECEIPT_REPO, receipt_sha, RECEIPT_PATH, REVIEWER,
                now=GRADE_NOW, api_base=mock.base_url,
            ))
            checks[-1]["pass"] = checks[-1]["pass"] and not (case / "grade-16.json").exists()

            case = fresh_case("case_tampered_manifest")
            with (case / "source_snapshot_manifest.csv").open("ab") as handle:
                handle.write(b"\n")
            _expect_reject(checks, "tampered_snapshot", "modified_manifest_rejected", lambda: grade_pilot(
                case, case / "finals.json", REPO_ROOT, 16, execution_commit,
                RECEIPT_REPO, receipt_sha, RECEIPT_PATH, REVIEWER,
                now=GRADE_NOW, api_base=mock.base_url,
            ))
            checks[-1]["pass"] = checks[-1]["pass"] and not (case / "grade-16.json").exists()

            case = fresh_case("case_duplicate_lock")
            lock_before = sha256_file(case / "pilot-16.json")
            _expect_reject(checks, "duplicate_lock", "second_lock_attempt_rejected", lambda: lock_pilot(
                case, REPO_ROOT, execution_commit, COLLECTOR, REVIEWER,
                week=16, now=CAPTURE_NOW,
            ))
            checks[-1]["pass"] = (checks[-1]["pass"] and sha256_file(case / "pilot-16.json") == lock_before
                                  and not (case / "grade-16.json").exists())

            # Adapter and deadline negative cases.
            case = fresh_case("case_missing_input")
            slate = load_json_unique(case / "slate.json", "slate")
            feed = load_json_unique(case / "feed.json", "feed")
            removed_gid = sorted(feed)[0]
            del feed[removed_gid]
            _expect_reject(checks, "missing_inputs", "missing_feed_game_rejected", lambda: trial.build(
                slate, feed, CAPTURE_NOW,
            ))

            weather_bad = copy.deepcopy(weather_doc)
            weather_bad["games"].pop(removed_gid)
            _expect_reject(checks, "missing_inputs", "missing_weather_game_rejected",
                           lambda: load_weather_document_from_doc(
                               weather_bad, schedule, cutoff, window_start, CAPTURE_NOW))

            stale_weather = copy.deepcopy(weather_doc)
            stale_weather["games"][removed_gid]["available_at_utc"] = iso_z(cutoff)
            _expect_reject(checks, "stale_evidence", "weather_issue_at_or_after_cutoff_rejected",
                           lambda: load_weather_document_from_doc(
                               stale_weather, schedule, cutoff, window_start, CAPTURE_NOW))

            weather_missing_field = copy.deepcopy(weather_doc)
            weather_missing_field["games"][removed_gid].pop("wind_mph")
            _expect_reject(checks, "missing_inputs", "weather_missing_wind_field_rejected",
                           lambda: load_weather_document_from_doc(
                               weather_missing_field, schedule, cutoff, window_start, CAPTURE_NOW))

            wrong_lead = copy.deepcopy(weather_doc)
            valid = parse_utc(weather_doc["games"][removed_gid]["forecast_hour_utc"])
            wrong_lead["games"][removed_gid].update({
                "available_at_utc": iso_z(valid - timedelta(hours=24)),
                "lead_days": 1,
                "lead_time_hours": 24,
            })
            _expect_reject(checks, "stale_evidence", "production_24h_weather_lead_rejected",
                           lambda: load_weather_document_from_doc(
                               wrong_lead, schedule, cutoff, window_start, CAPTURE_NOW))

            case = fresh_case("case_stale_slate")
            stale_slate = load_json_unique(case / "slate.json", "slate")
            stale_feed = load_json_unique(case / "feed.json", "feed")
            stale_slate["captured"] = "2026-12-22T15:00:00Z"
            _expect_reject(checks, "stale_evidence", "pre_window_capture_rejected", lambda: trial.build(
                stale_slate, stale_feed, CAPTURE_NOW,
            ))

            card_next = copy.deepcopy(frozen)
            for game in card_next["games"]:
                game["date"] = game["date"]
            card_next["frozenAt"] = iso_z(cutoff)
            next_path = root / "delayed_model_b.json"
            next_path.write_text(json.dumps(card_next, indent=2) + "\n", encoding="utf-8")
            _expect_reject(checks, "delayed_model_b", "model_b_frozen_at_cutoff_rejected",
                           lambda: load_frozen_model_b(next_path, schedule, 16, cutoff, cutoff))

            card_short = copy.deepcopy(frozen)
            card_short["games"] = card_short["games"][:-1]
            short_path = root / "incomplete_model_b.json"
            short_path.write_text(json.dumps(card_short, indent=2) + "\n", encoding="utf-8")
            _expect_reject(checks, "incomplete_coverage", "fifteen_game_frozen_archive_rejected",
                           lambda: load_frozen_model_b(short_path, schedule, 16, cutoff, CAPTURE_NOW))

            deadline_dir = root / "case_deadline"
            deadline_dir.mkdir()
            for name in ("slate.json", "feed.json", "source_snapshot_manifest.csv"):
                shutil.copyfile(base_dir / name, deadline_dir / name)
            shutil.copytree(base_dir / "source_snapshots", deadline_dir / "source_snapshots")
            _expect_reject(checks, "deadline_violation", "lock_at_cutoff_rejected", lambda: lock_pilot(
                deadline_dir, REPO_ROOT, execution_commit, COLLECTOR, REVIEWER,
                week=16, now=cutoff,
            ))
            checks[-1]["pass"] = checks[-1]["pass"] and not (deadline_dir / "pilot-16.json").exists()
            _expect_reject(checks, "deadline_violation", "adapter_before_window_rejected",
                           lambda: build_live_inputs(
                               schedule_path, independent, frozen_path, cache_dir, weather_path,
                               now=datetime(2026, 12, 22, 15, 59, tzinfo=timezone.utc), week=16,
                           ))
            _expect_reject(checks, "stale_evidence", "stale_cache_manifest_rejected",
                           lambda: verify_cache_manifest(
                               cache_source, CAPTURE_NOW, window_start, require_window=True,
                           ))

            unlisted_cache = root / "case_unlisted_cache"
            shutil.copytree(cache_dir, unlisted_cache)
            (unlisted_cache / "rogue.csv.gz").write_text("unlisted\n", encoding="utf-8")
            _expect_reject(checks, "source_integrity", "unlisted_cache_file_rejected",
                           lambda: verify_cache_manifest(
                               unlisted_cache, CAPTURE_NOW, window_start, require_window=True,
                           ))
            missing_required_cache = root / "case_missing_required_cache"
            shutil.copytree(cache_dir, missing_required_cache)
            (missing_required_cache / "injuries_2026.csv.gz").unlink()
            _expect_reject(checks, "source_integrity", "missing_required_cache_file_rejected",
                           lambda: verify_cache_manifest(
                               missing_required_cache, CAPTURE_NOW, window_start, require_window=True,
                           ))

            case = fresh_case("case_wrong_commit")
            _expect_reject(checks, "receipt_forged", "wrong_execution_commit_rejected", lambda: grade_pilot(
                case, case / "finals.json", REPO_ROOT, 16, "0" * 40,
                RECEIPT_REPO, receipt_sha, RECEIPT_PATH, REVIEWER,
                now=GRADE_NOW, api_base=mock.base_url,
            ))
            checks[-1]["pass"] = checks[-1]["pass"] and not (case / "grade-16.json").exists()

            summary = {
                "status": "PASS" if all(c["pass"] for c in checks) else "FAIL",
                "rehearsal": "SYNTHETIC Week 16 end-to-end rehearsal",
                "warning": "Synthetic temporary inputs only. No real Week 16 lock or receipt was created.",
                "execution_commit_used": execution_commit,
                "window_start": iso_z(window_start),
                "cutoff": iso_z(cutoff),
                "capture_now": iso_z(CAPTURE_NOW),
                "receipt_recorded": iso_z(RECEIPT_RECORDED),
                "grade_now": iso_z(GRADE_NOW),
                "schedule": {
                    "status": schedule_doc["status"],
                    "game_count": schedule_doc["game_count"],
                    "team_count": schedule_doc["team_count"],
                    "espn_schedule_sha256": schedule_doc["espn_schedule_sha256"],
                    "nflverse_schedule_sha256": schedule_doc["nflverse_schedule_sha256"],
                },
                "adapter": {
                    "status": inputs["report"]["status"],
                    "frozen_model_b_kind": inputs["report"]["frozen_model_b"]["kind"],
                    "frozen_model_b_frozen_at": inputs["report"]["frozen_model_b"]["frozen_at"],
                    "frozen_model_b_sha256": inputs["report"]["frozen_model_b"]["sha256"],
                    "weather_sha256": inputs["report"]["weather"]["sha256"],
                    "cache_manifest_sha256": inputs["report"]["cache_manifest"]["sha256"],
                    "adapter_report_sha256": hashlib.sha256(
                        (json.dumps(inputs["report"], sort_keys=True, indent=2) + "\n").encode("utf-8")
                    ).hexdigest(),
                    "games": [
                        {
                            "game_id": g["game_id"],
                            "home": g["home"],
                            "away": g["away"],
                            "features": g["features"],
                            "matchup": g["matchup"],
                            "rest": g["rest"],
                        }
                        for g in inputs["report"]["games"]
                    ],
                },
                "lock": lock_result,
                "source_manifest": {
                    "manifest_sha256": snapshot_info["manifest_sha256"],
                    "bundle_sha256": snapshot_info["bundle_sha256"],
                    "entry_count": snapshot_info["entry_count"],
                },
                "receipt": {
                    "repo": RECEIPT_REPO,
                    "commit_sha": receipt_sha,
                    "path": RECEIPT_PATH,
                    "reviewer": REVIEWER,
                    "source": expected_source,
                    "document": receipt_doc,
                    "comment_document": comment_doc,
                    "verification": verified["status"],
                    "server_comment_id": verified["metadata"].get("server_comment_id"),
                    "server_comment_created_at": verified["metadata"].get("server_comment_created_at"),
                },
                "grade": grade_summary,
                "checks": checks,
                "summary": {
                    "total": len(checks),
                    "passed": sum(1 for c in checks if c["pass"]),
                    "failed": sum(1 for c in checks if not c["pass"]),
                },
            }
            return summary
    finally:
        mock.close()


def load_weather_document_from_doc(doc: Dict[str, Any], schedule: Dict[str, Dict[str, Any]],
                                   cutoff: datetime, window_start: Optional[datetime] = None,
                                   now: Optional[datetime] = None) -> Dict[str, Any]:
    """Apply the shared fail-closed weather validation to an in-memory document."""
    return validate_weather_document(
        doc, schedule, cutoff, window_start=window_start, now=now,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    default_cache = REPO_ROOT.parents[1] / "modelb_work" / "cache_r2_6"
    parser.add_argument("--cache-dir", type=Path, default=default_cache)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    summary = rehearse(args.cache_dir)
    text = json.dumps(summary, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(json.dumps({
        "status": summary["status"],
        "checks": summary["summary"],
        "adapter_status": summary["adapter"]["status"],
        "lock_status": summary["lock"]["status"],
        "grade_status": summary["grade"]["status"],
        "out": str(args.out) if args.out else None,
    }, indent=2, sort_keys=True))
    if any(not c["pass"] for c in summary["checks"]):
        for c in summary["checks"]:
            if not c["pass"]:
                print("FAILED CHECK:", json.dumps(c, sort_keys=True))
    return 0 if summary["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
