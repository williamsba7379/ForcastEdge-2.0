"""Complete synthetic end-to-end ATS 3.4 prospective rehearsal.

Everything here is synthetic and clearly labelled. No real 2026 prediction,
lock or grade is created. The rehearsal exercises the extended collector,
evidence manifest, independent anchor check, immutable lock archive, duplicate
and deadline refusals, automatic grading and secondary comparative report.
"""
import json
import math
import random
import tempfile
from datetime import timedelta
from pathlib import Path

from ats3.models import quote, tilt
from ats34 import archive, collector, custody, evidence, grade, models
from ats34.protocol import (
    DEFAULT_COMPLETION_BUFFER_MINUTES, EVIDENCE_CLASSES, MODES, SECONDARY_MODELS,
    freeze_utc, parse_utc, zulu,
)

SEASON = 2026
WEEK = 16
TEAMS = (
    "ARI", "ATL", "BAL", "BUF", "CAR", "CHI", "CIN", "CLE",
    "DAL", "DEN", "DET", "GB", "HOU", "IND", "JAX", "KC",
    "LA", "LAC", "LV", "MIA", "MIN", "NE", "NO", "NYG",
    "NYJ", "PHI", "PIT", "SEA", "SF", "TB", "TEN", "WAS",
)
LINES = (-7.0, 3.0, -3.5, 1.0, 6.5, -1.0, 4.0, -10.5,
         2.5, 7.0, -2.5, 1.5, 13.5, -6.0, 10.0, -4.0)
MARGINS = (-14, 7, -3, 1, 14, -6, 4, -7, 9, 11, 2, 3, 17, 8, 15, 5)


def synthetic_games():
    cutoff = freeze_utc(SEASON, WEEK)
    kick_base = cutoff + timedelta(hours=10)
    games = []
    scores = {}
    for i in range(16):
        away, home = TEAMS[i], TEAMS[i + 16]
        gid = f"{SEASON}_{WEEK:02d}_{away}_{home}"
        kick = kick_base + timedelta(hours=2 * i)
        line = LINES[i]
        away_score = 17 + (i % 5)
        home_score = away_score + MARGINS[i]
        games.append(dict(
            game_id=gid, home=home, away=away, kickoff_utc=zulu(kick),
            market_line=float(line), home_price=-110, away_price=-110,
        ))
        scores[gid] = dict(home=int(home_score), away=int(away_score))
    return games, scores


def synthetic_test_rows(games):
    rows = []
    for i, g in enumerate(games):
        rng = random.Random(3400 + i)
        line = float(g["market_line"])
        hp, ap = float(g["home_price"]), float(g["away_price"])
        now = quote(line, hp, ap)
        old_line = line + (-1.0, 0.5, 0.0, 1.0)[i % 4]
        old = quote(old_line, hp, ap)
        crossed = sum(
            min(old_line, line) <= k <= max(old_line, line) and old_line != line
            for k in (-7, -3, 3, 7)
        )
        shift = now[0] - old[0]
        move = [shift, tilt(hp, ap) - tilt(hp, ap),
                (1.0 if shift > 0 else -1.0 if shift < 0 else 0.0) * crossed]
        x = dict(
            core=[1.0, now[0] / 7.0, tilt(hp, ap), float(abs(now[0]) in (3, 7))],
            movement=move,
            disruption=[rng.uniform(-0.6, 0.6) for _ in range(4)],
            agreement=[rng.uniform(-0.5, 0.5) for _ in range(5)],
            trenches=[rng.uniform(-0.5, 0.5) for _ in range(11)],
            rest=[rng.uniform(-0.3, 0.3) for _ in range(8)],
            qb=[rng.uniform(-0.3, 0.3) for _ in range(8)],
        )
        rows.append(dict(game=g["game_id"], season=SEASON, week=WEEK,
                         q=(now[0], now[1], now[2]),
                         kick=parse_utc(g["kickoff_utc"]), x=x,
                         home=g["home"], away=g["away"]))
    return rows


def _mock_anchor_fetcher(receipt, comment_id=9000001):
    body = custody.receipt_comment_body(receipt)
    commit_obj = dict(
        sha=receipt["commit"],
        author=dict(login=receipt["reviewer"]),
        committer=dict(login=receipt["reviewer"]),
        commit=dict(author=dict(name=receipt["reviewer"]),
                    committer=dict(name=receipt["reviewer"])),
    )
    comments = [dict(
        id=comment_id, body=body, user=dict(login=receipt["reviewer"]),
        commit_id=receipt["commit"], created_at=receipt["recorded_at_utc"],
        updated_at=receipt["recorded_at_utc"],
        html_url=f"https://example.test/receipts/comment/{comment_id}",
    )]
    def fetch(url):
        if url.endswith("/comments?per_page=100"):
            return dict(status=200, json=comments)
        return dict(status=200, json=commit_obj)
    return fetch, dict(commit=commit_obj, comments=comments)


def run_rehearsal(out_dir=None):
    tempdir = None
    if out_dir is None:
        tempdir = tempfile.TemporaryDirectory()
        base = Path(tempdir.name)
    else:
        base = Path(out_dir)
        base.mkdir(parents=True, exist_ok=True)
        if (base / "archive").exists() or (base / "collector_store").exists():
            raise ValueError("rehearsal output directory is not empty")
    try:
        return _run(base, out_dir is not None)
    finally:
        if tempdir is not None:
            tempdir.cleanup()


def _run(base, persistent=False):
    cutoff_dt = freeze_utc(SEASON, WEEK)
    lock_dt = cutoff_dt - timedelta(hours=1)
    cutoff_s, lock_s = zulu(cutoff_dt), zulu(lock_dt)
    games, synthetic_scores = synthetic_games()
    max_kick = max(parse_utc(g["kickoff_utc"]) for g in games)
    score_dt = max_kick + timedelta(days=1)
    graded_dt = score_dt + timedelta(minutes=5)
    score_s, graded_s = zulu(score_dt), zulu(graded_dt)

    store_root = base / "collector_store"
    archive_root = base / "archive"
    store = collector.CaptureStore(store_root)
    payload_by_url = {
        collector.SOURCES[sid]["url"]:
            json.dumps({"synthetic_rehearsal": sid, "warning": "SYNTHETIC ONLY"}).encode()
        for sid in collector.DEFAULT_CAPTURE_ORDER
    }
    def ev_fetcher(url):
        body = payload_by_url.get(url, b'{"synthetic_rehearsal":"custom"}')
        return dict(status=200, body=body,
                    headers={"Content-Type": "application/json", "ETag": '"synthetic"'},
                    final_url=url)
    first_req = lock_dt - timedelta(hours=1)
    for i, sid in enumerate(collector.DEFAULT_CAPTURE_ORDER):
        req = first_req + timedelta(seconds=30 * i)
        store.capture(sid, fetcher=ev_fetcher, requested_at=req,
                      retrieved_at=req + timedelta(seconds=5), cutoff=cutoff_dt)
    manifest = evidence.build_manifest(store_root, cutoff_s, as_of_utc=lock_s)
    evidence.validate_manifest(manifest, cutoff_utc=cutoff_s, lock_time_utc=lock_s,
                               required=("market",), expected_classes=EVIDENCE_CLASSES,
                               require_all_available=True)
    evidence.verify_manifest_against_store(store_root, manifest, cutoff_utc=cutoff_s)

    test_rows = synthetic_test_rows(games)
    train = [r for r in models.load_historical()
             if r["season"] < SEASON or
             (r["season"] == SEASON and int(r["game"][5:7]) < WEEK)]
    preds = models.fit_predict(train, test_rows)
    predictions = []
    for model in SECONDARY_MODELS:
        for mode in MODES:
            for g in games:
                p = preds[model].get(g["game_id"])
                q = (float(g["market_line"]), float(g["home_price"]), float(g["away_price"]))
                predictions.append(dict(model=model, mode=mode, game_id=g["game_id"],
                                        p=p, side=models.choose_side(p, mode, q)))
    schedule = [dict(game_id=g["game_id"], home=g["home"], away=g["away"],
                     kickoff_utc=g["kickoff_utc"]) for g in games]
    schedule_sha = archive.sha256_bytes(archive.canonical_json_bytes(schedule))
    feature_snapshot = dict(
        warning="SYNTHETIC REHEARSAL ONLY",
        season=SEASON, week=WEEK,
        evidence_manifest_sha256=manifest["manifest_sha256"],
        rows=[dict(game=r["game"], q=list(r["q"]), x=r["x"]) for r in test_rows],
    )
    feature_sha = archive.sha256_bytes(archive.canonical_json_bytes(feature_snapshot))
    payload = dict(
        version=archive.VERSION, season=SEASON, week=WEEK,
        cutoff_utc=cutoff_s, locked_at_utc=lock_s, status="NO BET",
        research_only=True, synthetic_rehearsal=True,
        primary_validation_untouched=True, no_2027=True,
        models=list(SECONDARY_MODELS),
        evidence_manifest_sha256=manifest["manifest_sha256"],
        feature_snapshot_sha256=feature_sha,
        schedule_sha256=schedule_sha,
        games=games,
        predictions=predictions,
    )
    written = archive.write_lock(archive_root, payload, cutoff_utc=cutoff_s,
                                 schedule_games=schedule)
    lock_sha = written["lock_sha256"]
    archive.verify_archive(archive_root, expected_digests={(SEASON, WEEK): lock_sha})

    receipt = dict(
        scheme="github_commit_comment",
        repository="reviewer-synthetic/ats34-receipts",
        commit="a" * 40,
        reviewer="independent-reviewer",
        recorded_at_utc=zulu(lock_dt + timedelta(minutes=5)),
        digest=lock_sha, season=SEASON, week=WEEK,
    )
    fetcher, mock_responses = _mock_anchor_fetcher(receipt)
    anchor_result = custody.verify_github_anchor(
        receipt, lock_sha, lock_s, cutoff_s, fetcher=fetcher,
        require_independent=True)
    collector_receipt = dict(receipt, repository="williamsba7379/ForcastEdge-2.0",
                             reviewer="williamsba7379")
    collector_owned_rejected = False
    try:
        custody.verify_github_anchor(collector_receipt, lock_sha, lock_s, cutoff_s,
                                     fetcher=fetcher, require_independent=True)
    except custody.CustodyError:
        collector_owned_rejected = True

    checks = dict(
        anchor_verified=bool(anchor_result["verified"] and anchor_result["independent"]),
        collector_owned_anchor_rejected=collector_owned_rejected,
    )
    duplicate_lock_rejected = False
    try:
        archive.write_lock(archive_root, payload, cutoff_utc=cutoff_s,
                           schedule_games=schedule)
    except archive.DuplicateLockError:
        duplicate_lock_rejected = True
    checks["duplicate_lock_rejected"] = duplicate_lock_rejected
    late_payload = dict(payload, locked_at_utc=cutoff_s)
    late_lock_rejected = False
    try:
        archive.validate_payload(late_payload, cutoff_utc=cutoff_s,
                                 schedule_games=schedule)
    except archive.DeadlineError:
        late_lock_rejected = True
    checks["late_lock_rejected"] = late_lock_rejected
    post_cutoff_rejected = False
    try:
        store.capture("open_meteo_forecast", fetcher=ev_fetcher,
                      requested_at=cutoff_dt + timedelta(seconds=1),
                      retrieved_at=cutoff_dt + timedelta(seconds=2),
                      cutoff=cutoff_dt)
    except ValueError:
        post_cutoff_rejected = True
    checks["post_cutoff_capture_rejected"] = post_cutoff_rejected

    score_body = json.dumps(dict(
        warning="SYNTHETIC REHEARSAL ONLY. NOT REAL SCORES.",
        scores={g: dict(home=s["home"], away=s["away"])
                for g, s in synthetic_scores.items()},
    )).encode()
    def score_fetcher(url):
        return dict(status=200, body=score_body,
                    headers={"Content-Type": "application/json"}, final_url=url)
    scores_record = store.capture(
        "synthetic_final_scores",
        url="https://example.test/ats34/synthetic_final_scores.json",
        fetcher=score_fetcher, requested_at=score_dt, retrieved_at=score_dt)
    graded = grade.grade_archive(archive_root, SEASON, WEEK, store_root,
                                 scores_record, graded_at_utc=graded_s,
                                 expected_lock_sha256=lock_sha)
    duplicate_grade_rejected = False
    try:
        grade.grade_archive(archive_root, SEASON, WEEK, store_root,
                            scores_record, graded_at_utc=graded_s,
                            expected_lock_sha256=lock_sha)
    except grade.DuplicateGradeError:
        duplicate_grade_rejected = True
    checks["duplicate_grade_rejected"] = duplicate_grade_rejected
    checks["grade_verified"] = bool(grade.verify_grade(
        archive_root, SEASON, WEEK, store_root, scores_record))
    checks["archive_verified"] = bool(archive.verify_archive(
        archive_root, expected_digests={(SEASON, WEEK): lock_sha}))
    checks["evidence_manifest_verified"] = bool(
        evidence.verify_manifest_against_store(store_root, manifest, cutoff_utc=cutoff_s))

    summary = dict(
        status="PASS" if all(checks.values()) else "FAIL",
        warning="SYNTHETIC REHEARSAL ONLY. NOT A REAL 2026 PREDICTION, LOCK OR GRADE. NO BET.",
        season=SEASON, week=WEEK,
        synthetic_clock=dict(cutoff_utc=cutoff_s, lock_utc=lock_s,
                             scores_capture_utc=score_s, graded_at_utc=graded_s),
        lock=dict(lock_path=written["lock_path"], lock_sha256=lock_sha,
                  manifest=written["manifest_record"]),
        evidence=dict(manifest_sha256=manifest["manifest_sha256"],
                      captured_classes=manifest["captured_classes"],
                      missing_classes=manifest["missing_classes"],
                      records=len(manifest["entries"]),
                      collector_rejected=manifest["rejected"],
                      collector_owned_timestamps=True,
                      independent_custody=False),
        anchor=dict(scheme=anchor_result["scheme"],
                    independent=anchor_result["independent"],
                    verified=anchor_result["verified"],
                    repository=anchor_result["repository"],
                    reviewer=anchor_result["reviewer"],
                    comment_id=anchor_result["comment_id"],
                    server_created_at_utc=anchor_result["server_created_at_utc"],
                    note="Synthetic mock reviewer for rehearsal; not a real receipt."),
        grade=dict(grade_sha256=graded["grade_sha256"],
                   metrics=graded["grade"]["metrics"],
                   comparative=graded["grade"]["comparative"],
                   executable_odds_verified=False,
                   clv="unavailable"),
        checks=checks,
        status_note="No real archive, evidence or score was written outside this synthetic directory." if persistent else "Temporary synthetic directory cleaned up.",
    )
    if persistent:
        (base / "evidence_manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        (base / "synthetic_feature_snapshot.json").write_text(
            json.dumps(feature_snapshot, indent=2, sort_keys=True) + "\n")
        (base / "anchor_receipt.json").write_text(
            json.dumps(receipt, indent=2, sort_keys=True) + "\n")
        (base / "anchor_verification.json").write_text(
            json.dumps(anchor_result, indent=2, sort_keys=True) + "\n")
        (base / "anchor_mock_responses.json").write_text(
            json.dumps(mock_responses, indent=2, sort_keys=True) + "\n")
        (base / "synthetic_scores_snapshot.json").write_text(
            json.dumps(dict(warning="SYNTHETIC REHEARSAL ONLY", scores=synthetic_scores),
                       indent=2, sort_keys=True) + "\n")
        (base / "rehearsal_summary.json").write_text(
            json.dumps(summary, indent=2, sort_keys=True) + "\n")
        summary["artifacts_dir"] = str(base)
    return summary


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--out")
    a = p.parse_args()
    print(json.dumps(run_rehearsal(Path(a.out) if a.out else None), indent=2, sort_keys=True))
