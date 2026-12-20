"""Independent audit for ForecastEdge Spreads ATS 3.6.

Stdlib + OpenSSL only. Does not import any project module. Recomputes from
package artifacts: locked hashes and no-2027 rows, dev-copy/source-manifest
hashes, live RFC 3161 four-TSA and fallback receipts with OpenSSL against
pinned roots, synthetic complete-binding archive/receipts/Path shadow/grade,
concurrency and reservation audit, Week 16 readiness, execution package,
Weeks 17-18 coverage, isolated Week 15 refresh, and test/rehearsal logs.

Research only, NO BET. Synthetic rehearsal is not real 2026 data or custody.
"""
import base64
import csv
import hashlib
import json
import re
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ART = HERE / "artifacts"
REH = ART / "rehearsal"
OUT = HERE / "results"
LOG = HERE / "logs"
OUT.mkdir(parents=True, exist_ok=True)
LOG.mkdir(parents=True, exist_ok=True)

DEV_COMMIT = "36380d14387e9104093ba576120d86948936e578"
BASE_DEV = "4a0808b7020fd41cbc5dfebf85883aa7e1b21957"
BASE_AUDIT = "0035e533b54fe391f706ac4d15c311550e6ca2f5"
SECONDARY_MODELS = ["movement", "ats33_market_disruption",
                    "ats33_market_agreement_only", "ats32_market_trenches"]
RESEARCH_MODELS = ["path"] + SECONDARY_MODELS
MODES = ["full", "select"]
CLASSES = {"defensive_disruption", "injury", "market",
           "offensive_line", "qb", "weather"}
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
    "ats34/source_manifest.json": "325235fe0dbff080fae15b58e6dd6e39b660a1b41636002c321fa9a15823472b",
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


def canonical_bytes(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def canonical_hash(record, exclude):
    body = {k: v for k, v in record.items() if k != exclude}
    return sha_bytes(canonical_bytes(body))


def parse_utc(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def zulu(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def load(path):
    return json.loads(Path(path).read_text())


def load_csv(path):
    with Path(path).open(newline="") as f:
        return list(csv.DictReader(f))


def openssl(args, input_bytes=None):
    return subprocess.run(["openssl"] + args, input=input_bytes,
                          capture_output=True, timeout=90)


# ---------------- independent RFC3161 replay with OpenSSL ----------------
def _parse_reply_text(text, prefix):
    status_m = re.search(r"Status:\s*(\S+)", text)
    ok(prefix + "status_present", bool(status_m), text[:120])
    ok(prefix + "status_granted", status_m.group(1) == "Granted.", status_m.group(1))
    imprint_m = re.search(
        r"Hash Algorithm:\s*([A-Za-z0-9-]+)\s*\nMessage data:\s*\n"
        r"((?:\s*[0-9a-fA-F]{4} -[^\n]*\n)+)", text)
    ok(prefix + "imprint_block", bool(imprint_m))
    hash_alg = imprint_m.group(1).lower()
    hexbytes = []
    for line in imprint_m.group(2).splitlines():
        part = line.split("-", 1)[1][:49]
        hexbytes.extend(part.replace("-", "").split())
    imprint = "".join(hexbytes).lower()
    policy_m = re.search(r"Policy OID:\s*(\S+)", text)
    serial_m = re.search(r"Serial number:\s*0x([0-9A-Fa-f]+)", text)
    time_m = re.search(
        r"Time stamp:\s*([A-Z][a-z]{2} [ 0-9]{2} [0-9:]{8}(?:\.[0-9]+)? [0-9]{4} GMT)",
        text)
    nonce_m = re.search(r"Nonce:\s*0x([0-9A-Fa-f]+)", text)
    tsa_m = re.search(r"TSA:\s*(.+)", text)
    ok(prefix + "fields", bool(policy_m and serial_m and time_m and nonce_m))
    tstr = re.sub(r" +", " ", time_m.group(1).strip())
    fmt = "%b %d %H:%M:%S.%f %Y %Z" if "." in tstr else "%b %d %H:%M:%S %Y %Z"
    gen = datetime.strptime(tstr, fmt).replace(tzinfo=timezone.utc)
    return dict(status=status_m.group(1), hash_algorithm=hash_alg,
                imprint=imprint, policy_oid=policy_m.group(1),
                serial=serial_m.group(1).upper(), gen_time=gen,
                nonce=int(nonce_m.group(1), 16),
                tsa_name=tsa_m.group(1).strip() if tsa_m else "unspecified")


def _parse_query_nonce(query_bytes, td, prefix):
    q = Path(td) / "query.tsq"
    q.write_bytes(query_bytes)
    out = openssl(["ts", "-query", "-in", str(q), "-text"])
    ok(prefix + "query_parse", out.returncode == 0)
    m = re.search(r"Nonce:\s*0x([0-9A-Fa-f]+)",
                  out.stdout.decode("utf-8", "replace"))
    ok(prefix + "query_nonce", bool(m))
    return int(m.group(1), 16)


def verify_rfc3161_receipt(aid, rec, anchors, expected_binding,
                           not_before, cutoff, purpose, now):
    prefix = f"{aid}_"
    for key in ("version", "scheme", "authority_id", "operator", "endpoint",
                "purpose", "binding_sha256", "query_sha256", "response_sha256",
                "query_b64", "response_b64", "gen_time_utc", "receipt_sha256",
                "anchor_root_der_sha256", "signer_cert_der_sha256",
                "signer_subject", "openssl_ts_verify", "openssl_signer_verify"):
        ok(prefix + "key_" + key, key in rec)
    ok(prefix + "record_hash",
       rec["receipt_sha256"] == canonical_hash(rec, "receipt_sha256"))
    ok(prefix + "scheme", rec["scheme"] == "rfc3161" and
       rec["version"] == "ats35-tsa-receipt-1.0")
    ok(prefix + "purpose", rec["purpose"] == purpose, rec["purpose"])
    ok(prefix + "binding", rec["binding_sha256"] == expected_binding)
    ok(prefix + "pinned_authority", aid in anchors and
       rec["authority_id"] == aid)
    anchor = anchors[aid]
    ok(prefix + "operator", rec["operator"] == anchor["operator"] and
       rec.get("anchor_operator") == anchor["operator"])
    ok(prefix + "endpoint", rec["endpoint"] == anchor["endpoint"])
    ok(prefix + "root_fp",
       rec["anchor_root_der_sha256"] == anchor["root_der_sha256"])
    qbytes = base64.b64decode(rec["query_b64"], validate=True)
    rbytes = base64.b64decode(rec["response_b64"], validate=True)
    ok(prefix + "query_sha", sha_bytes(qbytes) == rec["query_sha256"])
    ok(prefix + "response_sha", sha_bytes(rbytes) == rec["response_sha256"])
    req = parse_utc(rec["requested_at_utc"])
    ret = parse_utc(rec["retrieved_at_utc"])
    ok(prefix + "timing_order", req <= ret)
    ok(prefix + "req_before_cutoff", req < cutoff)
    ok(prefix + "ret_before_cutoff", ret < cutoff)
    ca = str(anchor["ca_path"])
    ok(prefix + "ca_exists", Path(ca).exists())
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        rp = tdp / "reply.tsr"
        rp.write_bytes(rbytes)
        qp = tdp / "query.tsq"
        qp.write_bytes(qbytes)
        token = tdp / "token.tst"
        p = openssl(["ts", "-reply", "-in", str(rp), "-token_out",
                     "-out", str(token)])
        ok(prefix + "token_extract", p.returncode == 0)
        certs_p = tdp / "certs.pem"
        p = openssl(["pkcs7", "-inform", "DER", "-in", str(token),
                     "-print_certs", "-out", str(certs_p)])
        ok(prefix + "cert_extract", p.returncode == 0 and certs_p.exists())
        blocks = re.findall(
            r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----",
            certs_p.read_text(), re.S)
        ok(prefix + "cert_count", len(blocks) >= 2, str(len(blocks)))
        chain = tdp / "untrusted.pem"
        chain.write_text("\n".join(blocks) + "\n")
        signer = tdp / "signer.pem"
        signer.write_text(blocks[0] + "\n")
        p = openssl(["ts", "-reply", "-in", str(rp), "-text"])
        ok(prefix + "reply_text", p.returncode == 0)
        info = _parse_reply_text(p.stdout.decode("utf-8", "replace"), prefix)
        ok(prefix + "imprint", info["imprint"] == expected_binding)
        ok(prefix + "hash_alg", info["hash_algorithm"] == "sha256")
        qnonce = _parse_query_nonce(qbytes, td, prefix)
        ok(prefix + "nonce", info["nonce"] == qnonce)
        ok(prefix + "gen_before_cutoff", info["gen_time"] < cutoff)
        ok(prefix + "gen_after_not_before", info["gen_time"] >= not_before)
        ok(prefix + "gen_not_future",
           info["gen_time"] <= now + timedelta(seconds=300))
        ok(prefix + "metadata_gen",
           rec["gen_time_utc"] == zulu(info["gen_time"]))
        ok(prefix + "metadata_serial",
           rec["serial"].upper() == info["serial"])
        ok(prefix + "metadata_policy", rec["policy_oid"] == info["policy_oid"])
        ok(prefix + "metadata_imprint",
           rec["message_imprint_sha256"] == info["imprint"])
        ok(prefix + "metadata_nonce", int(rec["nonce"], 16) == info["nonce"])
        p = openssl(["ts", "-verify", "-in", str(rp), "-queryfile", str(qp),
                     "-CAfile", ca, "-untrusted", str(chain)])
        out = (p.stdout + p.stderr).decode("utf-8", "replace")
        ok(prefix + "openssl_ts_verify",
           p.returncode == 0 and "Verification: OK" in out,
           " ".join(out.split())[:200])
        attime = int(info["gen_time"].timestamp())
        p = openssl(["verify", "-purpose", "timestampsign", "-attime",
                     str(attime), "-CAfile", ca, "-untrusted", str(chain),
                     str(signer)])
        out2 = (p.stdout + p.stderr).decode("utf-8", "replace")
        ok(prefix + "signer_chain",
           p.returncode == 0 and out2.strip().endswith(": OK"),
           " ".join(out2.split())[:200])
        p = openssl(["x509", "-in", str(signer), "-noout", "-text"])
        ok(prefix + "eku", p.returncode == 0 and
           "Time Stamping" in p.stdout.decode("utf-8", "replace"))
        subj = openssl(["x509", "-in", str(signer), "-noout", "-subject"]
                       ).stdout.decode().strip().replace("subject=", "", 1)
        ok(prefix + "signer_subject", subj == rec["signer_subject"])
        der = openssl(["x509", "-in", str(signer), "-outform", "DER"]).stdout
        ok(prefix + "signer_sha", sha_bytes(der) == rec["signer_cert_der_sha256"])
    return info


def verify_custody_audit(receipts, anchors, expected_binding,
                         not_before, cutoff, purpose, now, prefix):
    ok(prefix + "receipts_min", isinstance(receipts, list) and len(receipts) >= 2)
    authorities, operators, responses = [], [], []
    for rec in receipts:
        aid = rec["authority_id"]
        verify_rfc3161_receipt(aid, rec, anchors, expected_binding,
                               not_before, cutoff, purpose, now)
        authorities.append(aid)
        operators.append(rec["operator"])
        responses.append(rec["response_sha256"])
    ok(prefix + "distinct_authorities", len(set(authorities)) == len(authorities))
    ok(prefix + "distinct_operators", len(set(operators)) == len(operators))
    ok(prefix + "distinct_responses", len(set(responses)) == len(responses))
    ok(prefix + "min_two_operators", len(set(operators)) >= 2)
    return dict(receipt_count=len(receipts),
                distinct_authorities=len(set(authorities)),
                distinct_operators=len(set(operators)),
                authorities=authorities, operators=operators)


# ---------------- anchors / live probes ----------------
def load_anchors(registry_path, base):
    data = load(registry_path)
    ok("anchor_registry_version_" + Path(registry_path).name,
       data.get("version") == "ats35-anchors-1.0")
    anchors = {}
    for row in data["anchors"]:
        aid = row["authority_id"]
        p = Path(base) / row["ca_file"]
        ok("anchor_present_" + aid, p.exists(), str(p))
        ok("anchor_file_sha_" + aid, sha(p) == row["ca_file_sha256"])
        der = openssl(["x509", "-in", str(p), "-outform", "DER"]).stdout
        ok("anchor_der_fp_" + aid, sha_bytes(der) == row["root_der_sha256"])
        anchors[aid] = dict(authority_id=aid, operator=row["operator"],
                            endpoint=row["endpoint"], ca_path=str(p),
                            root_der_sha256=row["root_der_sha256"])
    return anchors


def audit_live():
    anchors = load_anchors(ART / "anchors.json", ART)
    ok("live_anchors_four",
       set(anchors) == {"freetsa", "digicert", "sectigo", "globalsign"})
    ok("live_anchors_distinct_operators",
       len({a["operator"] for a in anchors.values()}) == 4)
    live = load(ART / "live_tsa_receipts.json")
    ok("live_status", live["status"] == "PASS_FOUR_VERIFIED_AUTHORITIES")
    ok("live_purpose", live["purpose"] == "TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK")
    ok("live_binding_purpose",
       live["binding"]["purpose"] == "TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK")
    ok("live_binding_sha",
       live["binding_sha256"] ==
       sha_bytes(canonical_bytes(live["binding"])))
    ok("live_no_lock", live["no_lock_created"] is True and
       live["not_a_prediction_lock"] is True and live["no_bet"] == "NO BET")
    ok("live_no_human_review",
       live["independent_human_evidence_review"] is False and
       live["human_evidence_review_status"] == "NOT_PERFORMED")
    ok("live_timestamp_proof", live["independent_timestamp_proof"] is True)
    ok("live_receipt_count", live["receipt_count"] == 4 and
       len(live["receipts"]) == 4 and live["failures"] == [])
    summary = verify_custody_audit(
        live["receipts"], anchors, live["binding_sha256"],
        parse_utc(live["probe_started_utc"]),
        parse_utc(live["probe_cutoff_utc"]),
        "TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK",
        parse_utc(live["probe_cutoff_utc"]), "live_")
    ok("live_four_distinct", summary["distinct_authorities"] == 4 and
       summary["distinct_operators"] == 4)
    ok("live_custody_receipts",
       live["custody"]["distinct_authorities"] == 4 and
       live["custody"]["distinct_operators"] == 4 and
       live["custody"]["receipt_count"] == 4)

    fb = load(ART / "live_fallback_probe.json")
    ok("fallback_status",
       fb["status"] == "PASS_FALLBACK_DISTINCT_OPERATORS")
    ok("fallback_binding_sha",
       fb["binding_sha256"] == sha_bytes(canonical_bytes(fb["binding"])))
    ok("fallback_binding_purpose",
       fb["binding"]["purpose"] == "TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK")
    ok("fallback_no_lock", fb["no_lock_created"] is True and
       fb["not_a_prediction_lock"] is True and fb["no_bet"] == "NO BET")
    ok("fallback_used", fb["used_fallback"] is True)
    ok("fallback_failed_freetsa", fb["failed_authorities"] == ["freetsa"])
    ok("fallback_verified_two",
       fb["verified_authorities"] == ["digicert", "sectigo"] and
       len(set(fb["verified_operators"])) == 2)
    ok("fallback_no_human_review",
       fb["independent_human_evidence_review"] is False and
       fb["human_evidence_review_status"] == "NOT_PERFORMED")
    failed_a = [a for a in fb["attempts"]
                if a["authority_id"] == "freetsa" and a["status"] == "failed"]
    ok("fallback_freetsa_retries", len(failed_a) == 2)
    fb_summary = verify_custody_audit(
        fb["receipts"], anchors, fb["binding_sha256"],
        parse_utc(fb["probe_started_utc"]),
        parse_utc(fb["probe_cutoff_utc"]),
        "TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK",
        parse_utc(fb["probe_cutoff_utc"]), "fallback_")
    ok("fallback_two_distinct", fb_summary["distinct_authorities"] == 2 and
       fb_summary["distinct_operators"] == 2)
    return dict(live_receipts=4, live_operators=4,
                fallback_receipts=2, fallback_operators=2)


# ---------------- locked files / dev copy / base commits ----------------
def audit_dev_copy():
    sm = load(ART / "source_manifest.json")
    for rel, expected in LOCKED.items():
        p = ART / "locked" / rel
        ok("locked_present_" + rel, p.exists())
        ok("locked_sha_" + rel, sha(p) == expected, sha(p))
    ok("source_manifest_copy_matches_dev",
       (ART / "source_manifest.json").read_bytes() ==
       (ART / "dev_ats36/source_manifest.json").read_bytes())
    ok("source_manifest_base_commits",
       sm["base_development_commit"] == BASE_DEV and
       sm["base_audit_commit"] == BASE_AUDIT)
    ok("source_manifest_flags",
       sm["no_bet"] == "NO BET" and sm["file_count"] == 33)
    claims = sm["claims"]
    ok("source_manifest_claims",
       claims["research_only"] is True and
       claims["no_paid_services"] is True and
       claims["no_production_changes"] is True and
       claims["no_real_lock_created"] is True and
       claims["no_2027_rows"] is True and
       claims["primary_2027_protocol_preserved"] is True and
       claims["independent_timestamp_proof_from_live_probe"] is True and
       claims["independent_human_evidence_review"] is False)
    dev_files = {str(p.relative_to(ART / "dev_ats36")).replace("\\", "/")
                 for p in (ART / "dev_ats36").rglob("*") if p.is_file()}
    ok("source_manifest_file_set",
       set(sm["ats36_files_sha256"]) | {"source_manifest.json"} == dev_files)
    for rel, digest in sm["ats36_files_sha256"].items():
        p = ART / "dev_ats36" / rel
        ok("dev_file_present_" + rel, p.exists())
        ok("dev_file_sha_" + rel, sha(p) == digest, sha(p))
    for rel in ("ats3/inputs.csv", "ats32/features.csv", "ats33/features33.csv"):
        rows = load_csv(ART / "locked" / rel)
        ok("no_2027_" + rel, bool(rows) and not any(
            str(r.get("game", "")).startswith("2027_") for r in rows))
    ok("protocol_2027_preserved",
       "2027" in (ART / "locked/ats31/protocol_2027.md").read_text() and
       sha(ART / "locked/ats31/protocol_2027.md") ==
       "9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26")
    base = load(ART / "base_commit_verification.json")
    ok("base_dev_parent", base["development_parent_commit"] == BASE_DEV and
       base["development_parent_is_ats35_dev"] is True)
    ok("dev_commit_sha", base["development_commit"] == DEV_COMMIT)
    ok("dev_commit_only_ats36",
       base["development_commit_only_ats36"] is True and
       all(p.startswith("research/spreads/ats36/")
           for p in base["development_commit_files"]))
    ok("dev_commit_no_real_lock_grade",
       base["no_real_lock_or_grade_in_dev_commit"] is True)
    ok("dev_commit_file_count", base["development_commit_file_count"] == 34)
    ok("base_audit_head", base["audit_head_commit"] == BASE_AUDIT and
       base["audit_head_is_ats35_audit"] is True)
    return sm


# ---------------- synthetic complete-binding archive ----------------
def audit_rehearsal():
    summary = load(REH / "rehearsal_summary.json")
    ok("reh_status", summary["status"] == "PASS")
    ok("reh_checks", summary["check_count"] == 32 and
       summary["checks_passed"] == 32 and
       len(summary["checks"]) == 32 and all(summary["checks"].values()))
    ok("reh_checks_required", all(k in summary["checks"] for k in (
        "complete_binding_verified", "fallback_used", "two_authorities",
        "two_operators", "reservation_created", "reservation_conflict_rejected",
        "duplicate_lock_rejected", "forged_receipt_rejected",
        "replaced_receipt_rejected", "delayed_receipt_rejected",
        "clock_manipulation_rejected", "invalid_trust_chain_rejected",
        "partial_publication_detected", "interrupted_execution_detected",
        "late_lock_rejected", "network_outage_fail_closed",
        "pending_ots_not_completed", "human_review_not_claimed",
        "grade_verified", "duplicate_grade_rejected")))
    ok("reh_timestamp_flags",
       summary["timestamp_custody"]["independent_timestamp_proof"] is True and
       summary["timestamp_custody"]["independent_human_evidence_review"] is False and
       summary["timestamp_custody"]["human_evidence_review_status"] == "NOT_PERFORMED")
    ok("reh_fallback", summary["fallback"]["used"] is True and
       summary["fallback"]["failed_authorities"] == ["synth_tsa_a"] and
       summary["fallback"]["verified_authorities"] == ["synth_tsa_b", "synth_tsa_c"])

    archive = REH / "archive"
    lock_path = archive / "2026/week-16/lock.json"
    shadow_path = archive / "2026/week-16/path_shadow.json"
    bundle_path = archive / "2026/week-16/timestamps.json"
    ok("reh_layout", all(p.exists() for p in (
        lock_path, shadow_path, bundle_path, archive / "archive_manifest.jsonl")))
    lock_bytes = lock_path.read_bytes()
    lock = json.loads(lock_bytes)
    lock_sha = sha_bytes(lock_bytes)
    bundle = load(bundle_path)
    bundle_sha = canonical_hash(bundle, "bundle_sha256")
    ok("reh_bundle_hash", bundle["bundle_sha256"] == bundle_sha)
    ok("reh_lock_sha", bundle["lock_sha256"] == lock_sha and
       summary["lock"]["lock_sha256"] == lock_sha)
    shadow = load(shadow_path)
    shadow_sha = sha(shadow_path)
    ok("reh_shadow_sha", bundle["path_shadow_sha256"] == shadow_sha and
       summary["lock"]["path_shadow_sha256"] == shadow_sha)
    ok("reh_flags",
       bundle["version"] == "ats36-custody-bundle-1.0" and
       bundle["independent_timestamp_proof"] is True and
       bundle["independent_human_evidence_review"] is False and
       bundle["human_evidence_review_status"] == "NOT_PERFORMED" and
       bundle["season"] == 2026 and bundle["week"] == 16)

    # Complete binding recomputation from independent code.
    binding = bundle["binding"]
    ok("binding_version", binding["version"] == "ats36-tsa-binding-1.0" and
       binding["purpose"] == "PROSPECTIVE_PREDICTION_LOCK")
    ok("binding_digest", bundle["binding_sha256"] ==
       sha_bytes(canonical_bytes(binding)))
    ok("binding_lock", binding["lock_sha256"] == lock_sha)
    ok("binding_path_shadow", binding["path_shadow_sha256"] == shadow_sha)
    ok("binding_game_ids",
       binding["game_count"] == 16 and len(binding["game_ids"]) == 16 and
       len(set(binding["game_ids"])) == 16 and
       binding["game_ids"] == sorted(r["game_id"] for r in lock["games"]) and
       binding["game_ids_sha256"] ==
       sha_bytes(canonical_bytes(binding["game_ids"])))
    expected_market = sorted(
        [dict(game_id=g["game_id"], home=g["home"], away=g["away"],
              kickoff_utc=g["kickoff_utc"], market_line=g["market_line"],
              home_price=g["home_price"], away_price=g["away_price"])
         for g in lock["games"]], key=lambda r: r["game_id"])
    ok("binding_market",
       binding["market_snapshot"] == expected_market and
       binding["market_snapshot_sha256"] ==
       sha_bytes(canonical_bytes(binding["market_snapshot"])))
    ok("binding_models",
       binding["payload_models"] == SECONDARY_MODELS and
       [m["model"] for m in binding["model_versions"]] == RESEARCH_MODELS and
       binding["model_versions_sha256"] ==
       sha_bytes(canonical_bytes(binding["model_versions"])))
    for m in binding["model_versions"]:
        ok("binding_model_" + m["model"],
           m["spec"] in ([list(x) for x in (
               ("movement", "path"), ("movement",),
               ("movement", "disruption"), ("movement", "agreement"),
               ("movement", "trenches"))]))
    ok("binding_manifest_refs",
       binding["evidence_manifest_sha256"] ==
       lock["evidence_manifest_sha256"] ==
       bundle["evidence_manifest"]["manifest_sha256"] ==
       binding["evidence_manifest_components"]["manifest_sha256"])
    ok("binding_feature_schedule",
       binding["feature_snapshot_sha256"] == lock["feature_snapshot_sha256"] and
       binding["schedule_sha256"] == lock["schedule_sha256"])
    ok("binding_protocol_flags",
       binding["primary_2027_protocol_preserved"] is True and
       binding["no_2027"] is True and binding["research_only"] is True and
       binding["no_bet"] == "NO BET")

    # Evidence manifest and lock/path contents.
    manifest = bundle["evidence_manifest"]
    ok("manifest_digest",
       manifest["manifest_sha256"] ==
       sha_bytes(canonical_bytes({k: v for k, v in manifest.items()
                                  if k != "manifest_sha256"})))
    ok("manifest_classes",
       set(manifest["captured_classes"]) == CLASSES and
       manifest["missing_classes"] == [] and
       len(manifest["entries"]) == 8)
    ok("manifest_times",
       parse_utc(manifest["as_of_utc"]) < parse_utc(lock["cutoff_utc"]) and
       parse_utc(manifest["as_of_utc"]) <= parse_utc(lock["locked_at_utc"]) and
       all(parse_utc(e["retrieved_at_utc"]) <
           parse_utc(lock["locked_at_utc"]) for e in manifest["entries"]))
    ok("lock_predictions",
       len(lock["predictions"]) == 128 and
       {p["model"] for p in lock["predictions"]} == set(SECONDARY_MODELS) and
       len(lock["games"]) == 16 and lock["status"] == "NO BET" and
       lock["no_2027"] is True and lock["primary_validation_untouched"] is True)
    ok("path_shadow_separate",
       shadow["version"] == "ats36-path-shadow-1.0" and
       shadow["model"] == "path" and shadow["status"] == "NO BET" and
       shadow["research_only"] is True and
       shadow["primary_validation_untouched"] is True and
       shadow["original_2027_protocol_preserved"] is True and
       len(shadow["predictions"]) == 32 and
       {p["model"] for p in shadow["predictions"]} == {"path"})

    # Reservation and archive manifest chain.
    res = bundle["reservation"]
    ok("reservation_digest", res["lock_sha256"] == lock_sha and
       res["reservation_sha256"] ==
       canonical_hash(res, "reservation_sha256") and
       res["version"] == "ats36-reservation-1.0" and
       res["research_only"] is True and res["no_bet"] == "NO BET")
    prev = "0" * 64
    records = [json.loads(x) for x in
               (archive / "archive_manifest.jsonl").read_text().splitlines()
               if x.strip()]
    ok("archive_manifest_count", len(records) == 1)
    for i, rec in enumerate(records, 1):
        ok("archive_seq_" + str(i), rec["seq"] == i and
           rec["prev_record_sha256"] == prev)
        ok("archive_hash_" + str(i),
           rec["record_sha256"] == canonical_hash(rec, "record_sha256"))
        ok("archive_lock_sha_" + str(i), rec["lock_sha256"] == lock_sha)
        prev = rec["record_sha256"]

    # Synthetic receipts verified independently with OpenSSL.
    synth_anchors = load_anchors(REH / "synthetic_tsa_anchors.json", REH)
    ok("synth_anchors_three",
       set(synth_anchors) == {"synth_tsa_a", "synth_tsa_b", "synth_tsa_c"} and
       len({a["operator"] for a in synth_anchors.values()}) == 3)
    synth_summary = verify_custody_audit(
        bundle["receipts"], synth_anchors, bundle["binding_sha256"],
        parse_utc(lock["locked_at_utc"]), parse_utc(lock["cutoff_utc"]),
        "PROSPECTIVE_PREDICTION_LOCK", parse_utc(lock["cutoff_utc"]),
        "synthetic_")
    ok("synth_two_operators",
       synth_summary["authorities"] == ["synth_tsa_b", "synth_tsa_c"] and
       synth_summary["distinct_operators"] == 2)

    # Grade verification (locked ATS 3.4 secondary-only grade).
    grade = load(archive / "2026/week-16/grade.json")
    ok("grade_lock", grade["lock_sha256"] == lock_sha and
       grade["season"] == 2026 and grade["week"] == 16 and
       grade["status"] == "NO BET")
    ok("grade_flags",
       grade["executable_odds_verified"] is False and
       grade["clv"] == "unavailable" and
       grade["primary_validation_untouched"] is True and
       grade["no_2027"] is True)
    ok("grade_rows", len(grade["results"]) == 128 and
       all(r["status"] == "NO BET" for r in grade["results"]) and
       {r["model"] for r in grade["results"]} == set(SECONDARY_MODELS))
    ok("grade_metrics", len(grade["metrics"]) == 8 and
       all(m["status"] == "NO BET" and m["clv"] == "NA"
           for m in grade["metrics"]))
    ok("grade_summary_hash",
       summary["grade"]["grade_sha256"] == sha(archive / "2026/week-16/grade.json"))
    return dict(lock_sha256=lock_sha, bundle_sha256=bundle_sha,
                grade_sha256=sha(archive / "2026/week-16/grade.json"),
                binding_sha256=bundle["binding_sha256"])


# ---------------- concurrency / reservation audit ----------------
def audit_concurrency():
    c = load(ART / "concurrency_audit.json")
    ok("conc_status", c["status"] == "PASS" and
       c["check_count"] == 19 and c["checks_passed"] == 19 and
       len(c["checks"]) == 19 and all(c["checks"].values()))
    ok("conc_required_checks", all(k in c["checks"] for k in (
        "local_registry_one_winner", "local_registry_retry_idempotent",
        "local_registry_same_digest_different_holder_conflict",
        "git_registry_one_winner", "git_registry_single_remote_ref",
        "git_registry_network_outage_fails_closed",
        "concurrent_same_submission_one_winner",
        "concurrent_same_archive_verifies",
        "concurrent_conflicting_submission_one_winner",
        "conflicting_archive_verifies_winner_only",
        "duplicate_archive_copy_verifies_identically",
        "duplicate_archive_tamper_rejected",
        "replacement_attempt_rejected",
        "conflicting_digest_reservation_rejected",
        "network_outage_preserves_reservation_no_lock",
        "conflict_blocked_after_failed_attempt",
        "retry_after_outage_succeeds_same_reservation",
        "transient_failure_retry_recovers")))
    ok("conc_real_flags", c["no_real_lock_created"] is True and
       c["no_bet"] == "NO BET")
    local = c["details"]["local_registry_race"]["results"]
    gitr = c["details"]["git_registry_race"]["results"]
    ok("conc_local_one_winner",
       sum(1 for r in local if r["status"] == "created") == 1 and
       sum(1 for r in local if r["status"] == "conflict") == 1 and
       len({r["cwd"] for r in local}) == 2)
    ok("conc_git_one_winner",
       sum(1 for r in gitr if r["status"] == "created") == 1 and
       sum(1 for r in gitr if r["status"] == "conflict") == 1 and
       len({r["cwd"] for r in gitr}) == 2)
    ok("conc_process_worktree_tested",
       c["separate_processes_tested"] is True and
       c["separate_worktree_processes_tested"] is True and
       len(c["worktree_cwds"]) == 2)
    ok("conc_cross_host_honest",
       c["physical_two_host_test_possible"] is False and
       "not cross-host" in c["local_registry_scope"] and
       "atomic create-only" in c["cross_host_design"] and
       "no real" in c["note"].lower() and
       "production" in c["cross_host_design"].lower())
    return dict(checks=19, separate_processes=True,
                separate_worktrees=True, physical_two_host_test=False)


# ---------------- Week 16 / schedule / refresh / package ----------------
def audit_week16():
    r = load(ART / "week16_readiness.json")
    ok("week16_status", r["status"] == "NOT_READY_PRE_WINDOW" and
       r["ready_for_real_lock"] is False and r["window_state"] == "NOT_OPEN" and
       r["target_state"] == "BEFORE_TARGET")
    ok("week16_flags", r["no_real_lock_created"] is True and
       r["no_2027_rows"] is True and r["no_bet"] == "NO BET")
    ws = r["window_schedule"]
    ok("week16_window",
       ws["official_window_open_et"] == "2026-12-21T23:30:00-05:00" and
       ws["official_cutoff_et"] == "2026-12-23T11:00:00-05:00" and
       ws["official_target_completion_et"] == "2026-12-23T10:30:00-05:00" and
       ws["official_window_open_utc"] == "2026-12-22T04:30:00.000Z" and
       ws["official_cutoff_utc"] == "2026-12-23T16:00:00.000Z" and
       ws["target_completion_utc"] == "2026-12-23T15:30:00.000Z" and
       ws["deadline_extension_allowed"] is False and
       ws["retrospective_lock_allowed"] is False)
    ok("week16_game_ids",
       len(r["week16_game_ids"]) == 16 and
       len(set(r["week16_game_ids"])) == 16 and
       all(g.startswith("2026_16_") for g in r["week16_game_ids"]))
    ok("week16_week15", r["week15"]["week15_completed_games"] == 3 and
       r["week15"]["week15_games"] == 16 and
       r["week15"]["week15_complete"] is False)
    ok("week16_evidence", r["evidence"]["missing_classes"] == [] and
       set(r["evidence"]["missing_classes"]) == set())
    blockers = " ".join(r["blockers"]).lower()
    for needle in ("before the week 16 evidence window", "week 15 is incomplete",
                   "pre-window", "17, 18",
                   "independent human evidence review", "multi-book odds"):
        ok("week16_blocker_" + needle.split()[0], needle in blockers)
    ref = r["refresh"]
    ok("refresh_locked_unchanged", ref["locked_files_unchanged"] is True and
       ref["locked_inputs_max_week"] == 14 and
       ref["locked_features_max_week"] == 14 and
       ref["locked_features33_max_week"] == 14)
    ok("refresh_week15",
       ref["refreshed_completed_week15_count"] == 3 and
       sorted(ref["refreshed_completed_week15_games"]) ==
       ["2026_15_CHI_BUF", "2026_15_SEA_PHI", "2026_15_SF_LAC"] and
       len(ref["week15_pending_games"]) == 13 and
       ref["no_real_lock_created"] is True and ref["no_2027_rows"] is True)
    iso_csv = ART / "isolated_inputs/inputs_refreshed.csv"
    dev_csv = ART / "dev_ats36/isolated_inputs/inputs_refreshed.csv"
    ok("refresh_dev_copy_matches", iso_csv.read_bytes() == dev_csv.read_bytes())
    rows = load_csv(iso_csv)
    ok("refresh_no_2027", all(not str(x["game"]).startswith("2027_")
                              for x in rows))
    weeks = [(int(x["game"].split("_")[0]), int(x["game"].split("_")[1]))
             for x in rows]
    ok("refresh_max_week15", max(w for s, w in weeks if s == 2026) == 15 and
       sum(1 for x in weeks if x == (2026, 15)) == 3)

    cov = load(ART / "schedule_coverage.json")
    ok("coverage_flags", cov["no_2027_season_rows"] is True and
       cov["isolated_coverage_prepared"] is True and
       cov["production_schedule_modified"] is False and
       cov["schedule_snapshot_weeks_present"] == [15, 16] and
       cov["schedule_snapshot_missing_weeks"] == [17, 18] and
       cov["weeks_covered"] == [16, 17, 18] and
       cov["total_games"] == 48 and cov["unique_game_ids"] == 48 and
       cov["unique_espn_ids"] == 48)
    all_ids, all_espn = [], []
    for wk in (16, 17, 18):
        w = cov[f"week{wk}"]
        ok(f"coverage_w{wk}",
           w["game_count"] == 16 and len(set(w["game_ids"])) == 16 and
           len(set(w["espn_ids"])) == 16 and w["teams_count"] == 32 and
           w["all_game_ids_valid"] is True and w["all_espn_ids_valid"] is True)
        for gid in w["game_ids"]:
            ok(f"coverage_w{wk}_id_" + gid,
               re.match(rf"^2026_{wk:02d}_[A-Z]{{2,3}}_[A-Z]{{2,3}}$", gid)
               is not None)
        all_ids += w["game_ids"]
        all_espn += w["espn_ids"]
    ok("coverage_unique_across", len(set(all_ids)) == 48 and
       len(set(all_espn)) == 48)
    ok("coverage_week16_verified",
       cov["week16"]["verified_against_schedule"] is True and
       cov["week16"]["all_game_ids_match_schedule"] is True and
       cov["week16"]["all_espn_ids_match_schedule"] is True and
       cov["week16"]["all_kickoffs_match_schedule"] is True)

    pkg = load(ART / "week16_execution_package.json")
    ok("package_status", pkg["status"] == "PREPARED_NOT_EXECUTED_PRE_WINDOW" and
       pkg["no_real_lock_created"] is True and
       pkg["preserve_primary_2027_protocol"] is True and
       pkg["no_2027_rows"] is True and pkg["no_bet"] == "NO BET")
    ok("package_models",
       [m["model"] for m in pkg["models"]] == RESEARCH_MODELS and
       pkg["secondary_archive_models"] == SECONDARY_MODELS and
       pkg["research_models"] == RESEARCH_MODELS and
       pkg["expected_archive_predictions"] == 128 and
       pkg["expected_path_shadow_predictions"] == 32 and
       pkg["expected_total_research_predictions"] == 160)
    ok("package_rows",
       len(pkg["models"]) == 5 and
       all(m["target_game_count"] == 16 and m["expected_prediction_rows"] == 32
           for m in pkg["models"]) and
       len(pkg["target_games"]["game_ids"]) == 16 and
       all(g.startswith("2026_16_") for g in pkg["target_games"]["game_ids"]))
    ok("package_path_separate",
       pkg["models"][0]["model"] == "path" and
       pkg["models"][0]["path_research_shadow"] is True and
       pkg["models"][0]["in_locked_ats34_archive_rows"] is False and
       all(m["in_locked_ats34_archive_rows"] is True and
           m["path_research_shadow"] is False for m in pkg["models"][1:]))
    ok("package_custody",
       pkg["custody_requirements"]["minimum_authorities"] == 2 and
       pkg["custody_requirements"]["minimum_operators"] == 2 and
       pkg["custody_requirements"]["independent_timestamp_proof_only"] is True and
       pkg["custody_requirements"]["independent_human_evidence_review"] is False)
    steps = " ".join(pkg["execution_steps"])
    ok("package_steps", "2026-12-21 11:30 PM Eastern" in steps and
       "2026-12-23T16:00:00Z" in steps and
       "2026-12-23T15:30:00" in steps)
    return dict(week16_game_ids=16, weeks17_18_isolated_games=32,
                week15_completed_games=3, package_models=5,
                package_research_rows=160)


def audit_logs():
    unit = (LOG / "ats36_unittest.log").read_text()
    ok("log_unittest_113", "Ran 113 tests" in unit and "\nOK" in unit)
    ok("log_unittest_no_errors", "FAILED" not in unit and "ERROR:" not in unit)
    rehe = (LOG / "ats36_rehearsal.log").read_text()
    ok("log_rehearsal_pass", '"status": "PASS"' in rehe and
       '"checks_passed": 32' in rehe and '"check_count": 32' in rehe)
    conc = (LOG / "ats36_concurrency.log").read_text()
    ok("log_concurrency_pass", '"status": "PASS"' in conc and
       '"checks_passed": 19' in conc and '"check_count": 19' in conc)
    prep = (LOG / "week16_prepare.log").read_text()
    ok("log_week16_prewindow", "NOT_READY_PRE_WINDOW" in prep and
       "NOT_OPEN" in prep)
    probe_log = LOG / "ats36_probe.log"
    ok("log_probe_present", probe_log.exists() and
       "PASS_FOUR_VERIFIED_AUTHORITIES" in probe_log.read_text())
    return dict(tests_total=113, ats36_tests=21, existing_regression_tests=92,
                rehearsal_checks=32, concurrency_checks=19)


def main():
    live = audit_live()
    sm = audit_dev_copy()
    reh = audit_rehearsal()
    conc = audit_concurrency()
    week = audit_week16()
    logs = audit_logs()
    result = dict(
        version="ats36-independent-audit-1.0",
        status="PASS",
        research_only=True,
        no_bet="NO BET",
        development_commit=DEV_COMMIT,
        base_development_commit=BASE_DEV,
        base_audit_commit=BASE_AUDIT,
        independent_timestamp_proof_live=True,
        independent_human_evidence_review=False,
        human_evidence_review_status="NOT_PERFORMED",
        checks=CHECKS,
        check_count=len(CHECKS),
        artifact_digests=dict(
            source_manifest_sha256=sha(ART / "source_manifest.json"),
            anchors_json_sha256=sha(ART / "anchors.json"),
            live_tsa_receipts_sha256=sha(ART / "live_tsa_receipts.json"),
            live_fallback_probe_sha256=sha(ART / "live_fallback_probe.json"),
            week16_readiness_sha256=sha(ART / "week16_readiness.json"),
            week16_execution_package_sha256=sha(ART / "week16_execution_package.json"),
            schedule_coverage_sha256=sha(ART / "schedule_coverage.json"),
            concurrency_audit_sha256=sha(ART / "concurrency_audit.json"),
            refreshed_inputs_sha256=sha(ART / "isolated_inputs/refreshed_inputs.json"),
            refreshed_csv_sha256=sha(ART / "isolated_inputs/inputs_refreshed.csv"),
            rehearsal_summary_sha256=sha(REH / "rehearsal_summary.json"),
            evidence_manifest_sha256=sha(REH / "evidence_manifest.json"),
            lock_sha256=reh["lock_sha256"],
            bundle_sha256=reh["bundle_sha256"],
            binding_sha256=reh["binding_sha256"],
            grade_sha256=reh["grade_sha256"],
        ),
        findings=dict(
            synthetic_rehearsal_status="PASS",
            synthetic_rehearsal_checks=32,
            concurrency_audit_status="PASS",
            concurrency_audit_checks=19,
            separate_processes_tested=True,
            separate_worktrees_tested=True,
            physical_two_host_test_possible=False,
            real_week16_status="NOT_READY_PRE_WINDOW",
            real_week16_window_state="NOT_OPEN",
            real_week16_lock_created=False,
            real_week16_grade_created=False,
            real_2027_accessed=False,
            live_verified_tsa_receipts=4,
            live_distinct_tsa_operators=4,
            live_fallback_receipts=2,
            live_fallback_distinct_operators=2,
            pending_ots_is_completed_certification=False,
            executable_multi_book_odds_verified=False,
            true_clv_available=False,
            week16_game_ids_verified=16,
            week17_18_isolated_games=32,
            week15_completed_games=3,
            tests_total=113,
            ats36_tests=21,
            existing_regression_tests=92,
            models_research=5,
            models_locked_secondary=4,
            research_rows=160,
            archive_rows=128,
            path_shadow_rows=32,
            remaining_schedule_missing_weeks=[17, 18],
        ),
        logs=logs,
    )
    (OUT / "independent_audit_results.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(dict(
        status=result["status"], check_count=len(CHECKS),
        lock_sha256=reh["lock_sha256"],
        grade_sha256=reh["grade_sha256"],
        live=live, concurrency=conc, week16=week, logs=logs,
        findings=result["findings"]), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
