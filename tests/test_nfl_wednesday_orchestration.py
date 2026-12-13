import copy
import pathlib
import sys
import unittest
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "research"))
from nfl_wednesday_orchestration import orchestrate

def fixture():
    game = {"id":"123","home":"HOME","away":"AWAY","date":"2026-11-06T01:15:00Z"}
    src = {"season":2026,"week":9,"source":"espn","sha256":"a"*64,
           "capturedAt":"2026-11-04T15:45:00Z","games":[game]}
    other = copy.deepcopy(src)
    other.update(source="nfl-official", sha256="b"*64)
    c = {"season":2026,"week":9,"sourceVerified":True,"generatedAt":"2026-11-04T15:54:00Z","games":[game]}
    cq = dict(c,generatedAt="2026-11-04T15:56:00Z")
    ab = dict(c,generatedAt="2026-11-04T15:58:00Z")
    card = {"season":2026,"week":9,"frozenAt":"2026-11-04T16:00:00Z",
            "immutableEvidenceVerified":True,"noBetPreserved":True,
            "games":[dict(game,picks={m:"HOME" for m in ("A","B","C","C-QB")})]}
    qb = [{"gameId":"123","side":side,"capturedAt":"2026-11-04T15:40:00Z",
           "source":"test-fixture","verification":"OFFICIAL_GAME_SPECIFIC"} for side in ("home","away")]
    market = {"season":2026,"week":9,"games":[{"id":"123","provider":"fixture",
              "total":44.5,"capturedAt":"2026-11-04T15:41:00Z"}]}
    finals = {"season":2026,"week":9,"games":[]}
    return dict(schedule=src,independent=other,c=c,cq=cq,ab=ab,card=card,qb=qb,
                market=market,finals=finals,cutoff="2026-11-04T16:00:00Z",
                graded_at="2026-11-05T16:00:00Z")

class OrchestrationContract(unittest.TestCase):
    def test_positive_synthetic_only(self):
        a=fixture(); before=copy.deepcopy(a); result=orchestrate(**a)
        self.assertEqual(result["modelRows"],4)
        self.assertFalse(result["productionReady"])
        self.assertEqual(result["pendingGames"],1)
        self.assertEqual(a,before)
    def test_stale_week(self):
        a=fixture();a["c"]["week"]=8
        with self.assertRaisesRegex(ValueError,"STALE_WEEK_C"):orchestrate(**a)
    def test_stale_input(self):
        a=fixture();a["cq"]["generatedAt"]="2026-11-03T18:00:00Z"
        with self.assertRaisesRegex(ValueError,"STALE_OR_LATE_C_QB"):orchestrate(**a)
    def test_wednesday_cutoff(self):
        a=fixture();a["cutoff"]="2026-11-04T16:01:00Z"
        with self.assertRaisesRegex(ValueError,"INVALID_WEDNESDAY"):orchestrate(**a)
    def test_missing_fourth_model(self):
        a=fixture();del a["card"]["games"][0]["picks"]["C-QB"]
        with self.assertRaisesRegex(ValueError,"INCOMPLETE_FOUR_MODEL"):orchestrate(**a)
    def test_missing_immutable_evidence(self):
        a=fixture();a["card"]["immutableEvidenceVerified"]=False
        with self.assertRaisesRegex(ValueError,"IMMUTABLE_EVIDENCE"):orchestrate(**a)
    def test_market_week_mismatch(self):
        a=fixture();a["market"]["week"]=8
        with self.assertRaisesRegex(ValueError,"MARKET_WEEK"):orchestrate(**a)
    def test_market_stale(self):
        a=fixture();a["market"]["games"][0]["capturedAt"]="2026-11-01T15:00:00Z"
        with self.assertRaisesRegex(ValueError,"STALE_OR_LATE_MARKET"):orchestrate(**a)
    def test_qb_unverified_is_flagged_not_invented(self):
        a=fixture();a["qb"][0]["verification"]="UNCONFIRMED"
        r=orchestrate(**a)
        self.assertEqual(r["verifiedQbSides"],1)
        self.assertFalse(r["qbFlags"][0]["verified"])
    def test_qb_missing_side(self):
        a=fixture();a["qb"].pop()
        with self.assertRaisesRegex(ValueError,"QB_EVIDENCE_COVERAGE"):orchestrate(**a)
    def test_grade_only_final(self):
        a=fixture();a["finals"]["games"]=[{"id":"123","status":"IN_PROGRESS","scoreHome":14,"scoreAway":7}]
        with self.assertRaisesRegex(ValueError,"GRADING_NONFINAL"):orchestrate(**a)
    def test_next_day(self):
        a=fixture();a["graded_at"]="2026-11-04T23:00:00Z"
        with self.assertRaisesRegex(ValueError,"GRADING_NOT_NEXT_DAY"):orchestrate(**a)
    def test_schedule_mismatch(self):
        a=fixture();a["independent"]["games"][0]["home"]="OTHER"
        with self.assertRaisesRegex(ValueError,"SCHEDULE_DISAGREEMENT"):orchestrate(**a)
    def test_no_bet_preserved(self):
        a=fixture();a["card"]["noBetPreserved"]=False
        with self.assertRaisesRegex(ValueError,"NO_BET"):orchestrate(**a)

if __name__=="__main__":unittest.main()
