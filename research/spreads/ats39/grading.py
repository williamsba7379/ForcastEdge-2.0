"""Historical and prospective grading for ATS 3.9 frozen football outputs.

Rules copied unchanged from locked ATS 2/3.3/3.7 grading:
- cover = (home_score - away_score) - frozen market_line
- HOME delta = cover; AWAY delta = -cover
- delta == 0 is a push, refunded
- one unit per pick; win payout = 100/abs(price) for negative price,
  price/100 for positive price; loss = -1
- Brier on decided picks only, pushes excluded
- matched five-model comparisons require all five full decisions to exist,
  not be PASS, and not be pushes
- missing predictions/markets/finals are excluded and counted, never backfilled
- Path remains separate research and never enters the locked four-model file
"""
import argparse
import json
import math
from pathlib import Path

from .protocol import (
    ALL_MODELS,
    COMPLETION_BUFFER_MINUTES,
    GRADE_VERSION,
    MODELS,
    MODES,
    PATH_MODEL,
    REPORT_VERSION,
    SEASON,
    STATUS_NO_BET,
    WEEKS,
    cutoff_utc,
    parse_utc,
    zulu,
)
from .schema import SchemaError, validate_frozen_output

Z95 = 1.959963984540054


class GradeError(ValueError):
    pass


def wilson_interval(wins, n):
    """Wilson 95% score interval for a binomial rate. None when n == 0."""
    if n <= 0:
        return None
    p = wins / n
    z2 = Z95 * Z95
    denom = 1.0 + z2 / n
    center = (p + z2 / (2.0 * n)) / denom
    half = Z95 * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n)) / n) / denom
    return [max(0.0, center - half), min(1.0, center + half)]


def payout_for_price(price):
    price = float(price)
    return 100.0 / abs(price) if price < 0 else price / 100.0


def pick_outcome(side, p, market, cover):
    """Return (result, units, decided, confidence, brier) for one row."""
    if market["market_status"] != "ok":
        return "missing_market", 0.0, False, None, None
    if p is None or side == "MISSING":
        return "missing_prediction", 0.0, False, None, None
    if side == "PASS":
        return "pass", 0.0, False, None, None
    price = market["home_price"] if side == "HOME" else market["away_price"]
    delta = cover if side == "HOME" else -cover
    if delta == 0:
        return "push", 0.0, False, None, None
    confidence = p if side == "HOME" else 1.0 - p
    if delta > 0:
        brier = (confidence - 1.0) ** 2
        return "win", payout_for_price(price), True, confidence, brier
    brier = confidence ** 2
    return "loss", -1.0, True, confidence, brier


def _validate_finals_week(finals_doc, bundle, week_finals):
    """Validate a week final-score capture. Return game_id -> final map."""
    if not isinstance(finals_doc, dict):
        raise GradeError("finals document must be an object")
    if finals_doc.get("season") != bundle["season"]:
        raise GradeError("finals season mismatch")
    if finals_doc.get("no_2027") is not True:
        raise GradeError("finals must declare no_2027=true")
    if week_finals is None or not isinstance(week_finals, dict):
        raise GradeError("finals missing for Week " + str(bundle["week"]))
    captured = parse_utc(week_finals.get("captured_at_utc"))
    if not isinstance(week_finals.get("games"), list):
        raise GradeError("finals.games must be a list")
    by_id = {}
    for row in week_finals["games"]:
        if not isinstance(row, dict):
            raise GradeError("final game row must be an object")
        gid = row.get("game_id")
        if not isinstance(gid, str) or gid.startswith("2027_"):
            raise GradeError("invalid or 2027 final game_id: " + str(gid))
        if gid in by_id:
            raise GradeError("duplicate final game_id: " + gid)
        if row.get("status") != "final":
            raise GradeError("game is not final: " + gid)
        hs, as_ = row.get("home_score"), row.get("away_score")
        if isinstance(hs, bool) or isinstance(as_, bool) or not isinstance(hs, int) or not isinstance(as_, int):
            raise GradeError("final scores must be integers: " + gid)
        if hs < 0 or as_ < 0:
            raise GradeError("final scores must be non-negative: " + gid)
        by_id[gid] = {"home_score": hs, "away_score": as_}
    expected = {g["game_id"] for g in bundle["games"]}
    if set(by_id) != expected:
        raise GradeError("final scores must cover the 16 frozen games exactly once")
    last_kick = max(parse_utc(g["kickoff_utc"]) for g in bundle["games"])
    earliest = parse_utc(last_kick) + __import__("datetime").timedelta(minutes=COMPLETION_BUFFER_MINUTES)
    if captured < earliest:
        raise GradeError("final-score capture is earlier than last kickoff plus 195 minutes")
    if captured < cutoff_utc(bundle["season"], bundle["week"]):
        raise GradeError("final-score capture cannot precede the frozen cutoff")
    return by_id, captured


def evaluate_week(bundle, finals_by_id):
    """Evaluate one schema-valid frozen bundle with complete finals."""
    games_by_id = {g["game_id"]: g for g in bundle["games"]}
    records = []
    by_game = {gid: {"game_id": gid, "models": {}} for gid in games_by_id}
    # Core predictions first; Path stays separate in file but is joined only for
    # descriptive five-model matched outcomes.
    for scope, rows in (("core", bundle["predictions"]), ("path", bundle["path_predictions"])):
        for row in rows:
            gid, model, mode = row["game_id"], row["model"], row["mode"]
            game = games_by_id[gid]
            final = finals_by_id[gid]
            market = {
                "market_status": game["market_status"],
                "market_line": game["market_line"],
                "home_price": game["home_price"],
                "away_price": game["away_price"],
            }
            cover = None
            if game["market_status"] == "ok":
                cover = (final["home_score"] - final["away_score"]) - float(game["market_line"])
            result, units, decided, confidence, brier = pick_outcome(
                row["side"], row["p"], market, cover)
            rec = {
                "game_id": gid, "week": bundle["week"], "model": model, "mode": mode,
                "scope": scope, "p": row["p"], "side": row["side"],
                "market_status": game["market_status"],
                "market_line": game["market_line"],
                "home_price": game["home_price"], "away_price": game["away_price"],
                "home_score": final["home_score"], "away_score": final["away_score"],
                "cover": cover, "result": result, "units": units,
                "decided": decided, "confidence": confidence, "brier": brier,
                "status": STATUS_NO_BET,
            }
            records.append(rec)
            by_game[gid]["models"][(model, mode)] = rec
    return {
        "version": "ats39-week-evaluation-1.0",
        "season": bundle["season"], "week": bundle["week"],
        "status": STATUS_NO_BET,
        "synthetic_only": bundle["synthetic_only"],
        "records": records,
        "by_game": by_game,
        "game_order": sorted(games_by_id),
        "games_by_id": games_by_id,
    }


def _summarize_metrics(records, models):
    out = {}
    for model in models:
        for mode in MODES:
            subset = [r for r in records if r["model"] == model and r["mode"] == mode]
            wins = sum(1 for r in subset if r["result"] == "win")
            losses = sum(1 for r in subset if r["result"] == "loss")
            pushes = sum(1 for r in subset if r["result"] == "push")
            picks = wins + losses + pushes
            decided = wins + losses
            units = sum(r["units"] for r in subset if r["result"] in ("win", "loss"))
            brier_rows = [r["brier"] for r in subset if r["brier"] is not None]
            out.setdefault(model, {})[mode] = {
                "rows": len(subset),
                "picks": picks,
                "wins": wins,
                "losses": losses,
                "pushes": pushes,
                "decided": decided,
                "units": round(units, 6),
                "roi_pct": round(100.0 * units / picks, 6) if picks else None,
                "brier": round(sum(brier_rows) / len(brier_rows), 9) if brier_rows else None,
                "coverage_pct": round(100.0 * picks / len(subset), 6) if subset else None,
                "missing_prediction_rows": sum(1 for r in subset if r["result"] == "missing_prediction"),
                "missing_market_rows": sum(1 for r in subset if r["result"] == "missing_market"),
                "pass_rows": sum(1 for r in subset if r["result"] == "pass"),
            }
    return out


def _matched_summary(eval_week, pressure_by_game):
    """Build five-model matched rows and descriptive observations for one week."""
    matched = []
    excluded = {"incomplete_full": 0, "push": 0, "market_missing": 0}
    for gid in eval_week["game_order"]:
        game = eval_week["games_by_id"][gid]
        if game["market_status"] != "ok":
            excluded["market_missing"] += 1
            continue
        rows = {}
        incomplete = False
        for model in ALL_MODELS:
            rec = eval_week["by_game"][gid]["models"].get((model, "full"))
            if rec is None or rec["p"] is None or rec["side"] not in ("HOME", "AWAY"):
                incomplete = True
                break
            rows[model] = rec
        if incomplete:
            excluded["incomplete_full"] += 1
            continue
        if any(rec["result"] == "push" for rec in rows.values()):
            excluded["push"] += 1
            continue
        if any(rec["result"] not in ("win", "loss") for rec in rows.values()):
            excluded["incomplete_full"] += 1
            continue
        wins = sum(1 for rec in rows.values() if rec["result"] == "win")
        pressure = pressure_by_game[gid]
        matched.append({
            "game_id": gid, "week": eval_week["week"],
            "abs_line": abs(float(game["market_line"])),
            "spread_le3": abs(float(game["market_line"])) <= 3.0,
            "wins_count": wins,
            "shared_loss": wins == 0,
            "unique_trenches_win": wins == 1 and rows["market_trenches"]["result"] == "win",
            "unique_path_win": wins == 1 and rows["path"]["result"] == "win",
            "pressure_status": pressure["status"],
            "abs_pressure": pressure["abs_pressure"],
            "pressure_missing_reason": pressure.get("missing_reason"),
        })
    return matched, excluded


def _describe_matched(matched, excluded):
    n_games = len(matched)
    pressure_ok = [m for m in matched if m["pressure_status"] == "ok" and m["abs_pressure"] is not None]
    ut = [m for m in pressure_ok if m["unique_trenches_win"]]
    other_t = [m for m in pressure_ok if not m["unique_trenches_win"]]
    if ut and other_t:
        mean_ut = sum(m["abs_pressure"] for m in ut) / len(ut)
        mean_other = sum(m["abs_pressure"] for m in other_t) / len(other_t)
        pressure_diff = mean_ut - mean_other
    else:
        mean_ut = sum(m["abs_pressure"] for m in ut) / len(ut) if ut else None
        mean_other = sum(m["abs_pressure"] for m in other_t) / len(other_t) if other_t else None
        pressure_diff = None
    pressure_observation = {
        "definition": "mean absolute 16-game defensive-pressure feature among unique Market Trenches wins minus other matched games",
        "n_matched": n_games,
        "n_unique_trenches_wins": len(ut),
        "n_other_matched": len(other_t),
        "mean_abs_pressure_unique_trenches_wins": mean_ut,
        "mean_abs_pressure_other": mean_other,
        "difference": pressure_diff,
        "difference_defined": pressure_diff is not None,
        "matched_pressure_missing": sum(1 for m in matched if m["pressure_status"] != "ok"),
        "matched_pressure_missing_games": [m["game_id"] for m in matched if m["pressure_status"] != "ok"],
    }
    le3 = [m for m in matched if m["spread_le3"]]
    gt3 = [m for m in matched if not m["spread_le3"]]
    le3_wins = sum(1 for m in le3 if m["unique_path_win"])
    gt3_wins = sum(1 for m in gt3 if m["unique_path_win"])
    r_le3 = le3_wins / len(le3) if le3 else None
    r_gt3 = gt3_wins / len(gt3) if gt3 else None
    path_observation = {
        "definition": "unique Path win rate at abs spread <=3 minus >3 among five-model matched games",
        "n_matched": n_games,
        "le3_n": len(le3),
        "le3_unique_path_wins": le3_wins,
        "le3_rate": r_le3,
        "le3_wilson_95": wilson_interval(le3_wins, len(le3)),
        "gt3_n": len(gt3),
        "gt3_unique_path_wins": gt3_wins,
        "gt3_rate": r_gt3,
        "gt3_wilson_95": wilson_interval(gt3_wins, len(gt3)),
        "difference": (r_le3 - r_gt3) if r_le3 is not None and r_gt3 is not None else None,
        "difference_defined": r_le3 is not None and r_gt3 is not None,
    }
    return {
        "counts": {
            "matched_games": n_games,
            "shared_losses": sum(1 for m in matched if m["shared_loss"]),
            "all_wins": sum(1 for m in matched if m["wins_count"] == 5),
            "unique_trenches_wins": sum(1 for m in matched if m["unique_trenches_win"]),
            "unique_path_wins": sum(1 for m in matched if m["unique_path_win"]),
            "excluded_incomplete_full": excluded["incomplete_full"],
            "excluded_push": excluded["push"],
            "excluded_market_missing": excluded["market_missing"],
            "matched_pressure_missing": pressure_observation["matched_pressure_missing"],
        },
        "matched_games": matched,
        "primary_observations": {
            "pressure_unique_trenches_vs_others": pressure_observation,
            "path_unique_win_rate_spread_le3_vs_gt3": path_observation,
            "no_confirmatory_claim": True,
            "max_total_games": 32,
        },
    }


def _summarize_week_bundle(bundle, eval_week):
    pressure_by_game = {g["game_id"]: g["pressure"] for g in bundle["games"]}
    metrics = _summarize_metrics(eval_week["records"], MODELS)
    path_metrics = _summarize_metrics(eval_week["records"], (PATH_MODEL,))[PATH_MODEL]
    matched_rows, excluded = _matched_summary(eval_week, pressure_by_game)
    matched_summary = _describe_matched(matched_rows, excluded)
    missing_counts = {
        "prediction_rows": sum(1 for r in eval_week["records"] if r["result"] == "missing_prediction"),
        "market_rows": sum(1 for r in eval_week["records"] if r["result"] == "missing_market"),
        "bundle_missing": bundle["missing"]["counts"],
    }
    return {
        "week": bundle["week"],
        "season": bundle["season"],
        "status": STATUS_NO_BET,
        "synthetic_only": bundle["synthetic_only"],
        "game_count": len(bundle["games"]),
        "model_metrics": metrics,
        "path_research_metrics": path_metrics,
        "matched": matched_summary,
        "missing_counts": missing_counts,
        "no_confirmatory_claim": True,
        "path_separate": True,
    }


def combine_evaluations(items):
    """Combine [(bundle, eval_week)] across weeks into a combined report."""
    all_records = []
    all_matched = []
    excluded = {"incomplete_full": 0, "push": 0, "market_missing": 0}
    weeks_detail = []
    for bundle, ev in items:
        weeks_detail.append(_summarize_week_bundle(bundle, ev))
        all_records.extend(ev["records"])
        pressure_by_game = {g["game_id"]: g["pressure"] for g in bundle["games"]}
        matched, exc = _matched_summary(ev, pressure_by_game)
        all_matched.extend(matched)
        for k in excluded:
            excluded[k] += exc[k]
    metrics = _summarize_metrics(all_records, MODELS)
    path_metrics = _summarize_metrics(all_records, (PATH_MODEL,))[PATH_MODEL]
    combined_matched = _describe_matched(all_matched, excluded)
    combined_matched["week_breakdown"] = [
        {"week": w["week"], "matched": w["matched"]["primary_observations"],
         "counts": w["matched"]["counts"]} for w in weeks_detail
    ]
    return {
        "weeks": [b["week"] for b, _ in items],
        "weeks_detail": weeks_detail,
        "combined": {
            "season": items[0][0]["season"],
            "status": STATUS_NO_BET,
            "synthetic_only": any(b["synthetic_only"] for b, _ in items),
            "records": len(all_records),
            "model_metrics": metrics,
            "path_research_metrics": path_metrics,
            "matched": combined_matched,
            "missing_counts": {
                "missing_prediction_rows": sum(
                    1 for r in all_records if r["result"] == "missing_prediction"),
                "missing_market_rows": sum(
                    1 for r in all_records if r["result"] == "missing_market"),
            },
            "no_confirmatory_claim": True,
            "path_separate": True,
        },
    }


def grade_bundles(bundle_paths, finals_doc, graded_at_utc, now_utc=None):
    """Grade one or more captured week bundles with a combined finals document."""
    if not isinstance(bundle_paths, (list, tuple)) or not bundle_paths:
        raise GradeError("at least one frozen bundle is required")
    graded = parse_utc(graded_at_utc)
    now = parse_utc(now_utc) if now_utc is not None else graded
    if graded > now:
        raise GradeError("graded_at_utc cannot be after now_utc")
    if not isinstance(finals_doc, dict):
        raise GradeError("finals document must be an object")
    if finals_doc.get("version") != "ats39-final-scores-1.0":
        raise GradeError("finals version must be ats39-final-scores-1.0")
    if finals_doc.get("season") != SEASON:
        raise GradeError("finals season must be 2026 only")
    if finals_doc.get("no_2027") is not True:
        raise GradeError("finals must declare no_2027=true")
    week_finals = finals_doc.get("weeks")
    if not isinstance(week_finals, dict):
        raise GradeError("finals.weeks must be an object keyed by week")
    items = []
    bundles = []
    all_records = []
    for bp in bundle_paths:
        try:
            bundle = json.loads(Path(bp).read_text(encoding="utf-8"))
            validate_frozen_output(bundle)
        except (OSError, json.JSONDecodeError, SchemaError) as exc:
            raise GradeError("invalid frozen bundle " + str(bp) + ": " + str(exc)) from exc
        if bundle["season"] != finals_doc["season"]:
            raise GradeError("bundle/finals season mismatch")
        wkey = str(bundle["week"])
        by_id, captured = _validate_finals_week(finals_doc, bundle, week_finals.get(wkey))
        if graded < captured:
            raise GradeError("graded_at_utc cannot precede final-score capture time")
        ev = evaluate_week(bundle, by_id)
        items.append((bundle, ev))
        bundles.append(bundle)
        all_records.extend(ev["records"])
    combined = combine_evaluations(items)
    doc = {
        "version": GRADE_VERSION,
        "status": STATUS_NO_BET,
        "research_only": True,
        "season": SEASON,
        "weeks": combined["weeks"],
        "graded_at_utc": zulu(graded),
        "now_utc": zulu(now),
        "synthetic_only": any(b["synthetic_only"] for b in bundles),
        "no_2027": True,
        "primary_validation_untouched": True,
        "original_2027_protocol_preserved": True,
        "path_separate": True,
        "no_model_training_performed": True,
        "no_confirmatory_claims": True,
        "weeks_detail": combined["weeks_detail"],
        "combined": combined["combined"],
        "records": all_records,
    }
    report = {
        "version": REPORT_VERSION,
        "status": STATUS_NO_BET,
        "research_only": True,
        "season": SEASON,
        "weeks": combined["weeks"],
        "graded_at_utc": zulu(graded),
        "synthetic_only": doc["synthetic_only"],
        "no_2027": True,
        "primary_validation_untouched": True,
        "original_2027_protocol_preserved": True,
        "path_separate": True,
        "no_model_training_performed": True,
        "no_confirmatory_claims": True,
        "weeks_detail": combined["weeks_detail"],
        "combined": combined["combined"],
    }
    return doc, report


def main(argv=None):
    p = argparse.ArgumentParser(description="ATS 3.9 grading and descriptive reporting (NO BET)")
    p.add_argument("--bundles", nargs="+", required=True,
                   help="paths to frozen_output.json captured bundles")
    p.add_argument("--finals", required=True, help="combined final-scores JSON after all finals")
    p.add_argument("--graded-at", required=True, help="ISO UTC grading timestamp after finals")
    p.add_argument("--now", help="synthetic rehearsal clock override only")
    p.add_argument("--synthetic", action="store_true", help="mark synthetic rehearsal; not real evidence")
    p.add_argument("--out-dir", required=True)
    a = p.parse_args(argv)
    if a.now is not None and not a.synthetic:
        print(json.dumps({"status": "FAIL", "error": "clock override requires --synthetic"}, indent=2))
        return 2
    try:
        finals = json.loads(Path(a.finals).read_text(encoding="utf-8"))
        doc, report = grade_bundles(a.bundles, finals, a.graded_at, a.now)
    except (GradeError, SchemaError, ValueError, OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "FAIL", "error": str(exc)}, indent=2, sort_keys=True))
        return 2
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "grade.json").write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (out / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": "GRADED",
        "weeks": doc["weeks"],
        "synthetic_only": doc["synthetic_only"],
        "matched": doc["combined"]["matched"]["counts"],
        "primary_observations": doc["combined"]["matched"]["primary_observations"],
        "no_bet": "NO BET",
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
