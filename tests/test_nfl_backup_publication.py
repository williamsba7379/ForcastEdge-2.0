"""Synthetic isolated acceptance tests. No live source, predictions or delivery."""
import base64
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import hashlib
import hmac
import io
import json
from pathlib import Path
import sqlite3
import tarfile
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import nfl_backup_publication as pub
from nfl_backup_integrity import Authorities, canonical, digest, slate_rows, history_rows
from nfl_wednesday_delivery import MODELS, slot_times, stamp

KEYS=(b"s"*32,b"f"*32,b"r"*32)
DAY="2026-12-30"
RECIPIENT="synthetic-test-recipient"
ROUTE="synthetic-exclusive-route"


def envelope(key,claims):
    return {"claims":claims,"mac":hmac.new(key,canonical(claims),hashlib.sha256).hexdigest()}


class AuthenticatedBackup(unittest.TestCase):
    def setUp(self):
        self.times=slot_times(stamp("2026-12-30T16:00:00Z"))
        self.now=self.times[0]-dt.timedelta(minutes=1)
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.db=Path(tmp.name)/"v2.sqlite3"
        self.auth=Authorities(*KEYS,RECIPIENT,ROUTE)
        self.store=pub.Publication(self.db,self.auth,lambda:self.now)
        self.games=[{"id":str(1000+i),"date":"2027-01-01T01:15:00Z",
                     "home":f"T{2*i}","away":f"T{2*i+1}"} for i in range(16)]
        self.history={"games":[{"season":2026,"week":i//15+1,"id":str(1+i),
                    "home":f"T{2*(i%15)}","away":f"T{2*(i%15)+1}","homeScore":20,"awayScore":10}
                    for i in range(240)]}

    def models(self,g,key="winner"):
        return {m:{key:g["home"],"wagerStatus":"NO BET"} for m in sorted(MODELS)}

    def archive(self, games=None, history=None, omit=None, bad_pick=False, wager="NO BET",
                evaluated=None, extra=False):
        gs=self.games if games is None else games
        h=self.history if history is None else history
        sched={"season":2026,"weeks":[{"week":17,"games":gs}],
               "completedScores":{g["id"]:{"home":g["homeScore"],"away":g["awayScore"]} for g in h["games"]}}
        pro={"season":2026,"week":17,"sourceComparisonFrozenAt":"2026-12-30T15:45:00Z",
             "generatedAt":"2026-12-30T15:46:00Z","games":[]}
        rep={"season":2026,"week":17,"games":[]}
        for g in gs:
            models=self.models(g,"winnerPick"); models.pop(omit,None)
            pro["games"].append({**g,"models":models})
            report=self.models(g)
            for row in report.values(): row["wagerStatus"]=wager
            rep["games"].append({**g,"models":report})
        if bad_pick: rep["games"][0]["models"]["B"]["winner"]=gs[0]["away"]
        files={"inputs/schedule.json":sched,"inputs/projections.json":pro,"inputs/draft.json":{},
               "inputs/shadow.json":{},"inputs/history.json":h,"report.json":rep,
               "report.html":"<html>SYNTHETIC ONLY</html>"}
        blobs={n:(v.encode() if isinstance(v,str) else canonical(v)) for n,v in files.items()}
        blobs["manifest.json"]=canonical({"evaluatedAt":(evaluated or self.now).isoformat(),
          "preparationStartedAt":"2026-12-30T15:37:00Z","members":{n:{"bytes":len(v),"sha256":digest(v)} for n,v in blobs.items()}})
        if extra: blobs["unmanifested.txt"]=b"extra"
        with io.BytesIO() as out:
            with tarfile.open(fileobj=out,mode="w:gz") as t:
                for n,v in blobs.items():
                    info=tarfile.TarInfo(n);info.size=len(v);t.addfile(info,io.BytesIO(v))
            return out.getvalue()

    def prepared(self, blob, **changes):
        return envelope(KEYS[0],{"version":1,"kind":"PREPARED_SOURCES","day":DAY,
            "source_ref":"synthetic-independent-sources","issued_at":self.now.isoformat(),
            "archive_sha256":digest(blob),"season":2026,"week":17,
            "slate":slate_rows(self.games),"completed":history_rows(self.history,2026,17),**changes})

    def seal(self,blob=None):
        blob=self.archive() if blob is None else blob
        self.assertEqual(self.store.seal(blob,self.prepared(blob))["status"],"SEALED")
        return blob

    def freeze(self,blob, card_changes=None, proof_changes=None):
        c={"status":"OFFICIAL_FROZEN","bet":"NO BET","season":2026,"week":17,
           "frozenAt":self.times[0].isoformat(),"games":[{**g,"models":self.models(g)} for g in self.games]}
        if card_changes: c.update(card_changes)
        raw=canonical(c)
        claims={"version":1,"kind":"OFFICIAL_FREEZE","day":DAY,"source_ref":"synthetic-official-source",
                "issued_at":self.now.isoformat(),"frozen_at":self.times[0].isoformat(),
                "season":2026,"week":17,"archive_sha256":digest(blob),"card_sha256":digest(raw),
                "exclusive_shared_route":True,"publication_route":ROUTE,"recipient":RECIPIENT,
                "card_b64":base64.b64encode(raw).decode()}
        if proof_changes: claims.update(proof_changes)
        return envelope(KEYS[1],claims),raw

    def authorize(self,blob):
        self.now=self.times[0]
        proof,raw=self.freeze(blob)
        self.assertEqual(self.store.authorize_freeze(proof)["status"],"AUTHORIZED")
        return raw

    def delivery(self,blob,raw,source="backup",**changes):
        return envelope(KEYS[2],{"version":1,"kind":"RECIPIENT_DELIVERY","day":DAY,
                "source_ref":"synthetic-recipient-proof","recipient":RECIPIENT,"publication_route":ROUTE,"status":"DELIVERED",
                "receipt_id":"synthetic-ack-1","archive_sha256":digest(blob),"card_sha256":digest(raw),
                "source":source,"delivered_at":self.now.isoformat(),"issued_at":self.now.isoformat(),**changes})

    def publish_backup(self):
        blob=self.seal(); raw=self.authorize(blob);self.now=self.times[7]
        self.assertEqual(self.store.publish("backup")["status"],"PUBLISHED")
        return blob,raw

    def test_01_no_authority_no_seal(self):
        with self.assertRaisesRegex(ValueError,"proof envelope"):
            self.store.seal(self.archive())
        with self.assertRaisesRegex(ValueError,"distinct"):
            Authorities(KEYS[0],KEYS[0],KEYS[2],RECIPIENT,ROUTE)

    def test_02_15_game_self_consistent_archive_denied(self):
        blob=self.archive(games=self.games[:-1])
        with self.assertRaisesRegex(ValueError,"slate mismatch"):
            self.store.seal(blob,self.prepared(blob))
        with self.assertRaisesRegex(ValueError,"16 games"):
            self.store.seal(blob,self.prepared(blob,slate=slate_rows(self.games[:-1])))

    def test_03_empty_and_239_game_history_denied(self):
        for h in ({"games":[]},{"games":self.history["games"][:-1]}):
            blob=self.archive(history=h)
            with self.assertRaises(ValueError):
                self.store.seal(blob,self.prepared(blob))
        h={"games":self.history["games"][:-1]}; blob=self.archive(history=h)
        with self.assertRaisesRegex(ValueError,"240 finals"):
            self.store.seal(blob,self.prepared(blob,completed=history_rows(h,2026,17)))

    def test_04_altered_history_duplicate_and_future_denied(self):
        import copy
        h=copy.deepcopy(self.history);h["games"][-1]["homeScore"]=99
        blob=self.archive(history=h)
        with self.assertRaisesRegex(ValueError,"history mismatch"):
            self.store.seal(blob,self.prepared(blob))
        for extra in ({**self.history["games"][-1]},{**self.history["games"][-1],"id":"7000","season":2027}):
            blob=self.archive(history={"games":self.history["games"]+[extra]})
            with self.assertRaises(ValueError):
                self.store.seal(blob,self.prepared(blob))

    def test_05_missing_model_mismatch_no_bet_and_extra_member_rejected(self):
        for args in ({"omit":"C-QB"},{"bad_pick":True},{"wager":"BET"},{"extra":True}):
            b=self.archive(**args)
            with self.assertRaises(ValueError):
                self.store.seal(b,self.prepared(b))

    def test_06_bogus_signature_wrong_day_future_proof(self):
        blob=self.archive()
        for p in (envelope(KEYS[1],self.prepared(blob)["claims"]),
                  self.prepared(blob,day="2026-12-23"),
                  self.prepared(blob,issued_at=self.times[0].isoformat()),
                  self.prepared(blob,archive_sha256="0"*64)):
            with self.assertRaises(ValueError):
                self.store.seal(blob,p)

    def test_07_immutable_seal_and_late_seal(self):
        blob=self.seal()
        self.assertEqual(self.store.seal(blob,self.prepared(blob))["status"],"ALREADY_SEALED")
        # Same semantically equivalent archive with a different tar gzip timestamp/body.
        self.now-=dt.timedelta(seconds=1); replacement=self.archive()
        self.now+=dt.timedelta(seconds=1)
        with self.assertRaisesRegex(ValueError,"conflicting"):
            self.store.seal(replacement,self.prepared(replacement))
        self.now=self.times[0]
        with self.assertRaisesRegex(ValueError,"pre-freeze"):
            self.store.seal(blob,self.prepared(blob))

    def test_08_both_actions_missed_backup_waits_for_official_proof(self):
        blob=self.seal();self.now=self.times[7]
        self.assertEqual(self.store.publish("backup")["status"],"OFFICIAL_FREEZE_UNVERIFIED")
        proof,raw=self.freeze(blob)
        self.store.authorize_freeze(proof)
        restarted=pub.Publication(self.db,self.auth,lambda:self.now)
        self.assertEqual(restarted.publish("backup")["status"],"PUBLISHED")
        self.assertEqual(restarted.read(DAY,"frozen-card"),raw)
        self.assertEqual(restarted.read(DAY,"archive"),blob)

    def test_09_official_freeze_pre_cutoff_review_only_and_wrong_scope(self):
        blob=self.seal(); proof,_=self.freeze(blob)
        with self.assertRaisesRegex(ValueError,"official proof time"):
            self.store.authorize_freeze(proof)
        self.now=self.times[0]
        for p in (self.freeze(blob,card_changes={"status":"REVIEW_ONLY_UNPUBLISHED"})[0],
                  self.freeze(blob,proof_changes={"archive_sha256":"0"*64})[0],
                  self.freeze(blob,proof_changes={"frozen_at":"2026-12-30T15:59:00Z"})[0],
                  self.freeze(blob,proof_changes={"card_sha256":"0"*64})[0]):
            with self.assertRaises(ValueError):
                self.store.authorize_freeze(p)

    def test_24_no_certified_shared_route_no_publication(self):
        blob=self.seal();self.now=self.times[0]
        for changes in ({"exclusive_shared_route":False},{"publication_route":"alternate"},{"recipient":"other"}):
            with self.assertRaisesRegex(ValueError,"shared exclusive"):
                self.store.authorize_freeze(self.freeze(blob,proof_changes=changes)[0])
        self.now=self.times[7]
        self.assertEqual(self.store.publish("backup")["status"],"OFFICIAL_FREEZE_UNVERIFIED")

    def test_10_official_model_b_pick_difference_denied(self):
        blob=self.seal();self.now=self.times[0]
        gs=[{**g,"models":self.models(g)} for g in self.games];gs[0]["models"]["B"]["winner"]=gs[0]["away"]
        p,_=self.freeze(blob,card_changes={"games":gs})
        with self.assertRaisesRegex(ValueError,"official frozen picks differ"):
            self.store.authorize_freeze(p)

    def test_11_duplicate_concurrent_primary_backup(self):
        blob=self.seal();self.authorize(blob);self.now=self.times[7]
        barrier=threading.Barrier(8)
        def call(source):
            s=pub.Publication(self.db,self.auth,lambda:self.now);barrier.wait(timeout=5)
            return s.publish(source)["status"]
        with ThreadPoolExecutor(max_workers=8) as exe:
            runs=list(exe.map(call,["primary","backup"]*4))
        self.assertEqual(runs.count("PUBLISHED"),1)
        self.assertEqual(runs.count("ALREADY_PUBLISHED"),7)

    def test_12_primary_receipt_suppresses_backup(self):
        blob=self.seal();raw=self.authorize(blob)
        self.assertEqual(self.store.publish("backup")["status"],"WAITING")
        self.assertEqual(self.store.publish("primary")["status"],"PUBLISHED")
        self.now=self.times[7];self.assertEqual(self.store.publish("backup")["status"],"ALREADY_PUBLISHED")
        self.assertEqual(self.store.read(DAY,"frozen-card"),raw)

    def test_13_deadline_and_earliest_kickoff(self):
        blob=self.seal();self.authorize(blob);self.now=self.times[30]
        self.assertEqual(self.store.publish("backup")["status"],"DEADLINE_MISSED")

    def test_14_early_kickoff_opens_backup_earlier(self):
        for g in self.games:g["date"]=(self.times[0]+dt.timedelta(minutes=5)).isoformat()
        blob=self.seal();self.authorize(blob)
        self.now=self.times[0]+dt.timedelta(minutes=2,seconds=29)
        self.assertEqual(self.store.publish("backup")["status"],"WAITING")
        self.now+=dt.timedelta(seconds=1)
        self.assertEqual(self.store.publish("backup")["status"],"PUBLISHED")

    def test_15_pre_freeze_kickoff_fails_closed(self):
        for g in self.games:g["date"]=(self.times[0]-dt.timedelta(seconds=15)).isoformat()
        blob=self.seal();self.assertEqual(self.store.publish("backup")["status"],"WAITING")
        self.now=self.times[0]
        with self.assertRaisesRegex(ValueError,"kickoff closed"):
            self.store.authorize_freeze(self.freeze(blob)[0])
        self.assertEqual(self.store.publish("backup")["status"],"DEADLINE_MISSED")

    def test_16_unpublished_bytes_and_recipient_ack(self):
        blob=self.seal(); self.assertEqual(self.store.read(DAY,"archive")["status"],"SEALED")
        raw=self.authorize(blob);self.assertEqual(self.store.read(DAY,"frozen-card")["status"],"SEALED")
        self.now=self.times[7];self.store.publish("backup")
        self.assertEqual(self.store.read(DAY)["status"],"ARCHIVE_VERIFIED_RECIPIENT_UNVERIFIED")
        self.now+=dt.timedelta(minutes=1);proof=self.delivery(blob,raw)
        self.assertEqual(self.store.acknowledge(proof)["status"],"DELIVERY_VERIFIED")
        self.assertEqual(self.store.acknowledge(proof)["status"],"ALREADY_ACKNOWLEDGED")
        self.assertEqual(self.store.read(DAY)["status"],"DELIVERY_VERIFIED")

    def test_17_recipient_forgery_wrong_identity_and_late_rejected(self):
        blob,raw=self.publish_backup()
        for p in (self.delivery(blob,raw,recipient="wrong"),
                  self.delivery(blob,raw,card_sha256="0"*64),
                  self.delivery(blob,raw,status="PENDING"),
                  self.delivery(blob,raw,source="primary"),
                  envelope(KEYS[0],self.delivery(blob,raw)["claims"])):
            with self.assertRaises(ValueError):self.store.acknowledge(p)
        self.now=self.times[30]
        with self.assertRaisesRegex(ValueError,"late/invalid"):
            self.store.acknowledge(self.delivery(blob,raw))

    def test_18_corrupt_archive_and_card_fail_read(self):
        blob,raw=self.publish_backup()
        with sqlite3.connect(self.db) as db:db.execute("UPDATE authenticated_slots SET card=?",(b"tampered",))
        with self.assertRaises(ValueError):self.store.read(DAY)
        with sqlite3.connect(self.db) as db:db.execute("UPDATE authenticated_slots SET card=?,archive=?",(raw,b"tampered"))
        with self.assertRaisesRegex(ValueError,"archive digest"):self.store.read(DAY)

    def test_19_legacy_database_not_adopted(self):
        path=self.db.parent/"old.db"
        with sqlite3.connect(path) as db:db.execute("CREATE TABLE archives(day TEXT)")
        with self.assertRaisesRegex(ValueError,"legacy"):
            pub.Publication(path,self.auth,lambda:self.now)

    def test_20_http_seal_freeze_publish_and_ack(self):
        server=pub.ThreadingHTTPServer(("127.0.0.1",0),pub.handler(self.store,"write","read"))
        t=threading.Thread(target=server.serve_forever);t.start()
        self.addCleanup(t.join);self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        url=f"http://127.0.0.1:{server.server_port}"
        def req(path,data=None,token="write"):
            with urlopen(Request(url+path,data=data,headers={"Authorization":"Bearer "+token}),timeout=5) as r:
                return r.read()
        blob=self.archive();payload=canonical({"archive_b64":base64.b64encode(blob).decode(),"proof":self.prepared(blob)})
        with self.assertRaises(HTTPError) as e:req("/seal",payload,token="read")
        self.assertEqual(e.exception.code,401);e.exception.close()
        with self.assertRaises(HTTPError) as e:req("/seal",blob)
        self.assertEqual(e.exception.code,422);e.exception.close()
        self.assertEqual(json.loads(req("/seal",payload))["status"],"SEALED")
        with self.assertRaises(HTTPError) as e:req("/frozen-card/"+DAY,token="read")
        self.assertEqual(e.exception.code,404);e.exception.close()
        self.now=self.times[0];proof,raw=self.freeze(blob)
        self.assertEqual(json.loads(req("/authorize-freeze",canonical(proof)))["status"],"AUTHORIZED")
        self.now=self.times[7];self.assertEqual(json.loads(req("/backup",b""))["status"],"PUBLISHED")
        self.assertEqual(req("/frozen-card/"+DAY,token="read"),raw)
        self.assertEqual(req("/archive/"+DAY,token="read"),blob)
        self.assertEqual(json.loads(req("/receipt/"+DAY,token="read"))["status"],"ARCHIVE_VERIFIED_RECIPIENT_UNVERIFIED")
        self.assertEqual(json.loads(req("/acknowledge",canonical(self.delivery(blob,raw))))["status"],"DELIVERY_VERIFIED")

    def test_21_daylight_saving(self):
        for value in ("2026-12-02T16:00:00Z","2026-09-09T15:00:00Z"):
            cutoff=stamp(value);times=slot_times(cutoff)
            self.assertEqual(times[7],cutoff+dt.timedelta(minutes=7))
            self.assertEqual(times[30],cutoff+dt.timedelta(minutes=30))
        with self.assertRaises(ValueError):slot_times(stamp("2026-09-10T15:07:00Z"))

    def test_22_missing_archive_no_publication(self):
        self.now=self.times[7];self.assertEqual(self.store.publish("backup")["status"],"NO_ARCHIVE")

    def test_23_conflicting_freeze_and_recipient_ack_rejected(self):
        blob=self.seal();self.now=self.times[0];proof,raw=self.freeze(blob);self.store.authorize_freeze(proof)
        self.assertEqual(self.store.authorize_freeze(proof)["status"],"ALREADY_AUTHORIZED")
        with self.assertRaisesRegex(ValueError,"conflicting"):
            self.store.authorize_freeze(self.freeze(blob,proof_changes={"source_ref":"other"})[0])
        self.now=self.times[7];self.store.publish("backup");ack=self.delivery(blob,raw);self.store.acknowledge(ack)
        with self.assertRaisesRegex(ValueError,"conflicting"):
            self.store.acknowledge(self.delivery(blob,raw,receipt_id="other"))


if __name__=="__main__":
    unittest.main()
