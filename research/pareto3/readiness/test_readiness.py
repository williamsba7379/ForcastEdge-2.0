#!/usr/bin/env python3
"""Focused fail-closed tests for Pareto 3.0 readiness components.

Self-contained; no network calls and no production or pilot writes.
Research only. NO BET.
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import json
import math
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from archive_retrieval import (
    PRODUCTION_BOT_EMAIL, retrieve_original_archive,
)
from capture_weather import capture_week_weather
from deadline_plan import assess_archive, build_plan
from prepare_sources import build_source_bundle
from live_adapter import (
    AdapterError, iso_z, load_frozen_model_b, load_weather_document, pilot_window,
    REPO_ROOT, required_cache_files, validate_weather_document,
    verify_cache_manifest, verify_prior_week_complete,
)
from schedule_verify import load_espn_week, parse_utc, verify_schedule
from snapshot_manifest import build_manifest, verify_manifest, write_manifest_csv
from custody import (
    COLLECTOR_REPO, CustodyError, make_comment_receipt, make_handoff,
    make_receipt_document, receipt_comment_body, verify_independent_receipt,
    verify_lock_against_handoff,
)

ET = ZoneInfo("America/New_York")
TEAM_FULL = {
    "ARI": "Arizona Cardinals", "ATL": "Atlanta Falcons", "BAL": "Baltimore Ravens",
    "BUF": "Buffalo Bills", "CAR": "Carolina Panthers", "CHI": "Chicago Bears",
    "CIN": "Cincinnati Bengals", "CLE": "Cleveland Browns", "DAL": "Dallas Cowboys",
    "DEN": "Denver Broncos", "DET": "Detroit Lions", "GB": "Green Bay Packers",
    "HOU": "Houston Texans", "IND": "Indianapolis Colts", "JAX": "Jacksonville Jaguars",
    "KC": "Kansas City Chiefs", "LV": "Las Vegas Raiders", "LAC": "Los Angeles Chargers",
    "LA": "Los Angeles Rams", "MIA": "Miami Dolphins", "MIN": "Minnesota Vikings",
    "NE": "New England Patriots", "NO": "New Orleans Saints", "NYG": "New York Giants",
    "NYJ": "New York Jets", "PHI": "Philadelphia Eagles", "PIT": "Pittsburgh Steelers",
    "SF": "San Francisco 49ers", "SEA": "Seattle Seahawks", "TB": "Tampa Bay Buccaneers",
    "TEN": "Tennessee Titans", "WAS": "Washington Commanders",
}


REV_FULL = {v: k for k, v in TEAM_FULL.items()}


def _week_games(doc: dict):
    weeks = [w for w in doc.get("weeks", []) if int(w.get("week", -1)) == 16]
    if len(weeks) != 1:
        raise AssertionError("schedule JSON must contain one Week 16")
    return weeks[0]["games"]


def _write_nflverse(path: Path, schedule_doc: dict, mutate=None) -> None:
    rows = []
    for game in _week_games(schedule_doc):
        away = REV_FULL[game["away"]]
        home = REV_FULL[game["home"]]
        kick = parse_utc(game["date"]).astimezone(ET)
        rows.append({
            "season": "2026", "week": "16", "game_type": "REG",
            "game_id": f"2026_16_{away}_{home}",
            "away_team": away, "home_team": home,
            "gameday": kick.date().isoformat(), "gametime": kick.strftime("%H:%M"),
            "home_score": "", "away_score": "",
        })
    if mutate is not None:
        mutate(rows)
    fields = ["season", "week", "game_type", "game_id", "away_team", "home_team",
              "gameday", "gametime", "home_score", "away_score"]
    with gzip.open(path, "wt", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _schedule_doc():
    return json.loads((REPO_ROOT / "data" / "nfl-schedule.json").read_text(encoding="utf-8"))


def _schedule_map(doc):
    out = {}
    for g in _week_games(doc):
        away, home = REV_FULL[g["away"]], REV_FULL[g["home"]]
        gid = f"2026_16_{away}_{home}"
        kick = parse_utc(g["date"])
        out[gid] = {
            "game_id": gid, "espn_id": str(g["id"]), "kickoff_utc": g["date"],
            "kickoff": kick, "away": away, "home": home,
            "away_name": g["away"], "home_name": g["home"],
        }
    return out


def _card(doc, frozen_at="2026-12-23T14:00:00Z"):
    games = []
    for g in _week_games(doc):
        games.append({
            "id": str(g["id"]), "date": g["date"],
            "home": g["home"], "away": g["away"],
            "picks": {"A": g["home"], "B": g["home"],
                      "C": g["home"], "C-QB": g["home"]},
            "winner": None, "correct": None,
        })
    return {
        "season": 2026, "week": 16, "status": "FROZEN_PREKICKOFF",
        "frozenAt": frozen_at, "games": games,
    }


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.doc = _schedule_doc()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.schedule_path = self.root / "schedule.json"
        self.schedule_path.write_text(json.dumps(self.doc), encoding="utf-8")
        self.games_path = self.root / "games.csv.gz"

    def tearDown(self):
        self.tmp.cleanup()

    def test_accepts_real_16_game_slate(self):
        _write_nflverse(self.games_path, self.doc)
        result = verify_schedule(self.schedule_path, self.games_path)
        self.assertEqual(result["status"], "VERIFIED")
        self.assertEqual(result["game_count"], 16)
        self.assertEqual(result["team_count"], 32)
        self.assertTrue(result["all_32_teams_once"])
        self.assertEqual(len(result["games"]), 16)
        self.assertEqual(result["mismatches"], [])

    def test_rejects_kickoff_mismatch(self):
        def mutate(rows):
            rows[0]["gametime"] = "00:00"
        _write_nflverse(self.games_path, self.doc, mutate)
        result = verify_schedule(self.schedule_path, self.games_path)
        self.assertEqual(result["status"], "FAILED")
        self.assertEqual(result["mismatches"][0]["kind"], "kickoff")

    def test_rejects_incomplete_or_duplicate_coverage(self):
        def drop(rows):
            rows.pop()
        _write_nflverse(self.games_path, self.doc, drop)
        with self.assertRaises(ValueError):
            verify_schedule(self.schedule_path, self.games_path)

        def duplicate(rows):
            rows[1]["game_id"] = rows[0]["game_id"]
        _write_nflverse(self.games_path, self.doc, duplicate)
        with self.assertRaises(ValueError):
            verify_schedule(self.schedule_path, self.games_path)

    def test_rejects_duplicate_espn_id_or_team(self):
        doc = json.loads(json.dumps(self.doc))
        week = next(w for w in doc["weeks"] if int(w.get("week", -1)) == 16)
        week["games"][1]["id"] = week["games"][0]["id"]
        bad = self.root / "dup.json"
        bad.write_text(json.dumps(doc), encoding="utf-8")
        with self.assertRaises(ValueError):
            load_espn_week(bad)


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.snap = self.root / "snapshots"
        self.snap.mkdir()
        (self.snap / "a.json").write_text('{"a":1}\n', encoding="utf-8")
        (self.snap / "b.json").write_text('{"b":2}\n', encoding="utf-8")
        self.manifest = self.root / "manifest.csv"
        self.entries = []
        for i, name in enumerate(("a.json", "b.json")):
            self.entries.append({
                "source_id": f"src-{i}", "team": "", "game": "",
                "evidence_type": "synthetic_test",
                "source_url": f"https://example.invalid/test/{name}",
                "source_published_utc": "2026-12-23T14:00:00Z",
                "captured_utc": "2026-12-23T14:30:00Z",
                "snapshot_file": name, "sha256": "",
                "reviewer_id": "reviewer-test", "reviewed_official": "false",
                "notes": "unit test only",
            })

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, entries=None):
        rows = build_manifest(self.snap, entries or self.entries)
        write_manifest_csv(self.manifest, rows)
        return rows

    def test_verify_accepts_valid_manifest(self):
        self._write()
        result = verify_manifest(
            self.manifest, self.snap,
            window_start=datetime(2026, 12, 22, 16, 0, tzinfo=timezone.utc),
            cutoff=datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc),
            now=datetime(2026, 12, 23, 15, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(result["status"], "VERIFIED")
        self.assertEqual(result["entry_count"], 2)

    def test_rejects_tampered_snapshot_extra_file_and_manifest(self):
        self._write()
        (self.snap / "a.json").write_text('{"a":9}\n', encoding="utf-8")
        with self.assertRaises(ValueError):
            verify_manifest(self.manifest, self.snap)
        (self.snap / "a.json").write_text('{"a":1}\n', encoding="utf-8")
        (self.snap / "extra.txt").write_text("x\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            verify_manifest(self.manifest, self.snap)
        (self.snap / "extra.txt").unlink()
        rows = build_manifest(self.snap, self.entries)
        rows[0]["sha256"] = "0" * 64
        bad = self.root / "bad-hash.csv"
        write_manifest_csv(bad, rows)
        with self.assertRaises(ValueError):
            verify_manifest(bad, self.snap)

    def test_rejects_stale_future_and_bad_url_and_duplicate_ids(self):
        rows = build_manifest(self.snap, self.entries)
        stale = [dict(r) for r in rows]
        stale[0]["captured_utc"] = "2026-12-22T15:59:59Z"
        write_manifest_csv(self.manifest, stale)
        with self.assertRaises(ValueError):
            verify_manifest(
                self.manifest, self.snap,
                window_start=datetime(2026, 12, 22, 16, 0, tzinfo=timezone.utc),
            )
        self.manifest.unlink()
        future = [dict(r) for r in rows]
        future[0]["captured_utc"] = "2026-12-23T16:00:00Z"
        write_manifest_csv(self.manifest, future)
        with self.assertRaises(ValueError):
            verify_manifest(self.manifest, self.snap, cutoff=datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc))
        bad_entries = [dict(r) for r in self.entries]
        bad_entries[0]["source_url"] = "http://example.invalid/x"
        bad_rows = build_manifest(self.snap, bad_entries)
        bad_path = self.root / "bad-url.csv"
        write_manifest_csv(bad_path, bad_rows)
        with self.assertRaises(ValueError):
            verify_manifest(bad_path, self.snap)
        dup = [dict(r) for r in self.entries]
        dup[1]["source_id"] = dup[0]["source_id"]
        with self.assertRaises(ValueError):
            build_manifest(self.snap, dup)


class FrozenArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.doc = _schedule_doc()
        self.schedule = _schedule_map(self.doc)
        self.cutoff = datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc)
        self.now = datetime(2026, 12, 23, 15, 0, tzinfo=timezone.utc)

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, card, name="card.json"):
        path = self.root / name
        path.write_text(json.dumps(card), encoding="utf-8")
        return path

    def test_accepts_frozen_card_of_both_production_schemas(self):
        path = self._write(_card(self.doc))
        loaded = load_frozen_model_b(path, self.schedule, 16, self.cutoff, self.now)
        self.assertEqual(loaded["kind"], "four-model-head-to-head")
        self.assertEqual(len(loaded["picks"]), 16)
        prospective = {
            "season": 2026, "status": "frozen_pre_kickoff",
            "frozenAt": "2026-12-23T14:00:00Z",
            "comparison": "30% recent three-game differential vs 0%; +1.5 home points",
            "games": [
                {"id": str(g["id"]), "date": g["date"], "home": g["home"],
                 "away": g["away"], "week": 16, "experimental0Pick": g["home"],
                 "winner": None}
                for g in _week_games(self.doc)
            ],
        }
        loaded2 = load_frozen_model_b(self._write(prospective, "pro.json"), self.schedule, 16,
                                      self.cutoff, self.now)
        self.assertEqual(loaded2["kind"], "prospective-head-to-head")

    def test_rejects_delayed_refresh_graded_missing_bad_matchup(self):
        delayed = _card(self.doc, frozen_at="2026-12-23T16:00:00Z")
        with self.assertRaises(AdapterError):
            load_frozen_model_b(self._write(delayed, "delayed.json"), self.schedule, 16,
                                self.cutoff, self.cutoff)
        future = _card(self.doc, frozen_at="2026-12-23T15:30:00Z")
        with self.assertRaises(AdapterError):
            load_frozen_model_b(self._write(future, "future.json"), self.schedule, 16,
                                self.cutoff, self.now)
        refresh = _card(self.doc)
        refresh["changesFromOriginal"] = [{"game": "x"}]
        with self.assertRaises(AdapterError):
            load_frozen_model_b(self._write(refresh, "refresh.json"), self.schedule, 16,
                                self.cutoff, self.now)
        graded = _card(self.doc)
        graded["status"] = "GRADED"
        with self.assertRaises(AdapterError):
            load_frozen_model_b(self._write(graded, "graded.json"), self.schedule, 16,
                                self.cutoff, self.now)
        short = _card(self.doc)
        short["games"].pop()
        with self.assertRaises(AdapterError):
            load_frozen_model_b(self._write(short, "short.json"), self.schedule, 16,
                                self.cutoff, self.now)
        no_b = _card(self.doc)
        no_b["games"][0]["picks"].pop("B")
        with self.assertRaises(AdapterError):
            load_frozen_model_b(self._write(no_b, "nob.json"), self.schedule, 16,
                                self.cutoff, self.now)
        bad_team = _card(self.doc)
        bad_team["games"][0]["home"] = "Wrong Team"
        with self.assertRaises(AdapterError):
            load_frozen_model_b(self._write(bad_team, "badteam.json"), self.schedule, 16,
                                self.cutoff, self.now)
        outcome = _card(self.doc)
        outcome["games"][0]["winner"] = outcome["games"][0]["home"]
        with self.assertRaises(AdapterError):
            load_frozen_model_b(self._write(outcome, "outcome.json"), self.schedule, 16,
                                self.cutoff, self.now)

    def test_weather_document_fail_closed(self):
        window_start = datetime(2026, 12, 22, 16, 0, tzinfo=timezone.utc)
        weather = {"generated_at_utc": "2026-12-23T14:30:00Z", "games": {}}
        for gid, info in self.schedule.items():
            weather["games"][gid] = {
                "forecast_hour_utc": info["kickoff_utc"],
                "available_at_utc": "2026-12-22T18:00:00Z",
                "wind_mph": 5.0, "temp_f": 55.0, "precip_mm": 0.0,
            }
        path = self.root / "weather.json"
        path.write_text(json.dumps(weather), encoding="utf-8")
        self.assertEqual(
            load_weather_document(path, self.schedule, self.cutoff, window_start, self.now),
            weather,
        )
        missing = json.loads(json.dumps(weather))
        missing["games"].pop(sorted(missing["games"])[0])
        path.write_text(json.dumps(missing), encoding="utf-8")
        with self.assertRaises(AdapterError):
            load_weather_document(path, self.schedule, self.cutoff, window_start, self.now)
        stale = json.loads(json.dumps(weather))
        gid = sorted(stale["games"])[0]
        stale["games"][gid]["available_at_utc"] = "2026-12-23T16:00:00Z"
        path.write_text(json.dumps(stale), encoding="utf-8")
        with self.assertRaises(AdapterError):
            load_weather_document(path, self.schedule, self.cutoff, window_start, self.now)
        bad = json.loads(json.dumps(weather))
        bad["games"][gid]["wind_mph"] = float("nan")
        path.write_text(json.dumps(bad), encoding="utf-8")
        with self.assertRaises(AdapterError):
            load_weather_document(path, self.schedule, self.cutoff, window_start, self.now)
        no_field = json.loads(json.dumps(weather))
        no_field["games"][gid].pop("wind_mph")
        with self.assertRaises(AdapterError):
            validate_weather_document(no_field, self.schedule, self.cutoff, window_start, self.now)
        wrong_lead = json.loads(json.dumps(weather))
        wrong_lead["games"][gid].update({
            "available_at_utc": "2026-12-24T18:00:00Z",
            "lead_days": 1, "lead_time_hours": 24,
        })
        with self.assertRaises(AdapterError):
            validate_weather_document(wrong_lead, self.schedule, self.cutoff, window_start, self.now)
        pre_window = json.loads(json.dumps(weather))
        pre_window["generated_at_utc"] = "2026-12-22T15:59:59Z"
        with self.assertRaises(AdapterError):
            validate_weather_document(pre_window, self.schedule, self.cutoff, window_start, self.now)

    def test_pilot_window_boundaries(self):
        start, cutoff = pilot_window(16)
        self.assertEqual(start, datetime(2026, 12, 22, 16, 0, tzinfo=timezone.utc))
        self.assertEqual(cutoff, datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc))
        self.assertEqual(pilot_window(17)[1] - cutoff, timedelta(days=7))
        with self.assertRaises(AdapterError):
            pilot_window(15)
        with self.assertRaises(AdapterError):
            pilot_window(19)


class CustodyTests(unittest.TestCase):
    def setUp(self):
        self.locked = datetime(2026, 12, 23, 15, 0, tzinfo=timezone.utc)
        self.cutoff = datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc)
        self.now = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)
        self.handoff = {
            "version": "1", "status": "AWAITING_INDEPENDENT_RECEIPT", "week": 16,
            "locked": self.locked.isoformat(), "cutoff": self.cutoff.isoformat(),
            "lock_file": "pilot-16.json", "lock_sha256": "a" * 64,
            "canonical_digest": "b" * 64, "execution_commit": "c" * 40,
            "source_manifest_file": "source_snapshot_manifest.csv",
            "source_manifest_sha256": "d" * 64, "snapshot_dir": "source_snapshots",
            "snapshot_bundle_sha256": "e" * 64,
            "collector": "collector-x", "reviewer": "reviewer-x",
        }
        self.sha = "f" * 40
        self.repo = "reviewer-x/receipts"
        self.path = "week16/receipt.json"
        self.source = f"github-receipt:{self.repo}@{self.sha}:{self.path}"
        self.recorded = "2026-12-23T15:30:00Z"
        self.commit_date = "2026-12-23T15:30:05Z"
        self.receipt = make_receipt_document(self.handoff, self.recorded)
        self.comment_receipt = make_comment_receipt(
            self.receipt, self.repo, self.sha, self.path
        )

    def _verify(self, receipt=None, commit_date=None, author="reviewer-x",
                repo=None, sha=None, recorded_now=None, get_json=None, get_raw=None,
                reviewer="reviewer-x", comment_date=None, comment_updated=None,
                comment_author=None, comment_body=None, omit_comment=False):
        receipt = receipt if receipt is not None else self.receipt
        commit_date = commit_date or self.commit_date
        comment_created = comment_date or commit_date
        repo = repo or self.repo
        sha = sha or self.sha
        now = recorded_now or self.now
        def default_json(path):
            if path.endswith("/comments"):
                if omit_comment:
                    return []
                return [{
                    "id": 1,
                    "commit_id": sha,
                    "body": comment_body if comment_body is not None else receipt_comment_body(
                        make_comment_receipt(receipt, repo, sha, self.path)
                    ),
                    "user": {"login": comment_author or reviewer},
                    "created_at": comment_created,
                    "updated_at": comment_updated or comment_created,
                }]
            return {
                "sha": sha, "author": {"login": author}, "committer": {"login": author},
                "commit": {
                    "author": {"name": author, "date": commit_date},
                    "committer": {"name": author, "date": commit_date},
                    "message": "Synthetic receipt",
                },
            }
        def default_raw(path):
            return json.dumps(receipt).encode("utf-8")
        return verify_independent_receipt(
            self.handoff, "a" * 64, "c" * 40, repo, sha, self.path, reviewer, now,
            get_json=get_json or default_json, get_raw=get_raw or default_raw,
        )

    def test_accepts_valid_receipt(self):
        result = self._verify()
        self.assertEqual(result["status"], "INDEPENDENT_RECEIPT_VERIFIED")
        self.assertEqual(set(result["receipt_for_trial"]), {"digest", "recorded", "source"})

    def test_rejects_forged_wrong_reviewer_and_wrong_commit(self):
        bad = dict(self.receipt, digest="0" * 64)
        with self.assertRaises(CustodyError):
            self._verify(receipt=bad)
        with self.assertRaises(CustodyError):
            self._verify(author="someone-else")
        with self.assertRaises(CustodyError):
            self._verify(reviewer="different-reviewer")
        self.assertEqual(self._verify()["status"], "INDEPENDENT_RECEIPT_VERIFIED")

    def test_rejects_late_receipt_and_commit(self):
        late = make_receipt_document(self.handoff, "2026-12-23T16:00:00Z")
        with self.assertRaises(CustodyError) as ctx:
            self._verify(receipt=late, commit_date="2026-12-23T15:59:55Z")
        self.assertIn("LATE_RECEIPT", str(ctx.exception))
        with self.assertRaises(CustodyError) as ctx:
            self._verify(commit_date="2026-12-23T16:00:00Z")
        self.assertIn("LATE_RECEIPT", str(ctx.exception))
        with self.assertRaises(CustodyError):
            self._verify(commit_date="2026-12-23T15:40:00Z")  # >300s from recorded
        with self.assertRaises(CustodyError):
            self._verify(recorded_now=self.now, commit_date="2026-12-23T15:30:00Z",
                         receipt=make_receipt_document(self.handoff, "2026-12-23T15:45:00Z"))

    def test_rejects_missing_and_unavailable_channel(self):
        def missing(path):
            raise CustodyError("RECEIPT_MISSING: independent receipt commit or file was not found (HTTP 404)")
        def unavailable(path):
            raise CustodyError("REVIEWER_UNAVAILABLE: independent receipt channel is unreachable")
        with self.assertRaises(CustodyError):
            self._verify(get_json=missing)
        with self.assertRaises(CustodyError):
            self._verify(get_raw=unavailable)

    def test_requires_server_timestamped_commit_comment_and_reviewer_owned_repo(self):
        with self.assertRaises(CustodyError) as ctx:
            self._verify(comment_date="2026-12-23T16:00:00Z")
        self.assertIn("LATE_RECEIPT", str(ctx.exception))
        with self.assertRaises(CustodyError):
            self._verify(omit_comment=True)
        with self.assertRaises(CustodyError):
            self._verify(comment_body=receipt_comment_body(dict(self.comment_receipt, digest="0" * 64)))
        with self.assertRaises(CustodyError):
            self._verify(comment_updated="2026-12-23T15:35:00Z")
        with self.assertRaises(CustodyError):
            self._verify(comment_author="someone-else")
        with self.assertRaises(CustodyError):
            self._verify(comment_date="2026-12-23T15:40:00Z")
        with self.assertRaises(CustodyError):
            self._verify(repo="williamsba7379/other-receipts")
        with self.assertRaises(CustodyError):
            self._verify(repo="someone-else/receipts")
        self.assertEqual(self._verify()["status"], "INDEPENDENT_RECEIPT_VERIFIED")

    def test_rejects_collector_repo_and_source_mismatch(self):
        with self.assertRaises(CustodyError):
            self._verify(repo=COLLECTOR_REPO)
        bad_source = dict(self.comment_receipt, source="https://example.invalid/receipt")
        with self.assertRaises(CustodyError):
            self._verify(comment_body=receipt_comment_body(bad_source))
        extra_source = dict(self.receipt, source=self.source)
        with self.assertRaises(CustodyError):
            self._verify(receipt=extra_source)
        bad_keys = dict(self.receipt)
        bad_keys.pop("reviewer")
        with self.assertRaises(CustodyError):
            self._verify(receipt=bad_keys)
        bad_manifest = dict(self.receipt, source_manifest_sha256="0" * 64)
        with self.assertRaises(CustodyError):
            self._verify(receipt=bad_manifest)

    def test_lock_hash_and_handoff_verification(self):
        lock = {"version": "3.0", "status": "NO BET", "week": 16,
                "cut": self.cutoff.isoformat(), "locked": self.locked.isoformat(), "x": [1, 2]}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lock_path = root / "pilot-16.json"
            lock_path.write_text(json.dumps(lock, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            manifest_info = {
                "manifest_file": str(root / "source_snapshot_manifest.csv"),
                "manifest_sha256": "d" * 64, "snapshot_dir": str(root / "source_snapshots"),
                "bundle_sha256": "e" * 64,
            }
            handoff = make_handoff(lock_path, lock, "c" * 40, manifest_info,
                                   "collector-x", "reviewer-x")
            self.assertEqual(verify_lock_against_handoff(lock_path, handoff)["week"], 16)
            lock_path.write_text(lock_path.read_text(encoding="utf-8") + " ", encoding="utf-8")
            with self.assertRaises(CustodyError):
                verify_lock_against_handoff(lock_path, handoff)
            with self.assertRaises(CustodyError):
                make_handoff(lock_path, lock, "c" * 40, manifest_info,
                             "same-person", "same-person")


class CacheManifestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.cache = self.root / "cache"
        self.cache.mkdir()
        self.window_start = datetime(2026, 12, 22, 16, 0, tzinfo=timezone.utc)
        self.now = datetime(2026, 12, 23, 15, 0, tzinfo=timezone.utc)
        entries = []
        for name in required_cache_files():
            path = self.cache / name
            path.write_bytes(("unit-test " + name + "\n").encode("utf-8"))
            data = path.read_bytes()
            entries.append({
                "name": name,
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            })
        self.manifest = {
            "generated_at_utc": "2026-12-23T14:30:00Z",
            "retrieved_at_utc": "2026-12-23T14:30:00Z",
            "files": entries,
        }
        self._write_weather()
        self._write_manifest()

    def tearDown(self):
        self.tmp.cleanup()

    def _write_weather(self):
        data = b'{"games":{}}\n'
        self.weather = self.cache / "weather_pregame.json"
        self.weather.write_bytes(data)
        self.manifest["weather_file"] = self.weather.name
        self.manifest["weather_file_bytes"] = len(data)
        self.manifest["weather_file_sha256"] = hashlib.sha256(data).hexdigest()

    def _write_manifest(self):
        (self.cache / "input_manifest.json").write_text(
            json.dumps(self.manifest, indent=2) + "\n", encoding="utf-8"
        )

    def test_accepts_complete_hash_bound_cache(self):
        result = verify_cache_manifest(self.cache, self.now, self.window_start)
        self.assertEqual(result["weather_file"], "weather_pregame.json")
        self.assertEqual(len(result["files"]), 17)

    def test_rejects_unlisted_missing_tampered_and_stale_manifest(self):
        rogue = self.cache / "rogue.csv.gz"
        rogue.write_text("x\n", encoding="utf-8")
        with self.assertRaises(AdapterError):
            verify_cache_manifest(self.cache, self.now, self.window_start)
        rogue.unlink()
        required = self.cache / "stats_team_week_2023.csv.gz"
        saved = required.read_bytes()
        required.unlink()
        with self.assertRaises(AdapterError):
            verify_cache_manifest(self.cache, self.now, self.window_start)
        required.write_bytes(saved)
        old_weather_hash = self.manifest["weather_file_sha256"]
        self.manifest["weather_file_sha256"] = "0" * 64
        self._write_manifest()
        with self.assertRaises(AdapterError):
            verify_cache_manifest(self.cache, self.now, self.window_start)
        self.manifest["weather_file_sha256"] = old_weather_hash
        self.manifest["retrieved_at_utc"] = "2026-12-22T15:59:59Z"
        self._write_manifest()
        with self.assertRaises(AdapterError):
            verify_cache_manifest(self.cache, self.now, self.window_start)


class PriorWeekTests(unittest.TestCase):
    def _games(self):
        teams = sorted(TEAM_FULL)
        return [{
            "season": 2026, "week": 15,
            "game_id": f"2026_15_{teams[i]}_{teams[i + 1]}",
            "home": teams[i + 1], "away": teams[i],
            "home_score": 20.0, "away_score": 10.0,
            "date": "2026-12-15T01:15:00Z",
        } for i in range(0, len(teams), 2)]

    def test_accepts_complete_prior_week_and_rejects_missing_score(self):
        cutoff = datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc)
        games = self._games()
        self.assertEqual(verify_prior_week_complete(games, 16, cutoff)["games"], 16)
        missing_score = [dict(g) for g in games]
        missing_score[0]["home_score"] = None
        with self.assertRaises(AdapterError):
            verify_prior_week_complete(missing_score, 16, cutoff)
        missing_game = [dict(g) for g in games[:-1]]
        with self.assertRaises(AdapterError):
            verify_prior_week_complete(missing_game, 16, cutoff)
        duplicate_team = [dict(g) for g in games]
        duplicate_team[1]["home"] = duplicate_team[0]["home"]
        with self.assertRaises(AdapterError):
            verify_prior_week_complete(duplicate_team, 16, cutoff)


class DeadlineTests(unittest.TestCase):
    def test_slot_classification_and_archive_assessment(self):
        plan = build_plan(16)
        self.assertEqual(plan["cutoff"], "2026-12-23T16:00:00Z")
        self.assertEqual(plan["operational_checkpoints"]["latest_recommended_lock"],
                         "2026-12-23T15:30:00Z")
        slots = {s["name"]: s for s in plan["production_slots"]}
        self.assertFalse(slots["prospective_wednesday_guard"]["before_cutoff"])
        self.assertFalse(slots["prospective_wednesday_guard"]["can_supply_frozen_b"])
        self.assertTrue(slots["four_model_wednesday_first"]["can_supply_frozen_b"])
        self.assertEqual(slots["four_model_wednesday_first"]["minutes_relative_to_cutoff"], -45)
        cutoff = datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc)
        self.assertTrue(assess_archive("2026-12-23T15:59:59Z", cutoff, cutoff)["eligible"])
        self.assertFalse(assess_archive("2026-12-23T16:00:00Z", cutoff, cutoff)["eligible"])
        self.assertFalse(assess_archive(None, cutoff, cutoff)["eligible"])

    def test_weather_capture_rejects_before_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(AdapterError):
                capture_week_weather(
                    Path(tmp), 16,
                    now=datetime(2026, 12, 22, 15, 59, tzinfo=timezone.utc),
                )


class ArchiveRetrievalTests(unittest.TestCase):
    def setUp(self):
        self.doc = _schedule_doc()
        self.schedule = _schedule_map(self.doc)
        self.now = datetime(2026, 12, 23, 15, 30, tzinfo=timezone.utc)
        self.sha = "a" * 40

    def _retrieve(self, card, commit_date, schema="four-model",
                  commit_email=PRODUCTION_BOT_EMAIL, save=None, commits=None):
        raw = json.dumps(card).encode("utf-8")
        commit = {
            "sha": self.sha,
            "author": {"login": "github-actions[bot]"},
            "committer": {"login": "github-actions[bot]"},
            "commit": {
                "committer": {"date": commit_date, "email": commit_email},
                "message": "Update frozen four-model NFL comparison",
            },
        }
        def get_json(path):
            self.assertIn("/commits?", path)
            return commits if commits is not None else [commit]
        def get_raw(path):
            return raw
        return retrieve_original_archive(
            repo="williamsba7379/ForcastEdge-2.0", branch="main", schema=schema,
            now=self.now, schedule_map=self.schedule, save_archive=save,
            get_json=get_json, get_raw=get_raw,
        )

    def test_tuesday_and_wednesday_archives_accepted_and_saved(self):
        with tempfile.TemporaryDirectory() as tmp:
            tuesday = self._retrieve(
                _card(self.doc, "2026-12-22T09:35:00Z"),
                "2026-12-22T09:36:00Z", save=Path(tmp) / "tuesday.json",
            )
            self.assertEqual(tuesday["status"], "ELIGIBLE_ORIGINAL_ARCHIVE")
            self.assertEqual(tuesday["slot_classification"]["slot"], "tuesday_0430_et")
            self.assertTrue((Path(tmp) / "tuesday.json").is_file())
            wednesday = self._retrieve(
                _card(self.doc, "2026-12-23T15:20:00Z"),
                "2026-12-23T15:21:00Z", save=Path(tmp) / "wednesday.json",
            )
            self.assertEqual(wednesday["status"], "ELIGIBLE_ORIGINAL_ARCHIVE")
            self.assertEqual(wednesday["slot_classification"]["slot"], "wednesday_1015_et")
            prospective = self._retrieve(
                _card(self.doc, "2026-12-23T14:50:00Z"),
                "2026-12-23T14:51:00Z", schema="prospective",
            )
            self.assertEqual(prospective["status"], "ELIGIBLE_ORIGINAL_ARCHIVE")
            self.assertIn("2026-12-24.json", prospective["archive_path"])

    def test_rejects_missing_delayed_refresh_and_wrong_bot(self):
        missing = self._retrieve(_card(self.doc), "2026-12-23T14:51:00Z", commits=[])
        self.assertEqual(missing["status"], "MISSING")
        late = self._retrieve(_card(self.doc, "2026-12-23T16:00:00Z"),
                              "2026-12-23T15:59:00Z")
        self.assertEqual(late["status"], "REJECTED")
        late_commit = self._retrieve(_card(self.doc, "2026-12-23T14:50:00Z"),
                                     "2026-12-23T16:00:00Z")
        self.assertEqual(late_commit["status"], "REJECTED")
        refresh = _card(self.doc, "2026-12-23T14:50:00Z")
        refresh["changesFromOriginal"] = [{"game": "x"}]
        self.assertEqual(
            self._retrieve(refresh, "2026-12-23T14:51:00Z")["status"], "REJECTED"
        )
        wrong_bot = self._retrieve(
            _card(self.doc, "2026-12-23T14:50:00Z"), "2026-12-23T14:51:00Z",
            commit_email="someone@example.invalid",
        )
        self.assertEqual(wrong_bot["status"], "REJECTED")


class SourceBundleTests(unittest.TestCase):
    def test_builds_verified_source_bundle_without_lock(self):
        now = datetime(2026, 12, 23, 14, 30, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = root / "cache"
            cache.mkdir()
            files = []
            for name in required_cache_files():
                path = cache / name
                path.write_bytes(("source-bundle-test " + name + "\n").encode("utf-8"))
                data = path.read_bytes()
                files.append({"name": name, "bytes": len(data),
                              "sha256": hashlib.sha256(data).hexdigest()})
            weather = cache / "weather_pregame.json"
            weather.write_text(json.dumps({"generated_at_utc": "2026-12-23T14:20:00Z"}) + "\n", encoding="utf-8")
            wdata = weather.read_bytes()
            manifest = {
                "generated_at_utc": "2026-12-23T14:15:00Z",
                "retrieved_at_utc": "2026-12-23T14:15:00Z",
                "files": files,
                "weather_file": weather.name,
                "weather_file_bytes": len(wdata),
                "weather_file_sha256": hashlib.sha256(wdata).hexdigest(),
            }
            (cache / "input_manifest.json").write_text(json.dumps(manifest) + "\n", encoding="utf-8")
            pilot = root / "pilot"
            pilot.mkdir()
            (pilot / "slate.json").write_text("{}\n", encoding="utf-8")
            (pilot / "feed.json").write_text("{}\n", encoding="utf-8")
            schedule = root / "schedule.json"
            schedule.write_text(json.dumps({"updatedAt": "2026-12-16T19:59:29Z"}), encoding="utf-8")
            model_b = root / "model_b.json"
            model_b.write_text(json.dumps({"frozenAt": "2026-12-23T14:00:00Z"}), encoding="utf-8")
            report = {
                "status": "INPUTS_VALIDATED",
                "frozen_model_b": {"sha256": hashlib.sha256(model_b.read_bytes()).hexdigest()},
                "weather": {"sha256": hashlib.sha256(weather.read_bytes()).hexdigest()},
            }
            (pilot / "adapter_report.json").write_text(json.dumps(report), encoding="utf-8")
            result = build_source_bundle(
                pilot, cache, model_b, schedule, "reviewer-x", now=now,
            )
            self.assertEqual(result["status"], "SOURCE_BUNDLE_READY")
            self.assertEqual(result["entry_count"], 17 + 4)
            verified = verify_manifest(
                Path(result["manifest_file"]), Path(result["snapshot_dir"]),
                window_start=datetime(2026, 12, 22, 16, 0, tzinfo=timezone.utc),
                cutoff=datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc),
                now=now,
            )
            self.assertEqual(verified["manifest_sha256"], result["manifest_sha256"])
            self.assertFalse((pilot / "pilot-16.json").exists())


class WeatherCaptureTests(unittest.TestCase):
    def test_capture_updates_manifest_with_pre_cutoff_weather(self):
        now = datetime(2026, 12, 23, 14, 30, tzinfo=timezone.utc)
        cutoff = datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc)
        schedule_doc = _schedule_doc()
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "cache"
            cache.mkdir()
            rows = []
            for g in _week_games(schedule_doc):
                away, home = REV_FULL[g["away"]], REV_FULL[g["home"]]
                kick = parse_utc(g["date"]).astimezone(ET)
                rows.append({
                    "season": "2026", "week": "16", "game_type": "REG",
                    "game_id": f"2026_16_{away}_{home}",
                    "away_team": away, "home_team": home,
                    "gameday": kick.date().isoformat(), "gametime": kick.strftime("%H:%M"),
                    "home_score": "", "away_score": "",
                })
            fields = ["season", "week", "game_type", "game_id", "away_team", "home_team",
                      "gameday", "gametime", "home_score", "away_score"]
            with gzip.open(cache / "games.csv.gz", "wt", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
                writer.writeheader()
                writer.writerows(rows)
            entries = []
            for name in required_cache_files():
                path = cache / name
                if name != "games.csv.gz":
                    path.write_bytes(b"dummy\n")
                data = path.read_bytes()
                entries.append({
                    "name": name, "bytes": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                })
            weather = cache / "weather_pregame.json"
            weather.write_text('{"games":{}}\n', encoding="utf-8")
            data = weather.read_bytes()
            manifest = {
                "generated_at_utc": "2026-12-23T14:25:00Z",
                "retrieved_at_utc": "2026-12-23T14:25:00Z",
                "files": entries,
                "weather_file": weather.name,
                "weather_file_bytes": len(data),
                "weather_file_sha256": hashlib.sha256(data).hexdigest(),
            }
            (cache / "input_manifest.json").write_text(
                json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
            )

            def fetcher(targets):
                games = {}
                for target in targets:
                    kick = parse_utc(target["date"])
                    valid = kick.replace(minute=0, second=0, microsecond=0)
                    available = valid - timedelta(days=7)
                    games[target["game_id"]] = {
                        "forecast_hour_utc": iso_z(valid),
                        "available_at_utc": iso_z(available),
                        "lead_days": 7, "lead_time_hours": 168,
                        "wind_mph": 5.0, "temp_f": 50.0, "precip_mm": 0.0,
                    }
                return {
                    "generated_at_utc": iso_z(now), "source": "unit-test",
                    "model": "unit-test", "games": games,
                }

            result = capture_week_weather(cache, 16, now=now, fetcher=fetcher)
            self.assertEqual(result["status"], "WEATHER_CAPTURED")
            self.assertEqual(result["games"], 16)
            self.assertTrue(all(v < cutoff for v in [
                parse_utc(e["available_at_utc"]) for e in
                json.loads(weather.read_text(encoding="utf-8"))["games"].values()
            ]))
            verified = verify_cache_manifest(
                cache, now, datetime(2026, 12, 22, 16, 0, tzinfo=timezone.utc)
            )
            self.assertEqual(verified["weather_sha256"], result["weather_sha256"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
