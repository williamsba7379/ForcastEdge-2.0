import json, tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from ats35 import synthetic_tsa
from ats36 import reservation
from ats40 import operational, rehearsals, recovery
from ats40 import protocol as p40
from ats40.timeparse import zulu

class Clock:
    def __init__(self, values):
        self.values = list(values); self.calls = 0
    def __call__(self):
        v = self.values[min(self.calls, len(self.values)-1)]; self.calls += 1; return v

class Crash(Exception):
    pass

def read_json(p):
    return json.loads(Path(p).read_text()) if Path(p).exists() else None

def attempt(fn, *a, **k):
    try:
        return {"rejected": False, "error": None, "value": fn(*a, **k)}
    except Exception as exc:
        return {"rejected": True, "error_type": type(exc).__name__, "error": str(exc), "value": None}

out = {"base_commit": "fa099ff6753ba98cde0bc8553f4c72d6abd6c746",
       "research_only": True, "no_bet": "NO BET", "cases": {}}
with tempfile.TemporaryDirectory(prefix="ats40_bypass_repro_") as td:
    base = Path(td)
    with synthetic_tsa.SyntheticTSA("repro_tsa_a", "Repro Operator A") as ta, \
         synthetic_tsa.SyntheticTSA("repro_tsa_b", "Repro Operator B") as tb:
        tsas = [ta, tb]
        real_now = datetime.now(timezone.utc).replace(microsecond=0)
        now_dt = real_now + timedelta(seconds=10)
        lock_dt = now_dt - timedelta(minutes=5)
        open_dt = lock_dt - timedelta(hours=2)
        cutoff_dt = now_dt + timedelta(hours=6)
        inputs = rehearsals.make_week_inputs(base/"inputs", 17, tsas, now_dt, lock_dt, open_dt, cutoff_dt)
        t1 = real_now + timedelta(seconds=6)
        t2 = real_now + timedelta(seconds=7)
        t3 = real_now + timedelta(seconds=8)
        t_cross = cutoff_dt
        preferred = [t.authority_id for t in tsas]
        # 1 primary bypass: cutoff at pre-write check
        j = base/"primary_journal.json"; root = base/"primary_archive"; reg = base/"primary_reg"
        res = attempt(operational.publish_strict, root, inputs["payload"], inputs["manifest"],
            inputs["path_shadow"], inputs["cutoff_s"], inputs["schedule"], inputs["anchors"],
            reservation.LocalFileRegistry(reg), "repro-primary", season=2026, week=17,
            now_utc=inputs["now_s"], window_open_utc=inputs["open_s"], official=False,
            evidence_store=inputs["store_root"], preferred=preferred, retries=1,
            issuer=rehearsals.make_synthetic_issuer(tsas), clock=Clock([t1,t2,t_cross]),
            recovery_journal=str(j))
        jd = read_json(j)
        before = {"journal_exists": j.exists(), "journal_publication_time_utc": jd.get("publication_time_utc") if jd else None,
                  "lock_exists": (root/"2026/week-17/lock.json").exists(), "timestamp_exists": (root/"2026/week-17/timestamps.json").exists()}
        rec = attempt(recovery.recover_from_journal, j, evidence_store=inputs["store_root"]) if j.exists() else {"rejected": True, "error": "no journal", "value": None}
        bundle = read_json(root/"2026/week-17/timestamps.json")
        out["cases"]["primary_deadline_bypass"] = {
            "rejected_publish": res["rejected"], "publish_error": res["error"], "before": before,
            "recovery_rejected": rec["rejected"], "recovery_error": rec["error"],
            "recovery_status": (rec["value"] or {}).get("status") if isinstance(rec["value"], dict) else None,
            "lock_exists_after_recovery": (root/"2026/week-17/lock.json").exists(),
            "bundle_published_at_utc": bundle.get("published_at_utc") if bundle else None,
            "fresh_time_after_cutoff": zulu(cutoff_dt + timedelta(hours=1)),
            "recovery_used_fresh_clock": False,
            "late_lock_created_from_saved_time": bool((root/"2026/week-17/lock.json").exists() and bundle and bundle.get("published_at_utc") == zulu(t2)),
        }
        # 2 path bypass
        pj = base/"path_journal.json"; proot = base/"path_archive"; preg = base/"path_reg"
        pres = attempt(operational.publish_path_strict, proot, inputs["path_shadow"], inputs["payload"],
            inputs["manifest"], inputs["cutoff_s"], inputs["anchors"], reservation.LocalFileRegistry(preg),
            "repro-path", season=2026, week=17, now_utc=inputs["now_s"], window_open_utc=inputs["open_s"],
            official=False, evidence_store=inputs["store_root"], preferred=preferred, retries=1,
            issuer=rehearsals.make_synthetic_issuer(tsas, purpose=p40.PATH_TIMESTAMP_PURPOSE),
            warning="SYNTHETIC BYPASS REPRO. NO BET.", clock=Clock([t1,t2,t_cross]), recovery_journal=str(pj))
        pjd = read_json(pj)
        pbefore = {"journal_exists": pj.exists(), "journal_publication_time_utc": pjd.get("publication_time_utc") if pjd else None,
                   "path_archive_exists": (proot/"2026/week-17/path_archive.json").exists(),
                   "path_timestamp_exists": (proot/"2026/week-17/timestamps.json").exists()}
        prec = attempt(recovery.recover_from_journal, pj, evidence_store=inputs["store_root"]) if pj.exists() else {"rejected": True, "error": "no journal", "value": None}
        pbundle = read_json(proot/"2026/week-17/timestamps.json")
        out["cases"]["path_deadline_bypass"] = {
            "rejected_publish": pres["rejected"], "publish_error": pres["error"], "before": pbefore,
            "recovery_rejected": prec["rejected"], "recovery_error": prec["error"],
            "recovery_status": (prec["value"] or {}).get("status") if isinstance(prec["value"], dict) else None,
            "path_archive_exists_after_recovery": (proot/"2026/week-17/path_archive.json").exists(),
            "bundle_written_at_utc": pbundle.get("written_at_utc") if pbundle else None,
            "bundle_published_at_utc": pbundle.get("published_at_utc") if pbundle else None,
            "fresh_time_after_cutoff": zulu(cutoff_dt + timedelta(hours=1)),
            "recovery_used_fresh_clock": False,
            "late_path_created_from_saved_time": bool((proot/"2026/week-17/path_archive.json").exists() and pbundle and pbundle.get("written_at_utc") == zulu(t2)),
        }
        # 3 journal vs actual bundle mismatch primary and path
        for mode in ("primary", "path"):
            mj = base/f"mismatch_{mode}_journal.json"; mroot = base/f"mismatch_{mode}_archive"
            mreg = base/f"mismatch_{mode}_reg"
            crashed_stage = "after_timestamps" if mode == "primary" else "path_after_bundle"
            def hook(stage, target=crashed_stage):
                if stage == target:
                    raise Crash("simulated interruption after frozen write before journal cleanup")
            if mode == "primary":
                r = attempt(operational.publish_strict, mroot, inputs["payload"], inputs["manifest"],
                    inputs["path_shadow"], inputs["cutoff_s"], inputs["schedule"], inputs["anchors"],
                    reservation.LocalFileRegistry(mreg), "mismatch-primary", season=2026, week=17,
                    now_utc=inputs["now_s"], window_open_utc=inputs["open_s"], official=False,
                    evidence_store=inputs["store_root"], preferred=preferred, retries=1,
                    issuer=rehearsals.make_synthetic_issuer(tsas), clock=Clock([t1,t2,t3]),
                    recovery_journal=str(mj), fault_hook=hook)
                bundle_path = mroot/"2026/week-17/timestamps.json"
            else:
                r = attempt(operational.publish_path_strict, mroot, inputs["path_shadow"], inputs["payload"],
                    inputs["manifest"], inputs["cutoff_s"], inputs["anchors"], reservation.LocalFileRegistry(mreg),
                    "mismatch-path", season=2026, week=17, now_utc=inputs["now_s"], window_open_utc=inputs["open_s"],
                    official=False, evidence_store=inputs["store_root"], preferred=preferred, retries=1,
                    issuer=rehearsals.make_synthetic_issuer(tsas, purpose=p40.PATH_TIMESTAMP_PURPOSE),
                    warning="SYNTHETIC MISMATCH REPRO. NO BET.", clock=Clock([t1,t2,t3]),
                    recovery_journal=str(mj), fault_hook=hook)
                bundle_path = mroot/"2026/week-17/timestamps.json"
            jdoc = read_json(mj); bund = read_json(bundle_path)
            recm = attempt(recovery.recover_from_journal, mj, evidence_store=inputs["store_root"])
            out["cases"][f"{mode}_journal_bundle_mismatch"] = {
                "interrupted": r["rejected"], "journal_exists": mj.exists(),
                "journal_publication_time_utc": jdoc.get("publication_time_utc") if jdoc else None,
                "bundle_published_at_utc": bund.get("published_at_utc") if bund else None,
                "bundle_written_at_utc": bund.get("written_at_utc") if bund else None,
                "mismatch_detected_on_load": False,
                "recovery_rejected": recm["rejected"], "recovery_error": recm["error"],
                "recovery_status": (recm["value"] or {}).get("status") if isinstance(recm["value"], dict) else None,
                "recovery_verification_true": bool((recm["value"] or {}).get("verification", {}).get("verified")) if isinstance(recm["value"], dict) else False,
                "mismatch_accepted_without_error": bool(not recm["rejected"] and jdoc and bund and jdoc.get("publication_time_utc") != bund.get("published_at_utc")),
            }
out["bypass_reproduced_primary"] = bool(out["cases"]["primary_deadline_bypass"]["late_lock_created_from_saved_time"])
out["bypass_reproduced_path"] = bool(out["cases"]["path_deadline_bypass"]["late_path_created_from_saved_time"])
out["timestamp_mismatch_reproduced_primary"] = bool(out["cases"]["primary_journal_bundle_mismatch"]["mismatch_accepted_without_error"])
out["timestamp_mismatch_reproduced_path"] = bool(out["cases"]["path_journal_bundle_mismatch"]["mismatch_accepted_without_error"])
out["all_defects_reproduced"] = all(out[k] for k in ("bypass_reproduced_primary","bypass_reproduced_path","timestamp_mismatch_reproduced_primary","timestamp_mismatch_reproduced_path"))
print(json.dumps(out, indent=2, sort_keys=True))
