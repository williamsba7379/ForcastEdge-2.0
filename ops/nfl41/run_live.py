"""One isolated research snapshot. Writes only under a new output directory."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import sys
from feeds import collect
from compare import ROOT,ET,run,require
sys.path.insert(0,str(ROOT/'ops/nfl34'))
import weekly

def main(dest):
    os.umask(0o077)
    cutoff=dt.datetime(2026,12,16,11,tzinfo=ET)
    require(dt.datetime.now(ET)<cutoff,'research window closed')
    dest.mkdir(mode=0o700)
    snap=dest/'sources'
    inputs=weekly.collect(dt.datetime.now(dt.timezone.utc))
    require(inputs and inputs[0]['weeks'][0]['week']==15 and len(inputs[1])==208,'wrong slate')
    data=weekly.compute(*inputs,'preview')
    original=dest/'baseline.json'
    blob=json.dumps(data,sort_keys=True).encode()
    original.write_bytes(blob)
    collect(snap)
    (snap/'finals.json').write_text(json.dumps(inputs[1],sort_keys=True))
    summary=run(snap,original,hashlib.sha256(blob).hexdigest())
    require(dt.datetime.now(ET)<cutoff,'analysis crossed cutoff')
    (dest/'result.json').write_text(json.dumps(summary,indent=2))
    print('Week 15 research only. No publication, grading or pool writes.')
if __name__=='__main__':main(Path(sys.argv[1]))
