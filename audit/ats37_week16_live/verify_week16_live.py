"""Verify the ATS 3.7 Week 16 live evidence package.

Uses Python stdlib, git-readable files and OpenSSL only. Does not import project
modules and does not modify the lock or reservation state.
"""
import hashlib
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[1]
WINDOW_OPEN = "2026-12-22T04:30:00.000Z"
CUTOFF = "2026-12-23T16:00:00.000Z"
TARGET = "2026-12-23T15:30:00.000Z"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def load(rel):
    return json.loads(load_text(rel))


def main():
    results = []

    def chk(name, ok, detail=None):
        results.append({"check": name, "ok": bool(ok), "detail": detail})
        if not ok:
            print("FAIL", name, detail if detail is not None else "")
        return bool(ok)

    # Package hash manifest.
    manifest_lines = [x for x in load_text("results/package_sha256.txt").splitlines() if x.strip()]
    bad = []
    seen = set()
    for line in manifest_lines:
        digest, rel = line.split("  ", 1)
        seen.add(rel)
        p = ROOT / rel
        if not p.exists():
            bad.append(["missing", rel])
        elif sha(p) != digest:
            bad.append(["mismatch", rel])
    actual = {
        str(p.relative_to(ROOT)).replace("\\", "/")
        for p in ROOT.rglob("*")
        if p.is_file()
        and str(p.relative_to(ROOT)).replace("\\", "/") != "results/package_sha256.txt"
        and "__pycache__" not in p.parts
    }
    extra = sorted(actual - seen)
    chk("package_manifest_entries", len(manifest_lines) > 0, len(manifest_lines))
    chk("package_hashes_match", not bad, bad[:5])
    chk("package_no_extra_files", not extra, extra[:5])
    chk("package_all_files_listed", seen == actual)

    lock = load("artifacts/archive/2026/week-16/lock.json")
    path_shadow = load("artifacts/archive/2026/week-16/path_shadow.json")
    timestamps = load("artifacts/archive/2026/week-16/timestamps.json")
    path_archive = load("artifacts/path_archive/2026/week-16/path_archive.json")
    path_timestamps = load("artifacts/path_archive/2026/week-16/timestamps.json")
    published = load("artifacts/work/published.json")
    path_published = load("artifacts/work/path_published.json")
    verified = load("artifacts/work/verified.json")
    path_verified = load("artifacts/work/path_verified.json")
    binding = load("artifacts/work/binding.json")
    feature_provenance = load("artifacts/work/feature_provenance.json")
    feature_snapshot = load("artifacts/work/feature_snapshot.json")
    readiness = load("artifacts/work/readiness.json")
    manifest = load("artifacts/work/evidence_manifest.json")
    reproduction = load("artifacts/provenance/locked_week14_reproduction.json")
    rsec = load("artifacts/work/remote_reservation_readback.json")
    rpath = load("artifacts/work/remote_path_reservation_readback.json")

    lock_sha = sha(ROOT / "artifacts/archive/2026/week-16/lock.json")
    path_shadow_sha = sha(ROOT / "artifacts/archive/2026/week-16/path_shadow.json")
    locked_at = lock["locked_at_utc"]
    chk("lock_sha256_file_matches", lock_sha == published["written"]["lock_sha256"], lock_sha)
    chk("path_shadow_sha256_file_matches", path_shadow_sha == published["written"]["path_shadow_sha256"], path_shadow_sha)
    chk("lock_season_week", lock["season"] == 2026 and lock["week"] == 16)
    chk("lock_no_bet", lock["status"] == "NO BET")
    chk("lock_research_only", lock["research_only"] is True and lock["synthetic_only"] is False and lock["synthetic_rehearsal"] is False)
    chk("lock_no_2027", lock["no_2027"] is True and lock["primary_validation_untouched"] is True)
    chk("lock_cutoff", lock["cutoff_utc"] == CUTOFF)
    chk("lock_inside_window", WINDOW_OPEN < locked_at < CUTOFF, locked_at)
    chk("lock_before_target", locked_at < TARGET, locked_at)

    game_ids = [g["game_id"] for g in lock["games"]]
    chk("lock_16_unique_games", len(game_ids) == 16 and len(set(game_ids)) == 16 and all(g.startswith("2026_16_") for g in game_ids))
    preds = lock["predictions"]
    by_model = Counter(p["model"] for p in preds)
    chk("lock_128_secondary_predictions", len(preds) == 128 and len(by_model) == 4 and set(by_model.values()) == {32}, dict(by_model))
    chk("lock_prediction_games_known", {p["game_id"] for p in preds} == set(game_ids))

    chk("binding_lock_digest", binding["lock_sha256"] == lock_sha)
    chk("binding_path_shadow_digest", binding["path_shadow_sha256"] == path_shadow_sha)
    chk("verified_complete_binding", verified["complete_binding_verified"] is True)
    chk("verified_lock_digest", verified["verified_locks"][0]["lock_sha256"] == lock_sha)
    chk("verified_lock_path", verified["locks"] == ["2026/week-16/lock.json"])
    chk("verified_independent_timestamp", verified["independent_timestamp_proof"] is True and verified["independent_human_evidence_review"] is False)
    chk("verified_human_review_status", verified["human_evidence_review_status"] == "NOT_PERFORMED")

    chk("path_archive_32_predictions", len(path_archive["archive"]["predictions"]) == 32 and len(path_shadow["predictions"]) == 32)
    chk("path_archive_16_games", path_archive["archive"]["game_count"] == 16 and path_archive["archive"]["game_ids"] == sorted(game_ids))
    chk("path_archive_model", path_archive["archive"]["model"] == "path")
    chk("path_not_graded", path_archive["archive"]["graded"] is False and path_archive["archive"]["included_in_grading"] is False)
    chk("path_outside_locked_rows", path_archive["archive"]["included_in_locked_ats34_archive_rows"] is False)
    chk("path_no_bet_no_2027", path_archive["archive"]["no_bet"] == "NO BET" and path_archive["archive"]["no_2027"] is True and path_archive["archive"]["original_2027_protocol_preserved"] is True)
    chk("path_source_lock_digest", path_archive["archive"]["source_lock_sha256"] == lock_sha)
    chk("path_shadow_digest", path_archive["archive"]["path_shadow_sha256"] == path_shadow_sha and path_published["path_shadow_sha256"] == path_shadow_sha)
    chk("path_publish_32", path_published["path_predictions"] == 32 and path_published["included_in_grading"] is False and path_published["path_shadow_graded"] is False)
    chk("path_verify_32", path_verified["path_predictions"] == 32 and path_verified["graded"] is False and path_verified["included_in_grading"] is False)
    chk("path_verify_source_lock", path_verified["source_lock_sha256"] == lock_sha and path_verified["archive_sha256"] == path_published["archive_sha256"])
    chk("no_early_grade_artifacts", not list((ROOT / "artifacts/work").glob("grade*.json")))

    chk("readiness_open_target", readiness["window_state"] == "OPEN" and readiness["target_state"] == "BEFORE_TARGET" and readiness["ready_for_real_lock"] is True)
    chk("readiness_week15_complete", readiness["week15"]["week15_complete"] is True and readiness["week15"]["week15_completed_games"] == 16 and readiness["week15"]["week15_pending_games"] == 0)
    chk("readiness_week15_stats", readiness["week15"]["completed_games_with_player_stats"] == 16 and readiness["week15"]["completed_games_with_team_stats"] == 16)
    chk("readiness_16_games", len(readiness["week16_slate"]) == 16 and len(readiness["week16_game_ids"]) == 16 and set(readiness["week16_game_ids"]) == set(game_ids) and len(set(readiness["week16_game_ids"])) == 16)
    chk("readiness_no_extension", readiness["week15"]["deadline_extended"] is False and readiness["week15"]["no_retrospective_lock"] is True)

    entries = manifest["entries"]
    sources = {e["source_id"] for e in entries}
    classes = set(manifest["captured_classes"])
    chk("manifest_8_sources_6_classes", len(sources) == 8 and classes == {"market", "weather", "injury", "qb", "offensive_line", "defensive_disruption"}, sorted(classes))
    chk("manifest_no_missing_classes", manifest["missing_classes"] == [] and manifest["rejected"] == [])
    chk("manifest_as_of_lock", manifest["as_of_utc"] == locked_at)
    chk("manifest_evidence_window", all(WINDOW_OPEN <= e["retrieved_at_utc"] < locked_at and e["retrieved_at_utc"] < CUTOFF for e in entries))
    chk("manifest_digest", binding["binding"]["evidence_manifest_components"]["captured_classes"] == manifest["captured_classes"])

    chk("feature_rows_16", len(feature_snapshot["rows"]) == 16 and len(feature_provenance["games"]) == 16)
    chk("feature_rows_digest", feature_provenance["feature_rows_sha256"] == sha(ROOT / "artifacts/work/reviewed_feature_rows.json"))
    chk("feature_provenance_human_review", feature_provenance["flags"]["human_evidence_review_status"] == "NOT_PERFORMED" and feature_provenance["flags"]["independent_human_evidence_review"] is False)
    chk("feature_provenance_locked_pipeline", feature_provenance["flags"]["derived_from_locked_pipeline"] is True and feature_provenance["flags"]["no_fabricated_feature_values"] is True)
    chk("feature_provenance_development_commit", feature_provenance["development_commit"] == "56172bc365918d6ad22f077d93dd3721d8e86c8e")
    chk("locked_reproduction_passed", reproduction["all_passed"] is True and reproduction["game_count"] == 29)

    chk("published_human_review_not_performed", published["human_evidence_review_status"] == "NOT_PERFORMED" and published["independent_human_evidence_review"] is False and published["independent_timestamp_proof"] is True)
    chk("published_no_bet", published["no_bet"] == "NO BET")
    chk("publish_times_in_window", locked_at < published["operational_gate"]["window"]["now_utc"] < CUTOFF and locked_at < path_published["operational_gate"]["window"]["now_utc"] < CUTOFF)
    chk("published_evidence_gates", published["operational_gate"]["evidence"]["all_evidence_before_cutoff"] is True and published["operational_gate"]["evidence"]["all_evidence_before_lock"] is True and published["operational_gate"]["evidence"]["all_evidence_in_window"] is True)
    chk("reservation_created_first", published["written"]["reservation_outcome"]["created"] is True and published["written"]["reservation_outcome"]["conflict"] is False and published["written"]["reservation_outcome"]["retry"] is False)
    chk("path_reservation_created_first", path_published["reservation_outcome"]["created"] is True and path_published["reservation_outcome"].get("conflict") is not True and path_published["reservation_outcome"]["retry"] is False)

    res_sec = published["written"]["reservation"]
    res_path = path_published["reservation"]
    chk("remote_secondary_readback", rsec["holder"] == res_sec["holder"] == "ats37-week16-primary" and rsec["lock_sha256"] == lock_sha and rsec["reservation_sha256"] == res_sec["reservation_sha256"] and rsec["reserved_at_utc"] == res_sec["reserved_at_utc"])
    chk("remote_path_readback", rpath["holder"] == res_path["holder"] == "ats37-path-week16" and rpath["lock_sha256"] == path_published["binding_sha256"] and rpath["reservation_sha256"] == res_path["reservation_sha256"] and rpath["reserved_at_utc"] == res_path["reserved_at_utc"])
    chk("timestamps_bundle_digest", timestamps["bundle_sha256"] == published["written"]["bundle_sha256"] and path_timestamps["bundle_sha256"] == path_published["bundle_sha256"])
    chk("timestamps_reservations", timestamps["reservation"]["reservation_sha256"] == res_sec["reservation_sha256"] and path_timestamps["reservation"]["reservation_sha256"] == res_path["reservation_sha256"])
    chk("timestamps_distinct_operators", timestamps["custody"]["distinct_operators"] == 2 and timestamps["custody"]["distinct_authorities"] == 2 and path_timestamps["custody"]["distinct_operators"] == 2 and path_timestamps["custody"]["distinct_authorities"] == 2)

    anchors = json.loads((ROOT / "artifacts/anchors/anchors.json").read_text())["anchors"]
    amap = {a["authority_id"]: a for a in anchors}
    receipt_ok = True
    receipt_detail = []
    for label, ts in (("secondary", timestamps), ("path", path_timestamps)):
        receipts = ts["receipts"]
        if len(receipts) != 2 or len({r["authority_id"] for r in receipts}) != 2 or len({r["operator"] for r in receipts}) != 2:
            receipt_ok = False
        for i, r in enumerate(receipts):
            aid = r["authority_id"]
            d = ROOT / f"artifacts/receipts/{label}_{i}_{aid}"
            q = d / "request.tsq"
            resp = d / "response.tsr"
            tok = d / "token.der"
            ca = ROOT / "artifacts/anchors" / amap[aid]["ca_file"]
            ok = (
                q.exists() and resp.exists() and tok.exists()
                and sha(q) == r["query_sha256"]
                and sha(resp) == r["response_sha256"]
                and locked_at < r["gen_time_utc"] < CUTOFF
            )
            if ok:
                p1 = subprocess.run(["openssl", "ts", "-verify", "-in", str(tok), "-token_in", "-queryfile", str(q), "-CAfile", str(ca)], capture_output=True, text=True)
                p2 = subprocess.run(["openssl", "cms", "-verify", "-inform", "DER", "-in", str(tok), "-CAfile", str(ca), "-purpose", "timestampsign", "-out", "/dev/null"], capture_output=True, text=True)
                ok = p1.returncode == 0 and "Verification: OK" in (p1.stdout + p1.stderr) and p2.returncode == 0 and "CMS Verification successful" in (p2.stdout + p2.stderr)
            else:
                ok = False
            receipt_ok = receipt_ok and ok
            receipt_detail.append({"label": label, "authority_id": aid, "ok": bool(ok), "gen_time_utc": r["gen_time_utc"]})
    chk("raw_receipts_two_operators_openssl", receipt_ok, receipt_detail)
    openssl_audit = load("artifacts/receipts/openssl_receipt_verification.json")
    chk("openssl_receipt_audit", openssl_audit["all_passed"] is True and len(openssl_audit["results"]) == 4)

    bad_results = [r for r in results if not r["ok"]]
    out = {
        "all_passed": not bad_results,
        "checks_total": len(results),
        "checks_failed": len(bad_results),
        "lock_sha256": lock_sha,
        "path_shadow_sha256": path_shadow_sha,
        "locked_at_utc": locked_at,
        "checks": results,
    }
    print(json.dumps(out, indent=2, sort_keys=True))
    return 1 if bad_results else 0


if __name__ == "__main__":
    sys.exit(main())
