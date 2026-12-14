"""Local-only Week 15 rehearsal using systemd calendar expansion and simulated time."""
import os, sys, datetime as dt, subprocess, tempfile, threading, json
from unittest.mock import patch
from pathlib import Path
root = Path(__file__).resolve().parents[2]
os.chdir(root)
sys.path.insert(0, str(root/"tests"))
from test_nfl_recovery_3 import rehearsal, NOW, DAY, pub, watch, stamp
def timer(name,base):
    calendar=next(l.split("=",1)[1] for l in Path('ops/nfl-backup/forecastedge-nfl-'+name+'.timer').read_text().splitlines() if l.startswith('OnCalendar='))
    o=subprocess.check_output(['systemd-analyze','calendar',calendar,'--base-time='+base],text=True,env=dict(os.environ,TZ='UTC',LC_ALL='C'))
    return dt.datetime.strptime(o.split('Next elapse: ')[1].splitlines()[0],'%a %Y-%m-%d %H:%M:%S UTC').replace(tzinfo=dt.timezone.utc)
with tempfile.TemporaryDirectory() as tmp:
    folder=Path(tmp)
    os.environ.update(FORECASTEDGE_PREPARE='1',FORECASTEDGE_PUBLICATION_TOKEN='simulation')
    blob=rehearsal(folder)
    for scenario in ['primary','missed primary','missed deadline']:
        print('Scenario',scenario,flush=True)
        now=NOW
        store=pub.Publication(folder/scenario,lambda:now,folder/('mirror-'+scenario))
        with pub.ThreadingHTTPServer(('127.0.0.1',0),pub.handler(store,'simulation')) as server:
            os.environ['FORECASTEDGE_PUBLICATION_URL']=f'http://127.0.0.1:{server.server_port}'
            threading.Thread(target=server.serve_forever,daemon=True).start()
            def command(arg):
                with patch.object(pub,'utcnow',lambda:now),patch.object(sys,'argv',['service',arg]):
                    pub.main()
            assert pub.request('/seal',blob)['status']=='SEALED'
            if scenario=='primary':
                now=timer('primary','2026-12-16 15:59:59 UTC')
                command('primary')
            if scenario!='missed deadline':
                now=timer('backup','2026-12-16 16:06:59 UTC')
                command('tick')
                command('verify')
                assert store.read(DAY)['source']==('primary' if scenario=='primary' else 'backup')
                assert store.read(DAY,True)==blob
            else:
                now=timer('verify','2026-12-16 16:29:59 UTC')
                command('tick')
                try: command('verify')
                except SystemExit as e: assert e.code==1;print('Expected negative verifier exit 1')
                else: raise AssertionError('false verification')
                assert store.read(DAY)['status']=='SEALED'
            server.shutdown()
            print('PASS',scenario)
