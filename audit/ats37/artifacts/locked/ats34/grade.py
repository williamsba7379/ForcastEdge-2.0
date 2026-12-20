"""Isolated automatic grading and secondary comparative reporting for ATS 3.4.

Grading only runs after final scores are captured after all lock games and the
completion buffer. All outputs are research only, NO BET, and never touch the
locked 2027 primary validation.
"""
import csv
import io
import json
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

import spread
from ats3.report import stats
from ats34 import archive
from ats34.collector import load_manifest, verify_capture, verify_chain
from ats34.models import BASELINE_MODEL, MODES, SECONDARY_CHALLENGERS, SECONDARY_MODELS
from ats34.protocol import DEFAULT_COMPLETION_BUFFER_MINUTES, parse_utc

VERSION = "ats34-grade-1.0"


class ScoreError(ValueError):
    pass


class DuplicateGradeError(archive.ArchiveError):
    pass


def grade_pick(side, p, q, margin):
    if side == "PASS":
        return dict(result="pass", units=0.0, price=None, handicap=None, confidence=None)
    if side not in ("HOME", "AWAY"):
        raise ScoreError("invalid side " + str(side))
    if q is None or p is None:
        raise ScoreError("a pick requires a quote and probability")
    line, hp, ap = q
    result, units = spread.grade(
        dict(home_handicap=-line, home_price=hp, away_price=ap, final_margin=margin),
        side,
    )
    confidence = float(p) if side == "HOME" else 1.0 - float(p)
    return dict(result=result, units=float(units),
                price=hp if side == "HOME" else ap,
                handicap=-line if side == "HOME" else line,
                confidence=confidence)


def read_scores_capture(store_root, record, season, week):
    store_root = Path(store_root)
    chain = verify_chain(store_root)
    records = {r["record_sha256"]: r for r in load_manifest(store_root)}
    found = records.get(record.get("record_sha256"))
    if found is None:
        raise ScoreError("score capture record is not in the collector chain")
    if found != record:
        raise ScoreError("score capture record does not match collector store")
    verify_capture(store_root, record)
    if not (200 <= int(record.get("http_status", 0)) < 300):
        raise ScoreError("score capture is not a successful source response")
    body = (store_root / record["snapshot_path"]).read_bytes()
    scores = {}
    source_id = record.get("source_id")
    if source_id == "nfldata_games_raw":
        text = body.decode("utf-8-sig")
        prefix = f"{int(season)}_{int(week):02d}_"
        for row in csv.DictReader(io.StringIO(text)):
            gid = row.get("game_id") or row.get("game") or ""
            if not gid.startswith(prefix):
                continue
            hs, as_ = row.get("home_score"), row.get("away_score")
            if hs in (None, "") or as_ in (None, ""):
                continue
            if gid in scores:
                raise ScoreError("duplicate score game " + gid)
            try:
                scores[gid] = (int(float(hs)), int(float(as_)))
            except (TypeError, ValueError):
                raise ScoreError("invalid final score for " + gid)
    else:
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ScoreError("invalid scores snapshot JSON: " + str(exc))
        raw = payload.get("scores", payload) if isinstance(payload, dict) else None
        if not isinstance(raw, dict):
            raise ScoreError("scores snapshot must hold a game mapping")
        for gid, val in raw.items():
            if not isinstance(gid, str) or not isinstance(val, dict):
                raise ScoreError("invalid score row")
            if "home" in val and "away" in val:
                hs, as_ = val["home"], val["away"]
            elif "home_score" in val and "away_score" in val:
                hs, as_ = val["home_score"], val["away_score"]
            else:
                raise ScoreError("score row missing home/away")
            try:
                scores[gid] = (int(hs), int(as_))
            except (TypeError, ValueError):
                raise ScoreError("invalid final score for " + gid)
    meta = dict(source_id=source_id, record_sha256=record["record_sha256"],
                sha256=record["sha256"], bytes=record["bytes"],
                retrieved_at_utc=record["retrieved_at_utc"],
                requested_at_utc=record.get("requested_at_utc"),
                chain_head_sha256=chain["head_sha256"])
    return scores, meta


def _metrics(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row["model"], row["mode"]].append(row)
    out = []
    for model in SECONDARY_MODELS:
        for mode in MODES:
            out.append(dict(model=model, mode=mode, status="NO BET",
                            **stats(groups[model, mode])))
    return out


def build_grade(payload, lock_sha256, scores, scores_meta, graded_at_utc,
                completion_buffer_minutes=DEFAULT_COMPLETION_BUFFER_MINUTES):
    season, week = int(payload["season"]), int(payload["week"])
    if season >= 2027:
        raise ScoreError("ATS 3.4 must not grade 2027 or later")
    games = {g["game_id"]: g for g in payload["games"]}
    last_kick = max(parse_utc(g["kickoff_utc"]) for g in payload["games"])
    retrieved = parse_utc(scores_meta["retrieved_at_utc"])
    earliest = last_kick + timedelta(minutes=completion_buffer_minutes)
    if retrieved < earliest:
        raise ScoreError("final scores captured before all games complete with completion buffer")
    graded = parse_utc(graded_at_utc)
    if graded < retrieved:
        raise ScoreError("grading time before scores capture")
    missing = [gid for gid in games if gid not in scores]
    if missing:
        raise ScoreError("missing final score for: " + ",".join(sorted(missing)))
    rows = []
    for pred in payload["predictions"]:
        gid = pred["game_id"]
        g = games[gid]
        hs, as_ = scores[gid]
        g = games[gid]
        margin = int(hs) - int(as_)
        q = (float(g["market_line"]), float(g["home_price"]), float(g["away_price"]))
        gd = grade_pick(pred["side"], pred["p"], q, margin)
        rows.append(dict(
            game=gid, model=pred["model"], mode=pred["mode"],
            p=pred["p"], side=pred["side"], status="NO BET",
            season=season, kick=g["kickoff_utc"], sample="Wednesday",
            **gd,
        ))
    rows.sort(key=lambda r: (r["kick"], r["model"], r["mode"], r["game"]))
    metrics = _metrics(rows)
    by = {(r["model"], r["mode"], r["game"]): r for r in rows}
    comparative = []
    game_ids = sorted(games)
    for model in SECONDARY_CHALLENGERS:
        for mode in MODES:
            matched = [gid for gid in game_ids
                       if by[model, mode, gid]["p"] is not None
                       and by[BASELINE_MODEL, mode, gid]["p"] is not None]
            delta_units = sum(by[model, mode, gid]["units"] - by[BASELINE_MODEL, mode, gid]["units"]
                              for gid in matched)
            both_picks = sum(1 for gid in matched
                             if by[model, mode, gid]["side"] != "PASS"
                             and by[BASELINE_MODEL, mode, gid]["side"] != "PASS")
            diffs = []
            for gid in matched:
                a, b = by[model, mode, gid], by[BASELINE_MODEL, mode, gid]
                if a["result"] in ("win", "loss") and b["result"] in ("win", "loss"):
                    ya = 1.0 if a["result"] == "win" else 0.0
                    yb = 1.0 if b["result"] == "win" else 0.0
                    diffs.append((a["confidence"] - ya) ** 2 - (b["confidence"] - yb) ** 2)
            comparative.append(dict(
                model=model, baseline=BASELINE_MODEL, mode=mode,
                matched_games=len(matched), both_picks=both_picks,
                delta_units=round(float(delta_units), 6),
                delta_brier=(round(float(sum(diffs) / len(diffs)), 8) if diffs else None),
                decided_matched=len(diffs),
                research_label="secondary_research_only",
                can_promote=False,
                status="NO BET",
            ))
    return dict(
        version=VERSION,
        season=season,
        week=week,
        lock_sha256=lock_sha256,
        status="NO BET",
        graded_at_utc=graded_at_utc,
        completion_buffer_minutes=completion_buffer_minutes,
        scores_meta=scores_meta,
        results=rows,
        metrics=metrics,
        comparative=comparative,
        primary_validation_untouched=True,
        no_2027=True,
        executable_odds_verified=False,
        clv="unavailable",
        note="Research only. NO BET. Secondary comparisons cannot promote a model. CLV is unavailable; no executable multi-book quotes are claimed.",
    )


def grade_archive(root, season, week, store_root, scores_record, graded_at_utc,
                  expected_lock_sha256=None,
                  completion_buffer_minutes=DEFAULT_COMPLETION_BUFFER_MINUTES):
    root = Path(root)
    expected = None
    if expected_lock_sha256 is not None:
        expected = {(int(season), int(week)): expected_lock_sha256}
    archive.verify_archive(root, expected_digests=expected)
    payload, lock_sha = archive.load_lock(root, season, week, expected_digest=expected_lock_sha256)
    scores, scores_meta = read_scores_capture(store_root, scores_record, season, week)
    grade = build_grade(payload, lock_sha, scores, scores_meta, graded_at_utc,
                        completion_buffer_minutes=completion_buffer_minutes)
    path = root / str(int(season)) / f"week-{int(week):02d}" / "grade.json"
    if path.exists():
        raise DuplicateGradeError("duplicate grade rejected; first grade is immutable")
    text = archive.canonical_json_bytes(grade).decode("utf-8") + "\n"
    try:
        with path.open("x", encoding="utf-8") as f:
            f.write(text)
            f.flush()
    except FileExistsError:
        raise DuplicateGradeError("duplicate grade rejected; first grade is immutable")
    return dict(grade=grade, grade_path=str(path),
                grade_sha256=archive.sha256_file(path))


def verify_grade(root, season, week, store_root, scores_record):
    root = Path(root)
    path = root / str(int(season)) / f"week-{int(week):02d}" / "grade.json"
    if not path.exists():
        raise archive.ArchiveError("grade file missing")
    saved = json.loads(path.read_text())
    payload, lock_sha = archive.load_lock(root, season, week,
                                          expected_digest=saved.get("lock_sha256"))
    scores, scores_meta = read_scores_capture(store_root, scores_record, season, week)
    recomputed = build_grade(payload, lock_sha, scores, scores_meta,
                             graded_at_utc=saved["graded_at_utc"],
                             completion_buffer_minutes=saved.get(
                                 "completion_buffer_minutes",
                                 DEFAULT_COMPLETION_BUFFER_MINUTES))
    if recomputed != saved:
        raise archive.IntegrityError("grade file does not match recomputed grading")
    return True
