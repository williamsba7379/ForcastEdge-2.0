"""Portable ATS 3.9 reproduction builder for reviewed Week 16 feature rows.

Research only. NO BET. This is the portable replacement for the historical
ATS 3.7 provenance builder. It:
- resolves market snapshots, commit metadata, raw stats and captures relative
  to the evidence package root (no absolute workspace dependency);
- takes the locked code repository path explicitly with --spreads-dir;
- refuses market inputs outside the package root so generated provenance paths
  stay package-relative;
- imports only locked ATS 3.1-3.4 functions and never fabricates values.
"""
import argparse
import csv
import hashlib
import json
import math
import sys
from datetime import date, datetime, timezone
from pathlib import Path


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_csv(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def read_jsonl(path):
    return [json.loads(x) for x in Path(path).read_text().splitlines() if x.strip()]


def finite(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def load_commit_metadata(path):
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(doc, list):
        if not doc:
            raise SystemExit("empty commit metadata list: " + str(path))
        return doc[0]
    if isinstance(doc, dict):
        return doc
    raise SystemExit("invalid commit metadata: " + str(path))


def package_relative(package_root, path, label):
    root = Path(package_root).resolve()
    target = Path(path).resolve()
    try:
        rel = target.relative_to(root).as_posix()
    except ValueError as exc:
        raise SystemExit(label + " must be inside package root for portable provenance: " + str(path)) from exc
    return rel


def main():
    p = argparse.ArgumentParser(description="Portable reviewed feature builder (NO BET)")
    p.add_argument("--package-root", default=None)
    p.add_argument("--spreads-dir", required=True)
    p.add_argument("--readiness", default=None)
    p.add_argument("--monday", default=None)
    p.add_argument("--early", default=None)
    p.add_argument("--late", default=None)
    p.add_argument("--monday-meta", default=None)
    p.add_argument("--early-meta", default=None)
    p.add_argument("--raw-stats", default=None)
    p.add_argument("--store", default=None)
    p.add_argument("--out", required=True)
    p.add_argument("--provenance-out", required=True)
    p.add_argument("--late-purpose", default="late_in_window_consensus")
    args = p.parse_args()

    package_root = (Path(args.package_root).resolve() if args.package_root
                    else Path(__file__).resolve().parents[2])
    provenance_in = json.loads(
        (package_root / "artifacts/work/feature_provenance.json").read_text(encoding="utf-8"))
    late_sha = provenance_in["market_snapshots"]["late"]["sha256"]
    monday_candidates = sorted((package_root / "artifacts/provenance").glob(
        "nfldata_games_monday_*.csv"))
    early_candidates = sorted((package_root / "artifacts/provenance").glob(
        "nfldata_games_early_*.csv"))
    if len(monday_candidates) != 1 or len(early_candidates) != 1:
        raise SystemExit("package must contain exactly one Monday and one early nfldata CSV")
    readiness_path = Path(args.readiness) if args.readiness else package_root / "artifacts/work/readiness.json"
    monday_path = Path(args.monday) if args.monday else monday_candidates[0]
    early_path = Path(args.early) if args.early else early_candidates[0]
    late_path = Path(args.late) if args.late else package_root / "artifacts/store/snapshots" / (late_sha + ".bin")
    monday_meta_path = Path(args.monday_meta) if args.monday_meta else package_root / "artifacts/provenance/nfldata_monday_commit.json"
    early_meta_path = Path(args.early_meta) if args.early_meta else package_root / "artifacts/provenance/nfldata_early_commit.json"
    raw_stats_path = Path(args.raw_stats) if args.raw_stats else package_root / "artifacts/provenance/raw_stats"
    store_path = Path(args.store) if args.store else package_root / "artifacts/store"

    spreads = Path(args.spreads_dir).resolve()
    if not spreads.is_dir():
        raise SystemExit("--spreads-dir does not exist: " + str(spreads))
    sys.path.insert(0, str(spreads))

    from ats3.models import quote, tilt  # noqa: E402
    from ats32.build_features import (  # noqa: E402
        load_qb_rows, load_team_rows, mean_block, qb_prior, team_prior,
    )
    from ats33.build_features import T1_KEYS, t1_features  # noqa: E402
    from ats33.models import FEATURE_BLOCKS  # noqa: E402
    from ats37 import week16_build  # noqa: E402

    readiness = json.loads(readiness_path.read_text(encoding="utf-8"))
    slate = readiness["week16_slate"]
    if len(slate) != 16:
        raise SystemExit("readiness must have 16 Week 16 games")

    monday_rows = {r["game_id"]: r for r in read_csv(monday_path)}
    early_rows = {r["game_id"]: r for r in read_csv(early_path)}
    late_rows = {r["game_id"]: r for r in read_csv(late_path)}
    store_records = read_jsonl(store_path / "captures.jsonl")
    late_records = [r for r in store_records if r.get("sha256") == late_sha]
    if not late_records:
        raise SystemExit("late snapshot is not in the packaged collector store: " + late_sha)
    late_record = late_records[-1]
    if late_record.get("source_id") != "nfldata_games_raw":
        raise SystemExit("late snapshot is not the packaged nfldata_games_raw capture")

    per_team = load_team_rows(raw_stats_path)
    per_qb = load_qb_rows(raw_stats_path)

    last_date = {}
    for r in late_rows.values():
        if r.get("season") != "2026" or r.get("game_type") != "REG":
            continue
        try:
            week = int(r.get("week", ""))
        except ValueError:
            continue
        if week >= 16:
            continue
        gd = date.fromisoformat(r["gameday"])
        for team in (r["home_team"], r["away_team"]):
            if team not in last_date or gd > last_date[team]:
                last_date[team] = gd

    rows = []
    provenance_games = []
    for g in sorted(slate, key=lambda x: x["game_id"]):
        gid = g["game_id"]
        home, away = g["home"], g["away"]
        for label, table in (("monday", monday_rows), ("early", early_rows), ("late", late_rows)):
            if gid not in table:
                raise SystemExit(label + " snapshot missing game " + gid)
        mr, er, lr = monday_rows[gid], early_rows[gid], late_rows[gid]
        if lr["home_team"] != home or lr["away_team"] != away:
            raise SystemExit("late snapshot teams differ for " + gid)
        if mr["home_team"] != home or mr["away_team"] != away:
            raise SystemExit("monday snapshot teams differ for " + gid)
        if er["home_team"] != home or er["away_team"] != away:
            raise SystemExit("early snapshot teams differ for " + gid)

        line, hp, ap = quote(lr["spread_line"], lr["home_spread_odds"], lr["away_spread_odds"])
        old, oh, oa = quote(er["spread_line"], er["home_spread_odds"], er["away_spread_odds"])
        initial, ih, ia = quote(mr["spread_line"], mr["home_spread_odds"], mr["away_spread_odds"])
        if not all(v is not None for v in (line, hp, ap, old, oh, oa, initial, ih, ia)):
            raise SystemExit("missing quote in market snapshots for " + gid)

        ms = g.get("market_snapshot", {})
        if (float(ms["spread_line"]) != float(line) or int(float(ms["home_spread_odds"])) != int(hp)
                or int(float(ms["away_spread_odds"])) != int(ap)):
            raise SystemExit("readiness market snapshot differs from live late snapshot for " + gid)

        H = mean_block(team_prior(per_team, home, 2026, 16), T1_KEYS)
        A = mean_block(team_prior(per_team, away, 2026, 16), T1_KEYS)
        trench = dict(
            ol_sack_rate_diff=(A["off_sack_rate"] - H["off_sack_rate"]) * 10.0,
            ol_sack_yards_diff=(A["off_sack_yards"] - H["off_sack_yards"]),
            ol_pass_epa_diff=(H["off_pass_epa"] - A["off_pass_epa"]) * 2.0,
            ol_rush_epa_diff=(H["off_rush_epa"] - A["off_rush_epa"]) * 2.0,
            ol_rush_yds_diff=(H["off_rush_yds"] - A["off_rush_yds"]) / 2.0,
            off_turnover_diff=(A["off_turnover"] - H["off_turnover"]) * 5.0,
            def_pressure_diff=(H["def_pressure"] - A["def_pressure"]) * 10.0,
            def_sack_diff=(H["def_sack"] - A["def_sack"]) * 10.0,
            def_tfl_diff=(H["def_tfl"] - A["def_tfl"]) * 5.0,
            def_takeaway_diff=(H["def_takeaway"] - A["def_takeaway"]) * 10.0,
            def_epa_diff=(H["def_epa"] - A["def_epa"]) * 5.0,
        )
        t1 = t1_features(H, A)

        hq_id = (mr.get("home_qb_id") or "").strip()
        aq_id = (mr.get("away_qb_id") or "").strip()
        if not hq_id or not aq_id:
            raise SystemExit("Monday listed QB missing for " + gid)
        qbh = qb_prior(per_qb, hq_id, 2026, 16)
        qba = qb_prior(per_qb, aq_id, 2026, 16)
        qb_pass_epa_diff = (qbh["pass_epa"] - qba["pass_epa"]) * 2.0

        gd = date.fromisoformat(lr["gameday"])
        if home not in last_date or away not in last_date:
            raise SystemExit("prior game date missing for rest diff: " + gid)
        home_rest_days = (gd - last_date[home]).days
        away_rest_days = (gd - last_date[away]).days
        rest_diff = (home_rest_days - away_rest_days) / 7.0

        shift = line - old
        juice = tilt(hp, ap) - tilt(oh, oa)
        crossed = sum(
            min(old, line) <= k <= max(old, line) and old != line
            for k in (-7, -3, 3, 7))
        movement = [line - old, juice, float(1 if shift > 0 else (-1 if shift < 0 else 0)) * crossed]
        path = [old - initial, tilt(oh, oa) - tilt(ih, ia)]
        trench_avg = (trench["ol_pass_epa_diff"] + trench["ol_rush_epa_diff"]
                      + trench["def_epa_diff"]) / 3.0
        agreement = {
            "t2_move_trench": shift * trench_avg,
            "t2_move_qb": shift * qb_pass_epa_diff,
            "t2_move_rest": shift * rest_diff,
            "t2_juice_trench": juice * trench_avg,
            "t2_move_joint": shift * (trench_avg + qb_pass_epa_diff + rest_diff) / 3.0,
        }
        core = [1.0, line / 7.0, tilt(hp, ap), float(abs(line) in (3, 7))]
        x = {
            "core": [float(v) for v in core],
            "movement": [float(v) for v in movement],
            "path": [float(v) for v in path],
            "disruption": [float(t1[k]) for k in FEATURE_BLOCKS["disruption"]],
            "agreement": [float(agreement[k]) for k in FEATURE_BLOCKS["agreement"]],
            "trenches": [float(trench[k]) for k in FEATURE_BLOCKS["trenches"]],
        }
        for block, vals in x.items():
            if not all(finite(v) for v in vals):
                raise SystemExit("non-finite feature %s for %s" % (block, gid))
        rows.append(dict(game=gid, q=[float(line), int(round(hp)), int(round(ap))], x=x))
        provenance_games.append(dict(
            game_id=gid, home=home, away=away,
            late_quote=dict(line=float(line), home_price=int(round(hp)), away_price=int(round(ap))),
            early_quote=dict(line=float(old), home_price=int(round(oh)), away_price=int(round(oa))),
            monday_quote=dict(line=float(initial), home_price=int(round(ih)), away_price=int(round(ia))),
            monday_qb=dict(home=hq_id, away=aq_id),
            rest_days=dict(home=home_rest_days, away=away_rest_days, rest_diff=rest_diff),
            prior_team_games_used=dict(
                home=len(team_prior(per_team, home, 2026, 16)[-16:]),
                away=len(team_prior(per_team, away, 2026, 16)[-16:])),
            prior_qb_games_used=dict(
                home=qbh.get("games", 0), away=qba.get("games", 0)),
        ))

    schedule = [dict(game_id=g["game_id"], home=g["home"], away=g["away"],
                     kickoff_utc=g["kickoff_utc"]) for g in slate]
    week16_build._feature_rows({"rows": rows}, schedule)

    monday_meta = load_commit_metadata(monday_meta_path)
    early_meta = load_commit_metadata(early_meta_path)
    raw_stats = []
    for path in sorted(raw_stats_path.glob("stats_*_week_*.csv.gz")):
        raw_stats.append(dict(file=path.name, sha256=sha256_file(path), bytes=path.stat().st_size))

    monday_rel = package_relative(package_root, monday_path, "Monday nfldata CSV")
    early_rel = package_relative(package_root, early_path, "early nfldata CSV")
    late_rel = package_relative(package_root, late_path, "late nfldata snapshot")
    provenance = dict(
        version="ats37-week16-feature-provenance-1.0",
        warning=("Reviewed reconstruction from the locked ATS 3.1-3.4 feature pipeline. "
                 "Research only. NO BET. Independent human evidence review is NOT_PERFORMED; "
                 "this file records deterministic derivation and historical reproduction checks."),
        generated_at_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
        development_commit="56172bc365918d6ad22f077d93dd3721d8e86c8e",
        locked_pipeline_code_sha256={name: sha256_file(spreads / name) for name in (
            "ats3/models.py", "ats31/models.py", "ats32/build_features.py",
            "ats33/build_features.py", "ats33/models.py", "ats34/models.py",
            "ats37/week16_build.py")},
        market_snapshots=dict(
            monday=dict(
                path=monday_rel, sha256=sha256_file(monday_path),
                bytes=monday_path.stat().st_size,
                commit_sha=monday_meta["sha"],
                commit_time_utc=monday_meta["commit"]["committer"]["date"],
                cutoff_utc="2026-12-21T16:00:00.000Z",
                note="Public nfldata commit snapshot before the window; used only for Path lead/prev features."),
            early=dict(
                path=early_rel, sha256=sha256_file(early_path),
                bytes=early_path.stat().st_size,
                commit_sha=early_meta["sha"],
                commit_time_utc=early_meta["commit"]["committer"]["date"],
                cutoff_utc="2026-12-22T14:59:59.000Z",
                note="Public nfldata commit snapshot inside the window; used for early quote."),
            late=dict(
                path=late_rel, sha256=late_sha,
                bytes=late_path.stat().st_size,
                source_id=late_record["source_id"], seq=late_record["seq"],
                retrieved_at_utc=late_record["retrieved_at_utc"],
                record_sha256=late_record["record_sha256"],
                purpose=args.late_purpose,
                note="Live in-window collector capture; used as late/current lock quote."),
        ),
        raw_stats=raw_stats,
        games=provenance_games,
        feature_rows_sha256=None,
        flags=dict(
            derived_from_locked_pipeline=True,
            no_fabricated_feature_values=True,
            in_window_evidence_for_late_quote=True,
            monday_snapshot_pre_window_only_for_path=True,
            independent_human_evidence_review=False,
            human_evidence_review_status="NOT_PERFORMED",
        ),
    )
    rows_doc = dict(
        version="ats37-week16-reviewed-feature-rows-1.0",
        warning=("Week 16 feature rows reconstructed from the locked pipeline with recorded provenance. "
                 "Research only. NO BET. Independent human evidence review is NOT_PERFORMED."),
        season=2026, week=16,
        rows=rows,
    )
    rows_doc["provenance_note"] = "See feature_provenance.json; row values match locked ATS 3.1-3.4 formulas."
    out_text = json.dumps(rows_doc, indent=2, sort_keys=True) + "\n"
    Path(args.out).write_text(out_text)
    provenance["feature_rows_sha256"] = hashlib.sha256(out_text.encode()).hexdigest()
    Path(args.provenance_out).write_text(json.dumps(provenance, indent=2, sort_keys=True) + "\n")
    print(json.dumps(dict(
        status="BUILT", games=len(rows),
        feature_rows_sha256=provenance["feature_rows_sha256"],
        monday_commit=monday_meta["sha"], early_commit=early_meta["sha"],
        late_capture_retrieved_at_utc=late_record["retrieved_at_utc"],
        late_snapshot_sha256=late_sha,
        market_paths_portable=True), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
