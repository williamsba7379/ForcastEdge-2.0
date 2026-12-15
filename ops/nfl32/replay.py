"""Offline clock test only. Synthetic pending score never enters staging."""
import datetime as dt
import sys, json, zipfile
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import worker
with zipfile.ZipFile(sys.argv[1]) as z:
    base=z.read('history13.json')
data=json.loads(Path(sys.argv[2]).read_text())
class Clock(dt.datetime):
    @classmethod
    def now(cls,tz=None):
        return cls(2026,12,16,15,35,tzinfo=dt.timezone.utc).astimezone(tz)
data['observed']='2026-12-16T15:30:00Z'
with patch.object(dt,'datetime',Clock):
    for x in data['games']:
        if x['week']==14 and not x['final']:
            try:worker.generate(data,base)
            except ValueError as e:assert str(e)=='pending finals'
            else:raise AssertionError('accepted pending')
            print('PASS pending blocked')
            x.update(final=True,state='post')
            x['teams']['home'][1]='20'
            x['teams']['away'][1]='17'
    c=worker.generate(data,base)
    assert c['status']=='STAGING_ONLY' and c['finals']==208 and len(c['games'])==16
    print('PASS synthetic Wednesday 208 finals / 64 rows')
    Path(sys.argv[3]).write_text(json.dumps(c))
