"""ATS 3.6 Week 16 lock custody CLI (research only, NO BET).

Gated executable runbook steps for manifest, complete binding, first-lock
reservation, real TSA stamping with fallback, immutable first-lock publication,
verification and locked ATS 3.4 grading. Never extends a deadline, never
replaces an existing lock, receipt bundle, Path shadow or grade.
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from ats34 import archive, collector, evidence, grade
from ats36 import binding, custody, fallback, protocol, publish, reservation
from ats35 import tsa
from ats36 import protocol as p36

EVIDENCE_CLASSES = ("market", "injury", "qb", "offensive_line",
                    "defensive_disruption", "weather")


def _read_json(path):
    return json.loads(Path(path).read_text())


def _anchors(path=None):
    if path:
        return custody.load_anchors(path)
    return custody.load_anchors()


def _schedule(readiness=None, schedule=None):
    if readiness:
        r = _read_json(readiness)
        slate = r.get("week16_slate") or r.get("target_games", {}).get("games")
        if not slate:
            raise SystemExit("readiness file lacks week16_slate")
        return [dict(game_id=g["game_id"], home=g["home"], away=g["away"],
                     kickoff_utc=g["kickoff_utc"]) for g in slate]
    if not schedule:
        raise SystemExit("provide --schedule or --readiness")
    doc = _read_json(schedule)
    games = doc["games"] if isinstance(doc, dict) else doc
    return [dict(game_id=g["game_id"], home=g["home"], away=g["away"],
                 kickoff_utc=g["kickoff_utc"]) for g in games]


def cmd_manifest(a):
    required = tuple(a.required.split(",")) if a.required else EVIDENCE_CLASSES
    manifest = evidence.build_manifest(
        a.store, a.cutoff, as_of_utc=a.as_of)
    evidence.validate_manifest(
        manifest, cutoff_utc=a.cutoff, lock_time_utc=a.as_of,
        required=required, expected_classes=EVIDENCE_CLASSES,
        require_all_available=True)
    evidence.verify_manifest_against_store(a.store, manifest, cutoff_utc=a.cutoff)
    target = Path(a.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return dict(manifest_path=str(target), manifest_sha256=manifest["manifest_sha256"],
                captured_classes=manifest["captured_classes"],
                missing_classes=manifest["missing_classes"],
                independent_human_evidence_review=False)


def cmd_binding(a):
    payload = _read_json(a.payload)
    manifest = _read_json(a.manifest)
    path_shadow = _read_json(a.path_shadow)
    prepared = custody.prepare_ats36_lock(payload, manifest, path_shadow,
                                          evidence_store=a.store)
    out = dict(
        lock_sha256=prepared["lock_sha256"],
        path_shadow_sha256=prepared["path_shadow_sha256"],
        binding=prepared["binding"],
        binding_sha256=prepared["binding_sha256"],
        independent_timestamp_proof_note=(
            "Binding digest is the RFC 3161 query digest. Independent timestamp "
            "proof only; independent human evidence review is NOT_PERFORMED."),
    )
    if a.out:
        Path(a.out).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    return out


def cmd_stamp(a):
    payload = _read_json(a.payload)
    manifest = _read_json(a.manifest)
    path_shadow = _read_json(a.path_shadow)
    now = parse_now(a.now)
    cutoff = _dt(payload["cutoff_utc"])
    locked_at = _dt(payload["locked_at_utc"])
    if now >= cutoff:
        raise SystemExit("refusing timestamp stamping at or after lock cutoff")
    if now < locked_at:
        raise SystemExit("refusing timestamp stamping before locked_at_utc")
    prepared = custody.prepare_ats36_lock(payload, manifest, path_shadow,
                                          evidence_store=a.store)
    anchors = _anchors(a.anchors)
    preferred = a.preferred.split(",") if a.preferred else None
    fb = fallback.issue_with_fallback(
        prepared["binding_sha256"], anchors, payload["locked_at_utc"],
        payload["cutoff_utc"], now_utc=zulu_now(now), preferred=preferred,
        timeout=a.timeout, retries=a.retries, retry_delay=a.retry_delay,
        purpose="PROSPECTIVE_PREDICTION_LOCK")
    out = dict(
        version="ats36-lock-receipts-1.0",
        purpose="PROSPECTIVE_PREDICTION_LOCK",
        binding=prepared["binding"], binding_sha256=prepared["binding_sha256"],
        lock_sha256=prepared["lock_sha256"],
        path_shadow_sha256=prepared["path_shadow_sha256"],
        receipts=fb["receipts"], attempts=fb["attempts"],
        failed_authorities=fb["failed_authorities"],
        verified_authorities=fb["verified_authorities"],
        verified_operators=fb["verified_operators"],
        fallback_used=fb["fallback_used"], custody=fb["custody"],
        independent_timestamp_proof=True,
        independent_human_evidence_review=False,
        human_evidence_review_status="NOT_PERFORMED",
        no_bet=p36.NO_BET,
        note=("Real RFC 3161 receipts for the complete ATS 3.6 binding digest. "
              "Independent timestamp proof only; not independent human evidence review."),
    )
    target = Path(a.receipts_out)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open("x", encoding="utf-8") as f:
            f.write(json.dumps(out, indent=2, sort_keys=True) + "\n")
    except FileExistsError:
        raise SystemExit("refusing to replace existing receipt file: " + str(target))
    return dict(receipts_path=str(target), receipt_count=len(fb["receipts"]),
                failed_authorities=fb["failed_authorities"],
                verified_authorities=fb["verified_authorities"],
                verified_operators=fb["verified_operators"],
                fallback_used=fb["fallback_used"], custody=fb["custody"])


def _registry(a):
    if a.git_remote:
        return reservation.GitRefReservationRegistry(a.git_remote)
    if a.local_registry:
        return reservation.LocalFileRegistry(a.local_registry)
    return None


def cmd_publish(a):
    payload = _read_json(a.payload)
    manifest = _read_json(a.manifest)
    path_shadow = _read_json(a.path_shadow)
    schedule = _schedule(a.readiness, a.schedule)
    anchors = _anchors(a.anchors)
    now = parse_now(a.now)
    written = publish.publish_ats36(
        a.archive, payload, manifest, path_shadow, payload["cutoff_utc"],
        schedule, anchors, registry=_registry(a), holder=a.holder,
        now_utc=zulu_now(now), evidence_store=a.store,
        preferred=a.preferred.split(",") if a.preferred else None,
        timeout=a.timeout, retries=a.retries, retry_delay=a.retry_delay)
    summary = custody.verify_ats36_archive(
        a.archive, anchors, evidence_store=a.store,
        expected_digests={(int(payload["season"]), int(payload["week"])):
                          written["lock_sha256"]},
        now_utc=zulu_now(now))
    out = dict(written=written, verification=summary,
               independent_timestamp_proof=True,
               independent_human_evidence_review=False,
               human_evidence_review_status="NOT_PERFORMED")
    if a.out:
        Path(a.out).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    return out


def cmd_write(a):
    payload = _read_json(a.payload)
    manifest = _read_json(a.manifest)
    path_shadow = _read_json(a.path_shadow)
    receipts_doc = _read_json(a.receipts)
    receipts = receipts_doc["receipts"] if isinstance(receipts_doc, dict) else receipts_doc
    schedule = _schedule(a.readiness, a.schedule)
    anchors = _anchors(a.anchors)
    now = parse_now(a.now)
    now_s = zulu_now(now)
    if now >= _dt(payload["cutoff_utc"]):
        raise SystemExit("refusing lock write at or after lock cutoff (no deadline extension)")
    if now < _dt(payload["locked_at_utc"]):
        raise SystemExit("refusing lock write before locked_at_utc")
    reservation_record = None
    if a.reservation:
        reservation_record = _read_json(a.reservation)
    written = custody.write_ats36_lock(
        a.archive, payload, manifest, receipts, path_shadow,
        payload["cutoff_utc"], schedule, anchors, evidence_store=a.store,
        now_utc=now_s, require_two=True, reservation=reservation_record)
    summary = custody.verify_ats36_archive(
        a.archive, anchors, evidence_store=a.store,
        expected_digests={(int(payload["season"]), int(payload["week"])):
                          written["lock_sha256"]},
        now_utc=now_s)
    out = dict(written=written, verification=summary)
    if a.out:
        Path(a.out).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    return out


def cmd_verify(a):
    anchors = _anchors(a.anchors)
    summary = custody.verify_ats36_archive(
        a.archive, anchors, evidence_store=a.store, now_utc=a.now)
    if a.out:
        Path(a.out).write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    return summary


def cmd_capture_scores(a):
    import urllib.request
    store = collector.CaptureStore(a.store)
    def fetcher(url):
        req = urllib.request.Request(url, headers={"User-Agent": "ForecastEdge-ATS36/1.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return dict(status=r.status, body=r.read(), headers=dict(r.headers),
                        final_url=r.geturl())
    return store.capture("final_scores", url=a.url, fetcher=fetcher, cutoff=a.cutoff)


def cmd_grade(a):
    graded = grade.grade_archive(
        a.archive, int(a.season), int(a.week), a.store, a.scores_record,
        graded_at_utc=a.graded_at or zulu_now(datetime.now(timezone.utc)),
        expected_lock_sha256=a.expected_lock_sha)
    out = dict(grade_sha256=graded["grade_sha256"],
               grade_path=graded["grade_path"], grade=graded["grade"])
    if a.out:
        Path(a.out).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    return out


def cmd_verify_grade(a):
    ok = grade.verify_grade(a.archive, int(a.season), int(a.week),
                            a.store, a.scores_record)
    out = dict(verified=bool(ok), season=int(a.season), week=int(a.week),
               archive=a.archive, scores_record=a.scores_record,
               no_bet=p36.NO_BET)
    if a.out:
        Path(a.out).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    return out


def _dt(s):
    return p36.parse_utc(s)


def zulu_now(dt):
    return p36.zulu(dt)


def parse_now(value):
    return p36.parse_utc(value) if value else datetime.now(timezone.utc)


def main():
    p = argparse.ArgumentParser(description="ATS 3.6 lock custody CLI (NO BET)")
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("manifest")
    m.add_argument("--store", required=True)
    m.add_argument("--cutoff", required=True)
    m.add_argument("--as-of", required=True)
    m.add_argument("--required")
    m.add_argument("--out", required=True)
    m.set_defaults(func=cmd_manifest)
    b = sub.add_parser("binding")
    b.add_argument("--payload", required=True)
    b.add_argument("--manifest", required=True)
    b.add_argument("--path-shadow", required=True)
    b.add_argument("--store")
    b.add_argument("--out")
    b.set_defaults(func=cmd_binding)
    s = sub.add_parser("stamp")
    s.add_argument("--payload", required=True)
    s.add_argument("--manifest", required=True)
    s.add_argument("--path-shadow", required=True)
    s.add_argument("--receipts-out", required=True)
    s.add_argument("--store")
    s.add_argument("--anchors")
    s.add_argument("--preferred")
    s.add_argument("--now")
    s.add_argument("--timeout", type=int, default=30)
    s.add_argument("--retries", type=int, default=2)
    s.add_argument("--retry-delay", type=float, default=0.5)
    s.set_defaults(func=cmd_stamp)
    pub = sub.add_parser("publish")
    pub.add_argument("--archive", required=True)
    pub.add_argument("--payload", required=True)
    pub.add_argument("--manifest", required=True)
    pub.add_argument("--path-shadow", required=True)
    pub.add_argument("--schedule")
    pub.add_argument("--readiness")
    pub.add_argument("--store", required=True)
    pub.add_argument("--anchors")
    pub.add_argument("--local-registry")
    pub.add_argument("--git-remote")
    pub.add_argument("--holder", default="ats36-researcher")
    pub.add_argument("--preferred")
    pub.add_argument("--now")
    pub.add_argument("--timeout", type=int, default=30)
    pub.add_argument("--retries", type=int, default=2)
    pub.add_argument("--retry-delay", type=float, default=0.5)
    pub.add_argument("--out")
    pub.set_defaults(func=cmd_publish)
    w = sub.add_parser("write")
    w.add_argument("--archive", required=True)
    w.add_argument("--payload", required=True)
    w.add_argument("--manifest", required=True)
    w.add_argument("--path-shadow", required=True)
    w.add_argument("--receipts", required=True)
    w.add_argument("--schedule")
    w.add_argument("--readiness")
    w.add_argument("--reservation")
    w.add_argument("--store", required=True)
    w.add_argument("--anchors")
    w.add_argument("--now")
    w.add_argument("--out")
    w.set_defaults(func=cmd_write)
    v = sub.add_parser("verify")
    v.add_argument("--archive", required=True)
    v.add_argument("--store")
    v.add_argument("--anchors")
    v.add_argument("--now")
    v.add_argument("--out")
    v.set_defaults(func=cmd_verify)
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
    vg = sub.add_parser("verify-grade")
    vg.add_argument("--archive", required=True)
    vg.add_argument("--store", required=True)
    vg.add_argument("--season", required=True)
    vg.add_argument("--week", required=True)
    vg.add_argument("--scores-record", required=True)
    vg.add_argument("--out")
    vg.set_defaults(func=cmd_verify_grade)
    a = p.parse_args()
    print(json.dumps(a.func(a), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
