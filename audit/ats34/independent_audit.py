"""Independent audit for ForecastEdge Spreads ATS 3.4 infrastructure.

Does not import ats34 or any project module. Recomputes from package artifacts:
locked hashes and no-2027 rows, dev-copy hashes, collector hash chains,
evidence provenance, immutable archive integrity/deadline/schema, independent
grading and metrics, comparative deltas, synthetic custody anchor, live capture
chain, remaining-2026 feasibility and test log. Research only, NO BET.
"""
import csv
import hashlib
import json
import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ART = HERE / "artifacts"
REH = ART / "rehearsal"
OUT = HERE / "results"
OUT.mkdir(parents=True, exist_ok=True)

FIXED_MODELS = ("movement", "ats33_market_disruption",
                "ats33_market_agreement_only", "ats32_market_trenches")
BASELINE = "movement"
CHALLENGERS = ("ats33_market_disruption", "ats33_market_agreement_only",
               "ats32_market_trenches")
MODES = ("full", "select")
CLASSES = {"defensive_disruption", "injury", "market", "offensive_line", "qb", "weather"}
EVIDENCE_SOURCES = {
    "nfldata_games_commits", "nfldata_games_raw", "open_meteo_forecast",
    "nflverse_injuries_2026", "nflverse_depth_charts_2026",
    "nflverse_weekly_rosters_2026", "nflverse_stats_player_week_2026",
    "nflverse_stats_team_week_2026",
}
DEV_COMMIT = "e4e6d711e2917a074866b6de9b110f0ef2a97b7e"
BASE_DEV = "434cf2fbcebd22519654e0af0555f331185dc9c4"
BASE_AUDIT = "939f42496aa2c3bef4476bf1111b139c9a097902"
LIVE_HEAD = "2908488b40796a66ef63c017047641359ac8978739faa26ec6fe5a71bc5e34c1"
LOCKED = {
    "ats3/inputs.csv": "eb4b90802cc80072c4ab8fdbdf91d00107b3a787a4703705aa7ded005d97cb37",
    "ats3/scores.csv": "1a96abcedb1343f49a57bd0e04463d9a5742506eda1f061a44777af969bf626f",
    "ats3/sources.csv": "f29dcae83d43444da729f6e80c1607c490399e3c01a51aef34ba682b122c6339",
    "ats31/manifest.csv": "3fdce2b02e5d404f997a846cd0c8a2e14785984e80da8eacbe2b8dc3a436236b",
    "ats31/monday.csv": "3cd6b93de0bb7230e8fccdce313f7e580491775790ea7540bb64c85c8e4d4499",
    "ats31/pregame.csv": "9046ff50350bdcc8c983159c758dd456a751bc970789cd9702868d8f6ef21a39",
    "ats31/metrics.csv": "aed01e47a9f7a627b154f2ce460daf603a887d3f69b245f86ccc2869987efc5d",
    "ats31/paired.csv": "41619720cd5a8dd0df7db3172f86198a916c2b906cfae6549db908bb38d0899a",
    "ats31/models.py": "7584c0f76041e54065162ac9a4ba95ae7e03b0b2d07ea8bdbd6e4c63c858ca90",
    "ats31/protocol_2027.md": "9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26",
    "ats32/features.csv": "f83df853a7c1f647e911b8b9d22fd2e81c74caa6ca019f69b82b36ac04b49889",
    "ats32/weather_raw.jsonl.gz": "ffe99cc29978a4791ca38d15378f659d0cc50bfd84b30a5a60e4b192b415dd65",
    "ats32/reference/airports.csv": "c12105094b040c7b1223a33f79bbe7a15947282da50e6d773a0733a56227c30e",
    "ats33/features33.csv": "aaeae9cd35d590330c23ec38f66e25d5a961dd2966c3190eb1125e78dff2bec5",
    "ats33/PREREGISTRATION.md": "816020b7a69b3a1204bcc0752c21a05846eff4604fde648792212fba2eb91ea6",
    "ats33/source_manifest.json": "faff068bf86ef651c2d5746c48876adc2e63596b12cffd9ba94547b3bf90df9f",
    "ats33/report_summary.json": "790ef746ce2fe88b1956909eba1f12310f814f6ef71dd9376e8cdbb5ad438335",
}
CHECKS = {}


def ok(name, condition, detail=""):
    if not condition:
        raise AssertionError(name + (": " + detail if detail else ""))
    CHECKS[name] = True
    return True


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def canonical_hash(record, exclude="record_sha256"):
    body = {k: v for k, v in record.items() if k != exclude}
    return sha_bytes(json.dumps(body, sort_keys=True, separators=(",", ":")).encode())


def parse_utc(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def utc(value):
    return parse_utc(value)


def load(path):
    return json.loads(Path(path).read_text())


def load_csv(path):
    with Path(path).open(newline="") as f:
        return list(csv.DictReader(f))


def verify_record_chain(root, records, cutoff=None, evidence_only=False):
    prev = "0" * 64
    for i, rec in enumerate(records, 1):
        ok("chain_seq_" + str(i), rec["seq"] == i)
        ok("chain_prev_" + str(i), rec["prev_record_sha256"] == prev)
        computed = canonical_hash(rec)
        ok("chain_record_hash_" + str(i), computed == rec["record_sha256"])
        snap = Path(root) / rec["snapshot_path"]
        ok("chain_snapshot_" + str(i), snap.exists(), str(snap))
        data = snap.read_bytes()
        ok("chain_snapshot_sha_" + str(i), sha_bytes(data) == rec["sha256"])
        ok("chain_snapshot_bytes_" + str(i), len(data) == rec["bytes"])
        ok("chain_http_ok_" + str(i), 200 <= int(rec["http_status"]) < 300)
        ok("chain_collector_owned_" + str(i), rec["collector_owned_timestamp"] is True)
        ok("chain_not_independent_" + str(i), rec["independent_timestamp"] is False)
        ok("chain_retrieved_order_" + str(i),
           utc(rec["retrieved_at_utc"]) >= utc(rec["requested_at_utc"]))
        if evidence_only:
            ok("chain_pre_cutoff_" + str(i), utc(rec["retrieved_at_utc"]) < utc(cutoff),
               rec["retrieved_at_utc"])
        prev = computed
    ok("chain_head", prev == records[-1]["record_sha256"])
    return prev


def stats_independent(rows):
    rows = sorted(rows, key=lambda d: (d["kick"], d["game"]))
    picks = [r for r in rows if r["side"] != "PASS"]
    w, l, t = [sum(r["result"] == v for r in picks) for v in ("win", "loss", "push")]
    n, k = w + l, len(picks)
    total = peak = dd = streak = worst = 0
    for r in picks:
        total += r["units"]
        peak = max(peak, total)
        dd = max(dd, peak - total)
        if r["result"] != "push":
            streak = streak + 1 if r["result"] == "loss" else 0
            worst = max(streak, worst)
    lo = hi = pct = None
    if n:
        z = 1.96
        center = (w + z * z / 2) / (n + z * z)
        radius = z * math.sqrt(w * l / n + z * z / 4) / (n + z * z)
        pct, lo, hi = [round(100 * x, 2) for x in (w / n, center - radius, center + radius)]
    decided = [r for r in picks if r["result"] != "push"]
    return dict(
        games=len(rows), picks=k,
        coverage=round(100 * k / len(rows), 2) if rows else None,
        W=w, L=l, push=t, passes=len(rows) - k, pct=pct, low95=lo, high95=hi,
        avg_price=round(sum(r["price"] for r in picks) / k, 2) if k else None,
        units=round(total, 3), roi=round(100 * total / k, 2) if k else None,
        drawdown=round(dd, 3), streak=worst,
        expected=round(sum(r["confidence"] for r in decided) / len(decided), 5) if n else None,
        brier=round(sum((r["confidence"] - int(r["result"] == "win")) ** 2
                        for r in decided) / len(decided), 6) if n else None,
        clv="NA",
    )


def audit_locked_and_dev():
    accounted = {}
    for rel, expected in LOCKED.items():
        p = ART / "locked" / rel
        ok("locked_present:" + rel, p.exists(), str(p))
        actual = sha(p)
        ok("locked_sha:" + rel, actual == expected, actual)
        accounted[rel] = actual
    sm = load(ART / "source_manifest.json")
    ok("source_manifest_matches_dev_copy",
       (ART / "source_manifest.json").read_bytes() == (ART / "dev_ats34/source_manifest.json").read_bytes())
    ok("locked_hashes_in_source_manifest", sm["locked_hashes"] == LOCKED)
    for rel, digest in sm["ats34_files_sha256"].items():
        p = ART / "dev_ats34" / rel
        ok("dev_file_present:" + rel, p.exists(), str(p))
        ok("dev_file_sha:" + rel, sha(p) == digest, sha(p))
    ok("source_manifest_has_all_dev_files",
       set(sm["ats34_files_sha256"]) | {"__init__.py", "source_manifest.json"} ==
       {p.name for p in (ART / "dev_ats34").iterdir() if p.is_file()})
    ok("protocol_sha", sha(ART / "dev_ats34/PROTOCOL.md") == sm["protocol_sha256"])
    # No 2027 rows in locked inputs/features.
    for rel in ("ats3/inputs.csv", "ats32/features.csv", "ats33/features33.csv"):
        rows = load_csv(ART / "locked" / rel)
        ok("no_2027_" + rel, bool(rows) and not any(
            str(r.get("game", "")).startswith("2027_") for r in rows))
        ok("max_2026_" + rel, all(int(str(r.get("game", "0"))[:4]) <= 2026 for r in rows))
    ok("protocol_2027_preserved", "2027" in (ART / "locked/ats31/protocol_2027.md").read_text())
    dev = sm.get("claims", {})
    ok("source_manifest_claims", dev.get("executable_multi_book_odds_verified") is False
       and dev.get("true_clv_available") is False
       and dev.get("collector_timestamps_independent") is False
       and dev.get("local_hash_chain_independent") is False
       and dev.get("primary_2027_accessed") is False
       and dev.get("no_2027_rows") is True)
    base = load(ART / "base_commit_verification.json")
    ok("base_dev_parent", base["development_parent_commit"] == BASE_DEV and base["development_parent_is_ats33_dev"])
    ok("base_audit_head", base["audit_head_commit"] == BASE_AUDIT and base["audit_head_is_ats33_audit"])
    ok("dev_commit_sha", base["development_commit"] == DEV_COMMIT)
    ok("dev_commit_only_ats34", all(p.startswith("research/spreads/ats34/") for p in base["development_commit_files"]))
    ok("no_real_archive_in_dev", not any("archive" in p.lower() for p in base["development_commit_files"]
                                         if not p.endswith((".py", ".json", ".md"))))
    return accounted


def audit_rehearsal_collector():
    lines = [json.loads(x) for x in (REH / "collector_store/captures.jsonl").read_text().splitlines() if x.strip()]
    ok("rehearsal_records_count", len(lines) == 9, str(len(lines)))
    evidence = [r for r in lines if r["source_id"] in EVIDENCE_SOURCES]
    scores = [r for r in lines if r["source_id"] == "synthetic_final_scores"]
    ok("rehearsal_evidence_count", len(evidence) == 8)
    ok("rehearsal_score_count", len(scores) == 1)
    ok("rehearsal_no_unknown_sources", len(evidence) + len(scores) == len(lines))
    ok("rehearsal_source_set", {r["source_id"] for r in evidence} == EVIDENCE_SOURCES)
    head = verify_record_chain(REH / "collector_store", lines)
    verify_record_chain(REH / "collector_store", evidence,
                        cutoff="2026-12-23T16:00:00.000Z", evidence_only=True)
    classes = set()
    for r in evidence:
        classes.update(r["evidence_classes"])
    ok("rehearsal_all_evidence_classes", classes == CLASSES, str(sorted(classes)))
    ok("rehearsal_evidence_unique_sources", len({r["source_id"] for r in evidence}) == 8)
    return evidence, scores, head


def audit_evidence(evidence, scores, chain_head):
    m = load(REH / "evidence_manifest.json")
    body = {k: v for k, v in m.items() if k != "manifest_sha256"}
    manifest_sha = sha_bytes(json.dumps(body, sort_keys=True, separators=(",", ":")).encode())
    ok("evidence_manifest_self_digest", manifest_sha == m["manifest_sha256"])
    ok("evidence_manifest_sha_matches_summary",
       manifest_sha == load(REH / "rehearsal_summary.json")["evidence"]["manifest_sha256"])
    ok("evidence_store_head", m["store_head_sha256"] == evidence[-1]["record_sha256"] and
       m["records_considered"] == 8)
    ok("evidence_cutoff", m["cutoff_utc"] == "2026-12-23T16:00:00.000Z")
    ok("evidence_as_of", m["as_of_utc"] == "2026-12-23T15:00:00.000Z" and
       utc(m["as_of_utc"]) < utc(m["cutoff_utc"]))
    ok("evidence_missing_empty", m["missing_classes"] == [])
    ok("evidence_rejected_empty", m.get("rejected", []) == [])
    ok("evidence_classes_complete", set(m["captured_classes"]) == CLASSES)
    ok("evidence_flags", m["collector_owned_timestamps"] is True and m["independent_custody"] is False)
    by_id = {r["record_sha256"]: r for r in evidence}
    ok("evidence_entry_count", len(m["entries"]) == 8 and len(m["entries"]) == len(by_id))
    seen_sources = set()
    for e in m["entries"]:
        ok("evidence_entry_in_store:" + e["source_id"], e["record_sha256"] in by_id)
        r = by_id[e["record_sha256"]]
        seen_sources.add(e["source_id"])
        for key in ("source_id", "sha256", "bytes", "retrieved_at_utc", "requested_at_utc",
                    "snapshot_path", "http_status", "evidence_classes", "collector_owned_timestamp",
                    "independent_timestamp"):
            ok("evidence_field_" + e["source_id"] + "_" + key, e[key] == r[key])
        ok("evidence_pre_cutoff_" + e["source_id"], utc(e["retrieved_at_utc"]) < utc(m["cutoff_utc"]))
        ok("evidence_owned_flag_" + e["source_id"], e["collector_owned_timestamp"] is True and
           e["independent_timestamp"] is False)
        ok("evidence_not_first_pub_" + e["source_id"], e["first_publication_proven"] is False)
    ok("evidence_sources_match", seen_sources == EVIDENCE_SOURCES)
    # Score record metadata in grade must match the collector chain.
    g = load(REH / "archive/2026/week-16/grade.json")
    r = scores[0]
    meta = g["scores_meta"]
    ok("scores_chain_head", meta["chain_head_sha256"] == chain_head)
    for key in ("source_id", "record_sha256", "sha256", "bytes", "retrieved_at_utc", "requested_at_utc"):
        ok("scores_meta_" + key, meta[key] == r[key])
    snap = load(REH / "collector_store" / r["snapshot_path"])
    ok("scores_snapshot_warning", str(snap.get("warning", "")).startswith("SYNTHETIC REHEARSAL ONLY"))
    ok("scores_snapshot_games", len(snap["scores"]) == 16)
    ok("scores_snapshot_matches_artifact", snap["scores"] == load(REH / "synthetic_scores_snapshot.json")["scores"])
    return m, manifest_sha, g


def audit_archive_and_features(manifest_sha):
    lock_path = REH / "archive/2026/week-16/lock.json"
    lock_bytes = lock_path.read_bytes()
    lock_sha = sha_bytes(lock_bytes)
    lock = json.loads(lock_bytes)
    ok("lock_sha_expected", lock_sha == "65fd5f17711c77517fdf291805282020c56288a27421bc70db42cc7ca956d4b6", lock_sha)
    ok("lock_evidence_digest", lock["evidence_manifest_sha256"] == manifest_sha)
    ok("lock_version_status", lock["version"] == "ats34-lock-1.0" and lock["status"] == "NO BET")
    ok("lock_flags", lock["season"] == 2026 and lock["week"] == 16 and
       lock["research_only"] is True and lock["primary_validation_untouched"] is True and
       lock["no_2027"] is True and lock["synthetic_rehearsal"] is True)
    ok("lock_models_fixed", tuple(lock["models"]) == FIXED_MODELS)
    lock_time, cutoff = utc(lock["locked_at_utc"]), utc(lock["cutoff_utc"])
    ok("lock_strict_deadline", lock_time < cutoff and lock["cutoff_utc"] == "2026-12-23T16:00:00.000Z")
    ok("lock_top_keys", set(lock) == {
        "cutoff_utc", "evidence_manifest_sha256", "feature_snapshot_sha256", "games",
        "locked_at_utc", "models", "no_2027", "predictions", "primary_validation_untouched",
        "research_only", "schedule_sha256", "season", "status", "synthetic_rehearsal",
        "version", "week"})
    ok("lock_schedule_sha_shape", len(lock["schedule_sha256"]) == 64 and
       all(c in "0123456789abcdef" for c in lock["schedule_sha256"]))
    games = lock["games"]
    ok("lock_games_count", len(games) == 16)
    ok("lock_unique_game_ids", len({g["game_id"] for g in games}) == 16)
    game_by_id = {}
    for g in games:
        gid = g["game_id"]
        ok("game_keys_" + gid, set(g) == {
            "game_id", "home", "away", "kickoff_utc", "market_line", "home_price", "away_price"})
        parts = gid.split("_")
        ok("game_id_format_" + gid, len(parts) == 4 and parts[0] == "2026" and parts[1] == "16" and
           len(parts[2]) in (2, 3) and len(parts[3]) in (2, 3) and parts[2] != parts[3])
        ok("game_teams_match_" + gid, g["away"] == parts[2] and g["home"] == parts[3])
        ok("game_kickoff_after_cutoff_" + gid, utc(g["kickoff_utc"]) > cutoff)
        ok("game_line_finite_" + gid, math.isfinite(float(g["market_line"])))
        for price_key in ("home_price", "away_price"):
            price = float(g[price_key])
            ok("game_price_" + gid + "_" + price_key,
               math.isfinite(price) and price.is_integer() and abs(price) >= 100)
        game_by_id[gid] = g
    preds = lock["predictions"]
    ok("predictions_count", len(preds) == 16 * 4 * 2)
    combos = set()
    for p in preds:
        ok("prediction_keys_" + p["game_id"], set(p) == {"game_id", "model", "mode", "p", "side"})
        ok("prediction_game_" + p["game_id"], p["game_id"] in game_by_id)
        ok("prediction_model_" + p["game_id"], p["model"] in FIXED_MODELS)
        ok("prediction_mode_" + p["game_id"], p["mode"] in MODES)
        ok("prediction_side_" + p["game_id"], p["side"] in ("HOME", "AWAY", "PASS"))
        ok("prediction_p_" + p["game_id"], isinstance(p["p"], (int, float)) and 0.0 <= p["p"] <= 1.0)
        combos.add((p["game_id"], p["model"], p["mode"]))
    ok("predictions_complete_unique", len(combos) == 128 and
       combos == {(gid, model, mode) for gid in game_by_id for model in FIXED_MODELS for mode in MODES})
    # Manifest chain.
    manifest_lines = [json.loads(x) for x in (REH / "archive/archive_manifest.jsonl").read_text().splitlines()
                      if x.strip()]
    ok("archive_manifest_lines", len(manifest_lines) == 1)
    rec = manifest_lines[0]
    ok("archive_manifest_prev", rec["prev_record_sha256"] == "0" * 64)
    ok("archive_manifest_hash", canonical_hash(rec) == rec["record_sha256"])
    ok("archive_manifest_lock", rec["lock_path"] == "2026/week-16/lock.json" and
       rec["lock_sha256"] == lock_sha and rec["season"] == 2026 and rec["week"] == 16 and
       rec["locked_at_utc"] == lock["locked_at_utc"] and rec["seq"] == 1)
    locks = sorted(str(p.relative_to(REH / "archive")) for p in (REH / "archive").rglob("lock.json"))
    ok("archive_only_one_lock", locks == ["2026/week-16/lock.json"], str(locks))
    ok("archive_no_2027_paths", not any("2027" in str(p.relative_to(REH / "archive"))
                                        for p in (REH / "archive").rglob("*")))
    # Feature snapshot digest/provenance (synthetic rehearsal only).
    feat_path = REH / "synthetic_feature_snapshot.json"
    feat = load(feat_path)
    feat_digest = sha_bytes(json.dumps(feat, sort_keys=True, separators=(",", ":")).encode())
    ok("feature_snapshot_digest", feat_digest == lock["feature_snapshot_sha256"])
    ok("feature_snapshot_evidence", feat["evidence_manifest_sha256"] == manifest_sha)
    ok("feature_snapshot_warning", "SYNTHETIC REHEARSAL ONLY" in feat.get("warning", ""))
    ok("feature_snapshot_rows", len(feat["rows"]) == 16 and
       {r["game"] for r in feat["rows"]} == set(game_by_id))
    ok("feature_snapshot_meta", feat["season"] == 2026 and feat["week"] == 16)
    return lock, lock_sha, game_by_id


def independent_grade(lock, lock_sha, game_by_id):
    g = load(REH / "archive/2026/week-16/grade.json")
    scores_data = load(REH / "synthetic_scores_snapshot.json")
    ok("scores_snapshot_warning", scores_data.get("warning") == "SYNTHETIC REHEARSAL ONLY")
    scores = scores_data["scores"]
    ok("grade_version_status", g["version"] == "ats34-grade-1.0" and g["status"] == "NO BET")
    ok("grade_lock_sha", g["lock_sha256"] == lock_sha)
    ok("grade_flags", g["season"] == 2026 and g["week"] == 16 and
       g["primary_validation_untouched"] is True and g["no_2027"] is True and
       g["executable_odds_verified"] is False and g["clv"] == "unavailable")
    ok("grade_claim_note", "NO BET" in g["note"] and "CLV is unavailable" in g["note"])
    ok("grade_buffer", g["completion_buffer_minutes"] == 195)
    last_kick = max(utc(x["kickoff_utc"]) for x in lock["games"])
    retrieved = utc(g["scores_meta"]["retrieved_at_utc"])
    graded = utc(g["graded_at_utc"])
    ok("grade_scores_after_buffer", retrieved >= last_kick + timedelta(minutes=195))
    ok("grade_time_after_scores", graded >= retrieved)
    ok("grade_scores_complete", set(scores) == set(game_by_id))
    rows = []
    for pred in lock["predictions"]:
        gid = pred["game_id"]
        game = game_by_id[gid]
        hs, as_ = int(scores[gid]["home"]), int(scores[gid]["away"])
        margin = hs - as_
        line, hp, ap = float(game["market_line"]), float(game["home_price"]), float(game["away_price"])
        side, p = pred["side"], pred["p"]
        if side == "PASS":
            gd = dict(result="pass", units=0.0, price=None, handicap=None, confidence=None)
        else:
            home_handicap = -line
            cover = (margin + home_handicap) * (1 if side == "HOME" else -1)
            odds = hp if side == "HOME" else ap
            if cover == 0:
                result, units = "push", 0.0
            elif cover < 0:
                result, units = "loss", -1.0
            else:
                result, units = "win", (odds / 100 if odds > 0 else -100 / odds)
            gd = dict(result=result, units=float(units), price=odds,
                      handicap=-line if side == "HOME" else line,
                      confidence=p if side == "HOME" else 1.0 - p)
        rows.append(dict(game=gid, model=pred["model"], mode=pred["mode"], p=p, side=side,
                         status="NO BET", season=2026, kick=game["kickoff_utc"],
                         sample="Wednesday", **gd))
    rows.sort(key=lambda r: (r["kick"], r["model"], r["mode"], r["game"]))
    ok("grade_results_count", len(g["results"]) == 128 and len(rows) == 128)
    ok("grade_results_exact", g["results"] == rows)
    # Independent metrics.
    groups = defaultdict(list)
    for row in rows:
        groups[row["model"], row["mode"]].append(row)
    metrics = []
    for model in FIXED_MODELS:
        for mode in MODES:
            metrics.append(dict(model=model, mode=mode, status="NO BET", **stats_independent(groups[model, mode])))
    ok("grade_metrics_exact", g["metrics"] == metrics)
    # Independent comparative reporting.
    by = {(r["model"], r["mode"], r["game"]): r for r in rows}
    game_ids = sorted(game_by_id)
    comparative = []
    for model in CHALLENGERS:
        for mode in MODES:
            matched = [gid for gid in game_ids
                       if by[model, mode, gid]["p"] is not None and
                       by[BASELINE, mode, gid]["p"] is not None]
            delta_units = sum(by[model, mode, gid]["units"] - by[BASELINE, mode, gid]["units"]
                              for gid in matched)
            both_picks = sum(1 for gid in matched
                             if by[model, mode, gid]["side"] != "PASS" and
                             by[BASELINE, mode, gid]["side"] != "PASS")
            diffs = []
            for gid in matched:
                a, b = by[model, mode, gid], by[BASELINE, mode, gid]
                if a["result"] in ("win", "loss") and b["result"] in ("win", "loss"):
                    ya = 1.0 if a["result"] == "win" else 0.0
                    yb = 1.0 if b["result"] == "win" else 0.0
                    diffs.append((a["confidence"] - ya) ** 2 - (b["confidence"] - yb) ** 2)
            comparative.append(dict(
                model=model, baseline=BASELINE, mode=mode, matched_games=len(matched),
                both_picks=both_picks, delta_units=round(float(delta_units), 6),
                delta_brier=(round(sum(diffs) / len(diffs), 8) if diffs else None),
                decided_matched=len(diffs), research_label="secondary_research_only",
                can_promote=False, status="NO BET"))
    ok("grade_comparative_exact", g["comparative"] == comparative)
    ok("grade_comparative_fixed", len(comparative) == 6 and
       {c["model"] for c in comparative} == set(CHALLENGERS) and
       all(c["baseline"] == BASELINE and c["can_promote"] is False and
           c["status"] == "NO BET" and c["research_label"] == "secondary_research_only"
           for c in comparative))
    ok("grade_no_path_model", all("path" not in m["model"] for m in g["metrics"] + g["comparative"]))
    ok("grade_all_no_bet", all(m["status"] == "NO BET" for m in g["metrics"] + g["results"] + g["comparative"]))
    ok("grade_clv_na", all(m["clv"] == "NA" for m in g["metrics"]) and g["clv"] == "unavailable")
    return g, rows, metrics, comparative


def audit_custody_and_live(lock_sha):
    receipt = load(REH / "anchor_receipt.json")
    mock = load(REH / "anchor_mock_responses.json")
    verify = load(REH / "anchor_verification.json")
    ok("anchor_synthetic_receipt_flag", "synthetic" in receipt["repository"])
    ok("anchor_digest_matches_lock", receipt["digest"] == lock_sha)
    ok("anchor_scheme", receipt["scheme"] == "github_commit_comment" and receipt["season"] == 2026 and
       receipt["week"] == 16)
    body = json.dumps(receipt, sort_keys=True, separators=(",", ":"))
    comment = mock["comments"][0]
    ok("anchor_comment_body", comment["body"] == body)
    ok("anchor_comment_author", comment["user"]["login"] == receipt["reviewer"] and
       comment["commit_id"] == receipt["commit"])
    ok("anchor_comment_unedited", comment["created_at"] == comment["updated_at"] == receipt["recorded_at_utc"])
    ok("anchor_server_time_window", receipt["recorded_at_utc"] == "2026-12-23T15:05:00.000Z" and
       utc("2026-12-23T15:00:00.000Z") <= utc(comment["created_at"]) < utc("2026-12-23T16:00:00.000Z"))
    ok("anchor_commit_owner", mock["commit"]["author"]["login"] == receipt["reviewer"] and
       mock["commit"]["committer"]["login"] == receipt["reviewer"] and
       mock["commit"]["commit"]["author"]["name"] == receipt["reviewer"] and
       mock["commit"]["sha"] == receipt["commit"])
    ok("anchor_verification_synthetic", verify["verified"] is True and verify["independent"] is True and
       verify["collector_owned"] is False and verify["digest"] == lock_sha and
       "Synthetic mock reviewer" in load(REH / "rehearsal_summary.json")["anchor"]["note"])
    # Live custody probe: collector-only account; no independent reviewer.
    probe = load(ART / "live_custody_probe.json")
    ok("live_probe_collector_only", probe["collector_login"] == "williamsba7379" and
       probe["collector_token_present"] is True and probe["reviewer_token_env_present"] is False and
       probe["orgs_count"] == 0 and probe["repos_count"] == 1 and
       probe["repos"] == ["williamsba7379/ForcastEdge-2.0"] and
       probe["independent_reviewer_account_available"] is False)
    tsa = load(ART / "tsa_probe.json")
    ok("free_tsa_unavailable", tsa["results"]["freetsa"]["available"] is False and
       tsa["results"]["digicert"]["available"] is False and
       tsa["results"]["freetsa"]["status"] == 403)
    custody_md = (ART / "dev_ats34/CUSTODY.md").read_text()
    ok("custody_doc_no_real_receipt", "No real independent receipt exists" in custody_md)
    prospective_md = (ART / "dev_ats34/PROSPECTIVE_DATA.md").read_text()
    ok("prospective_doc_no_clv_claim", "No CLV value is claimed" in prospective_md and
       "no paid service" in prospective_md.lower())
    # Live collector smoke chain (snapshot bodies kept outside package; chain + head verified).
    live = [json.loads(x) for x in (ART / "live_captures.jsonl").read_text().splitlines() if x.strip()]
    ok("live_records_count", len(live) == 8)
    ok("live_source_set", {r["source_id"] for r in live} == EVIDENCE_SOURCES)
    ok("live_all_classes", set(c for r in live for c in r["evidence_classes"]) == CLASSES)
    prev = "0" * 64
    for i, r in enumerate(live, 1):
        ok("live_seq_" + str(i), r["seq"] == i and r["prev_record_sha256"] == prev)
        h = canonical_hash(r)
        ok("live_hash_" + str(i), h == r["record_sha256"])
        ok("live_flags_" + str(i), r["collector_owned_timestamp"] is True and
           r["independent_timestamp"] is False and 200 <= int(r["http_status"]) < 300)
        ok("live_pre_cutoff_" + str(i), utc(r["retrieved_at_utc"]) < utc("2026-12-23T16:00:00.000Z"))
        prev = h
    ok("live_head", prev == LIVE_HEAD, prev)
    lv = load(ART / "live_verify.json")
    ok("live_verify_summary", lv["head_sha256"] == LIVE_HEAD and lv["records"] == 8 and
       lv["collector_owned_timestamps"] is True and lv["independent_timestamp"] is False and
       set(lv["sources"]) == EVIDENCE_SOURCES)


def audit_remaining_and_logs():
    r = load(ART / "remaining_2026_feasibility.json")
    ok("remaining_not_feasible", r["status"] == "NOT_FEASIBLE_NOW" and r["feasible"] is False and
       r["no_lock_created"] is True and r["no_2027_rows"] is True)
    ok("remaining_schedule", r["schedule_weeks"] == [15, 16] and r["schedule_missing_weeks"] == [17, 18])
    ok("remaining_data_max_week", r["historical_inputs_max_week"] == 14 and
       r["historical_features_max_week"] == 14)
    ok("remaining_blockers", any("Week 15 freeze" in b for b in r["blockers"]) and
       any("Week 16" in b for b in r["blockers"]) and
       any("Weeks 15-18" in b for b in r["blockers"]))
    ok("remaining_checked_time", r["checked_at_utc"] == "2026-12-20T04:23:55.000Z" and
       utc(r["checked_at_utc"]) < utc("2026-12-22T04:30:00.000Z"))
    log = (HERE / "logs/ats34_unittest.log").read_text()
    ok("test_log_total_81", "Ran 81 tests" in log and "\nOK\n" in log and "FAILED" not in log)
    ok("test_log_ats34_nine", sum(1 for line in log.splitlines() if "(ats34.test_ats34." in line) == 9)
    ok("test_log_existing_72", sum(1 for line in log.splitlines()
                                   if " ... ok" in line and "test_ats34" not in line) == 72)
    ok("rehearsal_summary_pass", load(REH / "rehearsal_summary.json")["status"] == "PASS" and
       all(load(REH / "rehearsal_summary.json")["checks"].values()))
    ok("dev_summary_pass", load(ART / "rehearsal_synthetic.json")["status"] == "PASS" and
       all(load(ART / "rehearsal_synthetic.json")["checks"].values()))


def main():
    locked = audit_locked_and_dev()
    evidence, scores, chain_head = audit_rehearsal_collector()
    manifest, manifest_sha, preliminary_grade = audit_evidence(evidence, scores, chain_head)
    lock, lock_sha, game_by_id = audit_archive_and_features(manifest_sha)
    grade, rows, metrics, comparative = independent_grade(lock, lock_sha, game_by_id)
    audit_custody_and_live(lock_sha)
    audit_remaining_and_logs()
    result = dict(
        status="PASS",
        audited_at_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        independent=True,
        imports_project_code=False,
        research_only=True,
        no_bet=True,
        development_commit=DEV_COMMIT,
        base_development_commit=BASE_DEV,
        base_audit_commit=BASE_AUDIT,
        checks=CHECKS,
        check_count=len(CHECKS),
        artifact_digests=dict(
            locked_copy=locked,
            source_manifest_sha256=sha(ART / "source_manifest.json"),
            evidence_manifest_sha256=manifest_sha,
            evidence_manifest_file_sha256=sha(REH / "evidence_manifest.json"),
            lock_sha256=lock_sha,
            grade_sha256=sha(REH / "archive/2026/week-16/grade.json"),
            live_head_sha256=LIVE_HEAD,
            live_captures_sha256=sha(ART / "live_captures.jsonl"),
            rehearsal_summary_sha256=sha(REH / "rehearsal_summary.json"),
        ),
        findings=dict(
            synthetic_rehearsal_status="PASS",
            real_remaining_2026_rehearsal="NOT_FEASIBLE_NOW",
            real_2026_lock_created=False,
            real_2027_accessed=False,
            independent_reviewer_custody_available=False,
            synthetic_anchor_only=True,
            executable_multi_book_odds_verified=False,
            true_clv_available=False,
            tests_total=81,
            ats34_tests=9,
            existing_regression_tests=72,
            rows_graded=len(rows),
            metrics=len(metrics),
            comparative=len(comparative),
        ),
    )
    (OUT / "independent_audit_results.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(dict(status=result["status"], check_count=len(CHECKS),
                          lock_sha256=lock_sha, grade_sha256=result["artifact_digests"]["grade_sha256"],
                          live_head_sha256=LIVE_HEAD, findings=result["findings"]),
                     indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
