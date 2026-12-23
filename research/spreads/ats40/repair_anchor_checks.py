"""ATS40-04 identical primary and Path pinned authority checks."""
from __future__ import annotations

import copy
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from ats35 import synthetic_tsa
from ats36 import reservation
from ats38 import hardening as h38
from ats40 import authority, crypto, operational, rehearsals
from ats40 import protocol as p40
from ats40.timeparse import parse_utc, zulu


def _mutations(anchors):
    aids = sorted(anchors)
    aid = aids[0]
    out = {}
    a = copy.deepcopy(anchors); del a[aid]
    out["missing_authority"] = (a, None, "pinned authority set mismatch")
    a = copy.deepcopy(anchors)
    extra = copy.deepcopy(a[aid]); extra["authority_id"] = "extra_authority"
    a["extra_authority"] = extra
    out["extra_authority"] = (a, None, "pinned authority set mismatch")
    a = copy.deepcopy(anchors); a[aid]["operator"] = "EVIL OPERATOR"
    out["operator_changed"] = (
        a, None, f"pinned anchor mismatch for {aid}: operator")
    a = copy.deepcopy(anchors); a[aid]["endpoint"] = "https://evil.invalid/tsr"
    out["endpoint_changed"] = (
        a, None, f"pinned anchor mismatch for {aid}: endpoint")
    a = copy.deepcopy(anchors); a[aid]["root_der_sha256"] = "0" * 64
    out["root_changed"] = (
        a, None, f"pinned anchor mismatch for {aid}: root_der_sha256")
    a = copy.deepcopy(anchors); a[aid]["authority_id"] = "wrong_id"
    out["authority_id_field_changed"] = (
        a, None, "anchor authority_id mismatch")
    out["endpoint_override_changed"] = (
        copy.deepcopy(anchors), {aid: "https://evil.invalid/tsr"},
        "endpoint override rejected")
    return out


def _run_official_probe(fn, tag, args, anchors, production, patched_load):
    calls = []
    with mock.patch.object(operational.custody, "load_anchors",
                           side_effect=lambda: production):
        try:
            if tag == "primary":
                fn(*args["primary_root"], args, anchors=anchors,
                   production=production, calls=calls)
            else:
                fn(*args["path_root"], args, anchors=anchors,
                   production=production, calls=calls)
        except Exception as exc:
            return {"rejected": True, "error_type": type(exc).__name__,
                    "error": str(exc)}
    return {"rejected": False, "error_type": None, "error": None}


def _call_primary(root, args, *, anchors, production, calls):
    return operational.publish_strict(
        root, args["payload"], args["manifest"], args["shadow"],
        args["cutoff"], args["schedule"], anchors,
        reservation.GitRefReservationRegistry(
            str(args["unused_remote"]), ref_prefix="refs/ats40-test-anchor"),
        "anchor-probe", season=2026, week=17, now_utc=args["now_s"],
        window_open_utc=args["open_s"], cutoff_utc=args["cutoff"],
        official=True, evidence_store=args["store_root"],
        preferred=args["preferred"], retries=1,
        issuer=lambda *a, **k: calls.append(1))


def _call_path(root, args, *, anchors, production, calls):
    return operational.publish_path_strict(
        root, args["shadow"], args["payload"], args["manifest"],
        args["cutoff"], anchors,
        reservation.GitRefReservationRegistry(
            str(args["unused_remote"]), ref_prefix="refs/ats40-test-anchor"),
        "anchor-path-probe", season=2026, week=17, now_utc=args["now_s"],
        window_open_utc=args["open_s"], official=True,
        evidence_store=args["store_root"], preferred=args["preferred"],
        retries=1, issuer=lambda *a, **k: calls.append(1),
        warning="OFFICIAL ANCHOR PROBE ONLY. NO BET.")


def run_anchor_parity_checks():
    checks = {}
    details = {}
    with tempfile.TemporaryDirectory(prefix="ats40_anchors_") as td:
        base = Path(td)
        with synthetic_tsa.SyntheticTSA(
                "anc40_tsa_a", "Anchor Operator A") as tsa_a, \
             synthetic_tsa.SyntheticTSA(
                "anc40_tsa_b", "Anchor Operator B") as tsa_b:
            tsas = [tsa_a, tsa_b]
            production = {}
            for t in tsas:
                production.update(t.anchors())
            # Valid helper check.
            ok = authority.validate_pinned_anchors(
                production, official=True,
                production_anchors=copy.deepcopy(production),
                label="probe")
            checks["shared_pinned_anchor_check_accepts_exact_production"] = bool(
                ok["identical_primary_and_path_checks"] is True and
                ok["endpoint_override_allowed"] is False and
                set(ok["authorities"]) == set(production))
            mutations = _mutations(production)
            for name, (mut_anchors, endpoints, expected) in mutations.items():
                try:
                    authority.validate_pinned_anchors(
                        mut_anchors, official=True,
                        production_anchors=production, endpoints=endpoints,
                        label="primary publication")
                    helper_rejected = False
                    helper_err = None
                except authority.AuthorityError as exc:
                    helper_rejected = True
                    helper_err = str(exc)
                checks[f"helper_{name}_rejected"] = bool(
                    helper_rejected and expected in (helper_err or ""))
                details[f"helper_{name}"] = {
                    "rejected": helper_rejected, "error": helper_err,
                    "expected_fragment": expected,
                }

            # Official Week 17 fixture: fixed window evidence and non-synthetic
            # payload flags, but receipts are never reached because anchor
            # validation fails before reservation or network work.
            cfg = p40.week_config(2026, 17)
            open_dt = parse_utc(cfg["window_open_utc"])
            lock_dt = open_dt + timedelta(minutes=30)
            cutoff_dt = parse_utc(cfg["cutoff_utc"])
            now_dt = open_dt + timedelta(hours=1)
            inputs = rehearsals.make_week_inputs(
                base / "official_inputs", 17, tsas, now_dt, lock_dt,
                open_dt, cutoff_dt)
            payload = copy.deepcopy(inputs["payload"])
            payload["synthetic_rehearsal"] = False
            payload["synthetic_only"] = False
            path_shadow = inputs["path_shadow"]
            args = {
                "payload": payload, "manifest": inputs["manifest"],
                "shadow": path_shadow, "schedule": inputs["schedule"],
                "store_root": inputs["store_root"],
                "preferred": [t.authority_id for t in tsas],
                "now_s": zulu(now_dt), "open_s": cfg["window_open_utc"],
                "cutoff": cfg["cutoff_utc"],
                "unused_remote": base / "unused-remote.git",
            }
            for name, (mut_anchors, endpoints, expected) in mutations.items():
                # Endpoint override is passed through the same keyword.
                probe_args = dict(args)
                if endpoints is not None:
                    # Inject endpoints via a small wrapper below.
                    pass
                p_calls = []
                p_err = None
                try:
                    with mock.patch.object(
                            operational.custody, "load_anchors",
                            side_effect=lambda: production):
                        if endpoints is None:
                            operational.publish_strict(
                                base / f"p_arch_{name}", probe_args["payload"],
                                probe_args["manifest"], probe_args["shadow"],
                                probe_args["cutoff"], probe_args["schedule"],
                                mut_anchors,
                                reservation.GitRefReservationRegistry(
                                    str(base / "unused.git"),
                                    ref_prefix="refs/ats40-test-anchor"),
                                "anchor-probe", season=2026, week=17,
                                now_utc=probe_args["now_s"],
                                window_open_utc=probe_args["open_s"],
                                official=True,
                                evidence_store=probe_args["store_root"],
                                preferred=probe_args["preferred"], retries=1,
                                issuer=lambda *a, **k: p_calls.append(1))
                        else:
                            operational.publish_strict(
                                base / f"p_arch_{name}", probe_args["payload"],
                                probe_args["manifest"], probe_args["shadow"],
                                probe_args["cutoff"], probe_args["schedule"],
                                mut_anchors,
                                reservation.GitRefReservationRegistry(
                                    str(base / "unused.git"),
                                    ref_prefix="refs/ats40-test-anchor"),
                                "anchor-probe", season=2026, week=17,
                                now_utc=probe_args["now_s"],
                                window_open_utc=probe_args["open_s"],
                                official=True,
                                evidence_store=probe_args["store_root"],
                                preferred=probe_args["preferred"], retries=1,
                                endpoints=endpoints,
                                issuer=lambda *a, **k: p_calls.append(1))
                    p_rejected = False
                except Exception as exc:
                    p_rejected = True
                    p_err = str(exc)
                q_calls = []
                q_err = None
                try:
                    with mock.patch.object(
                            operational.custody, "load_anchors",
                            side_effect=lambda: production):
                        if endpoints is None:
                            operational.publish_path_strict(
                                base / f"q_arch_{name}", probe_args["shadow"],
                                probe_args["payload"], probe_args["manifest"],
                                probe_args["cutoff"], mut_anchors,
                                reservation.GitRefReservationRegistry(
                                    str(base / "unused.git"),
                                    ref_prefix="refs/ats40-test-anchor"),
                                "anchor-path-probe", season=2026, week=17,
                                now_utc=probe_args["now_s"],
                                window_open_utc=probe_args["open_s"],
                                official=True,
                                evidence_store=probe_args["store_root"],
                                preferred=probe_args["preferred"], retries=1,
                                issuer=lambda *a, **k: q_calls.append(1),
                                warning="OFFICIAL ANCHOR PROBE ONLY. NO BET.")
                        else:
                            operational.publish_path_strict(
                                base / f"q_arch_{name}", probe_args["shadow"],
                                probe_args["payload"], probe_args["manifest"],
                                probe_args["cutoff"], mut_anchors,
                                reservation.GitRefReservationRegistry(
                                    str(base / "unused.git"),
                                    ref_prefix="refs/ats40-test-anchor"),
                                "anchor-path-probe", season=2026, week=17,
                                now_utc=probe_args["now_s"],
                                window_open_utc=probe_args["open_s"],
                                official=True,
                                evidence_store=probe_args["store_root"],
                                preferred=probe_args["preferred"], retries=1,
                                endpoints=endpoints,
                                issuer=lambda *a, **k: q_calls.append(1),
                                warning="OFFICIAL ANCHOR PROBE ONLY. NO BET.")
                    q_rejected = False
                except Exception as exc:
                    q_rejected = True
                    q_err = str(exc)
                same_fragment = (p_rejected and q_rejected and
                                 expected in (p_err or "") and
                                 expected in (q_err or ""))
                no_side_effect = (
                    p_calls == [] and q_calls == [] and
                    not (base / f"p_arch_{name}").exists() and
                    not (base / f"q_arch_{name}").exists())
                checks[f"primary_and_path_{name}_identical_rejection"] = bool(
                    same_fragment and no_side_effect)
                details[f"operational_{name}"] = {
                    "primary_error": p_err, "path_error": q_err,
                    "same_expected_fragment": same_fragment,
                    "issuer_calls": len(p_calls) + len(q_calls),
                    "no_files": no_side_effect,
                }

            # Receipt-level operator, endpoint and pinned-root metadata checks.
            real_now = datetime.now(timezone.utc).replace(microsecond=0)
            lock_near = real_now - timedelta(minutes=5)
            cutoff_near = real_now + timedelta(hours=6)
            digest = "a" * 64
            purpose = p40.PRIMARY_TIMESTAMP_PURPOSE
            receipts = [
                synthetic_tsa.fresh_receipt(
                    t, digest, purpose=purpose,
                    not_before_utc=zulu(lock_near),
                    cutoff_utc=zulu(cutoff_near), now_utc=zulu(real_now))
                for t in tsas
            ]
            try:
                verified = crypto.verify_receipt_set(
                    receipts, digest, purpose, production,
                    locked_at_utc=zulu(lock_near),
                    cutoff_utc=zulu(cutoff_near))
                base_ok = verified["openssl_rfc3161_verified"] is True
                base_err = None
            except Exception as exc:
                base_ok = False
                base_err = str(exc)
            checks["receipt_baseline_crypto_verified"] = bool(base_ok)
            details["receipt_baseline_error"] = base_err
            for field, value in (
                    ("operator", "EVIL OPERATOR"),
                    ("endpoint", "https://evil.invalid/tsr"),
                    ("anchor_root_der_sha256", "0" * 64),
                    ("anchor_operator", "EVIL OPERATOR")):
                bad = copy.deepcopy(receipts)
                bad[0][field] = value
                body = {k: v for k, v in bad[0].items() if k != "receipt_sha256"}
                bad[0]["receipt_sha256"] = h38.sha256_bytes(
                    h38.canonical_json_bytes(body))
                try:
                    crypto.verify_receipt_set(
                        bad, digest, purpose, production,
                        locked_at_utc=zulu(lock_near),
                        cutoff_utc=zulu(cutoff_near))
                    rejected = False
                    err = None
                except crypto.CryptoReceiptError as exc:
                    rejected = True
                    err = str(exc)
                except Exception as exc:
                    rejected = True
                    err = str(exc)
                checks[f"receipt_{field}_mismatch_rejected"] = bool(
                    rejected and err is not None and
                    ("mismatch" in err.lower() or
                     "differs from pinned" in err.lower()))
                details[f"receipt_{field}"] = {"rejected": rejected,
                                               "error": err}
    passed = sum(1 for v in checks.values() if v)
    return {
        "version": "ats40-repair-anchor-parity-checks-1.0",
        "status": "PASS" if passed == len(checks) else "FAIL",
        "check_count": len(checks), "checks_passed": passed,
        "failed_checks": [k for k, v in checks.items() if not v],
        "checks": checks, "details": details,
    }
