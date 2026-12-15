"""Build a portable private staging tool from the checked-out source. No data or credentials."""
from pathlib import Path
import zipfile
root=Path(__file__).resolve().parents[2]
files=['ops/nfl40/week15.py','ops/nfl40/sheets40.py','ops/nfl34/weekly.py','ops/nfl34/archive_mirror.py']
files+=['scripts/'+s+'.py' for s in ('model_c_engine','model_c_qb_shadow','nfl_four_model_head_to_head',
        'nfl_four_model_review_report','nfl_four_model_totals_research','nfl_review_current_schedule',
        'nfl_model_evidence','nfl_feed_transport')]
with zipfile.ZipFile('NFL40-Worker.zip','w') as z:
    for f in files:
        z.writestr(zipfile.ZipInfo(Path(f).name),(root/f).read_bytes())
    z.writestr(zipfile.ZipInfo('__main__.py'),'from week15 import main\nmain()\n')
