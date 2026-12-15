import concurrent.futures
import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest
from ops.nfl40 import week15 as w


class PrivateWeek15(unittest.TestCase):
    def setUp(self):
        self.card=dict(week=15,season=2026,finals=208,status='stage',sourceStatus='STAGING_ONLY',
                       sourceFrozenAt=None,wagerPolicy='NO_BET_NO_CALIBRATED_EDGE',qualifiedWagers=[],
                       generated='2026-12-16T15:45:00Z',games=[])
        for key,(away,home) in w.TEAMS.items():
            self.card['games'].append(dict(id=key,away=away,home=home,date='2026-12-18T01:15Z',
                models={k:dict(projectedAway=10,projectedHome=12,winner=home,wagerStatus='NO BET') for k in w.MODELS}))

    def check(self,mode='stage'):
        raw=json.dumps(self.card).encode()
        return w.validate(raw,w.sha(raw),mode)

    def test_valid(self):
        self.assertEqual(len(self.check()['games']),16)
        w.window(self.card,w.OPEN)
        w.window(self.card,w.OPEN+dt.timedelta(minutes=29,seconds=59))

    def test_deadline(self):
        for delta in (-1,1800):
            self.assertRaises(ValueError,w.window,self.card,w.OPEN+dt.timedelta(seconds=delta))

    def test_kickoff(self):
        self.card['games'][0]['date']='2026-12-16T16:02Z'
        self.assertRaises(ValueError,w.window,self.card,w.OPEN+dt.timedelta(minutes=2))

    def test_preview_is_never_a_stage_card(self):
        self.card.update(generated='2026-12-15T15:00:00Z',status='preview')
        self.check('preview')
        self.assertRaises(ValueError,self.check)

    def test_late_generation(self):
        self.card['generated']=w.OPEN.isoformat()
        self.assertRaises(ValueError,self.check)

    def test_wrong_fixture(self):
        self.card['games'][1]['home']='Wrong team'
        self.assertRaises(ValueError,self.check)

    def test_missing_model(self):
        del self.card['games'][1]['models']['C-QB']
        self.assertRaises(ValueError,self.check)

    def test_no_bet(self):
        self.card['games'][0]['models']['B']['wagerStatus']='BET'
        self.assertRaises(ValueError,self.check)

    def test_invalid_projection(self):
        for score in (10,9,float('nan')):
            self.card['games'][0]['models']['A']['projectedHome']=score
            self.assertRaises(ValueError,self.check)

    def test_tampered(self):
        self.assertRaises(ValueError,w.validate,b'{}','0'*64,'stage')

    def test_competing_copies(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'card'
            with concurrent.futures.ThreadPoolExecutor(6) as ex:
                list(ex.map(lambda _:w.write_once(p,b'first'),range(20)))
            self.assertRaises(ValueError,w.write_once,p,b'second')
            self.assertEqual(p.read_bytes(),b'first')
