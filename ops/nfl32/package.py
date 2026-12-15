from pathlib import Path
import zipfile,sys,hashlib
root=Path(__file__).resolve().parents[2]
with zipfile.ZipFile(sys.argv[2],'x',compression=zipfile.ZIP_DEFLATED) as z:
    z.write(Path(__file__).with_name('worker.py'),'__main__.py')
    z.write(sys.argv[1],'history13.json')
    for name in 'model_c_engine model_c_qb_shadow nfl_four_model_head_to_head nfl_model_evidence nfl_four_model_review_report nfl_four_model_totals_research'.split():
        z.write(root/'scripts'/(name+'.py'),name+'.py')
print(hashlib.sha256(Path(sys.argv[2]).read_bytes()).hexdigest())
