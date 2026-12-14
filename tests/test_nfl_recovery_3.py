"""Offline rehearsal only. Simulated time, historical inputs, no network except loopback."""
import datetime as dt
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import model_c_engine as engine
import model_c_qb_shadow as shadow
import nfl_current_week_review_handoff as handoff
import nfl_backup_publication as pub
import nfl_delivery_watch as watch
import nfl_archive_grades as grades
from nfl_recovery_store import unpack
from nfl_wednesday_delivery import stamp, slot_times

NOW = stamp("2026-12-16T15:40:00Z")
DAY = "2026-12-16"


class Clock(dt.datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz)


def rehearsal(folder):
    week = json.loads((ROOT/"tests/fixtures/recovery-week15.json").read_text())
    hist = json.loads(Path(os.getenv("NFL_REHEARSAL_HISTORY",ROOT/"data/nfl-historical-results.json")).read_text())
    hist["games"] = [g for g in hist["games"] if g["season"]==2026 and g["week"] < 15]
    scores = {str(g["id"]):dict(home=g["homeScore"],away=g["awayScore"]) for g in hist["games"]}
    schedule = dict(season=2026,weeks=[week],updatedAt=NOW.isoformat(),completedScores=scores,byes=[])
    (folder/"nfl-schedule.json").write_text(json.dumps(schedule))
    (folder/"nfl-historical-results.json").write_text(json.dumps(hist))
    with patch.object(engine,"DATA",folder),patch.object(dt,"datetime",Clock):
        engine.main(wednesday_review=True)
        draft = json.loads((folder/"model-c-automated-draft.json").read_text())
        qb = shadow.build(draft, [], {}, NOW)
        card = handoff.freeze(draft,qb,hist,NOW)
        projections = handoff.build_from_draft(card,hist,draft)
    target = folder/"rehearsal.tar.gz"
    argv = ["handoff","--as-of",NOW.isoformat(),"--external-started-at","2026-12-16T15:37:00Z",
            "--external-revision","simulation","--archive",str(target)]
    for name,value in dict(schedule=schedule,history=hist,shadow=qb,draft=draft,projections=projections).items():
        path = folder/name
        path.write_text(json.dumps(value))
        argv.extend(["--"+name,str(path)])
    with patch.object(sys,"argv",argv):
        handoff.main()
    return target.read_bytes()


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root/"out"
        self.now = NOW
        self.times = slot_times(NOW)
        self.mirror = self.root/"mirror"
        self.store = pub.Publication(self.root/"db",lambda:self.now,self.mirror)
        env = patch.dict(os.environ,FORECASTEDGE_PREPARE="1",FORECASTEDGE_PUBLICATION_TOKEN="simulation")
        env.start()
        self.addCleanup(env.stop)

    def server(self, handler):
        server = ThreadingHTTPServer(("127.0.0.1",0),handler)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}"

    def test_week15_primary_download_and_restart(self):
        blob = rehearsal(self.root)
        os.environ["FORECASTEDGE_PUBLICATION_URL"] = self.server(pub.handler(self.store,"simulation"))
        self.assertEqual(pub.request("/seal",blob)["status"],"SEALED")
        self.now = self.times[0]
        self.assertEqual(pub.request("/primary",b"")["status"],"PUBLISHED")
        watch.watch(self.now,self.out)
        self.assertEqual(pub.request("/archive/"+DAY),blob)
        from urllib.request import Request, urlopen
        url = os.environ["FORECASTEDGE_PUBLICATION_URL"] + "/report/" + DAY
        with urlopen(Request(url, headers={"Authorization":"Bearer simulation"})) as response:
            self.assertIn(b"NO BET",response.read())
        rows = [m for g in unpack(blob)["report.json"]["games"] for m in g["models"].values()]
        self.assertEqual(len(rows),64)
        self.assertTrue(all(m["wagerStatus"]=="NO BET" for m in rows))
        restored = pub.Publication(self.root/"blank",lambda:self.times[7],self.mirror)
        self.assertEqual(restored.publish("backup")["status"],"ALREADY_PUBLISHED")
        self.assertEqual(restored.read(DAY,True),blob)
        grades.run(dict(games=[]),self.root/"grade",self.root/"none",restored)
        self.assertEqual(len(list((self.root/"grade/sealed-review").glob("*.json"))),1)

    def test_history_refresh_adds_only_verified_finals(self):
        def fetch(year, week):
            teams = [dict(team=dict(displayName=side), homeAway=side,score=score)
                     for side,score in [("home","21"),("away","10")]]
            event = dict(id=str(week),date=NOW.isoformat(),status=dict(type=dict(completed=week==1)),
                         competitions=[dict(competitors=teams)])
            return dict(season=dict(year=year,type=2),week=dict(number=week,teamsOnBye=list(range(30))),
                        events=[event])
        history = dict(season=2026,games=[])
        result = grades.refresh(history,fetch)
        self.assertEqual(len(result["games"]),1)
        self.assertEqual(history["games"],[])
        self.assertEqual(grades.refresh(result,fetch),result)
        result["games"][0]["homeScore"]=0
        with self.assertRaises(ValueError):
            grades.refresh(result,fetch)

    def test_ineligible_late_review_never_seals(self):
        blob = rehearsal(self.root)
        self.now = self.times[0]
        with self.assertRaises(ValueError):
            self.store.seal(blob)
        self.assertEqual(self.store.publish("primary")["status"],"NO_ARCHIVE")

    def test_database_loss_before_backup(self):
        blob = rehearsal(self.root)
        self.store.seal(blob)
        restored = pub.Publication(self.root/"blank",lambda:self.times[7],self.mirror)
        self.assertEqual(restored.publish("backup")["status"],"PUBLISHED")
        self.assertEqual(restored.read(DAY,True),blob)

    def test_mirror_corruption_blocks_publish(self):
        self.store.seal(rehearsal(self.root))
        path = self.mirror/(DAY+".seal.json")
        path.chmod(0o600)
        path.write_text("{}")
        self.now = self.times[7]
        with self.assertRaises((KeyError,ValueError)):
            self.store.publish("backup")

    def test_retry_and_deduplicate_webhook(self):
        calls = []
        class Receiver(BaseHTTPRequestHandler):
            def do_POST(self):
                calls.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(503 if len(calls)==1 else 204)
                self.end_headers()
        os.environ["FORECASTEDGE_ALERT_URL"] = self.server(Receiver)
        with patch.object(watch,"request",return_value=dict(day=DAY,status="SEALED",kickoff="2026-12-18T01:15Z")):
            watch.watch(self.times[15],self.out)
            with self.assertRaises(RuntimeError):
                watch.flush(self.out)
            watch.flush(self.out)
            watch.watch(self.times[15],self.out)
            watch.flush(self.out)
            self.assertEqual(len(calls),2)
            self.assertEqual(calls[0],calls[1])
            self.assertEqual(calls[0]["status"],"RECEIPT_MISSING")
            with self.assertRaises(RuntimeError):
                watch.watch(self.times[30],self.out)
            self.assertTrue((self.out/f"nfl-{DAY}-DEADLINE_MISSED.json").exists())

    def test_no_slate_and_missing_preparation(self):
        with patch.object(watch,"request",return_value=dict(day=DAY,status="NO_ARCHIVE")),patch.object(
                watch,"upcoming_schedule",side_effect=[{"weeks":[{"games":[{"date":"2026-12-18T01:15Z"}]}]},None]):
            watch.watch(self.times[0],self.out)
            self.assertTrue((self.out/f"nfl-{DAY}-PREPARATION_MISSING.json").exists())
            watch.watch(self.times[30],self.root/"empty")
            self.assertFalse(list((self.root/"empty").glob("*.json")))

    def test_grading_never_changes_source_or_uses_live_scores(self):
        card = json.loads((ROOT/"data/four-model-head-to-head/2026-week-8.json").read_text())
        before = grades.fingerprint(card)
        row = card["games"][0]
        game = dict(id=row["id"],season=2026,week=8,home=row["home"],away=row["away"],
                    homeScore=10,awayScore=7,winner=row["home"],status="LIVE")
        hist = dict(games=[game])
        self.assertEqual(grades.checked(card,hist)["games"],[])
        game["status"]="FINAL"
        grades.snapshot(card,hist,self.root)
        grades.snapshot(card,hist,self.root)
        self.assertEqual(len(list(self.root.glob("*.json"))),1)
        self.assertEqual(grades.fingerprint(card),before)
        with self.assertRaises(ValueError):
            grades.checked(card,dict(games=[game,game]))
        game["winner"]=row["away"]
        with self.assertRaises(ValueError):
            grades.checked(card,hist)


if __name__ == "__main__":
    unittest.main(verbosity=2)
