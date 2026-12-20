"""Research-only mandatory timestamp gate; original reviewer remains required."""
from pathlib import Path
from datetime import datetime, timezone
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'pareto31'), str(ROOT/'pareto3'/'readiness')]
import timestamp_custody as tc
import pilot_procedure as pilot
import first_lock

RESERVATIONS = ROOT.parent / '.pareto32-reservations'

def lock(directory, repo, commit, collector, reviewer, model_b, model_b_commit, *, week=16):
    directory = Path(directory)
    # Reserve the week before any prediction lock is written; failures consume the attempt.
    import hashlib
    attempt = hashlib.sha256((str(directory.resolve()) + ':' + commit).encode()).hexdigest()
    first_lock.reserve(RESERVATIONS, week, attempt)
    result = pilot.lock_pilot(directory, Path(repo), commit, collector, reviewer, week)
    handoff = tc.load_json_unique(directory/'handoff.json', 'handoff')
    binding = tc.make_binding(handoff, lock_path=directory/f'pilot-{week}.json', model_b_path=Path(model_b), model_b_commit=model_b_commit, rehearsal=False)
    tc.write_once(directory/'binding.json', tc.binding_bytes(binding))
    first_lock.reserve_binding(RESERVATIONS, week, attempt, tc.sha256_file(directory/'binding.json'))
    return result


def verify(directory, repo, commit, model_b, receipts, reviewer_repo, reviewer_commit, reviewer_path, reviewer, *, week=16):
    directory = Path(directory)
    import hashlib
    attempt = hashlib.sha256((str(directory.resolve()) + ':' + commit).encode()).hexdigest()
    first_lock.require_binding(RESERVATIONS, week, attempt, tc.sha256_file(directory/'binding.json'))
    now = datetime.now(timezone.utc)
    if (directory/'missing-week.json').exists():
        raise ValueError('missing week cannot be certified')
    lock, handoff, _ = pilot.verify_local_bundle(directory, week, commit, now, Path(repo))
    if len({r['authority'] for r in receipts}) < 2 or any(not r.get('request') for r in receipts):
        raise ValueError('two distinct authorities and original requests required')
    stamp = tc.verify_timestamp_bundle(directory/'binding.json', rfc3161=receipts,
        require_rfc3161=2, allow_rehearsal=False, handoff=handoff,
        lock_path=directory/f'pilot-{week}.json', model_b_path=Path(model_b),
        manifest_path=directory/'source_snapshot_manifest.csv', snapshot_dir=directory/'source_snapshots')
    if stamp.get('status') != 'TIMESTAMP_CUSTODY_VERIFIED':
        raise ValueError('timestamp verification failed')
    review = pilot.verify_receipt_pilot(directory, Path(repo), week, commit,
        reviewer_repo, reviewer_commit, reviewer_path, reviewer, now=now)
    return {'status':'INTEGRATED_VERIFIED', 'timestamp':stamp, 'review':review}


def grade(directory, repo, commit, model_b, receipts, reviewer_repo, reviewer_commit, reviewer_path, reviewer, finals, *, week=16):
    verify(directory, repo, commit, model_b, receipts, reviewer_repo, reviewer_commit, reviewer_path, reviewer, week=week)
    return pilot._legacy_grade_pilot(Path(directory), Path(finals), Path(repo), week, commit,
        reviewer_repo, reviewer_commit, reviewer_path, reviewer)
