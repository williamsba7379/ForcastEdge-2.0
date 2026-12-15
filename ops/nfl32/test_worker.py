import copy,json,sys,datetime as dt,subprocess
from pathlib import Path
pyz=Path(sys.argv[1]).resolve()
board=json.loads(Path(sys.argv[2]).read_text())
def test(name,edit,ok=False,preview=True):
    data=copy.deepcopy(board)
    edit(data)
    r=subprocess.run([sys.executable,'-I',str(pyz)]+(['--preview'] if preview else []),input=json.dumps(data),text=True,capture_output=True)
    assert (r.returncode==0)==ok,(name,r.stderr)
    if ok:
        c=json.loads(r.stdout)
        assert len(c['games'])==16 and not c['qualifiedWagers'] and c['sourceFrozenAt'] is None
        assert all(set(g['models'])=={'A','B','C','C-QB'} and all(m['wagerStatus']=='NO BET' for m in g['models'].values()) for g in c['games'])
    print('PASS',name)
test('64 rows',lambda d:None,True)
test('missing',lambda d:d['games'].pop())
test('duplicate',lambda d:d['games'].append(d['games'][-1]))
test('stale',lambda d:d.update(observed='2026-01-01T00:00Z'))
test('started',lambda d:d['games'][-1].update(state='in'))
test('future',lambda d:d.update(observed='2027-01-01T00:00Z'))
test('refuse non-Wednesday or pending',lambda d:None,preview=False)
