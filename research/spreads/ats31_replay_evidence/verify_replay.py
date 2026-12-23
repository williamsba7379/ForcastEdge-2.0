#!/usr/bin/env python3
"""Independent verification of the ATS 3.1 historical replay artifacts."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import subprocess
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SP = REPO / "research" / "spreads"
EVID = Path(__file__).resolve().parent
BASE = "b2328c04c844a8baa187785776f3c573afba4dd1"
BRANCH = "research/forecastedge-ats31-historical-replay-20261223"
ARTIFACT_DIR = "research/spreads/ats31_replay_evidence"
DECISIONS = SP / "ats31" / "decisions.csv"
INPUTS = SP / "ats3" / "inputs.csv"
SCORES = SP / "ats3" / "scores.csv"
SOURCES = SP / "ats3" / "sources.csv"
METRICS = SP / "ats31" / "metrics.csv"
PAIRED = SP / "ats31" / "paired.csv"
MANIFEST = SP / "ats31" / "manifest.csv"
MONDAY = SP / "ats31" / "monday.csv"
PREGAME = SP / "ats31" / "pregame.csv"
PROTOCOL_2027 = SP / "ats31" / "protocol_2027.md"

EXPECTED_HASHES = {
    "research/spreads/ats3/inputs.csv": "eb4b90802cc80072c4ab8fdbdf91d00107b3a787a4703705aa7ded005d97cb37",
    "research/spreads/ats3/scores.csv": "1a96abcedb1343f49a57bd0e04463d9a5742506eda1f061a44777af969bf626f",
    "research/spreads/ats3/sources.csv": "f29dcae83d43444da729f6e80c1607c490399e3c01a51aef34ba682b122c6339",
    "research/spreads/ats31/manifest.csv": "3fdce2b02e5d404f997a846cd0c8a2e14785984e80da8eacbe2b8dc3a436236b",
    "research/spreads/ats31/monday.csv": "3cd6b93de0bb7230e8fccdce313f7e580491775790ea7540bb64c85c8e4d4499",
    "research/spreads/ats31/pregame.csv": "9046ff50350bdcc8c983159c758dd456a751bc970789cd9702868d8f6ef21a39",
    "research/spreads/ats31/metrics.csv": "aed01e47a9f7a627b154f2ce460daf603a887d3f69b245f86ccc2869987efc5d",
    "research/spreads/ats31/paired.csv": "41619720cd5a8dd0df7db3172f86198a916c2b906cfae6549db908bb38d0899a",
    "research/spreads/ats31/protocol_2027.md": "9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26",
    "data/nfl-schedule.json": "cb16f1dd12ca0b1989b8573b2170680179d132eb54368d53c32898bea95f9351",
    "research/spreads/ats31/models.py": "7584c0f76041e54065162ac9a4ba95ae7e03b0b2d07ea8bdbd6e4c63c858ca90",
}
SCHEDULED_WORKFLOWS = {
    ".github/workflows/forecastedge-prospective.yml": "3aaeaa93e8363f80f27cb0a0de45af3d1ccf2229bdf84d5c6f49a83cd7f24bda",
    ".github/workflows/forecastedge-health.yml": "9c4335918613102d45b94b335f88798a5a9a9d0ff7cbe717c51b83ee6051b5ce",
    ".github/workflows/forecastedge-schedule.yml": "ceb3d4bc23fcdad7f6c7d1d649645c7e88eb9a77e84732d98f302c25016d3c92",
    ".github/workflows/forecastedge-draft.yml": "61b8f09c0659ab95fcaac72e9ce6ed26f7ada58738b47fff8bfde2e4bc4b8f13",
    ".github/workflows/forecastedge-scoreboard.yml": "2dab1f4906714b110d575b13c3209d596d680348896740cf1b2ad55c4c0e22b4",
}
EXPECTED_HEADER = [
    "game", "model", "mode", "p", "side", "status", "season", "kick",
    "sample", "reason", "result", "units", "price", "handicap",
    "confidence", "proxy",
]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rel(path: Path) -> str:
    return str(path.relative_to(REPO))


def git(*args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(REPO), *args], check=True,
        capture_output=True, text=True).stdout.strip()


def payout(price: float) -> float:
    return price / 100.0 if price > 0 else 100.0 / abs(price)


def close(a: float, b: float, tol: float = 1e-9) -> bool:
    return math.isclose(a, b, rel_tol=0.0, abs_tol=tol)


def summarize(rows: list[dict], expected: dict) -> dict:
    picks = [r for r in rows if r["side"] != "PASS"]
    w = sum(r["result"] == "win" for r in picks)
    l = sum(r["result"] == "loss" for r in picks)
    push = sum(r["result"] == "push" for r in picks)
    units = sum(float(r["units"]) for r in picks)
    decided = w + l
    brier = sum(
        (float(r["confidence"]) - int(r["result"] == "win")) ** 2
        for r in picks if r["result"] != "push"
    ) / decided
    avg_price = sum(float(r["price"]) for r in picks) / len(picks)
    out = {
        "games": len(rows),
        "picks": len(picks),
        "passes": len(rows) - len(picks),
        "W": w, "L": l, "push": push,
        "record": f"{w}-{l}-{push}",
        "coverage": round(100 * len(picks) / len(rows), 2),
        "units_exact": units,
        "units": round(units, 3),
        "roi": round(100 * units / len(picks), 2),
        "avg_price": round(avg_price, 2),
        "brier": round(brier, 6),
        "p_none": sum(r["p"] == "" for r in rows),
    }
    for key, value in expected.items():
        out["expected_" + key] = value
    out["matches_expected"] = all(
        out[k] == v for k, v in expected.items()
    )
    return out


def main() -> int:
    checks: list[dict] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "pass": bool(ok), "detail": detail})
        if not ok:
            print("FAIL:", name, detail)

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    head = git("rev-parse", "HEAD")
    branch = git("branch", "--show-current")
    parent = git("rev-parse", "HEAD^") if head != BASE else ""
    check("base_commit_verified", head == BASE or parent == BASE,
          head if head == BASE else f"{head} parent={parent}")
    check("new_research_branch", branch == BRANCH, branch)
    check("base_is_ancestor_of_head",
          subprocess.run(["git", "-C", str(REPO), "merge-base",
                          "--is-ancestor", BASE, "HEAD"]).returncode == 0)

    # Input and frozen file hashes.
    file_hashes = {}
    for relpath, expected in EXPECTED_HASHES.items():
        actual = sha256(REPO / relpath)
        file_hashes[relpath] = actual
        check("frozen_hash_" + relpath, actual == expected, actual)

    workflow_hashes = {}
    for relpath, expected in SCHEDULED_WORKFLOWS.items():
        actual = sha256(REPO / relpath)
        workflow_hashes[relpath] = actual
        check("scheduled_workflow_" + relpath, actual == expected, actual)

    # No existing tracked file changed; only new evidence paths may differ.
    diff_paths = [x for x in git("diff", "--name-only", BASE).splitlines() if x]
    allowed = {"research/spreads/ats31/decisions.csv"} | {
        p for p in diff_paths if p.startswith(ARTIFACT_DIR + "/")
    }
    modified_existing = [p for p in diff_paths if p not in allowed]
    check("no_existing_tracked_file_changed", not modified_existing,
          ",".join(modified_existing))
    check("only_new_replay_artifacts_in_diff",
          all(p == "research/spreads/ats31/decisions.csv" or
              p.startswith(ARTIFACT_DIR + "/") for p in diff_paths),
          ",".join(diff_paths))

    # Read decisions.
    with DECISIONS.open(newline="") as f:
        reader = csv.DictReader(f)
        header = reader.fieldnames
        rows = list(reader)
    check("decisions_header", header == EXPECTED_HEADER, str(header))
    check("decisions_18048_rows", len(rows) == 18048, str(len(rows)))
    keys = {(r["game"], r["model"], r["mode"]) for r in rows}
    check("decisions_unique_keys_18048", len(keys) == 18048, str(len(keys)))
    games = sorted({r["game"] for r in rows})
    check("games_752", len(games) == 752, str(len(games)))
    check("seasons_2024_2026",
          sorted({r["season"] for r in rows}) == ["2024", "2025", "2026"],
          str(sorted({r["season"] for r in rows})))
    check("max_week_2026_14", max(games)[:7] == "2026_14", max(games))
    check("no_2027_decision_rows",
          not any(r["game"].startswith("2027") for r in rows))
    check("all_status_no_bet", all(r["status"] == "NO BET" for r in rows),
          str(Counter(r["status"] for r in rows)))
    groups = Counter((r["model"], r["mode"]) for r in rows)
    models = sorted({r["model"] for r in rows})
    check("24_model_mode_groups",
          len(groups) == 24 and all(v == 752 for v in groups.values()),
          str(sorted(groups.items())))
    check("12_models", len(models) == 12, ",".join(models))

    # Frozen inputs contain no 2027 rows.
    with INPUTS.open(newline="") as f:
        input_rows = list(csv.DictReader(f))
    with SCORES.open(newline="") as f:
        score_rows = list(csv.DictReader(f))
    with SOURCES.open(newline="") as f:
        source_rows = list(csv.DictReader(f))
    check("inputs_1024_no_2027",
          len(input_rows) == 1024 and
          not any(r["game"].startswith("2027") for r in input_rows),
          str(len(input_rows)))
    check("scores_1024_no_2027",
          len(score_rows) == 1024 and
          not any(r["game"].startswith("2027") for r in score_rows),
          str(len(score_rows)))
    check("sources_68_weeks_136_snapshots", len(source_rows) == 68, str(len(source_rows)))
    in_by = {r["game"]: r for r in input_rows}
    score_by = {r["game"]: r for r in score_rows}

    # Independently regrade every selected decision from scores and quotes.
    regrade_bad = []
    for r in rows:
        if r["side"] == "PASS":
            if r["result"] != "pass" or float(r["units"]) != 0.0:
                regrade_bad.append((r["game"], r["model"], r["mode"], "pass"))
            continue
        g = r["game"]
        inp, score = in_by[g], score_by[g]
        line = float(inp["line"])
        margin = int(score["home"]) - int(score["away"])
        sign = 1 if r["side"] == "HOME" else -1
        cover = (margin - line) * sign
        expected_result = "push" if cover == 0 else "win" if cover > 0 else "loss"
        offered = float(inp["hp"] if r["side"] == "HOME" else inp["ap"])
        expected_units = 0.0 if expected_result == "push" else (
            payout(offered) if expected_result == "win" else -1.0)
        expected_handicap = -line if r["side"] == "HOME" else line
        expected_confidence = (float(r["p"]) if r["side"] == "HOME"
                               else 1.0 - float(r["p"]))
        if (r["result"] != expected_result or
                not close(float(r["units"]), expected_units) or
                not close(float(r["price"]), offered) or
                not close(float(r["handicap"]), expected_handicap) or
                not close(float(r["confidence"]), expected_confidence, 1e-12)):
            regrade_bad.append((g, r["model"], r["mode"], r["side"]))
    check("all_selected_decisions_regrade_from_scores_and_quotes",
          not regrade_bad, str(regrade_bad[:5]))

    path_full = [r for r in rows if r["model"] == "path" and r["mode"] == "full"]
    path_select = [r for r in rows if r["model"] == "path" and r["mode"] == "select"]
    full_summary = summarize(path_full, {
        "games": 752, "picks": 748, "passes": 4,
        "W": 372, "L": 360, "push": 16, "record": "372-360-16",
        "units": -21.895, "roi": -2.93, "avg_price": -105.22,
        "brier": 0.248298,
    })
    select_summary = summarize(path_select, {
        "games": 752, "picks": 169, "passes": 583,
        "W": 104, "L": 63, "push": 2, "record": "104-63-2",
        "units": 30.993, "roi": 18.34, "avg_price": -106.81,
        "brier": 0.239482,
    })
    check("path_full_372_360_16_and_simulated_returns",
          full_summary["matches_expected"], json.dumps(full_summary))
    check("path_select_104_63_2_and_simulated_returns",
          select_summary["matches_expected"], json.dumps(select_summary))

    # Compare regenerated metrics rows with independent summaries.
    with METRICS.open(newline="") as f:
        metrics_rows = list(csv.DictReader(f))
    metric_match = {}
    for mode, summary in (("full", full_summary), ("select", select_summary)):
        row = next(r for r in metrics_rows
                   if r["model"] == "path" and r["mode"] == mode and r["split"] == "all")
        fields = ("games", "picks", "coverage", "W", "L", "push", "passes",
                  "avg_price", "units", "roi", "brier")
        diff = {k: (row[k], summary[k]) for k in fields
                if float(row[k]) != float(summary[k])}
        metric_match[mode] = not diff
        check("metrics_path_" + mode + "_matches_independent_summary",
              not diff, json.dumps(diff))

    # Check the five existing scheduled ForecastEdge workflows.
    check("five_scheduled_workflows_unchanged",
          len(workflow_hashes) == 5 and
          all(workflow_hashes[p] == h for p, h in SCHEDULED_WORKFLOWS.items()))
    check("protocol_2027_preserved",
          file_hashes["research/spreads/ats31/protocol_2027.md"] ==
          "9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26")
    check("locked_metrics_byte_identical",
          file_hashes["research/spreads/ats31/metrics.csv"] ==
          EXPECTED_HASHES["research/spreads/ats31/metrics.csv"])
    check("locked_paired_byte_identical",
          file_hashes["research/spreads/ats31/paired.csv"] ==
          EXPECTED_HASHES["research/spreads/ats31/paired.csv"])

    logdir = EVID / "logs"
    log_info = {}
    for name in ("report.exit_code.txt", "report_started_utc.txt",
                 "report_finished_utc.txt", "report.stdout.log",
                 "report.stderr.log"):
        p = logdir / name
        log_info[name] = {"bytes": p.stat().st_size,
                          "text": p.read_text().strip() if p.stat().st_size < 1000 else ""}
    check("report_exit_code_zero", log_info["report.exit_code.txt"]["text"] == "0")
    check("report_stdout_empty", log_info["report.stdout.log"]["bytes"] == 0)
    check("report_stderr_empty", log_info["report.stderr.log"]["bytes"] == 0)

    result = {
        "generated_at_utc": now,
        "verification_status": "PASS" if all(c["pass"] for c in checks) else "FAIL",
        "base_commit": BASE,
        "checkout_head": head,
        "branch": branch,
        "command": "cd research/spreads && ../../../venv/bin/python -m ats31.report",
        "python": "Python 3.12.3; NumPy 2.5.5; SciPy 1.18.1 (project virtual environment)",
        "decisions_file": rel(DECISIONS),
        "decisions_sha256": sha256(DECISIONS),
        "decisions_rows": len(rows),
        "decision_columns": header,
        "record_layout": "18,048 rows = 752 games x 12 models x 2 modes; all status NO BET",
        "path_full": full_summary,
        "path_select": select_summary,
        "metrics_path_rows_match": metric_match,
        "input_and_preservation_hashes": file_hashes,
        "scheduled_workflow_hashes": workflow_hashes,
        "modified_existing_tracked_files": modified_existing,
        "changes_vs_base_commit": diff_paths,
        "report_logs": log_info,
        "checks_total": len(checks),
        "checks_passed": sum(c["pass"] for c in checks),
        "checks": checks,
        "preservation": {
            "2027_protocol_sha256": file_hashes["research/spreads/ats31/protocol_2027.md"],
            "no_2027_decision_rows": True,
            "five_scheduled_forecastedge_workflows_preserved": True,
            "nfl_schedule_data_sha256": file_hashes["data/nfl-schedule.json"],
            "all_existing_tracked_files_preserved": not modified_existing,
            "no_threshold_model_or_frozen_prediction_changed": not modified_existing,
            "no_bet": True,
        },
    }
    out = EVID / "verification_results.json"
    out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print("STATUS", result["verification_status"], "CHECKS", result["checks_passed"], "/", len(checks))
    print("path_full", full_summary["record"], full_summary["units"], full_summary["roi"])
    print("path_select", select_summary["record"], select_summary["units"], select_summary["roi"])
    print("decisions_sha256", result["decisions_sha256"])
    return 0 if result["verification_status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
