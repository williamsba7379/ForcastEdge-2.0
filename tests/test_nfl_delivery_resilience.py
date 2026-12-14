"""Offline feed, archive and deadline checks. No live traffic."""
import datetime as dt
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import nfl_delivery_watch as watch
import nfl_feed_transport as transport
import nfl_review_current_schedule as schedule
from test_nfl_review_current_schedule import event


class Resilience(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = dt.datetime.fromisoformat("2026-12-16T11:30:00-05:00")
        self.req = Request("https://example.invalid/summary?event=11")
        self.detail = {"header":{"id":"11"},"boxscore":{"players":[]}}

    def response(self):
        return io.BytesIO(json.dumps(self.detail).encode())

    def test_timeout_then_success(self):
        with patch("urllib.request.urlopen",side_effect=[TimeoutError(),self.response()]) as url, patch("time.sleep"):
            self.assertEqual(transport.fetch_json(self.req, 1),self.detail)
            self.assertEqual(url.call_count,2)

    def test_retry_limit(self):
        with patch("urllib.request.urlopen",side_effect=TimeoutError()) as url, patch("time.sleep"):
            with self.assertRaises(TimeoutError):
                transport.fetch_json(self.req, 1)
            self.assertEqual(url.call_count,3)

    def test_no_retry_on_permission_denial(self):
        with patch("urllib.request.urlopen",side_effect=HTTPError(self.req.full_url,403,"denied",{},None)) as url:
            with self.assertRaises(HTTPError):
                transport.fetch_json(self.req, 1)
            self.assertEqual(url.call_count,1)

    def test_summary_reuse_is_one_run_only(self):
        with patch("urllib.request.urlopen",side_effect=[self.response(),self.response()]) as url:
            for run in ("one","two"):
                with patch.dict(os.environ,FORECASTEDGE_RUN_SUMMARIES=str(self.root/run)):
                    for _ in range(2):
                        self.assertEqual(transport.fetch_detail(self.req, 1),self.detail)
            self.assertEqual(url.call_count,2)

    def test_wrong_game_blocked_before_reuse(self):
        with patch("urllib.request.urlopen",return_value=self.response()), patch.dict(
                os.environ,FORECASTEDGE_RUN_SUMMARIES=str(self.root)):
            with self.assertRaisesRegex(ValueError,"does not match"):
                transport.fetch_detail(Request("https://example.invalid/summary?event=12"),1)
            self.assertFalse(list(self.root.iterdir()))

    def test_prior_week_missing_final(self):
        def board(year,week):
            date = "2026-12-15T01:00Z" if week==14 else "2026-12-18T01:15Z"
            return dict(week=dict(number=week,teamsOnBye=[dict(displayName=str(i)) for i in range(30)]),
                        events=[event(str(week),date)],season=dict(year=year,type=2))
        with patch.object(schedule,"WEEKS",[14,15]),self.assertRaisesRegex(ValueError,"lack finals"):
            schedule.upcoming_schedule(self.now,board)

    def test_deadline_when_publication_service_down(self):
        with patch.object(watch,"request",side_effect=TimeoutError()),self.assertRaises(TimeoutError):
            watch.watch(self.now,self.root)
        self.assertTrue(list(self.root.glob("*DEADLINE_UNVERIFIED.json")))
        self.assertTrue(list(self.root.glob("*SERVICE_UNAVAILABLE.json")))

    def test_deadline_when_schedule_unavailable(self):
        with patch.object(watch,"request",return_value={"status":"NO_ARCHIVE","day":"2026-12-16"}), patch.object(
                watch,"upcoming_schedule",side_effect=TimeoutError()), self.assertRaises(TimeoutError):
            watch.watch(self.now,self.root)
        self.assertTrue(list(self.root.glob("*DEADLINE_UNVERIFIED.json")))
        self.assertTrue(list(self.root.glob("*SCHEDULE_UNAVAILABLE.json")))

    def test_missing_archive_early_deadline_and_feed_outage(self):
        slate = {"weeks":[{"games":[{"date":"2026-12-16T16:04:00Z"}]}]}
        with patch.object(watch,"request",return_value={"status":"NO_ARCHIVE","day":"2026-12-16"}), patch.object(
                watch,"upcoming_schedule",side_effect=[slate,TimeoutError()]) as feed:
            watch.watch(self.now.replace(hour=10,minute=45),self.root)
            with self.assertRaisesRegex(RuntimeError,"deadline missed"):
                watch.watch(self.now.replace(minute=4),self.root)
            self.assertEqual(feed.call_count,1)
            self.assertTrue(list(self.root.glob("*DEADLINE_MISSED.json")))


if __name__=="__main__":
    unittest.main(verbosity=2)
