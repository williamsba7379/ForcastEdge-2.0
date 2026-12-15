import os,sys,tempfile,datetime as dt,unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import nfl_delivery_watch as watch
import nfl_emergency_delivery as emergency

class DeliveryChecks(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.day='2026-12-16'
        env=patch.dict(os.environ,dict(FORECASTEDGE_ALERT_URL='https://dummy.invalid',
            FORECASTEDGE_PUBLICATION_URL='https://dummy.invalid',FORECASTEDGE_PUBLICATION_TOKEN='fixture',
            FORECASTEDGE_STATE_DIR=folder.name,FORECASTEDGE_EMERGENCY_AUTO='1'),clear=True)
        env.start()
        self.addCleanup(env.stop)
        watch.event(self.root,self.day,'VERIFIED',kind='normal',deliveryLinks={'reportUrl':'dummy?sig=test'})

    def test_pending_claims_are_not_sent(self):
        for state in ['IN_PROGRESS','OUTCOME_UNKNOWN',None]:
            with patch.object(watch,'_channel_claim',side_effect=None if state else ConnectionError,
                              return_value={'status':state}),patch.object(watch,'send') as send:
                with self.assertRaises(RuntimeError):
                    watch.flush(self.root)
                send.assert_not_called()
                self.assertFalse(list(self.root.glob('*.sent')))

    def test_sign_only_in_transit(self):
        with patch.object(watch,'_channel_claim',return_value={'status':'CLAIMED'}),patch.object(watch,'_channel_finish'),patch.object(watch,'send') as send:
            watch.flush(self.root)
            watch.flush(self.root)
            self.assertEqual(send.call_count,1)
            self.assertIn('sig=',send.call_args.args[1]['deliveryLinks']['reportUrl'])
            self.assertFalse(any('sig=' in p.read_text() for p in self.root.iterdir()))

    def test_outage_cannot_regenerate(self):
        runner=Mock()
        with patch.object(emergency,'_http_get',side_effect=ConnectionError), self.assertRaises(emergency.EmergencyError):
            emergency.auto_deliver(self.day,now=dt.datetime.fromisoformat(self.day+'T16:12:00+00:00'),runner=runner)
        runner.assert_not_called()
