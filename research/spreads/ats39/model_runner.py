"""Isolated bridge to the existing frozen football model implementations.

ATS 3.9.1 connects the locked ATS 3.1-3.4 prediction code (pinned commit
56172bc) to the ATS 3.9 capture process. The bridge:
- verifies every pinned source and frozen historical-data hash before use;
- copies the pinned files read-only into a fresh temporary package;
- runs the unmodified locked implementations in an isolated subprocess;
- uses only the frozen historical rows through 2026 Week 14 (no new outcomes,
  no retraining data, no algorithm or threshold changes);
- maps the upstream aliases to the four canonical ATS 3.9 models and keeps
  Path separate and research-only;
- returns p=null + side=MISSING + explicit missing_reason whenever a required
  feature block is absent. Missing values are never zero-filled.

Research only. NO BET.
"""
import argparse
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .features import validate_feature_doc
from .pins import choose_side, load_manifest, sha256_file, verify_pin_manifest
from .protocol import (
    FEATURE_VERSION,
    FROZEN_INPUT_VERSION,
    MODELS,
    MODES,
    MODEL_RUNNER_VERSION,
    PATH_MODEL,
    ProtocolError,
    STATUS_NO_BET,
    validate_scope,
)

PACKAGE = Path(__file__).resolve().parent
UPSTREAM = PACKAGE / "pinned" / "upstream"
UPSTREAM_DATA = PACKAGE / "pinned" / "upstream_data"
DEVELOPMENT_COMMIT = "56172bc365918d6ad22f077d93dd3721d8e86c8e"
MODEL_ALIASES = {
    "movement": "movement",
    "market_trenches": "ats32_market_trenches",
    "market_disruption": "ats33_market_disruption",
    "market_agreement_only": "ats33_market_agreement_only",
}
REQUIRED_BLOCKS = {
    "movement": ("core", "movement"),
    "market_trenches": ("core", "movement", "trenches"),
    "market_disruption": ("core", "movement", "disruption"),
    "market_agreement_only": ("core", "movement", "agreement"),
    "path": ("core", "movement", "path"),
}

# This worker is executed only inside a temporary package assembled from
# hash-verified pinned snapshots. It reproduces the exact Week 16 predictor
# pattern: locked fit_predict on frozen historical rows plus separate locked
# Path fit. It writes no files outside stdout.
WORKER_SOURCE = r'''
import json, os, sys
from pathlib import Path

base = Path(sys.argv[1])
payload = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
sys.path.insert(0, str(base))
os.chdir(str(base))

from ats3 import models as models3
from ats31 import models as models31
from ats34 import models as models34

season = int(payload["season"])
week = int(payload["week"])
rows = []
for r in payload["features"]:
    rows.append({
        "game": r["game"], "season": int(r["season"]), "week": int(r["week"]),
        "q": r.get("q"), "x": r.get("x") or {}, "cover": None,
    })

def keep(r):
    s = int(r["season"])
    w = int(r["week"]) if "week" in r else int(str(r["game"])[5:7])
    return s < season or (s == season and w < week)

train4 = [r for r in models34.load_historical() if keep(r)]
preds4 = models34.fit_predict(train4, rows)
aliases = {
    "movement": "movement",
    "market_trenches": "ats32_market_trenches",
    "market_disruption": "ats33_market_disruption",
    "market_agreement_only": "ats33_market_agreement_only",
}
mapped = {}
for canon, alias in aliases.items():
    mapped[canon] = {str(g): float(p) for g, p in preds4.get(alias, {}).items()}

train_path = [r for r in models31.build() if keep(r)
              and r.get("x") and r["x"].get("core") and r["x"].get("movement")
              and r["x"].get("path")]
path_rows = [r for r in rows
             if r.get("x") and r["x"].get("core") and r["x"].get("movement")
             and r["x"].get("path")]
path = {}
if path_rows:
    vals = models3.fit(train_path, path_rows, ("movement", "path"))
    path = {r["game"]: float(p) for r, p in zip(path_rows, vals)}

print(json.dumps({
    "ok": True,
    "predictions": mapped,
    "path": path,
    "training_counts": {
        "locked_historical_train_rows": len(train4),
        "path_train_rows": len(train_path),
        "test_rows": len(rows),
        "path_test_rows": len(path_rows),
    },
}, sort_keys=True))
'''


class ModelRunnerError(ValueError):
    pass


def _canonical_sha256(doc):
    blob = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(blob).hexdigest()


def _assemble_package(base):
    """Copy hash-verified pinned snapshots into an isolated temp package."""
    def cp(src, dest):
        dst = Path(base) / dest
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    cp(UPSTREAM / "spread.py", "spread.py")
    for pkg in ("ats2", "ats3", "ats31", "ats33", "ats34"):
        (Path(base) / pkg).mkdir(parents=True, exist_ok=True)
        (Path(base) / pkg / "__init__.py").write_text("", encoding="utf-8")
    cp(UPSTREAM / "ats2_quotes.py", "ats2/quotes.py")
    cp(UPSTREAM / "ats3_models.py", "ats3/models.py")
    cp(UPSTREAM / "ats31_models.py", "ats31/models.py")
    cp(UPSTREAM / "ats33_models.py", "ats33/models.py")
    cp(UPSTREAM / "ats34_models.py", "ats34/models.py")
    cp(UPSTREAM_DATA / "ats3" / "inputs.csv", "ats3/inputs.csv")
    cp(UPSTREAM_DATA / "ats3" / "scores.csv", "ats3/scores.csv")
    cp(UPSTREAM_DATA / "ats3" / "sources.csv", "ats3/sources.csv")
    cp(UPSTREAM_DATA / "ats31" / "monday.csv", "ats31/monday.csv")
    cp(UPSTREAM_DATA / "ats31" / "manifest.csv", "ats31/manifest.csv")
    cp(UPSTREAM_DATA / "ats33" / "features33.csv", "ats33/features33.csv")


def _run_locked_worker(feature_doc, season, week):
    pin_check = verify_pin_manifest()
    if not pin_check.get("all_ok"):
        raise ModelRunnerError("pin verification failed before model execution")
    with tempfile.TemporaryDirectory(prefix="ats391_locked_models_") as tmp:
        base = Path(tmp)
        _assemble_package(base)
        worker = base / "_worker.py"
        worker.write_text(WORKER_SOURCE, encoding="utf-8")
        payload = {
            "season": season,
            "week": week,
            "features": [
                {
                    "game": r["game"], "season": r["season"], "week": r["week"],
                    "q": r.get("q"), "x": r.get("x") or {},
                }
                for r in sorted(feature_doc["rows"], key=lambda x: x["game"])
            ],
        }
        payload_path = base / "payload.json"
        payload_path.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, str(worker), str(base), str(payload_path)],
            capture_output=True, text=True, timeout=180,
            cwd=str(base), env=dict(os.environ),
        )
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()
            if "No module named 'numpy'" in detail:
                raise ModelRunnerError(
                    "numpy is required for the frozen upstream models; install requirements-ats39.txt")
            raise ModelRunnerError("locked model worker failed: " + detail[-1500:])
        try:
            result = json.loads(proc.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError) as exc:
            raise ModelRunnerError("locked model worker returned invalid JSON") from exc
        if not result.get("ok"):
            raise ModelRunnerError("locked model worker did not return ok")
        return result, pin_check


def _missing_reason(row, model):
    required = REQUIRED_BLOCKS[model]
    missing = [b for b in required if b not in row.get("x", {})]
    if missing:
        detail = ",".join(
            f"{b}:{row.get('missing_blocks', {}).get(b, 'absent')}" for b in missing)
        return "feature_blocks_missing:" + detail
    return "frozen_model_returned_no_prediction:" + model


def _normalize_prediction(row, model, mode, p, q):
    if p is None:
        return {
            "game_id": row["game"], "model": model, "mode": mode,
            "p": None, "side": "MISSING", "status": STATUS_NO_BET,
            "missing_reason": _missing_reason(row, model),
        }
    if isinstance(p, bool) or not isinstance(p, (int, float)) or not math.isfinite(float(p)):
        raise ModelRunnerError("non-finite p for " + row["game"] + " " + model)
    p = float(p)
    if not (0.0 <= p <= 1.0):
        raise ModelRunnerError("p outside [0,1] for " + row["game"] + " " + model)
    return {
        "game_id": row["game"], "model": model, "mode": mode,
        "p": p, "side": choose_side(p, mode, q), "status": STATUS_NO_BET,
        "missing_reason": None,
    }


def predict(feature_doc, source_commit, feature_doc_sha256=None, command=None):
    """Run locked frozen models on feature rows and return frozen-input doc."""
    try:
        validate_feature_doc(feature_doc)
    except ValueError as exc:
        raise ModelRunnerError("feature document invalid: " + str(exc)) from exc
    season, week = feature_doc["season"], feature_doc["week"]
    if not (season == 2026 and week == 16):
        try:
            validate_scope(season, week)
        except ProtocolError as exc:
            raise ModelRunnerError(str(exc)) from exc
    if not isinstance(source_commit, str) or len(source_commit) != 40 or any(
            c not in "0123456789abcdef" for c in source_commit):
        raise ModelRunnerError("source_commit must be 40-char lowercase hex")
    rows_by_game = {r["game"]: r for r in feature_doc["rows"]}
    result, pin_check = _run_locked_worker(feature_doc, season, week)
    predictions = []
    path_predictions = []
    for gid in sorted(rows_by_game):
        row = rows_by_game[gid]
        q = row.get("q")
        q = tuple(q) if isinstance(q, list) and len(q) == 3 else None
        for model in MODELS:
            p = result.get("predictions", {}).get(model, {}).get(gid)
            for mode in MODES:
                predictions.append(_normalize_prediction(row, model, mode, p, q))
        path_p = result.get("path", {}).get(gid)
        for mode in MODES:
            path_predictions.append(_normalize_prediction(row, PATH_MODEL, mode, path_p, q))
    doc = {
        "version": FROZEN_INPUT_VERSION,
        "status": STATUS_NO_BET,
        "research_only": True,
        "synthetic_only": bool(feature_doc.get("synthetic_only")),
        "season": season,
        "week": week,
        "source_commit": source_commit,
        "runner_version": MODEL_RUNNER_VERSION,
        "feature_version": FEATURE_VERSION,
        "feature_doc_sha256": feature_doc_sha256 or _canonical_sha256(feature_doc),
        "models": list(MODELS),
        "path_model": PATH_MODEL,
        "path_research_only": True,
        "no_2027": True,
        "upstream_implementation": {
            "development_commit": DEVELOPMENT_COMMIT,
            "pinned_manifest_sha256": sha256_file(PACKAGE / "pinned" / "manifest.json"),
            "pin_verification_ok": bool(pin_check.get("all_ok")),
            "pin_checked": pin_check.get("checked"),
            "isolated_subprocess": True,
            "snapshot_files_modified": False,
        },
        "training_policy": {
            "frozen_historical_rows_through": "2026 Week 14",
            "new_outcomes_used": False,
            "new_training_rows_added": False,
            "coefficients_or_algorithms_changed": False,
            "thresholds_changed": False,
            "retrained_from_scratch": False,
            "note": ("The pinned ATS 3.4 fit_predict and ATS 3.1/3.0 Path fit are "
                     "executed unchanged on the frozen historical rows to reproduce "
                     "the locked predictions, exactly as in the Week 16 builder."),
            **result.get("training_counts", {}),
        },
        "predictions": predictions,
        "path_predictions": path_predictions,
    }
    if command is not None:
        doc["command"] = list(command)
    return doc


def verify_week16_predictions(feature_doc_path, lock_path, path_shadow_path):
    """Reproduce frozen Week 16 lock and Path shadow; report max abs diff."""
    feature_doc = json.loads(Path(feature_doc_path).read_text(encoding="utf-8"))
    lock = json.loads(Path(lock_path).read_text(encoding="utf-8"))
    shadow = json.loads(Path(path_shadow_path).read_text(encoding="utf-8"))
    frozen = predict(feature_doc, DEVELOPMENT_COMMIT,
                     feature_doc_sha256=sha256_file(feature_doc_path))
    pred_by = {(r["game_id"], r["model"], r["mode"]): r for r in frozen["predictions"]}
    path_by = {(r["game_id"], r["model"], r["mode"]): r for r in frozen["path_predictions"]}
    lock_alias_to_canon = {
        "movement": "movement",
        "ats32_market_trenches": "market_trenches",
        "ats33_market_disruption": "market_disruption",
        "ats33_market_agreement_only": "market_agreement_only",
    }
    mismatches = []
    max_diff = 0.0
    checked_core = 0
    for ref in lock["predictions"]:
        canon = lock_alias_to_canon.get(ref["model"])
        if canon is None:
            mismatches.append({"error": "unknown lock model", "row": ref})
            continue
        key = (ref["game_id"], canon, ref["mode"])
        got = pred_by.get(key)
        checked_core += 1
        if got is None:
            mismatches.append({"key": list(key), "error": "missing_prediction"})
            continue
        if got["p"] is None:
            mismatches.append({"key": list(key), "error": "null_prediction", "expected": ref["p"]})
            continue
        diff = abs(float(ref["p"]) - float(got["p"]))
        max_diff = max(max_diff, diff)
        if diff > 1e-12:
            mismatches.append({"key": list(key), "expected": ref["p"],
                               "actual": got["p"], "abs_diff": diff})
        if ref.get("side") is not None and ref["side"] != got["side"]:
            mismatches.append({"key": list(key), "error": "side_mismatch",
                               "expected": ref["side"], "actual": got["side"]})
    checked_path = 0
    for ref in shadow["predictions"]:
        key = (ref["game_id"], "path", ref["mode"])
        got = path_by.get(key)
        checked_path += 1
        if got is None:
            mismatches.append({"key": list(key), "error": "missing_path_prediction"})
            continue
        if got["p"] is None:
            mismatches.append({"key": list(key), "error": "null_path_prediction",
                               "expected": ref["p"]})
            continue
        diff = abs(float(ref["p"]) - float(got["p"]))
        max_diff = max(max_diff, diff)
        if diff > 1e-12:
            mismatches.append({"key": list(key), "expected": ref["p"],
                               "actual": got["p"], "abs_diff": diff})
        if ref.get("side") is not None and ref["side"] != got["side"]:
            mismatches.append({"key": list(key), "error": "side_mismatch",
                               "expected": ref["side"], "actual": got["side"]})
    return {
        "version": "ats391-week16-prediction-reproduction-1.1",
        "feature_doc_sha256": sha256_file(feature_doc_path),
        "lock_sha256": sha256_file(lock_path),
        "path_shadow_sha256": sha256_file(path_shadow_path),
        "core_rows_expected": 128,
        "core_rows_checked": checked_core,
        "path_rows_expected": 32,
        "path_rows_checked": checked_path,
        "mismatches": mismatches,
        "max_abs_diff": max_diff,
        "all_exact": not mismatches and checked_core == 128 and checked_path == 32 and max_diff <= 1e-12,
        "training_policy": frozen["training_policy"],
        "no_retraining_or_threshold_change": True,
    }


def main(argv=None):
    p = argparse.ArgumentParser(description="ATS 3.9.1 locked model bridge (NO BET)")
    sub = p.add_subparsers(dest="cmd", required=True)
    pr = sub.add_parser("predict", help="run pinned frozen models on feature rows")
    pr.add_argument("--features", required=True)
    pr.add_argument("--source-commit", required=True)
    pr.add_argument("--out", required=True)
    vw = sub.add_parser("verify-week16", help="verify exact Week 16 lock + Path reproduction")
    vw.add_argument("--features", required=True)
    vw.add_argument("--lock", required=True)
    vw.add_argument("--path-shadow", required=True)
    vw.add_argument("--out-report", required=True)
    a = p.parse_args(argv)
    try:
        if a.cmd == "predict":
            feature_doc = json.loads(Path(a.features).read_text(encoding="utf-8"))
            doc = predict(feature_doc, a.source_commit,
                          feature_doc_sha256=sha256_file(a.features),
                          command=["python", "-m", "ats39.model_runner"] + list(argv or []))
            result = {
                "status": "PREDICTED", "season": doc["season"], "week": doc["week"],
                "prediction_rows": len(doc["predictions"]),
                "path_rows": len(doc["path_predictions"]),
                "missing_core_rows": sum(1 for r in doc["predictions"] if r["p"] is None),
                "missing_path_rows": sum(1 for r in doc["path_predictions"] if r["p"] is None),
                "out": a.out, "no_bet": "NO BET",
            }
        else:
            result = verify_week16_predictions(a.features, a.lock, a.path_shadow)
            result["out_report"] = a.out_report
        out = Path(a.out if a.cmd == "predict" else a.out_report)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(
            doc if a.cmd == "predict" else result, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
        if a.cmd == "verify-week16" and not result["all_exact"]:
            print(json.dumps(result, indent=2, sort_keys=True))
            return 2
    except (ModelRunnerError, ValueError, OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "FAIL", "error": str(exc)}, indent=2, sort_keys=True))
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
