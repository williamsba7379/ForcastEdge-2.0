#!/usr/bin/env python3
"""Focused fail-closed checks for the Pareto 3.0 manual shadow pilot.

Covers source URL syntax, OL player IDs, timestamps, evidence freshness and
duplicate player protection. Standard library only. No network calls.
"""
import argparse
import copy
import json
import sys
from datetime import timedelta
from pathlib import Path

TEAMS = "ARI ATL BAL BUF CAR CHI CIN CLE DAL DEN DET GB HOU IND JAX KC LV LAC LA MIA MIN NE NO NYG NYJ PHI PIT SF SEA TB TEN WAS".split()
CHECKS = []


def record(category, name, ok, detail=""):
    item = {"category": category, "name": name, "ok": bool(ok), "detail": str(detail)}
    CHECKS.append(item)
    print(("PASS" if item["ok"] else "FAIL"), "|", category, "|", name, "|", item["detail"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    p3 = repo / "research/pareto3"
    sys.path.insert(0, str(p3))
    sys.path.insert(0, str(repo / "research/pareto2"))
    import trial

    cutoff = trial.time("2026-12-23T16:00Z")
    window_start = cutoff - timedelta(hours=24)
    now = trial.time("2026-12-23T15:59Z")

    def reject_value_error(fn):
        """Return True only when fn fails closed with ValueError."""
        try:
            fn()
        except ValueError:
            return True
        return False

    def evidence_accepts(packet, team="WAS", game="2026_16_TEN_WAS"):
        try:
            trial.evidence(packet, game, team, now, window_start)
            return True
        except Exception:
            return False

    slate = dict(week=16, source="approved research snapshot 2026-12-23", captured="2026-12-23T14:00Z", games={})
    feed = {}
    for away, home in zip(TEAMS[::2], TEAMS[1::2]):
        gid = f"2026_16_{away}_{home}"
        slate["games"][gid] = "2026-12-27T18:00Z"
        x = dict(B=1, FO=1, SO=1, Select=1, margin=2, protection=-0.04, disruption=0, schedule_delta=0, trend=-5)
        feed[gid] = dict(features=x, matchup=0, rest=0, captured="2026-12-23T14:00Z", evidence={away: None, home: None})

    game = "2026_16_TEN_WAS"
    team = "WAS"
    base = dict(team=team, game=game, reviewed=True, official=True,
                source="https://example.org/official-injury-report",
                captured="2026-12-23T15:00Z", published="2026-12-23T13:00Z")
    qb = dict(base, starter="New Starter", baseline="Old Starter",
              stats_asof="2026-12-22T13:00Z", starter_aya=8, baseline_aya=6,
              same_team_attempts=[80, 81])
    ol = [dict(base, player_id=f"00-000000{i}", position=pos, player=f"Player {i}", status="out")
          for i, pos in enumerate("LT LG C RG RT".split())]
    valid_packet = dict(qb=copy.deepcopy(qb), ol=copy.deepcopy(ol))

    def build_accepts(sl=slate, fd=feed):
        try:
            trial.build(sl, fd, now)
            return True
        except Exception:
            return False

    # 1. Source URLs -------------------------------------------------------
    invalid_urls = [
        None, 123, "", "   ", "http://example.org/x", "ftp://example.org/x",
        "https:///path", "https://?", "https://#", "https://.", "https://user@:80",
        "https://exa mple.org/x", "https://example.org/x\n", " https://example.org/x",
        "https://:443/x", "https://example.org:bad/x", "https://user@/x", "https://..",
    ]
    good_url = evidence_accepts(valid_packet)
    bad_qb = []
    for value in invalid_urls:
        pkt = dict(ol=None, qb=dict(copy.deepcopy(qb), source=value))
        if not reject_value_error(lambda p=pkt: trial.evidence(p, game, team, now, window_start)):
            bad_qb.append(repr(value))
    record("source URLs", "Valid https host URL is accepted for QB and OL", good_url)
    record("source URLs", f"All {len(invalid_urls)} malformed/non-https QB source URLs raise ValueError",
           not bad_qb, f"accepted_bad={bad_qb}")
    bad_ol = []
    for value in invalid_urls:
        line = copy.deepcopy(ol)
        line[0]["source"] = value
        pkt = dict(ol=line, qb=None)
        if not reject_value_error(lambda p=pkt: trial.evidence(p, game, team, now, window_start)):
            bad_ol.append(repr(value))
    record("source URLs", f"All {len(invalid_urls)} malformed/non-https OL source URLs raise ValueError",
           not bad_ol, f"accepted_bad={bad_ol}")

    # 2. OL player IDs -----------------------------------------------------
    valid_ids = evidence_accepts(dict(ol=copy.deepcopy(ol), qb=None))
    record("OL player IDs", "Five distinct nonblank player_id values are accepted", valid_ids)
    id_cases = {}
    c = copy.deepcopy(ol); c[0].pop("player_id"); id_cases["missing"] = c
    c = copy.deepcopy(ol); c[0]["player_id"] = None; id_cases["null"] = c
    c = copy.deepcopy(ol); c[0]["player_id"] = 1001; id_cases["integer"] = c
    c = copy.deepcopy(ol); c[0]["player_id"] = ""; id_cases["empty"] = c
    c = copy.deepcopy(ol); c[0]["player_id"] = "   "; id_cases["blank"] = c
    c = copy.deepcopy(ol); c[1]["player_id"] = c[0]["player_id"]; id_cases["duplicate_exact"] = c
    c = copy.deepcopy(ol); c[1]["player_id"] = "  " + c[0]["player_id"] + "  "; id_cases["duplicate_trimmed"] = c
    c = copy.deepcopy(ol); c[0]["position"] = "LT"; c[1]["position"] = "LT"; id_cases["duplicate_position"] = c
    accepted_ids = []
    for label, line in id_cases.items():
        pkt = dict(ol=line, qb=None)
        if not reject_value_error(lambda p=pkt: trial.evidence(p, game, team, now, window_start)):
            accepted_ids.append(label)
    record("OL player IDs", "Missing, non-string, blank and duplicate player_id records raise ValueError",
           not accepted_ids, f"accepted_bad={accepted_ids}")

    # 3. Timestamps --------------------------------------------------------
    bad_time_values = [None, 123, "", "not-a-date", "2026-12-23T15:00:00", "2026-12-23 15:00"]
    accepted_times = []
    for value in bad_time_values:
        if not reject_value_error(lambda v=value: trial.time(v)):
            accepted_times.append(repr(value))
    record("timestamps", "Non-string, malformed and timezone-naive timestamps raise ValueError",
           not accepted_times, f"accepted_bad={accepted_times}")
    ts_cases = {}
    c = dict(copy.deepcopy(qb), captured=None); ts_cases["captured_null"] = c
    c = dict(copy.deepcopy(qb), published="2026-12-23T15:01Z"); ts_cases["published_after_capture"] = c
    c = dict(copy.deepcopy(qb), captured="2026-12-23T16:00Z", published="2026-12-23T13:00Z"); ts_cases["captured_at_cutoff"] = c
    c = dict(copy.deepcopy(qb), stats_asof="2026-12-23T14:00Z"); ts_cases["stats_after_published"] = c
    c = dict(copy.deepcopy(qb), published="2026-12-23T13:00:00"); ts_cases["published_naive"] = c
    accepted_ts = []
    for label, q in ts_cases.items():
        pkt = dict(ol=None, qb=q)
        if not reject_value_error(lambda p=pkt: trial.evidence(p, game, team, now, window_start)):
            accepted_ts.append(label)
    record("timestamps", "Evidence timestamp order and cutoff bounds raise ValueError",
           not accepted_ts, f"accepted_bad={accepted_ts}")

    # 4. Evidence freshness ------------------------------------------------
    freshness = {}
    sl = copy.deepcopy(slate); sl["captured"] = "2026-12-02T12:00Z"
    freshness["stale_slate"] = not build_accepts(sl, feed)
    sl = copy.deepcopy(slate); fd = copy.deepcopy(feed); fd[game]["captured"] = "2026-12-02T12:00Z"
    freshness["stale_feed"] = not build_accepts(slate, fd)
    sl = copy.deepcopy(slate); sl["captured"] = "2026-12-25T00:00Z"
    freshness["future_slate"] = not build_accepts(sl, feed)
    sl = copy.deepcopy(slate); fd = copy.deepcopy(feed); fd[game]["captured"] = "2026-12-25T00:00Z"
    freshness["future_feed"] = not build_accepts(sl, fd)
    fd = copy.deepcopy(feed)
    fd[game]["evidence"][team] = dict(qb=dict(copy.deepcopy(qb), published="2026-12-01T12:00Z",
                                              captured="2026-12-02T12:00Z", stats_asof="2026-11-30T12:00Z"), ol=None)
    freshness["stale_qb_capture"] = not build_accepts(slate, fd)
    fd = copy.deepcopy(feed)
    fd[game]["evidence"][team] = dict(qb=dict(copy.deepcopy(qb), captured="2026-12-23T16:00Z"), ol=None)
    freshness["future_qb_capture"] = not build_accepts(slate, fd)
    old_ol = copy.deepcopy(ol); old_ol[0].update(published="2026-12-01T12:00Z", captured="2026-12-02T12:00Z")
    fd = copy.deepcopy(feed); fd[game]["evidence"][team] = dict(qb=None, ol=old_ol)
    freshness["stale_ol_capture"] = not build_accepts(slate, fd)
    fut_ol = copy.deepcopy(ol); fut_ol[0].update(captured="2026-12-23T16:00Z")
    fd = copy.deepcopy(feed); fd[game]["evidence"][team] = dict(qb=None, ol=fut_ol)
    freshness["future_ol_capture"] = not build_accepts(slate, fd)
    c = dict(copy.deepcopy(qb), captured="2026-12-23T15:59Z", published="2026-12-23T13:00Z")
    freshness["evidence_at_lock_time"] = reject_value_error(
        lambda: trial.evidence(dict(qb=c, ol=None), game, team, now, window_start))
    c = dict(copy.deepcopy(qb), captured="2026-12-22T15:59:59Z", published="2026-12-22T13:00Z")
    freshness["capture_before_window"] = reject_value_error(
        lambda: trial.evidence(dict(qb=c, ol=None), game, team, now, window_start))
    record("evidence freshness", "Stale, future, at-lock and pre-window captures raise ValueError",
           all(freshness.values()), freshness)
    sl = copy.deepcopy(slate); sl["captured"] = window_start.isoformat()
    fd = copy.deepcopy(feed)
    for row in fd.values():
        row["captured"] = window_start.isoformat()
    fd[game]["evidence"][team] = dict(qb=dict(copy.deepcopy(qb), published=window_start.isoformat(),
                                              captured=window_start.isoformat(),
                                              stats_asof="2026-12-21T13:00Z"), ol=None)
    start_ok = build_accepts(sl, fd)
    record("evidence freshness", "Capture exactly at window start is accepted (inclusive boundary)",
           start_ok, f"window_start={window_start.isoformat()}")

    # 5. Duplicate player protection --------------------------------------
    dup_name = copy.deepcopy(ol); dup_name[1]["player"] = " player 0 "
    pkt = dict(ol=dup_name, qb=None)
    dup_name_reject = reject_value_error(lambda: trial.evidence(pkt, game, team, now, window_start))
    dup_id = copy.deepcopy(ol); dup_id[1]["player_id"] = dup_id[0]["player_id"]
    pkt = dict(ol=dup_id, qb=None)
    dup_id_reject = reject_value_error(lambda: trial.evidence(pkt, game, team, now, window_start))
    dup_trim_id = copy.deepcopy(ol); dup_trim_id[2]["player_id"] = " " + dup_trim_id[0]["player_id"] + " "
    pkt = dict(ol=dup_trim_id, qb=None)
    dup_trim_reject = reject_value_error(lambda: trial.evidence(pkt, game, team, now, window_start))
    same_qb = dict(copy.deepcopy(qb), starter=" Old Starter ", baseline="old starter")
    same_qb_reject = reject_value_error(lambda: trial.evidence(dict(qb=same_qb, ol=None), game, team, now, window_start))
    blank_qb = dict(copy.deepcopy(qb), starter="  ")
    blank_qb_reject = reject_value_error(lambda: trial.evidence(dict(qb=blank_qb, ol=None), game, team, now, window_start))
    short_ol = copy.deepcopy(ol)[:-1]
    short_ol_reject = reject_value_error(lambda: trial.evidence(dict(qb=None, ol=short_ol), game, team, now, window_start))
    dup_ok = (valid_packet and dup_name_reject and dup_id_reject and dup_trim_reject
              and same_qb_reject and blank_qb_reject and short_ol_reject)
    record("duplicate player protection",
           "Duplicate OL names/IDs, duplicate QB starter/baseline, blank names and incomplete OL reject",
           dup_ok,
           f"duplicate_name={dup_name_reject} duplicate_id={dup_id_reject} duplicate_trimmed_id={dup_trim_reject} "
           f"qb_same={same_qb_reject} qb_blank={blank_qb_reject} ol_short={short_ol_reject}")

    passed = sum(1 for c in CHECKS if c["ok"])
    categories = {}
    for c in CHECKS:
        d = categories.setdefault(c["category"], {"total": 0, "passed": 0, "failed": 0})
        d["total"] += 1
        d["passed" if c["ok"] else "failed"] += 1
    print(f"\nSUMMARY checks={len(CHECKS)} pass={passed} fail={len(CHECKS) - passed}")
    for name, d in categories.items():
        print(f"CATEGORY {name}: total={d['total']} pass={d['passed']} fail={d['failed']}")
    payload = {"repo": str(repo), "commit": "7665f37685d0bdbe3636c978644c5b204670d31a",
               "checks_total": len(CHECKS), "checks_passed": passed,
               "checks_failed": len(CHECKS) - passed, "categories": categories, "results": CHECKS}
    (out / "fail_closed_matrix_results.json").write_text(json.dumps(payload, indent=2) + "\n")
    return 0 if passed == len(CHECKS) else 1


if __name__ == "__main__":
    sys.exit(main())
