"""ATS 3.7 strict operational gates (research only, NO BET).

These gates add fail-closed checks in front of the locked ATS 3.6 custody
functions:
* no lock, reservation or timestamp request before the official window opens;
* no operation at or after the hard cutoff;
* all evidence and manifest times strictly inside the window and before lock;
* mandatory atomic reservation registry for publication;
* final scores are complete and captured no earlier than the fixed earliest time;
* deadline extensions and retrospective locks are refused.
"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from ats34 import archive, collector, evidence, grade
from ats34.protocol import EVIDENCE_CLASSES
from ats36 import custody, publish
from ats36 import protocol as p36
from ats36.protocol import parse_utc, zulu
from ats37 import protocol as p37


class OperationalGateError(ValueError):
    pass


def _bounds(official=True, window_open_utc=None, cutoff_utc=None):
    open_s = window_open_utc or p36.WINDOW_OPEN_UTC
    cut_s = cutoff_utc or p36.CUTOFF_UTC
    open_dt, cut_dt = parse_utc(open_s), parse_utc(cut_s)
    if official:
        if open_dt != parse_utc(p36.WINDOW_OPEN_UTC) or cut_dt != parse_utc(p36.CUTOFF_UTC):
            raise OperationalGateError("official run must use the fixed ATS 3.7 Week 16 window")
    if not open_dt < cut_dt:
        raise OperationalGateError("window open must be before hard cutoff")
    return open_dt, cut_dt


def require_operation_window(now_utc, locked_at_utc=None, action="operation",
                             official=True, window_open_utc=None, cutoff_utc=None):
    """Fail closed outside the eligible window or after the hard cutoff."""
    open_dt, cut_dt = _bounds(official, window_open_utc, cutoff_utc)
    now = parse_utc(now_utc)
    if now < open_dt:
        raise OperationalGateError(
            "refusing %s before the official window opens: %s < %s"
            % (action, zulu(now), p36.WINDOW_OPEN_UTC))
    if now >= cut_dt:
        raise OperationalGateError(
            "refusing %s at or after hard cutoff (no deadline extension): %s >= %s"
            % (action, zulu(now), p36.CUTOFF_UTC))
    if locked_at_utc is not None:
        locked = parse_utc(locked_at_utc)
        if locked < open_dt:
            raise OperationalGateError(
                "refusing %s with retrospective locked_at_utc before window open" % action)
        if locked >= cut_dt:
            raise OperationalGateError(
                "refusing %s with locked_at_utc at or after hard cutoff" % action)
        if now < locked:
            raise OperationalGateError(
                "refusing %s before locked_at_utc" % action)
    return dict(action=action, now_utc=zulu(now),
                window_open_utc=zulu(open_dt), cutoff_utc=zulu(cut_dt),
                deadline_extension_allowed=False,
                retrospective_lock_allowed=False)


def validate_evidence_in_window(manifest, payload, evidence_store=None,
                                official=True, window_open_utc=None, cutoff_utc=None):
    """Require complete evidence captured inside the real window before lock."""
    open_dt, cut_dt = _bounds(official, window_open_utc, cutoff_utc)
    if not isinstance(manifest, dict):
        raise OperationalGateError("mandatory evidence manifest missing")
    if parse_utc(payload["cutoff_utc"]) != cut_dt:
        raise OperationalGateError("payload cutoff does not match hard cutoff")
    lock_dt = parse_utc(payload["locked_at_utc"])
    if lock_dt < open_dt or lock_dt >= cut_dt:
        raise OperationalGateError("locked_at_utc is outside the official window")
    try:
        evidence.validate_manifest(
            manifest, cutoff_utc=zulu(cut_dt), lock_time_utc=zulu(lock_dt),
            required=(), expected_classes=EVIDENCE_CLASSES,
            require_all_available=True)
    except ValueError as exc:
        raise OperationalGateError("evidence manifest failed: " + str(exc))
    if parse_utc(manifest["cutoff_utc"]) != cut_dt:
        raise OperationalGateError("manifest cutoff does not match hard cutoff")
    as_of = parse_utc(manifest["as_of_utc"])
    if as_of < open_dt:
        raise OperationalGateError("manifest as_of_utc is before window opens")
    if as_of > lock_dt or as_of >= cut_dt:
        raise OperationalGateError("manifest as_of_utc is not before lock/cutoff")
    classes = set()
    for entry in manifest.get("entries", []):
        try:
            retrieved = parse_utc(entry["retrieved_at_utc"])
        except (KeyError, TypeError, ValueError):
            raise OperationalGateError("evidence entry retrieved_at_utc invalid")
        if retrieved < open_dt:
            raise OperationalGateError(
                "pre-window evidence is not eligible: " + str(entry.get("source_id")))
        if retrieved >= lock_dt:
            raise OperationalGateError(
                "evidence at or after lock time: " + str(entry.get("source_id")))
        if retrieved >= cut_dt:
            raise OperationalGateError(
                "evidence at or after cutoff: " + str(entry.get("source_id")))
        classes.update(entry.get("evidence_classes", []))
    missing = sorted(set(EVIDENCE_CLASSES) - classes)
    if missing:
        raise OperationalGateError("missing evidence classes: " + str(missing))
    if len(manifest.get("entries", [])) < len(collector.DEFAULT_CAPTURE_ORDER):
        raise OperationalGateError("not all required evidence sources are present")
    if evidence_store is not None:
        try:
            evidence.verify_manifest_against_store(
                evidence_store, manifest, cutoff_utc=zulu(cut_dt))
        except ValueError as exc:
            raise OperationalGateError("evidence does not match collector store: " + str(exc))
    return dict(captured_classes=sorted(classes), missing_classes=missing,
                sources=len(manifest.get("entries", [])),
                manifest_sha256=manifest["manifest_sha256"],
                all_evidence_in_window=True,
                all_evidence_before_lock=True,
                all_evidence_before_cutoff=True)


def prepare_strict_lock(payload, manifest, path_shadow, evidence_store=None,
                        now_utc=None, official=True, window_open_utc=None,
                        cutoff_utc=None):
    """Validate window, evidence and complete binding before any network/write."""
    now = parse_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
    cutoff_s = cutoff_utc or p36.CUTOFF_UTC
    gate = require_operation_window(
        now, payload.get("locked_at_utc"), action="lock preparation",
        official=official, window_open_utc=window_open_utc, cutoff_utc=cutoff_s)
    ev = validate_evidence_in_window(
        manifest, payload, evidence_store=evidence_store, official=official,
        window_open_utc=window_open_utc, cutoff_utc=cutoff_s)
    try:
        prepared = custody.prepare_ats36_lock(
            payload, manifest, path_shadow, evidence_store=evidence_store)
    except ValueError as exc:
        raise OperationalGateError("complete binding preparation failed: " + str(exc))
    prepared["operational_gate"] = dict(window=gate, evidence=ev)
    return prepared


def publish_strict(archive_root, payload, manifest, path_shadow, cutoff_utc,
                   schedule_games, anchors, registry, holder, now_utc=None,
                   evidence_store=None, preferred=None, timeout=30, retries=2,
                   retry_delay=0.0, issuer=None, endpoints=None,
                   official=True, window_open_utc=None):
    """Atomic reserve, strict window/evidence gate, TSA fallback, immutable write."""
    if registry is None:
        raise OperationalGateError("atomic first-lock reservation registry is required")
    now = parse_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
    gate = require_operation_window(
        now, payload.get("locked_at_utc"), action="reservation and lock publication",
        official=official, window_open_utc=window_open_utc, cutoff_utc=cutoff_utc)
    ev = validate_evidence_in_window(
        manifest, payload, evidence_store=evidence_store, official=official,
        window_open_utc=window_open_utc, cutoff_utc=cutoff_utc)
    try:
        archive.validate_payload(payload, cutoff_utc=cutoff_utc,
                                 schedule_games=schedule_games)
    except ValueError as exc:
        raise OperationalGateError("lock payload validation failed: " + str(exc))
    published = publish.publish_ats36(
        archive_root, payload, manifest, path_shadow, cutoff_utc, schedule_games,
        anchors, registry=registry, holder=holder, now_utc=zulu(now),
        evidence_store=evidence_store, preferred=preferred, timeout=timeout,
        retries=retries, retry_delay=retry_delay, issuer=issuer, endpoints=endpoints,
        minimum_authorities=2, minimum_operators=2)
    summary = custody.verify_ats36_archive(
        archive_root, anchors, evidence_store=evidence_store,
        expected_digests={(int(payload["season"]), int(payload["week"])):
                          published["lock_sha256"]}, now_utc=zulu(now))
    if not (published.get("independent_timestamp_proof") is True and
            published.get("independent_human_evidence_review") is False and
            published.get("human_evidence_review_status") == "NOT_PERFORMED"):
        raise OperationalGateError("custody flags do not distinguish timestamp proof from human review")
    return dict(written=published, verification=summary,
                operational_gate=dict(window=gate, evidence=ev),
                independent_timestamp_proof=True,
                independent_human_evidence_review=False,
                human_evidence_review_status="NOT_PERFORMED",
                no_bet=p37.NO_BET)


def verify_strict(archive_root, anchors, evidence_store=None, expected_digests=None,
                  now_utc=None):
    summary = custody.verify_ats36_archive(
        archive_root, anchors, evidence_store=evidence_store,
        expected_digests=expected_digests, now_utc=now_utc)
    if summary.get("independent_human_evidence_review") is not False:
        raise OperationalGateError("archive must not claim independent human evidence review")
    return summary


def grade_strict(archive_root, store_root, scores_record, expected_lock_sha256,
                 graded_at_utc=None, season=2026, week=16,
                 completion_buffer_minutes=195, official=True,
                 earliest_score_utc=None):
    """Fail closed on incomplete scores, early scores or missing expected lock."""
    if int(season) >= 2027:
        raise OperationalGateError("ATS 3.7 must not grade 2027 or later")
    if not isinstance(expected_lock_sha256, str) or len(expected_lock_sha256) != 64:
        raise OperationalGateError("expected lock SHA-256 is required for final grading")
    payload, lock_sha = archive.load_lock(
        archive_root, int(season), int(week), expected_digest=expected_lock_sha256)
    if lock_sha != expected_lock_sha256:
        raise OperationalGateError("archive lock digest does not match expected lock digest")
    scores, meta = grade.read_scores_capture(
        store_root, scores_record, int(season), int(week))
    game_ids = {g["game_id"] for g in payload["games"]}
    missing = sorted(game_ids - set(scores))
    if missing:
        raise OperationalGateError(
            "incomplete final scores: missing " + str(len(missing)) + " games: " +
            ",".join(missing[:5]))
    retrieved = parse_utc(meta["retrieved_at_utc"])
    last_kick = max(parse_utc(g["kickoff_utc"]) for g in payload["games"])
    from datetime import timedelta
    completion_floor = last_kick + timedelta(minutes=completion_buffer_minutes)
    if retrieved < completion_floor:
        raise OperationalGateError(
            "final scores captured before completion buffer after last kickoff")
    if official:
        earliest = parse_utc(p36.EARLIEST_SCORE_CAPTURE_UTC)
    elif earliest_score_utc is not None:
        earliest = parse_utc(earliest_score_utc)
    else:
        earliest = completion_floor
    if retrieved < earliest:
        raise OperationalGateError(
            "final scores captured before earliest eligible score capture time")
    graded = (parse_utc(graded_at_utc) if graded_at_utc is not None
              else datetime.now(timezone.utc))
    if graded < retrieved:
        raise OperationalGateError("grading time is before score capture time")
    graded_out = grade.grade_archive(
        archive_root, int(season), int(week), store_root, scores_record,
        graded_at_utc=zulu(graded), expected_lock_sha256=expected_lock_sha256,
        completion_buffer_minutes=completion_buffer_minutes)
    return dict(grade_sha256=graded_out["grade_sha256"],
                grade_path=graded_out["grade_path"],
                grade=graded_out["grade"],
                operational_gate=dict(
                    scores_complete=True,
                    game_count=len(game_ids),
                    scores_retrieved_at_utc=meta["retrieved_at_utc"],
                    earliest_score_capture_utc=zulu(earliest),
                    no_deadline_extension=True),
                path_shadow_graded=False,
                independent_human_evidence_review=False,
                human_evidence_review_status="NOT_PERFORMED",
                no_bet=p37.NO_BET)


def assert_week16_ready(readiness, store_root, now_utc, official=True):
    """Runtime Gate 1 check for a real Week 16 lock inside the window."""
    now = parse_utc(now_utc)
    gate = require_operation_window(
        now, action="Week 16 readiness gate", official=official)
    if not isinstance(readiness, dict):
        raise OperationalGateError("readiness document missing")
    if readiness.get("ready_for_real_lock") is not True:
        raise OperationalGateError("readiness is not ready_for_real_lock")
    if readiness.get("window_state") != "OPEN":
        raise OperationalGateError("readiness window_state is not OPEN")
    if readiness.get("no_real_lock_created") is not True:
        raise OperationalGateError("readiness must state no real lock was created during preparation")
    if readiness.get("week15", {}).get("week15_complete") is not True:
        raise OperationalGateError("Week 15 is incomplete; evidence is not in-window eligible")
    if readiness.get("evidence", {}).get("missing_classes") != []:
        raise OperationalGateError("evidence classes are missing")
    ids = readiness.get("week16_game_ids", [])
    if len(ids) != 16 or len(set(ids)) != 16 or not all(
            str(g).startswith("2026_16_") for g in ids):
        raise OperationalGateError("Week 16 game IDs are not 16 unique verified 2026_16_* values")
    cutoff = parse_utc(p36.CUTOFF_UTC)
    open_dt = parse_utc(p36.WINDOW_OPEN_UTC)
    for src in readiness.get("evidence", {}).get("sources", []):
        ts = parse_utc(src["retrieved_at_utc"])
        if ts < open_dt:
            raise OperationalGateError("pre-window evidence in readiness: " + str(src.get("source_id")))
        if ts >= cutoff:
            raise OperationalGateError("post-cutoff evidence in readiness: " + str(src.get("source_id")))
    chain = collector.verify_chain(store_root)
    return dict(ready=True, now_utc=zulu(now), window=gate,
                week16_game_ids=16,
                evidence_sources=len(readiness.get("evidence", {}).get("sources", [])),
                store_head_sha256=chain["head_sha256"],
                no_bet=p37.NO_BET)


def capture_final_scores(store_root, url, cutoff_utc, official=True,
                         earliest_score_utc=None, timeout=30):
    """Capture final scores only after the fixed earliest eligible time."""
    import urllib.request
    now = datetime.now(timezone.utc)
    cutoff = parse_utc(cutoff_utc)
    if official:
        earliest = parse_utc(p36.EARLIEST_SCORE_CAPTURE_UTC)
    elif earliest_score_utc is not None:
        earliest = parse_utc(earliest_score_utc)
    else:
        raise OperationalGateError("explicit earliest score time required for synthetic capture")
    if now < earliest:
        raise OperationalGateError("refusing early final-score capture before " + zulu(earliest))
    if now >= cutoff:
        raise OperationalGateError("refusing final-score capture at or after its cutoff")
    store = collector.CaptureStore(store_root)
    def fetcher(target):
        req = urllib.request.Request(target, headers={"User-Agent": "ForecastEdge-ATS37/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return dict(status=r.status, body=r.read(), headers=dict(r.headers),
                        final_url=r.geturl())
    requested = datetime.now(timezone.utc)
    captured = store.capture("final_scores", url=url, fetcher=fetcher, cutoff=cutoff,
                             requested_at=requested)
    retrieved = parse_utc(captured["retrieved_at_utc"])
    if retrieved < earliest:
        raise OperationalGateError("final-score capture completed before earliest eligible time")
    return captured


def _read_json(path):
    return json.loads(Path(path).read_text())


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


def main():
    p = argparse.ArgumentParser(description="ATS 3.7 strict operational CLI (NO BET)")
    sub = p.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gate")
    g.add_argument("--readiness", required=True)
    g.add_argument("--store", required=True)
    g.add_argument("--now")
    g.add_argument("--out")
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
    pub.add_argument("--holder", default="ats37-week16-primary")
    pub.add_argument("--preferred", default="freetsa,digicert,sectigo,globalsign")
    pub.add_argument("--now")
    pub.add_argument("--timeout", type=int, default=30)
    pub.add_argument("--retries", type=int, default=2)
    pub.add_argument("--retry-delay", type=float, default=0.5)
    pub.add_argument("--out")
    v = sub.add_parser("verify")
    v.add_argument("--archive", required=True)
    v.add_argument("--store")
    v.add_argument("--anchors")
    v.add_argument("--now")
    v.add_argument("--out")
    cs = sub.add_parser("capture-scores")
    cs.add_argument("--store", required=True)
    cs.add_argument("--url", required=True)
    cs.add_argument("--cutoff", required=True)
    cs.add_argument("--timeout", type=int, default=30)
    gr = sub.add_parser("grade")
    gr.add_argument("--archive", required=True)
    gr.add_argument("--store", required=True)
    gr.add_argument("--season", type=int, default=2026)
    gr.add_argument("--week", type=int, default=16)
    gr.add_argument("--scores-record", required=True)
    gr.add_argument("--expected-lock-sha", required=True)
    gr.add_argument("--graded-at")
    gr.add_argument("--out")
    a = p.parse_args()
    from ats36 import reservation
    if a.cmd == "gate":
        out = assert_week16_ready(
            _read_json(a.readiness), a.store,
            a.now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    elif a.cmd == "publish":
        if a.git_remote:
            registry = reservation.GitRefReservationRegistry(
                a.git_remote, ref_prefix="refs/ats37-reservations")
        elif a.local_registry:
            registry = reservation.LocalFileRegistry(a.local_registry)
        else:
            raise SystemExit("provide --local-registry or --git-remote")
        anchors = custody.load_anchors(a.anchors)
        now = a.now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        out = publish_strict(
            a.archive, _read_json(a.payload), _read_json(a.manifest),
            _read_json(a.path_shadow), _read_json(a.payload)["cutoff_utc"],
            _schedule(a.readiness, a.schedule), anchors, registry, a.holder,
            now_utc=now, evidence_store=a.store, preferred=a.preferred.split(","),
            timeout=a.timeout, retries=a.retries, retry_delay=a.retry_delay)
    elif a.cmd == "verify":
        anchors = custody.load_anchors(a.anchors)
        out = verify_strict(a.archive, anchors, evidence_store=a.store, now_utc=a.now)
    elif a.cmd == "capture-scores":
        out = capture_final_scores(a.store, a.url, a.cutoff, official=True,
                                   timeout=a.timeout)
    else:
        out = grade_strict(
            a.archive, a.store, a.scores_record, a.expected_lock_sha,
            graded_at_utc=a.graded_at, season=a.season, week=a.week)
    if getattr(a, "out", None):
        Path(a.out).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    print(json.dumps(out, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
