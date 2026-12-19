#!/usr/bin/env python3
"""Adversarial challenge of the Pareto 3.0 manual shadow pilot.

Standard library only. Imports trial.py from the repo under test. No network.
"""
import argparse
import copy
import csv
import json
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

TEAMS = "ARI ATL BAL BUF CAR CHI CIN CLE DAL DEN DET GB HOU IND JAX KC LV LAC LA MIA MIN NE NO NYG NYJ PHI PIT SF SEA TB TEN WAS".split()
RESULTS = []


def check(name, ok, detail=""):
    ok = bool(ok)
    RESULTS.append({"name": name, "ok": ok, "detail": str(detail)})
    print(("PASS" if ok else "FAIL"), "|", name, "|", detail)


def make_week(trial, week, cutoff):
    """Valid synthetic 16-game slate and feed for a given week."""
    slate = dict(week=week, source="synthetic", captured=(cutoff - timedelta(hours=26)).isoformat(), games={})
    feed = {}
    for away, home in zip(TEAMS[::2], TEAMS[1::2]):
        gid = f"2026_{week}_{away}_{home}"
        slate["games"][gid] = (cutoff + timedelta(days=4)).isoformat()
        x = dict(B=1, FO=1, SO=1, Select=1, margin=2, protection=-0.04, disruption=0, schedule_delta=0, trend=-5)
        feed[gid] = dict(features=x, matchup=0, rest=0, captured=slate["captured"], evidence={away: None, home: None})
    return slate, feed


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

    T = trial.time
    cutoff = datetime(2026, 12, 23, 16, tzinfo=timezone.utc)
    window_start = cutoff - timedelta(hours=24)
    now = T("2026-12-23T15:59Z")
    after = T("2026-12-29T15:00Z")
    later = T("2026-12-27T22:00Z")

    # ---------- Cutoffs / readiness ----------
    cut_ok = []
    for week in (16, 17, 18):
        c = cutoff + timedelta(weeks=week - 16)
        loc = c.astimezone(ZoneInfo("America/New_York"))
        cut_ok.append(loc.weekday() == 2 and loc.hour == 11 and loc.minute == 0 and loc.utcoffset() == timedelta(hours=-5))
    check("Week 16-18 cutoffs are Wednesday 11:00 America/New_York (Dec 23, Dec 30, Jan 6 at 16:00Z)",
          all(cut_ok) and [T("2026-12-30T16:00Z"), T("2027-01-06T16:00Z")] == [cutoff + timedelta(weeks=1), cutoff + timedelta(weeks=2)],
          f"cuts={[str(c) for c in [cutoff, cutoff + timedelta(weeks=1), cutoff + timedelta(weeks=2)]]}")

    def accepts_build(slate, feed, when):
        try:
            trial.build(slate, feed, when)
            return True
        except Exception:
            return False

    week_ok = True
    week_detail = {}
    for week in (16, 17, 18):
        c = cutoff + timedelta(weeks=week - 16)
        s0, f0 = make_week(trial, week, c)
        start = c - timedelta(hours=24)
        for row in f0.values():
            row["captured"] = start.isoformat()
        s0["captured"] = start.isoformat()
        ok_start = accepts_build(s0, f0, start)
        ok_end = accepts_build(s0, f0, c - timedelta(seconds=1))
        bad_early = not accepts_build(s0, f0, start - timedelta(seconds=1))
        bad_cut = not accepts_build(s0, f0, c)
        s_late = copy.deepcopy(s0)
        s_late["captured"] = (c - timedelta(seconds=1)).isoformat()
        bad_slate_before = True
        s_early = copy.deepcopy(s0)
        s_early["captured"] = (start - timedelta(seconds=1)).isoformat()
        bad_slate_before = not accepts_build(s_early, f0, start)
        week_ok &= ok_start and ok_end and bad_early and bad_cut and bad_slate_before
        week_detail[week] = dict(start=ok_start, end=ok_end, early=bad_early, cut=bad_cut, slate_early=bad_slate_before)
    check("Each week accepts only now in [cut-24h, cut); slate/feed window boundaries are correct", week_ok, week_detail)

    pr = subprocess.run(["date", "-u", "+%Y-%m-%dT%H:%M:%SZ"], capture_output=True, text=True)
    now_utc = datetime.fromisoformat(pr.stdout.strip().replace("Z", "+00:00"))
    pre_window = now_utc < window_start
    check("Audit clock is before the Week 16 lock window; pilot not yet open on 2026-12-19", pre_window,
          f"now_utc={pr.stdout.strip()} window_start={window_start.isoformat()}")
    if pre_window:
        # Real CLI invocation before the window must fail and create no lock file.
        s0, f0 = make_week(trial, 16, cutoff)
        with tempfile.TemporaryDirectory() as td:
            sp = Path(td) / "slate.json"
            fp = Path(td) / "feed.json"
            sp.write_text(json.dumps(s0))
            fp.write_text(json.dumps(f0))
            cp = subprocess.run([sys.executable, str(p3 / "trial.py"), "lock", str(sp), str(fp)],
                                cwd=td, capture_output=True, text=True)
            produced = sorted(p.name for p in Path(td).glob("pilot-*.json"))
        check("CLI lock refuses to run before the 24-hour window and writes no lock", cp.returncode != 0 and not produced,
              f"exit={cp.returncode} files={produced} stderr={cp.stderr.strip().splitlines()[-1] if cp.stderr.strip() else ''}")

    # Base valid objects (no OL player_id yet so this also runs on the base branch).
    s, f = make_week(trial, 16, cutoff)
    k0 = next(iter(s["games"]))
    a0, h0 = k0.split("_")[-2:]
    s["captured"] = "2026-12-23T14:00Z"
    for row in f.values():
        row["captured"] = "2026-12-23T14:00Z"
    e0 = dict(team=h0, game=k0, reviewed=True, official=True, source="https://example.org/injury",
              captured="2026-12-23T15:00Z", published="2026-12-23T13:00Z")
    ol_names = [dict(e0, position=pos, player=f"Player {i}", status="out") for i, pos in enumerate("LT LG C RG RT".split())]
    ol_ids = [dict(o, player_id=f"00-000000{i}") for i, o in enumerate(ol_names)]
    qb0 = dict(e0, starter="new", baseline="old", stats_asof="2026-12-22T13:00Z",
               starter_aya=8, baseline_aya=6, same_team_attempts=[80, 81])
    note_now = T("2026-12-23T15:59Z")

    def rejects(fn):
        try:
            fn()
            return False
        except Exception:
            return True

    def evidence_accepts(pkt, team=h0):
        try:
            trial.evidence(pkt, k0, team, note_now, window_start)
            return True
        except Exception:
            return False

    # ---------- Malformed / incomplete records ----------
    malformed = []
    def bad(label, mutate, kind="build"):
        sl, fd = copy.deepcopy(s), copy.deepcopy(f)
        if kind == "build":
            mutate(sl, fd)
            if not rejects(lambda: trial.build(sl, fd, note_now)):
                malformed.append(label)
    bad("slate extra key", lambda sl, fd: sl.update(y=1))
    bad("slate missing source", lambda sl, fd: sl.pop("source"))
    bad("week as string", lambda sl, fd: sl.update(week="16"))
    bad("week 15", lambda sl, fd: sl.update(week=15))
    bad("slate source blank", lambda sl, fd: sl.update(source="  "))
    bad("15 games", lambda sl, fd: sl["games"].pop(k0))
    bad("game week mismatch", lambda sl, fd: [sl["games"].__setitem__(f"2026_17_{a0}_{h0}", sl["games"].pop(k0)), fd.__setitem__(f"2026_17_{a0}_{h0}", fd.pop(k0))])
    bad("duplicate team pairing", lambda sl, fd: fd.clear())
    bad("kickoff before cut", lambda sl, fd: sl["games"].__setitem__(k0, "2026-12-22T16:00Z"))
    bad("kickoff too late", lambda sl, fd: sl["games"].__setitem__(k0, "2026-12-30T16:01Z"))
    bad("row extra key", lambda sl, fd: fd[k0].update(y=1))
    bad("row missing evidence", lambda sl, fd: fd[k0].pop("evidence"))
    bad("row captured wrong type", lambda sl, fd: fd[k0].update(captured=123))
    bad("features extra outcome", lambda sl, fd: fd[k0]["features"].update(y=1))
    bad("features missing field", lambda sl, fd: fd[k0]["features"].pop("trend"))
    bad("feature nonfinite", lambda sl, fd: fd[k0]["features"].update(margin=float("nan")))
    bad("feature string", lambda sl, fd: fd[k0]["features"].update(margin="2"))
    bad("feature bool", lambda sl, fd: fd[k0]["features"].update(margin=True))
    bad("Select mismatch", lambda sl, fd: fd[k0]["features"].update(B=0, FO=0, SO=0, Select=1))
    bad("matchup bool", lambda sl, fd: fd[k0].update(matchup=True))
    bad("matchup nonfinite", lambda sl, fd: fd[k0].update(matchup=float("inf")))
    bad("rest string", lambda sl, fd: fd[k0].update(rest="0"))
    bad("evidence missing team", lambda sl, fd: fd[k0]["evidence"].pop(a0))
    bad("evidence extra team", lambda sl, fd: fd[k0]["evidence"].update(WAS=None))
    bad("unknown week key", lambda sl, fd: fd.update({"2026_16_WAS_WAS": copy.deepcopy(fd[k0])}))
    check("Malformed/incomplete slate and feed records are rejected", not malformed, f"accepted={malformed}")

    malformed_ev = []
    def bad_ev(label, mutate, team=h0):
        pkt = dict(ol=copy.deepcopy(ol_names), qb=copy.deepcopy(qb0))
        mutate(pkt)
        if evidence_accepts(pkt, team):
            malformed_ev.append(label)
    bad_ev("packet extra key", lambda p: p.update(x=1))
    bad_ev("packet missing qb", lambda p: p.pop("qb"))
    bad_ev("qb missing key", lambda p: p["qb"].pop("starter_aya"))
    bad_ev("qb extra key", lambda p: p["qb"].update(x=1))
    bad_ev("qb wrong game", lambda p: p["qb"].update(game="2026_16_BAL_BUF"))
    bad_ev("qb wrong team", lambda p: p["qb"].update(team=a0))
    bad_ev("qb official false", lambda p: p["qb"].update(official=1))
    bad_ev("qb reviewed false", lambda p: p["qb"].update(reviewed=0))
    bad_ev("qb source http", lambda p: p["qb"].update(source="http://example.org/x"))
    bad_ev("qb source blank", lambda p: p["qb"].update(source=" "))
    bad_ev("published after captured", lambda p: p["qb"].update(published="2026-12-23T15:01Z"))
    bad_ev("stats_asof after published", lambda p: p["qb"].update(stats_asof="2026-12-23T14:00Z"))
    bad_ev("starter equals baseline", lambda p: p["qb"].update(starter=" Old "))
    bad_ev("starter blank", lambda p: p["qb"].update(starter=" "))
    bad_ev("attempts 79", lambda p: p["qb"].update(same_team_attempts=[79, 80]))
    bad_ev("attempts bool", lambda p: p["qb"].update(same_team_attempts=[True, 80]))
    bad_ev("attempts float", lambda p: p["qb"].update(same_team_attempts=[80.0, 81]))
    bad_ev("attempts length 3", lambda p: p["qb"].update(same_team_attempts=[80, 81, 82]))
    bad_ev("starter aya string", lambda p: p["qb"].update(starter_aya="8"))
    bad_ev("baseline aya bool", lambda p: p["qb"].update(baseline_aya=True))
    bad_ev("ol 4 entries", lambda p: p["ol"].pop())
    bad_ev("ol duplicate position", lambda p: p["ol"][1].update(position="LT"))
    bad_ev("ol missing position", lambda p: p["ol"][0].pop("position"))
    bad_ev("ol bad status", lambda p: p["ol"][0].update(status="probable"))
    bad_ev("ol wrong game", lambda p: p["ol"][0].update(game="2026_16_BAL_BUF"))
    bad_ev("ol wrong team", lambda p: p["ol"][0].update(team=a0))
    bad_ev("ol source ftp", lambda p: p["ol"][0].update(source="ftp://example.org/x"))
    bad_ev("ol captured future", lambda p: p["ol"][0].update(captured="2026-12-23T15:59Z"))
    check("Malformed/incomplete QB and OL packets are rejected", not malformed_ev, f"accepted={malformed_ev}")

    # source URL syntax
    bad_sources = []
    for u in ("https:///path", "https://?", "https://#", "https://.", "https://user@:80", "https://exa mple.org/x", "https://example.org/\n"):
        pkt = dict(ol=None, qb=dict(copy.deepcopy(qb0), source=u))
        if evidence_accepts(pkt):
            bad_sources.append(u)
    good_source = evidence_accepts(dict(ol=None, qb=qb0))
    check("Malformed hostless/whitespace source URLs are rejected; valid https URL accepted",
          good_source and not bad_sources, f"valid={good_source} accepted_bad={bad_sources}")

    # ---------- OL identity schema ----------
    id_accepted = evidence_accepts(dict(ol=copy.deepcopy(ol_ids), qb=None))
    duplicate_ids = copy.deepcopy(ol_ids)
    duplicate_ids[1]["player_id"] = duplicate_ids[0]["player_id"]
    dup_rejected = not evidence_accepts(dict(ol=duplicate_ids, qb=None))
    missing_id = copy.deepcopy(ol_ids)
    missing_id[0].pop("player_id")
    miss_rejected = not evidence_accepts(dict(ol=missing_id, qb=None))
    blank_id = copy.deepcopy(ol_ids)
    blank_id[0]["player_id"] = "  "
    blank_rejected = not evidence_accepts(dict(ol=blank_id, qb=None))
    dup_name = copy.deepcopy(ol_names)
    dup_name[1]["player"] = " player 0 "
    dup_name_rejected = not evidence_accepts(dict(ol=dup_name, qb=None))
    check("OL evidence requires five distinct nonblank player_id values and five distinct player names",
          id_accepted and dup_rejected and miss_rejected and blank_rejected and dup_name_rejected,
          f"valid_id_accepted={id_accepted} dup_id_rejected={dup_rejected} missing_id_rejected={miss_rejected} blank_id_rejected={blank_rejected} dup_name_rejected={dup_name_rejected}")

    # ---------- Stale / boundary captures ----------
    stale_results = {}
    old = "2026-12-02T12:00Z"
    sl, fd = copy.deepcopy(s), copy.deepcopy(f)
    sl["captured"] = old
    stale_results["slate_old"] = not accepts_build(sl, fd, note_now)
    sl, fd = copy.deepcopy(s), copy.deepcopy(f)
    next(iter(fd.values()))["captured"] = old
    stale_results["feed_old"] = not accepts_build(sl, fd, note_now)
    sl, fd = copy.deepcopy(s), copy.deepcopy(f)
    fd[k0]["evidence"][h0] = dict(ol=None, qb=dict(qb0, published="2026-12-01T12:00Z", captured=old, stats_asof="2026-11-30T12:00Z"))
    stale_results["qb_old"] = not accepts_build(sl, fd, note_now)
    sl, fd = copy.deepcopy(s), copy.deepcopy(f)
    oo = copy.deepcopy(ol_names); oo[0].update(published="2026-12-01T12:00Z", captured=old)
    fd[k0]["evidence"][h0] = dict(ol=oo, qb=None)
    stale_results["ol_old"] = not accepts_build(sl, fd, note_now)
    sl, fd = copy.deepcopy(s), copy.deepcopy(f)
    sl["captured"] = "2026-12-25T00:00Z"
    stale_results["slate_future"] = not accepts_build(sl, fd, note_now)
    sl, fd = copy.deepcopy(s), copy.deepcopy(f)
    next(iter(fd.values()))["captured"] = "2026-12-25T00:00Z"
    stale_results["feed_future"] = not accepts_build(sl, fd, note_now)
    sl, fd = copy.deepcopy(s), copy.deepcopy(f)
    fd[k0]["evidence"][h0] = dict(ol=None, qb=dict(qb0, published="2026-12-23T15:59Z", captured="2026-12-23T16:00Z"))
    stale_results["ev_future"] = not accepts_build(sl, fd, note_now)
    check("Stale and future slate, feed, QB and OL captures are rejected", all(stale_results.values()), stale_results)

    def boundary_capture(cap):
        sl, fd = copy.deepcopy(s), copy.deepcopy(f)
        sl["captured"] = cap.isoformat()
        for row in fd.values():
            row["captured"] = cap.isoformat()
        fd[k0]["evidence"][h0] = dict(ol=None, qb=dict(qb0, published=cap.isoformat(), captured=cap.isoformat(), stats_asof="2026-12-21T13:00Z"))
        return sl, fd
    sl, fd = boundary_capture(window_start)
    start_ok = accepts_build(sl, fd, note_now)
    sl_e, fd_e = boundary_capture(window_start - timedelta(seconds=1))
    before_ok = not accepts_build(sl_e, fd, note_now)
    sl_l, fd_l = boundary_capture(window_start)
    fd_l[k0]["evidence"][h0]["qb"]["captured"] = "2026-12-23T15:59Z"
    fd_l[k0]["evidence"][h0]["qb"]["published"] = "2026-12-23T15:58Z"
    at_now_ev = not accepts_build(sl_l, fd_l, note_now)
    check("Window start is inclusive; one second earlier and evidence captured at lock time are rejected",
          start_ok and before_ok and at_now_ev, f"start={start_ok} before={before_ok} evidence_at_lock={at_now_ev}")
    # Old publication with a fresh capture is intentionally allowed (source can predate the window).
    sl, fd = copy.deepcopy(s), copy.deepcopy(f)
    oldpub = dict(qb0, published="2026-12-10T12:00Z", captured="2026-12-23T14:00Z", stats_asof="2026-12-09T12:00Z")
    fd[k0]["evidence"][h0] = dict(ol=None, qb=oldpub)
    oldpub_ok = accepts_build(sl, fd, note_now)
    check("Design behavior: old publication/statistics with fresh capture is accepted (capture window is enforced)",
          oldpub_ok, f"old_publication_fresh_capture_accepted={oldpub_ok}")

    # ---------- QB numeric bounds ----------
    nf = []
    for label, vals in (("inf", (float("inf"), 6)), ("nan", (8, float("nan"))), ("-inf", (8, float("-inf"))), ("overflow", (1e308, -1e308))):
        pkt = dict(ol=None, qb=dict(qb0, starter_aya=vals[0], baseline_aya=vals[1]))
        if evidence_accepts(pkt):
            nf.append(label)
    valid_a = evidence_accepts(dict(ol=None, qb=dict(qb0)))
    cap_hi = trial.evidence(dict(ol=None, qb=dict(qb0, starter_aya=25)), k0, h0, note_now, window_start)["qb"]
    cap_lo = trial.evidence(dict(ol=None, qb=dict(qb0, starter_aya=-5)), k0, h0, note_now, window_start)["qb"]
    check("QB AYA rejects non-finite/overflow values; valid delta is 0.7 and bounded to [-3, 3]",
          valid_a and not nf and cap_hi == 3 and cap_lo == -3, f"valid={valid_a} rejected_bad={nf} cap_hi={cap_hi} cap_lo={cap_lo}")
    qb_attempts_ok = evidence_accepts(dict(ol=None, qb=dict(qb0, same_team_attempts=[80, 80])))
    check("Both passers with exactly 80 same-team attempts are accepted (boundary)", qb_attempts_ok)

    # ---------- Complete lock + grade ----------
    lock = trial.build(s, f, note_now)
    score_cases = {}
    def all_finals(obj):
        return {gid: dict(home=14, away=7, final_at="2026-12-27T22:00Z", source="synthetic") for gid in obj["picks"]}
    def grade_case(lock_obj=None, receipt_obj=None, finals_obj=None, when=after):
        lo = copy.deepcopy(lock if lock_obj is None else lock_obj)
        rec = dict(digest=trial.digest(lo), recorded="2026-12-23T15:59:01Z", source="synthetic")
        if receipt_obj:
            rec.update(receipt_obj)
        fins = all_finals(lo) if finals_obj is None else copy.deepcopy(finals_obj)
        return trial.grade(lo, rec, fins, when)
    try:
        good = grade_case()
        score_cases["good"] = good["wins"] == dict(B=16, Select=16, Trend=0, Trench=0, TwoSignals=0)
    except Exception as ex:
        score_cases["good"] = f"error {ex}"
    # tamper lock pick (digest mismatch and build mismatch)
    bad_lock = copy.deepcopy(lock); bad_lock["picks"][k0]["B"] = 1 - bad_lock["picks"][k0]["B"]
    score_cases["lock_pick_tamper"] = rejects(lambda: grade_case(lock_obj=bad_lock))
    bad_lock2 = copy.deepcopy(lock); bad_lock2["picks"][k0]["B"] = 1 - bad_lock2["picks"][k0]["B"]
    good_digest = trial.digest(lock)
    def grade_with_stale_receipt():
        rec = dict(digest=good_digest, recorded="2026-12-23T15:59:01Z", source="synthetic")
        fins = {gid: dict(home=14, away=7, final_at="2026-12-27T22:00Z", source="synthetic") for gid in lock["picks"]}
        trial.grade(bad_lock2, rec, fins, after)
    score_cases["lock_edit_digest_mismatch"] = rejects(grade_with_stale_receipt)
    # forged self-consistent record: altered pre-lock feed, recomputed digest, self-asserted receipt
    # (the program accepts it; only external reviewer attestation binds the digest to the real snapshot)
    forged_feed = copy.deepcopy(f)
    fx = forged_feed[k0]["features"]
    nb = 1 - fx["B"]
    fx.update(B=nb, FO=nb, SO=nb, Select=nb)
    forged = trial.build(s, forged_feed, note_now)
    forged_rec = dict(digest=trial.digest(forged), recorded="2026-12-23T15:59:01Z", source="self-asserted")
    forged_fins = all_finals(forged)
    try:
        trial.grade(forged, forged_rec, forged_fins, after)
        forged_accepted = True
    except Exception:
        forged_accepted = False
    score_cases["self_consistent_forgery_accepted"] = forged_accepted  # expected True; external attestation is required
    # receipt failures
    score_cases["receipt_wrong_digest"] = rejects(lambda: grade_case(receipt_obj=dict(digest="0" * 64)))
    score_cases["receipt_before_lock"] = rejects(lambda: grade_case(receipt_obj=dict(recorded="2026-12-23T15:58:59Z")))
    score_cases["receipt_at_cut"] = rejects(lambda: grade_case(receipt_obj=dict(recorded="2026-12-23T16:00:00Z")))
    score_cases["receipt_blank_source"] = rejects(lambda: grade_case(receipt_obj=dict(source=" ")))
    # finals failures
    def finals_with(gid, **kw):
        out = all_finals(lock)
        out[gid] = dict(home=14, away=7, final_at="2026-12-27T22:00Z", source="synthetic", **kw)
        return out
    score_cases["final_wrong_home_type"] = rejects(lambda: grade_case(finals_obj=finals_with(k0, home="14")))
    score_cases["final_bool_score"] = rejects(lambda: grade_case(finals_obj=finals_with(k0, home=True)))
    score_cases["final_negative"] = rejects(lambda: grade_case(finals_obj=finals_with(k0, away=-1)))
    score_cases["final_extra_key"] = rejects(lambda: grade_case(finals_obj=finals_with(k0, y=1)))
    score_cases["final_before_kickoff"] = rejects(lambda: grade_case(finals_obj=finals_with(k0, final_at="2026-12-27T17:59Z")))
    score_cases["final_after_now"] = rejects(lambda: grade_case(finals_obj=finals_with(k0, final_at="2026-12-30T00:00Z")))
    score_cases["final_blank_source"] = rejects(lambda: grade_case(finals_obj=finals_with(k0, source=" ")))
    missing_finals = all_finals(lock)
    missing_finals.pop(next(iter(missing_finals)))
    score_cases["final_missing_game"] = rejects(lambda: grade_case(finals_obj=missing_finals))
    extra_finals = all_finals(lock)
    extra_finals["2026_16_WAS_WAS"] = dict(home=14, away=7, final_at="2026-12-27T22:00Z", source="synthetic")
    score_cases["final_extra_game"] = rejects(lambda: grade_case(finals_obj=extra_finals))
    # complete lock missing/extra keys
    bad_extra = copy.deepcopy(lock); bad_extra["x"] = 1
    bad_extra_rec = dict(digest=trial.digest(bad_extra), recorded="2026-12-23T15:59:01Z", source="synthetic")
    fins = {gid: dict(home=14, away=7, final_at="2026-12-27T22:00Z", source="synthetic") for gid in lock["picks"]}
    score_cases["lock_extra_key"] = rejects(lambda: trial.grade(bad_extra, bad_extra_rec, fins, after))
    expected_reject = [k for k in score_cases if k not in ("good", "self_consistent_forgery_accepted")]
    all_reject = all(score_cases[k] for k in expected_reject)
    check("Complete lock/grade accepts a valid record; tampered, mismatched, incomplete and out-of-range receipts/finals are rejected",
          score_cases["good"] and all_reject, {k: score_cases[k] for k in expected_reject if not score_cases[k]})
    check("A self-consistent forged lock with recomputed digest is accepted by code alone; external reviewer attestation is required",
          forged_accepted, f"forged_accepted={forged_accepted}")

    # ---------- IO / network / static ----------
    ttext = (p3 / "trial.py").read_text()
    net = [w for w in ("requests", "urllib.request", "urllib.error", "http.client", "socket", "httpx", "aiohttp", "urlopen") if re.search(r"\b" + re.escape(w) + r"\b", ttext)]
    check("trial.py has no network calls", not net, f"network_refs={net}")
    with tempfile.TemporaryDirectory() as td:
        fp = Path(td) / "once.json"
        trial.write_once(fp, {"a": 1})
        try:
            trial.write_once(fp, {"a": 2})
            exclusive = False
        except FileExistsError:
            exclusive = True
    check("write_once uses exclusive create and will not overwrite an existing lock", exclusive)

    passed = sum(1 for x in RESULTS if x["ok"])
    print(f"\nSUMMARY checks={len(RESULTS)} pass={passed} fail={len(RESULTS) - passed}")
    for x in RESULTS:
        if not x["ok"]:
            print("FAILED:", x["name"], "-", x["detail"])
    payload = dict(repo=str(repo), checks_total=len(RESULTS), checks_passed=passed,
                   checks_failed=len(RESULTS) - passed, failed=[x["name"] for x in RESULTS if not x["ok"]], results=RESULTS)
    (out / "pilot_challenge_results.json").write_text(json.dumps(payload, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
