"""Offline acceptance for the two publication paths and immutable grading."""
import datetime as dt
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from test_nfl_recovery_3 import rehearsal, NOW, DAY, pub, ROOT
import nfl_publish_dashboard as dash
import nfl_four_model_head_to_head as model
from nfl_freeze_archive import build_record


class Integration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.archives = self.root/"four-model-archive"
        env = patch.dict(os.environ,FORECASTEDGE_PREPARE="1",FORECASTEDGE_PUBLICATION_URL="http://127.0.0.1")
        env.start()
        self.addCleanup(env.stop)
        self.blob = rehearsal(self.root)
        self.now = NOW
        self.service = pub.Publication(self.root/"db",lambda:self.now,self.root/"journal")
        self.service.seal(self.blob)
        self.now = pub.slot_times(NOW)[7]
        self.service.publish("backup")
        self.receipt = self.service.read(DAY)
        self.fetch = patch.object(dash,"request",side_effect=self.get)
        self.fetch.start()
        self.addCleanup(self.fetch.stop)

    def get(self,route):
        self.assertIn(route,("/archive/"+DAY,"/receipt/"+DAY))
        return self.receipt if route.startswith("/receipt") else self.blob

    def publish(self):
        return dash.publish(DAY,self.now,self.archives,self.root)

    def test_backup_publishes_once_and_grades_separately(self):
        with patch.object(dash,"find_archive",side_effect=AssertionError("unexpected fallback")):
            self.assertEqual(self.publish(),"VERIFIED_REVIEW")
            original = (self.archives/(DAY+".json")).read_bytes()
            self.publish()
        latest = json.loads((self.root/"four-model-review-latest.json").read_bytes())
        self.assertEqual(latest["receipt"]["source"],"backup")
        self.assertEqual(len(latest["games"]),16)
        frozen = self.root/"four-model-head-to-head"
        frozen.mkdir()
        path = frozen/"2026-week-8.json"
        old = (ROOT/"data/four-model-head-to-head"/path.name).read_bytes()
        path.write_bytes(old)
        with patch.object(model,"DATA",self.root),patch.object(model,"OUT",frozen),patch.object(
                sys,"argv",["grade","--grade-only","--no-refresh-history"]):
            model.main()
            model.main()
        self.assertEqual(path.read_bytes(),old)
        self.assertEqual((self.archives/(DAY+".json")).read_bytes(),original)
        self.assertEqual(len(list((self.root/"four-model-grades").rglob("*.json"))),2)

    def test_missing_or_corrupt_receipt_blocks_dashboard(self):
        good = self.receipt
        for change in [dict(status="NO_RECEIPT"),dict(day="2026-12-09"),dict(sha256="0"*64),
                       dict(published_at="2026-12-16T11:30:00-05:00"),dict(source="manual"),
                       dict(sealed_at="2026-12-16T11:00:00-05:00")]:
            self.receipt = dict(good,**change)
            with self.assertRaises(ValueError):
                self.publish()
        self.assertFalse(self.archives.exists())
        self.assertFalse((self.root/"current-week.json").exists())

    def test_old_replay_cannot_rewrite_current(self):
        self.now += dt.timedelta(days=7)
        path = self.root/"current-week.json"
        path.write_text("{}")
        self.assertEqual(self.publish(),"ARCHIVED_ONLY")
        self.assertEqual(path.read_text(),"{}")
        self.assertFalse((self.root/"four-model-review-latest.json").exists())

    def test_github_publisher_and_bad_upload_time(self):
        os.environ["FORECASTEDGE_PUBLICATION_URL"]=""
        item = dict(id=10,created_at=self.now.isoformat())
        with patch.object(dash,"find_archive",return_value=(self.blob,self.now+dt.timedelta(days=1),item)):
            self.assertEqual(self.publish(),"VERIFIED_REVIEW")
            self.assertEqual(json.loads((self.root/"current-week.json").read_text())["receipt"]["artifactID"],10)
            item["created_at"]=NOW.isoformat()
            with self.assertRaises(ValueError):
                self.publish()

    def test_reject_misdated_record(self):
        with self.assertRaises(ValueError):
            build_record(self.blob,"2026-12-23")
