"""Build the Week 16 locked payload and separate Path shadow from frozen inputs.

Run only inside the eligible window with a complete in-window evidence manifest
and a reviewed feature snapshot that contains the locked feature blocks for all
16 verified games. Uses the locked ATS 3.1/3.3/3.4 model code unchanged. The
locked ATS 3.4 payload contains 128 secondary predictions only. The separate
Path shadow contains 32 Path predictions and is never added to that payload or
to grading. Research only, NO BET.
"""
import argparse
import json
import math
from datetime import datetime, timezone
from pathlib import Path

from ats3 import models as models3
from ats31 import models as models31
from ats34 import archive, models
from ats34.protocol import parse_utc, zulu
from ats36 import binding as b36
from ats36 import custody
from ats37 import operational, protocol as p37

FEATURE_SNAPSHOT_VERSION = "ats37-week16-feature-snapshot-1.0"
EXPECTED_BLOCK_LENGTHS = {
    "core": 4, "movement": 3, "path": 2, "disruption": 4,
    "agreement": 5, "trenches": 11,
}
REQUIRED_BLOCKS = {
    "movement": ("core", "movement"),
    "ats33_market_disruption": ("core", "movement", "disruption"),
    "ats33_market_agreement_only": ("core", "movement", "agreement"),
    "ats32_market_trenches": ("core", "movement", "trenches"),
    "path": ("core", "movement", "path"),
}


class Week16BuildError(ValueError):
    pass


def _read_json(path):
    return json.loads(Path(path).read_text())


def _schedule(readiness):
    slate = readiness.get("week16_slate") or \
        readiness.get("target_games", {}).get("games") or []
    if len(slate) != 16:
        raise Week16BuildError("readiness must contain exactly 16 Week 16 games")
    games = []
    seen = set()
    for g in slate:
        gid = str(g.get("game_id", ""))
        if gid in seen or not gid.startswith("2026_16_"):
            raise Week16BuildError("invalid or duplicate Week 16 game ID: " + gid)
        seen.add(gid)
        games.append(dict(
            game_id=gid, home=g["home"], away=g["away"],
            kickoff_utc=zulu(parse_utc(g["kickoff_utc"])),
            market_snapshot=dict(g.get("market_snapshot", {}))))
    return sorted(games, key=lambda x: x["game_id"])


def _finite_vector(block, values, label):
    if not isinstance(values, list) or len(values) != EXPECTED_BLOCK_LENGTHS[block]:
        raise Week16BuildError(
            "%s block %s must have length %d" %
            (label, block, EXPECTED_BLOCK_LENGTHS[block]))
    out = []
    for v in values:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or \
                not math.isfinite(float(v)):
            raise Week16BuildError(label + " block " + block + " has a non-finite value")
        out.append(float(v))
    return out


def _feature_rows(features_doc, schedule):
    raw_rows = features_doc.get("rows") if isinstance(features_doc, dict) else features_doc
    if not isinstance(raw_rows, list):
        raise Week16BuildError("feature rows missing")
    by_game = {str(r.get("game", r.get("game_id", ""))): r for r in raw_rows
               if isinstance(r, dict)}
    expected = {g["game_id"] for g in schedule}
    if len(raw_rows) != 16 or set(by_game) != expected:
        raise Week16BuildError("feature rows must cover the 16 verified Week 16 games exactly once")
    rows = []
    for g in schedule:
        gid = g["game_id"]
        r = by_game[gid]
        q_raw = r.get("q")
        if not isinstance(q_raw, (list, tuple)) or len(q_raw) != 3:
            raise Week16BuildError("feature row q must be [market_line, home_price, away_price]: " + gid)
        line, hp, ap = q_raw
        if isinstance(line, bool) or not isinstance(line, (int, float)) or \
                not math.isfinite(float(line)) or not (2 * float(line)).is_integer():
            raise Week16BuildError("invalid market line for " + gid)
        for price in (hp, ap):
            if isinstance(price, bool) or not isinstance(price, (int, float)) or \
                    not float(price).is_integer() or abs(float(price)) < 100:
                raise Week16BuildError("invalid American price for " + gid)
        x = r.get("x")
        if not isinstance(x, dict):
            raise Week16BuildError("feature row x missing for " + gid)
        cleaned = {}
        for block in sorted({b for blocks in REQUIRED_BLOCKS.values() for b in blocks}):
            if block in x:
                cleaned[block] = _finite_vector(block, x[block], gid)
        for model, blocks in REQUIRED_BLOCKS.items():
            missing = [b for b in blocks if b not in cleaned]
            if missing:
                raise Week16BuildError(
                    "feature row %s lacks blocks %s required by %s" % (gid, missing, model))
        rows.append(dict(
            game=gid, season=p37.SEASON, week=p37.WEEK,
            q=(float(line), int(round(float(hp))), int(round(float(ap)))),
            x=cleaned,
            kick=parse_utc(g["kickoff_utc"]),
            home=g["home"], away=g["away"]))
    return rows


def build_week16_payload(readiness, features_doc, manifest, locked_at_utc,
                         cutoff_utc, store_root=None, now_utc=None,
                         official=True, window_open_utc=None,
                         synthetic_only=False, warning=None):
    """Validate window/evidence/features and build locked payload + Path shadow."""
    now = parse_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
    cutoff = parse_utc(cutoff_utc)
    if official and cutoff != parse_utc(p37.CUTOFF_UTC):
        raise Week16BuildError("official Week 16 cutoff must be " + p37.CUTOFF_UTC)
    gate = operational.require_operation_window(
        now, locked_at_utc, action="Week 16 payload build", official=official,
        window_open_utc=window_open_utc, cutoff_utc=cutoff_utc)
    schedule = _schedule(readiness)
    # Check market snapshot fields exist on the approved schedule; the feature
    # row q supplies the exact locked market inputs.
    for g in schedule:
        ms = g.get("market_snapshot") or {}
        for key in ("spread_line", "home_spread_odds", "away_spread_odds"):
            if key not in ms or str(ms.get(key, "")).strip() == "":
                raise Week16BuildError("approved schedule market field missing: " + key)
    rows = _feature_rows(features_doc, schedule)
    seed_payload = dict(
        version=archive.VERSION, season=p37.SEASON, week=p37.WEEK,
        cutoff_utc=zulu(cutoff), locked_at_utc=zulu(parse_utc(locked_at_utc)),
        status=p37.NO_BET, research_only=True,
        synthetic_only=bool(synthetic_only), synthetic_rehearsal=bool(synthetic_only),
        primary_validation_untouched=True, no_2027=True,
        models=list(p37.SECONDARY_MODELS),
        evidence_manifest_sha256=manifest.get("manifest_sha256"),
        feature_snapshot_sha256="0" * 64, schedule_sha256="0" * 64,
        games=[dict(game_id=g["game_id"], home=g["home"], away=g["away"],
                    kickoff_utc=g["kickoff_utc"],
                    market_line=next(r["q"][0] for r in rows if r["game"] == g["game_id"]),
                    home_price=next(r["q"][1] for r in rows if r["game"] == g["game_id"]),
                    away_price=next(r["q"][2] for r in rows if r["game"] == g["game_id"]))
               for g in schedule],
        predictions=[])
    # Validate evidence and in-window timing before any model work.
    ev = operational.validate_evidence_in_window(
        manifest, seed_payload, evidence_store=store_root, official=official,
        window_open_utc=window_open_utc, cutoff_utc=cutoff_utc)
    # Locked ATS 3.4 secondary models unchanged.
    train4 = [r for r in models.load_historical()
              if r["season"] < p37.SEASON or
              (r["season"] == p37.SEASON and int(r["game"][5:7]) < p37.WEEK)]
    preds4 = models.fit_predict(train4, rows)
    predictions = []
    for model in p37.SECONDARY_MODELS:
        for mode in p37.MODES:
            for g in seed_payload["games"]:
                p = preds4.get(model, {}).get(g["game_id"])
                if p is None or not math.isfinite(float(p)) or not 0.0 <= float(p) <= 1.0:
                    raise Week16BuildError("locked model prediction invalid: %s %s" % (model, g["game_id"]))
                q = (float(g["market_line"]), float(g["home_price"]), float(g["away_price"]))
                predictions.append(dict(
                    model=model, mode=mode, game_id=g["game_id"], p=float(p),
                    side=models.choose_side(p, mode, q)))
    # Locked ATS 3.1 Path model unchanged; separate 32-row research shadow only.
    train_path = []
    for r in models31.build():
        if r.get("season", p37.SEASON) > p37.SEASON:
            continue
        if r.get("season") == p37.SEASON and int(r["game"][5:7]) >= p37.WEEK:
            continue
        x = r.get("x")
        if x and all(k in x for k in ("core", "movement", "path")):
            train_path.append(r)
    if not train_path:
        raise Week16BuildError("Path training rows missing")
    path_vals = models3.fit(train_path, rows, ("movement", "path"))
    path_preds = {r["game"]: float(p) for r, p in zip(rows, path_vals)}
    path_shadow = dict(
        version=p37.PATH_SHADOW_VERSION,
        warning=warning or (
            "SEPARATE PATH RESEARCH SHADOW ONLY. NOT INCLUDED IN THE LOCKED ATS 3.4 "
            "ARCHIVE OR GRADING. ORIGINAL 2027 PROTOCOL PRESERVED. NO BET."),
        season=p37.SEASON, week=p37.WEEK, model=p37.PATH_MODEL,
        status=p37.NO_BET, research_only=True, synthetic_only=bool(synthetic_only),
        primary_validation_untouched=True,
        original_2027_protocol_preserved=True,
        predictions=[])
    for mode in p37.MODES:
        for g in seed_payload["games"]:
            p = path_preds.get(g["game_id"])
            if p is None or not math.isfinite(float(p)) or not 0.0 <= float(p) <= 1.0:
                raise Week16BuildError("Path prediction invalid: " + g["game_id"])
            q = (float(g["market_line"]), float(g["home_price"]), float(g["away_price"]))
            path_shadow["predictions"].append(dict(
                model=p37.PATH_MODEL, mode=mode, game_id=g["game_id"],
                p=float(p), side=models.choose_side(p, mode, q)))
    custody.validate_path_shadow(path_shadow, seed_payload)
    schedule_list = [dict(game_id=g["game_id"], home=g["home"], away=g["away"],
                          kickoff_utc=g["kickoff_utc"]) for g in schedule]
    schedule_sha = b36.sha256_bytes(b36.canonical_json_bytes(schedule_list))
    feature_snapshot = dict(
        version=FEATURE_SNAPSHOT_VERSION,
        warning=warning or "Week 16 reviewed locked feature snapshot. Research only. NO BET.",
        season=p37.SEASON, week=p37.WEEK,
        evidence_manifest_sha256=manifest["manifest_sha256"],
        rows=[dict(game=r["game"], q=list(r["q"]), x=r["x"]) for r in rows])
    feature_sha = b36.sha256_bytes(b36.canonical_json_bytes(feature_snapshot))
    payload = dict(seed_payload)
    payload.update(dict(
        feature_snapshot_sha256=feature_sha,
        schedule_sha256=schedule_sha,
        games=seed_payload["games"],
        predictions=predictions))
    try:
        archive.validate_payload(payload, cutoff_utc=zulu(cutoff), schedule_games=schedule_list)
    except ValueError as exc:
        raise Week16BuildError("built payload failed locked ATS 3.4 validation: " + str(exc))
    if len(payload["predictions"]) != 128 or {p["model"] for p in payload["predictions"]} != \
            set(p37.SECONDARY_MODELS):
        raise Week16BuildError("locked archive payload must contain 128 secondary rows only")
    if p37.PATH_MODEL in {p["model"] for p in payload["predictions"]}:
        raise Week16BuildError("Path must not be added to locked archive payload")
    if len(path_shadow["predictions"]) != 32:
        raise Week16BuildError("Path shadow must contain 32 rows")
    prepared = custody.prepare_ats36_lock(payload, manifest, path_shadow,
                                          evidence_store=store_root)
    return dict(
        version="ats37-week16-build-result-1.0",
        payload=payload,
        path_shadow=path_shadow,
        feature_snapshot=feature_snapshot,
        schedule=schedule_list,
        lock_sha256=prepared["lock_sha256"],
        path_shadow_sha256=prepared["path_shadow_sha256"],
        binding_sha256=prepared["binding_sha256"],
        feature_snapshot_sha256=feature_sha,
        schedule_sha256=schedule_sha,
        archive_predictions=len(payload["predictions"]),
        path_shadow_predictions=len(path_shadow["predictions"]),
        path_shadow_separate=True,
        path_shadow_graded=False,
        operational_gate=dict(window=gate, evidence=ev),
        independent_human_evidence_review=False,
        human_evidence_review_status="NOT_PERFORMED",
        no_bet=p37.NO_BET)


def main():
    p = argparse.ArgumentParser(description="ATS 3.7 Week 16 payload and separate Path shadow builder (NO BET)")
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--readiness", required=True)
    b.add_argument("--features", required=True)
    b.add_argument("--manifest", required=True)
    b.add_argument("--store")
    b.add_argument("--locked-at", required=True)
    b.add_argument("--cutoff", default=p37.CUTOFF_UTC)
    b.add_argument("--now")
    b.add_argument("--out-payload", required=True)
    b.add_argument("--out-path-shadow", required=True)
    b.add_argument("--out-feature-snapshot", required=True)
    b.add_argument("--out-schedule", required=True)
    b.add_argument("--out-summary")
    a = p.parse_args()
    result = build_week16_payload(
        _read_json(a.readiness), _read_json(a.features), _read_json(a.manifest),
        a.locked_at, a.cutoff, store_root=a.store, now_utc=a.now, official=True)
    Path(a.out_payload).write_text(json.dumps(result["payload"], indent=2, sort_keys=True) + "\n")
    Path(a.out_path_shadow).write_text(json.dumps(result["path_shadow"], indent=2, sort_keys=True) + "\n")
    Path(a.out_feature_snapshot).write_text(
        json.dumps(result["feature_snapshot"], indent=2, sort_keys=True) + "\n")
    Path(a.out_schedule).write_text(json.dumps(
        dict(version="ats37-week16-schedule-1.0", games=result["schedule"]),
        indent=2, sort_keys=True) + "\n")
    summary = {k: v for k, v in result.items()
               if k not in ("payload", "path_shadow", "feature_snapshot", "schedule")}
    if a.out_summary:
        Path(a.out_summary).write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
