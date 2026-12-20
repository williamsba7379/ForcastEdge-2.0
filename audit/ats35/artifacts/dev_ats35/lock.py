"""ATS 3.5 Week 16 lock custody CLI (research only, NO BET).

Executable runbook steps for manifest, binding, real TSA stamping, first-lock
write, archive verification and grade verification. Never extends a deadline
or replaces an existing lock or receipt bundle.
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from ats34 import archive, evidence, grade
from ats35 import custodied_archive, tsa
from ats35.protocol import EVIDENCE_CLASSES, parse_utc, zulu


def _read_json(path):
    return json.loads(Path(path).read_text())


def cmd_binding(a):
    payload = _read_json(a.payload)
    manifest = _read_json(a.manifest)
    if payload.get("evidence_manifest_sha256") != manifest.get("manifest_sha256"):
        raise SystemExit("payload evidence manifest digest does not match manifest")
    lock_sha = tsa.sha256_bytes(archive.canonical_json_bytes(payload) + b"\n")
    binding = tsa.binding_for_lock(
        lock_sha, manifest["manifest_sha256"], int(payload["season"]),
        int(payload["week"]), payload["locked_at_utc"], payload["cutoff_utc"])
    out = dict(lock_sha256=lock_sha, binding=binding,
               binding_sha256=tsa.binding_digest(binding))
    if a.out:
        Path(a.out).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    return out


def cmd_stamp(a):
    payload = _read_json(a.payload)
    manifest = _read_json(a.manifest)
    cutoff = parse_utc(payload["cutoff_utc"])
    locked_at = parse_utc(payload["locked_at_utc"])
    now = parse_utc(a.now) if a.now else datetime.now(timezone.utc)
    if now >= cutoff:
        raise SystemExit("refusing timestamp stamping at or after lock cutoff")
    if now < locked_at:
        raise SystemExit("refusing timestamp stamping before locked_at_utc")
    if payload.get("evidence_manifest_sha256") != manifest.get("manifest_sha256"):
        raise SystemExit("payload evidence manifest digest does not match manifest")
    lock_sha = tsa.sha256_bytes(archive.canonical_json_bytes(payload) + b"\n")
    binding = tsa.binding_for_lock(
        lock_sha, manifest["manifest_sha256"], int(payload["season"]),
        int(payload["week"]), payload["locked_at_utc"], payload["cutoff_utc"])
    binding_sha = tsa.binding_digest(binding)
    anchors = tsa.load_anchors()
    receipts, failures = [], []
    for aid in anchors:
        try:
            rec = tsa.issue_receipt(
                aid, binding_sha, payload["locked_at_utc"], payload["cutoff_utc"],
                anchors, purpose="PROSPECTIVE_PREDICTION_LOCK", now_utc=zulu(now),
                timeout=a.timeout)
            receipts.append(rec)
            print("verified TSA receipt: " + aid, file=sys.stderr)
        except Exception as exc:
            failures.append(dict(authority_id=aid, error=type(exc).__name__ + ": " + str(exc)))
            print("TSA submission failed: " + aid + ": " + str(exc), file=sys.stderr)
    custody = tsa.verify_custody(
        receipts, binding_sha, payload["locked_at_utc"], payload["cutoff_utc"],
        anchors, now_utc=zulu(now), purpose="PROSPECTIVE_PREDICTION_LOCK")
    out = dict(
        version="ats35-lock-receipts-1.0", purpose="PROSPECTIVE_PREDICTION_LOCK",
        binding=binding, binding_sha256=binding_sha,
        receipts=receipts, failures=failures,
        custody=custody,
        independent_timestamp_proof=True,
        independent_human_evidence_review=False,
        human_evidence_review_status="NOT_PERFORMED",
        note=("Real RFC3161 receipts for the prospective lock binding digest. "
              "Independent timestamp proof only; not independent human evidence review."),
    )
    target = Path(a.receipts_out)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open("x", encoding="utf-8") as f:
            f.write(json.dumps(out, indent=2, sort_keys=True) + "\n")
    except FileExistsError:
        raise SystemExit("refusing to replace existing receipt file: " + str(target))
    return dict(receipts_path=str(target), receipt_count=len(receipts),
                failures=failures, custody=custody)


def cmd_manifest(a):
    manifest = evidence.build_manifest(
        a.store, a.cutoff, as_of_utc=a.as_of,
        required=a.required.split(",") if a.required else ("market",))
    evidence.validate_manifest(
        manifest, cutoff_utc=a.cutoff, lock_time_utc=a.as_of,
        required=a.required.split(",") if a.required else ("market",),
        expected_classes=EVIDENCE_CLASSES,
        require_all_available=a.require_all)
    evidence.verify_manifest_against_store(a.store, manifest, cutoff_utc=a.cutoff)
    target = Path(a.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return dict(manifest_path=str(target), manifest_sha256=manifest["manifest_sha256"],
                captured_classes=manifest["captured_classes"],
                missing_classes=manifest["missing_classes"])


def cmd_write(a):
    payload = _read_json(a.payload)
    manifest = _read_json(a.manifest)
    receipts_doc = _read_json(a.receipts)
    receipts = receipts_doc["receipts"] if isinstance(receipts_doc, dict) else receipts_doc
    if a.readiness:
        readiness = _read_json(a.readiness)
        schedule = [dict(game_id=g["game_id"], home=g["home"], away=g["away"],
                         kickoff_utc=g["kickoff_utc"])
                    for g in readiness["week16_slate"]]
    else:
        if not a.schedule:
            raise SystemExit("provide --schedule or --readiness")
        sched_doc = _read_json(a.schedule)
        schedule = sched_doc["games"] if isinstance(sched_doc, dict) else sched_doc
    anchors = tsa.load_anchors()
    now = a.now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    now_dt = parse_utc(now)
    cutoff_dt = parse_utc(payload["cutoff_utc"])
    locked_at_dt = parse_utc(payload["locked_at_utc"])
    if now_dt >= cutoff_dt:
        raise SystemExit("refusing lock write at or after lock cutoff (no deadline extension)")
    if now_dt < locked_at_dt:
        raise SystemExit("refusing lock write before locked_at_utc")
    written = custodied_archive.write_custodied_lock(
        a.archive, payload, manifest, receipts, payload["cutoff_utc"], schedule,
        anchors, evidence_store=a.store, now_utc=now, require_two=True)
    summary = custodied_archive.verify_custodied_archive(
        a.archive, anchors, evidence_store=a.store,
        expected_digests={(int(payload["season"]), int(payload["week"])): written["lock_sha256"]},
        now_utc=now)
    out = dict(written=written, verification=summary)
    if a.out:
        Path(a.out).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    return out


def cmd_capture_scores(a):
    import urllib.request
    from ats34 import collector
    store = collector.CaptureStore(a.store)
    def fetcher(url):
        req = urllib.request.Request(url, headers={"User-Agent": "ForecastEdge-ATS35/1.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return dict(status=r.status, body=r.read(), headers=dict(r.headers),
                        final_url=r.geturl())
    rec = store.capture("final_scores", url=a.url, fetcher=fetcher,
                        cutoff=a.cutoff)
    return rec


def cmd_grade(a):
    graded = grade.grade_archive(
        a.archive, int(a.season), int(a.week), a.store, a.scores_record,
        graded_at_utc=a.graded_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        expected_lock_sha256=a.expected_lock_sha)
    out = dict(grade_sha256=graded["grade_sha256"],
               grade_path=graded["grade_path"], grade=graded["grade"])
    if a.out:
        Path(a.out).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    return out


def cmd_verify(a):
    anchors = tsa.load_anchors()
    summary = custodied_archive.verify_custodied_archive(
        a.archive, anchors, evidence_store=a.store, now_utc=a.now)
    if a.out:
        Path(a.out).write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    return summary


def cmd_verify_grade(a):
    ok = grade.verify_grade(a.archive, int(a.season), int(a.week), a.store, a.scores_record)
    out = dict(verified=bool(ok), season=int(a.season), week=int(a.week),
               archive=a.archive, scores_record=a.scores_record, no_bet=True)
    if a.out:
        Path(a.out).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    return out


def main():
    p = argparse.ArgumentParser(description="ATS 3.5 lock custody CLI (NO BET)")
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("binding")
    b.add_argument("--payload", required=True)
    b.add_argument("--manifest", required=True)
    b.add_argument("--out")
    b.set_defaults(func=cmd_binding)
    s = sub.add_parser("stamp")
    s.add_argument("--payload", required=True)
    s.add_argument("--manifest", required=True)
    s.add_argument("--receipts-out", required=True)
    s.add_argument("--now")
    s.add_argument("--timeout", type=int, default=30)
    s.set_defaults(func=cmd_stamp)
    m = sub.add_parser("manifest")
    m.add_argument("--store", required=True)
    m.add_argument("--cutoff", required=True)
    m.add_argument("--as-of", required=True)
    m.add_argument("--out", required=True)
    m.add_argument("--required")
    m.add_argument("--require-all", action="store_true")
    m.set_defaults(func=cmd_manifest)
    w = sub.add_parser("write")
    w.add_argument("--archive", required=True)
    w.add_argument("--payload", required=True)
    w.add_argument("--manifest", required=True)
    w.add_argument("--receipts", required=True)
    w.add_argument("--schedule", help="approved schedule JSON file")
    w.add_argument("--readiness", help="week16_readiness.json with week16_slate")
    w.add_argument("--store", required=True)
    w.add_argument("--now")
    w.add_argument("--out")
    w.set_defaults(func=cmd_write)
    v = sub.add_parser("verify")
    v.add_argument("--archive", required=True)
    v.add_argument("--store")
    v.add_argument("--now")
    v.add_argument("--out")
    v.set_defaults(func=cmd_verify)
    g = sub.add_parser("verify-grade")
    g.add_argument("--archive", required=True)
    g.add_argument("--store", required=True)
    g.add_argument("--season", required=True)
    g.add_argument("--week", required=True)
    g.add_argument("--scores-record", required=True)
    g.add_argument("--out")
    g.set_defaults(func=cmd_verify_grade)
    cs = sub.add_parser("capture-scores")
    cs.add_argument("--store", required=True)
    cs.add_argument("--url", required=True)
    cs.add_argument("--cutoff", required=True)
    cs.set_defaults(func=cmd_capture_scores)
    gr = sub.add_parser("grade")
    gr.add_argument("--archive", required=True)
    gr.add_argument("--store", required=True)
    gr.add_argument("--season", required=True)
    gr.add_argument("--week", required=True)
    gr.add_argument("--scores-record", required=True)
    gr.add_argument("--graded-at")
    gr.add_argument("--expected-lock-sha")
    gr.add_argument("--out")
    gr.set_defaults(func=cmd_grade)
    a = p.parse_args()
    print(json.dumps(a.func(a), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
