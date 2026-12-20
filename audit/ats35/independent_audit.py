"""Independent audit for ForecastEdge Spreads ATS 3.5.

Stdlib only. Does not import any project module. Recomputes from package
artifacts: locked hashes and no-2027 rows, dev-copy/source-manifest hashes,
live RFC3161 receipts with OpenSSL against pinned roots, pending-only OTS
proofs, week 16 readiness and live capture chain, synthetic archive/custody
bundle/evidence manifest/grading, and test/rehearsal logs.

Research only, NO BET. Synthetic rehearsal is not real 2026 data or custody.
"""
import base64
import csv
import hashlib
import json
import math
import re
import subprocess
import tempfile
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ART = HERE / "artifacts"
REH = ART / "rehearsal"
OUT = HERE / "results"
LOG = HERE / "logs"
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
DEV_COMMIT = "4a0808b7020fd41cbc5dfebf85883aa7e1b21957"
BASE_DEV = "e4e6d711e2917a074866b6de9b110f0ef2a97b7e"
BASE_AUDIT = "d1c8bca6e7273c74a7ea8ab9e506123e5f1d8aae"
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
LIVE_HEAD = "e09c123a24ba82a8ec816c67c5f710e5953e39bd15f3d1ed2077e3fd5817ad75"
SYNTH_LOCK_SHA = "11fab3a13d0bc47c3c03483d3e2b937c69016be152dd88c2a30ca5305fcf86d4"
SYNTH_GRADE_SHA = "bc8ddec7be67fbed050cf7f4a0fa74c32ae2ac1c3e77434d1356ec8c17dae370"
PROBE_BINDING_SHA = None  # loaded from live file and checked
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


def canonical_hash(record, exclude="record_sha256"):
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
           parse_utc(rec["retrieved_at_utc"]) >= parse_utc(rec["requested_at_utc"]))
        if evidence_only:
            ok("chain_pre_cutoff_" + str(i),
               parse_utc(rec["retrieved_at_utc"]) < parse_utc(cutoff))
        prev = computed
    ok("chain_head", prev == records[-1]["record_sha256"])
    return prev


# ---------------- independent RFC3161 replay with OpenSSL ----------------
def _parse_reply_text(text):
    status_m = re.search(r"Status:\s*(\S+)", text)
    ok("tsa_status_present", bool(status_m), text[:120])
    ok("tsa_status_granted", status_m.group(1) == "Granted.", status_m.group(1))
    imprint_m = re.search(
        r"Hash Algorithm:\s*([A-Za-z0-9-]+)\s*\nMessage data:\s*\n((?:\s*[0-9a-fA-F]{4} -[^\n]*\n)+)",
        text)
    ok("tsa_imprint_block", bool(imprint_m))
    hash_alg = imprint_m.group(1).lower()
    hexbytes = []
    for line in imprint_m.group(2).splitlines():
        part = line.split("-", 1)[1][:49]
        hexbytes.extend(part.replace("-", "").split())
    imprint = "".join(hexbytes).lower()
    policy_m = re.search(r"Policy OID:\s*(\S+)", text)
    serial_m = re.search(r"Serial number:\s*0x([0-9A-Fa-f]+)", text)
    time_m = re.search(r"Time stamp:\s*([A-Z][a-z]{2} [ 0-9]{2} [0-9:]{8}(?:\.[0-9]+)? [0-9]{4} GMT)", text)
    nonce_m = re.search(r"Nonce:\s*0x([0-9A-Fa-f]+)", text)
    tsa_m = re.search(r"TSA:\s*(.+)", text)
    ok("tsa_fields", bool(policy_m and serial_m and time_m and nonce_m))
    tstr = re.sub(r" +", " ", time_m.group(1).strip())
    fmt = "%b %d %H:%M:%S.%f %Y %Z" if "." in tstr else "%b %d %H:%M:%S %Y %Z"
    gen = datetime.strptime(tstr, fmt).replace(tzinfo=timezone.utc)
    return dict(status=status_m.group(1), hash_algorithm=hash_alg,
                imprint=imprint, policy_oid=policy_m.group(1),
                serial=serial_m.group(1).upper(), gen_time=gen,
                nonce=int(nonce_m.group(1), 16),
                tsa_name=tsa_m.group(1).strip() if tsa_m else "unspecified")


def _parse_query_nonce(query_bytes, td):
    q = Path(td) / "probe_query.tsq"
    q.write_bytes(query_bytes)
    out = openssl(["ts", "-query", "-in", str(q), "-text"])
    ok("query_parse_rc", out.returncode == 0)
    m = re.search(r"Nonce:\s*0x([0-9A-Fa-f]+)", out.stdout.decode("utf-8", "replace"))
    ok("query_nonce_present", bool(m))
    return int(m.group(1), 16)


def verify_rfc3161_receipt(aid, rec, anchors, expected_binding, not_before, cutoff,
                           purpose, now):
    prefix = f"{aid}_"
    for key in ("version", "scheme", "authority_id", "operator", "endpoint", "purpose",
                "binding_sha256", "query_sha256", "response_sha256", "query_b64",
                "response_b64", "gen_time_utc", "gen_time_utc", "receipt_sha256",
                "anchor_root_der_sha256", "signer_cert_der_sha256", "signer_subject",
                "openssl_ts_verify", "openssl_signer_verify"):
        ok(prefix + "key_" + key, key in rec)
    ok(prefix + "record_hash", rec["receipt_sha256"] == canonical_hash(rec, "receipt_sha256"))
    ok(prefix + "scheme", rec["scheme"] == "rfc3161" and rec["version"] == "ats35-tsa-receipt-1.0")
    ok(prefix + "purpose", rec["purpose"] == purpose, rec["purpose"])
    ok(prefix + "binding", rec["binding_sha256"] == expected_binding)
    ok(prefix + "pinned_authority", aid in anchors and rec["authority_id"] == aid)
    anchor = anchors[aid]
    ok(prefix + "operator", rec["operator"] == anchor["operator"] and
       rec.get("anchor_operator") == anchor["operator"])
    ok(prefix + "endpoint", rec["endpoint"] == anchor["endpoint"])
    ok(prefix + "root_fp", rec["anchor_root_der_sha256"] == anchor["root_der_sha256"])
    qbytes = base64.b64decode(rec["query_b64"], validate=True)
    rbytes = base64.b64decode(rec["response_b64"], validate=True)
    ok(prefix + "query_sha", sha_bytes(qbytes) == rec["query_sha256"])
    ok(prefix + "response_sha", sha_bytes(rbytes) == rec["response_sha256"])
    req, ret = parse_utc(rec["requested_at_utc"]), parse_utc(rec["retrieved_at_utc"])
    ok(prefix + "timing_order", req <= ret)
    ok(prefix + "req_before_cutoff", req < cutoff)
    ok(prefix + "ret_before_cutoff", ret < cutoff)
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        rp = tdp / "reply.tsr"
        rp.write_bytes(rbytes)
        qp = tdp / "query.tsq"
        qp.write_bytes(qbytes)
        token = tdp / "token.tst"
        p = openssl(["ts", "-reply", "-in", str(rp), "-token_out", "-out", str(token)])
        ok(prefix + "token_extract", p.returncode == 0)
        certs_p = tdp / "certs.pem"
        p = openssl(["pkcs7", "-inform", "DER", "-in", str(token), "-print_certs",
                     "-out", str(certs_p)])
        ok(prefix + "cert_extract", p.returncode == 0 and certs_p.exists())
        blocks = re.findall(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----",
                            certs_p.read_text(), re.S)
        ok(prefix + "cert_count", len(blocks) >= 2, str(len(blocks)))
        chain = tdp / "untrusted.pem"
        chain.write_text("\n".join(blocks) + "\n")
        signer = tdp / "signer.pem"
        signer.write_text(blocks[0] + "\n")
        p = openssl(["ts", "-reply", "-in", str(rp), "-text"])
        ok(prefix + "reply_text_rc", p.returncode == 0)
        info = _parse_reply_text(p.stdout.decode("utf-8", "replace"))
        ok(prefix + "imprint", info["imprint"] == expected_binding)
        ok(prefix + "hash_alg", info["hash_algorithm"] == "sha256")
        qnonce = _parse_query_nonce(qbytes, td)
        ok(prefix + "nonce", info["nonce"] == qnonce)
        ok(prefix + "gen_before_cutoff", info["gen_time"] < cutoff)
        ok(prefix + "gen_after_not_before", info["gen_time"] >= not_before)
        ok(prefix + "gen_not_future", info["gen_time"] <= now + timedelta(seconds=300))
        ok(prefix + "metadata_gen", rec["gen_time_utc"] == zulu(info["gen_time"]))
        ok(prefix + "metadata_serial", rec["serial"].upper() == info["serial"])
        ok(prefix + "metadata_policy", rec["policy_oid"] == info["policy_oid"])
        ok(prefix + "metadata_imprint", rec["message_imprint_sha256"] == info["imprint"])
        ok(prefix + "metadata_nonce", int(rec["nonce"], 16) == info["nonce"])
        ca = str(ART / anchor["ca_file"]) if aid in ("freetsa", "digicert", "sectigo", "globalsign") else str(anchor["ca_path"])
        p = openssl(["ts", "-verify", "-in", str(rp), "-queryfile", str(qp),
                     "-CAfile", ca, "-untrusted", str(chain)])
        out = (p.stdout + p.stderr).decode("utf-8", "replace")
        ok(prefix + "openssl_ts_verify", p.returncode == 0 and "Verification: OK" in out,
           " ".join(out.split())[:200])
        attime = int(info["gen_time"].timestamp())
        p = openssl(["verify", "-purpose", "timestampsign", "-attime", str(attime),
                     "-CAfile", ca, "-untrusted", str(chain), str(signer)])
        out2 = (p.stdout + p.stderr).decode("utf-8", "replace")
        ok(prefix + "signer_chain", p.returncode == 0 and out2.strip().endswith(": OK"),
           " ".join(out2.split())[:200])
        p = openssl(["x509", "-in", str(signer), "-noout", "-text"])
        ok(prefix + "eku", p.returncode == 0 and "Time Stamping" in p.stdout.decode("utf-8", "replace"))
        subj = openssl(["x509", "-in", str(signer), "-noout", "-subject"]).stdout.decode().strip().replace("subject=", "", 1)
        ok(prefix + "signer_subject", subj == rec["signer_subject"])
        der = openssl(["x509", "-in", str(signer), "-outform", "DER"]).stdout
        ok(prefix + "signer_sha", sha_bytes(der) == rec["signer_cert_der_sha256"])
    return info


def verify_custody_audit(receipts, anchors, expected_binding, not_before, cutoff,
                         purpose, now):
    ok("custody_two_receipts", isinstance(receipts, list) and len(receipts) >= 2)
    authorities, operators, responses = [], [], []
    for rec in receipts:
        aid = rec["authority_id"]
        verify_rfc3161_receipt(aid, rec, anchors, expected_binding,
                               not_before, cutoff, purpose, now)
        authorities.append(aid)
        operators.append(rec["operator"])
        responses.append(rec["response_sha256"])
    ok("custody_distinct_authorities", len(set(authorities)) == len(authorities))
    ok("custody_distinct_operators", len(set(operators)) == len(operators))
    ok("custody_distinct_responses", len(set(responses)) == len(responses))
    ok("custody_min_two_operators", len(set(operators)) >= 2)
    return dict(receipt_count=len(receipts), distinct_authorities=len(set(authorities)),
                distinct_operators=len(set(operators)))


# ---------------- live anchors / receipts / OTS ----------------
def load_live_anchors():
    data = load(ART / "anchors.json")
    anchors = {}
    for row in data["anchors"]:
        p = ART / row["ca_file"]
        ok("anchor_file_present_" + row["authority_id"], p.exists())
        ok("anchor_file_sha_" + row["authority_id"], sha(p) == row["ca_file_sha256"])
        der = openssl(["x509", "-in", str(p), "-outform", "DER"]).stdout
        ok("anchor_der_fp_" + row["authority_id"],
           sha_bytes(der) == row["root_der_sha256"])
        anchors[row["authority_id"]] = dict(
            authority_id=row["authority_id"], operator=row["operator"],
            endpoint=row["endpoint"], ca_file=row["ca_file"],
            root_der_sha256=row["root_der_sha256"])
    ok("anchors_pinned_count", set(anchors) == {"freetsa", "digicert", "sectigo", "globalsign"})
    ok("anchors_distinct_operators", len({a["operator"] for a in anchors.values()}) == 4)
    return anchors


def parse_ots_proof(proof):
    def varint(buf, i):
        first = buf[i]
        i += 1
        if first < 0xfd:
            return first, i
        size = {0xfd: 2, 0xfe: 4, 0xff: 8}[first]
        return int.from_bytes(buf[i:i + size], "little"), i + size

    def varbytes(buf, i):
        n, i = varint(buf, i)
        if i + n > len(buf):
            raise AssertionError("truncated OTS varbytes")
        return buf[i:i + n], i + n

    i = 0
    pending, bitcoin, other_tags = 0, 0, []
    while i < len(proof):
        tag = proof[i]
        i += 1
        if tag in (0xf0, 0xf1):  # append/prepend
            arg, i = varbytes(proof, i)
            if not arg:
                raise AssertionError("empty OTS op argument")
        elif tag in (0x02, 0x03, 0x08):  # reverse/hexlify/sha256
            pass
        elif tag == 0x00:  # attestation
            tag8 = proof[i:i + 8]
            i += 8
            payload, i = varbytes(proof, i)
            if tag8 == bytes.fromhex("83dfe30d2ef90c8e"):
                uri, used = varbytes(payload, 0)
                if used != len(payload) or not uri.startswith((b"http://", b"https://")):
                    raise AssertionError("invalid pending calendar URI")
                pending += 1
            elif tag8 == bytes.fromhex("058239aa2b0f3b75"):
                bitcoin += 1
            else:
                other_tags.append(tag8.hex())
            if i != len(proof):
                raise AssertionError("unexpected trailing OTS bytes")
            break
        else:
            raise AssertionError("unexpected OTS op tag 0x%02x" % tag)
    return dict(pending=pending, bitcoin=bitcoin, other_tags=other_tags)


def audit_live_tsa_and_ots():
    anchors = load_live_anchors()
    live = load(ART / "live_tsa_receipts.json")
    purpose = "TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK"
    ok("live_probe_flags", live["status"] == "PASS_TWO_PLUS_INDEPENDENT_TSA" and
       live["no_bet"] == "NO BET" and live["no_lock_created"] is True and
       live["not_a_prediction_lock"] is True and
       live["independent_human_evidence_review"] is False and
       live["purpose"] == purpose)
    binding = live["binding"]
    bdig = sha_bytes(canonical_bytes(binding))
    ok("live_probe_binding_sha", bdig == live["binding_sha256"])
    ok("live_probe_binding_purpose", binding["purpose"] == purpose and
       binding["version"] == "ats35-tsa-binding-1.0" and
       binding["created_at_utc"] == live["probe_started_utc"])
    start = parse_utc(live["probe_started_utc"])
    cutoff = parse_utc(live["probe_cutoff_utc"])
    ok("live_probe_window", start < cutoff and cutoff - start == timedelta(minutes=15))
    summary = verify_custody_audit(live["receipts"], anchors, bdig, start, cutoff,
                                   purpose, cutoff)
    ok("live_probe_four_verified", summary["receipt_count"] == 4 and
       summary["distinct_operators"] == 4)
    ok("live_probe_expected_authorities",
       {r["authority_id"] for r in live["receipts"]} ==
       {"freetsa", "digicert", "sectigo", "globalsign"})
    ok("live_probe_status_claims", live["verified_authorities"] ==
       ["digicert", "freetsa", "globalsign", "sectigo"])
    ok("live_custody_summary_claims", live["custody"]["distinct_authorities"] == 4 and
       live["custody"]["distinct_operators"] == 4 and
       live["custody"]["independent_timestamp_proof"] is True and
       live["custody"]["independent_human_evidence_review"] is False and
       live["custody"]["human_evidence_review_status"] == "NOT_PERFORMED" and
       live["custody"]["receipt_count"] == 4)
    # OTS: pending-only, never completed.
    ots = load(ART / "live_ots_proofs.json")
    ok("ots_probe_flags", ots["status"] == "SUBMITTED_PENDING_CALENDAR_RECEIPTS_ONLY" and
       ots["no_lock_created"] is True and ots["not_a_prediction_lock"] is True and
       ots["completed_independent_timestamp_count"] == 0 and
       ots["all_pending_not_completed"] is True and ots["submitted_count"] == 4)
    ok("ots_results_count", len(ots["results"]) == 4)
    for row in ots["results"]:
        proof = base64.b64decode(row["proof_b64"], validate=True)
        ok("ots_proof_sha_" + row["calendar"],
           sha_bytes(proof) == row["proof_sha256"])
        parsed = parse_ots_proof(proof)
        ok("ots_pending_" + row["calendar"], parsed["pending"] >= 1)
        ok("ots_no_bitcoin_" + row["calendar"], parsed["bitcoin"] == 0)
        cls = row["classification"]
        ok("ots_class_" + row["calendar"],
           cls["completed_independent_timestamp"] is False and
           cls["independent_timestamp_certified"] is False and
           cls["has_bitcoin_attestation"] is False and
           cls["has_pending"] is True and
           cls["status"] == "PENDING_CALENDAR_RECEIPT_NOT_COMPLETED")
    # Availability matrix.
    av = load(ART / "tsa_availability.json")
    ok("availability_pinned_4", av["pinned_authorities_verified"] == 4 and
       len(av["pinned_receipts"]) == 4)
    by_name = {r["name"]: r for r in av["endpoint_probes"]}
    ok("availability_certum", by_name["certum"]["http_status"] == 200 and
       by_name["certum"]["timestamp_status"] == "Granted.")
    ok("availability_apple", by_name["apple"]["http_status"] == 200 and
       by_name["apple"]["timestamp_status"] == "Granted.")
    ok("availability_sslcom", by_name["sslcom"]["http_status"] == 200 and
       by_name["sslcom"]["timestamp_status"] == "Granted.")
    ok("availability_entrust_same_operator",
       by_name["entrust"]["http_status"] == 200 and
       "Sectigo Limited" in by_name["entrust"]["signer_subject"] and
       "Sectigo" in by_name["entrust"]["signer_subject"])
    ok("availability_sectigo_http", by_name["sectigo_http"]["http_status"] == 200)
    ok("availability_digicert_https_failed", by_name["digicert_https"]["reachable"] is False)
    ok("availability_starfield_failed", by_name["starfield"]["reachable"] is False)
    ok("availability_freetsa_get_403", av["freetsa_get_probe"]["http_status"] == 403)
    ok("availability_ots_pending", av["ots_calendars"]["submitted"] == 4 and
       av["ots_calendars"]["pending_only"] is True and
       av["ots_calendars"]["completed_independent_timestamp_count"] == 0)
    return anchors, live, ots, av


# ---------------- source manifest / dev copy / base commits ----------------
def audit_locked_dev_source_manifest():
    accounted = {}
    for rel, expected in LOCKED.items():
        p = ART / "locked" / rel
        ok("locked_present:" + rel, p.exists(), str(p))
        actual = sha(p)
        ok("locked_sha:" + rel, actual == expected, actual)
        accounted[rel] = actual
    sm = load(ART / "source_manifest.json")
    ok("source_manifest_copy_matches_dev",
       (ART / "source_manifest.json").read_bytes() ==
       (ART / "dev_ats35/source_manifest.json").read_bytes())
    ok("source_manifest_locked_hashes", sm["locked_hashes"] == LOCKED)
    ok("source_manifest_base_commits",
       sm["base_development_commit"] == BASE_DEV and sm["base_audit_commit"] == BASE_AUDIT)
    ok("source_manifest_flags", sm["no_bet"] is True and sm["research_only"] is True and
       sm["manifest_version"] == "ats35-source-manifest-1.0")
    ok("source_manifest_protocol_sha",
       sm["protocol_sha256"] == sha(ART / "dev_ats35/PROTOCOL.md"))
    dev_files = {str(p.relative_to(ART / "dev_ats35")).replace("\\", "/")
                 for p in (ART / "dev_ats35").rglob("*") if p.is_file()}
    ok("source_manifest_file_set",
       set(sm["ats35_files_sha256"]) | {"source_manifest.json"} == dev_files)
    for rel, digest in sm["ats35_files_sha256"].items():
        p = ART / "dev_ats35" / rel
        ok("dev_file_present:" + rel, p.exists())
        ok("dev_file_sha:" + rel, sha(p) == digest, sha(p))
    claims = sm["claims"]
    ok("source_manifest_claims",
       claims["collector_timestamps_independent"] is False and
       claims["local_hash_chain_independent"] is False and
       claims["independent_timestamp_proof_live"] is True and
       claims["independent_human_evidence_review"] is False and
       claims["pending_ots_is_completed_certification"] is False and
       claims["executable_multi_book_odds_verified"] is False and
       claims["true_clv_available"] is False and
       claims["primary_2027_accessed"] is False and claims["no_2027_rows"] is True and
       claims["real_week16_lock_created"] is False and
       claims["real_week16_grade_created"] is False and
       claims["real_week15_or_earlier_lock_created"] is False)
    # No 2027 rows; preserved locked 2027 protocol.
    for rel in ("ats3/inputs.csv", "ats32/features.csv", "ats33/features33.csv"):
        rows = load_csv(ART / "locked" / rel)
        ok("no_2027_" + rel, bool(rows) and not any(
            str(r.get("game", "")).startswith("2027_") for r in rows))
        ok("max_2026_" + rel, all(int(str(r.get("game", "0"))[:4]) <= 2026 for r in rows))
    ok("protocol_2027_preserved",
       "2027" in (ART / "locked/ats31/protocol_2027.md").read_text() and
       sha(ART / "locked/ats31/protocol_2027.md") ==
       "9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26")
    base = load(ART / "base_commit_verification.json")
    ok("base_dev_parent", base["development_parent_commit"] == BASE_DEV and
       base["development_parent_is_ats34_dev"] is True)
    ok("base_audit_head", base["audit_head_commit"] == BASE_AUDIT and
       base["audit_head_is_ats34_audit"] is True)
    ok("dev_commit_sha", base["development_commit"] == DEV_COMMIT)
    ok("dev_commit_only_ats35", base["development_commit_only_ats35"] is True and
       all(p.startswith("research/spreads/ats35/") for p in base["development_commit_files"]))
    ok("dev_commit_no_real_lock_grade", base["no_real_lock_or_grade_in_dev_commit"] is True)
    ok("dev_commit_file_count", len(base["development_commit_files"]) == 30)
    return accounted, sm


# ---------------- live week 16 readiness / refresh / chain ----------------
def audit_week16():
    readiness = load(ART / "week16_readiness.json")
    ref = load(ART / "isolated_inputs/refreshed_inputs.json")
    live_rows = [json.loads(x) for x in (ART / "live_captures.jsonl").read_text().splitlines() if x.strip()]
    ok("live_records_count", len(live_rows) == 8)
    ok("live_source_set", {r["source_id"] for r in live_rows} == EVIDENCE_SOURCES)
    ok("live_all_classes",
       set(c for r in live_rows for c in r["evidence_classes"]) == CLASSES)
    # live_captures.jsonl snapshots are kept outside the package; verify hashes from records.
    prev = "0" * 64
    for i, r in enumerate(live_rows, 1):
        ok("live_seq_" + str(i), r["seq"] == i and r["prev_record_sha256"] == prev)
        h = canonical_hash(r)
        ok("live_hash_" + str(i), h == r["record_sha256"])
        ok("live_flags_" + str(i), r["collector_owned_timestamp"] is True and
           r["independent_timestamp"] is False and 200 <= int(r["http_status"]) < 300)
        ok("live_pre_cutoff_" + str(i),
           parse_utc(r["retrieved_at_utc"]) < parse_utc("2026-12-23T16:00:00.000Z"))
        prev = h
    ok("live_head", prev == LIVE_HEAD, prev)
    lv = load(ART / "live_verify.json")
    ok("live_verify_summary", lv["head_sha256"] == LIVE_HEAD and lv["records"] == 8 and
       lv["collector_owned_timestamps"] is True and lv["independent_timestamp"] is False and
       set(lv["sources"]) == EVIDENCE_SOURCES)
    ok("readiness_flags", readiness["status"] == "NOT_READY_PRE_WINDOW" and
       readiness["window_state"] == "NOT_OPEN" and
       readiness["ready_for_real_lock"] is False and
       readiness["no_bet"] is True and readiness["no_real_lock_created"] is True and
       readiness["no_2027_rows"] is True)
    w = readiness["window"]
    ok("readiness_window", w["cutoff_utc"] == "2026-12-23T16:00:00.000Z" and
       w["evidence_window_start_utc"] == "2026-12-22T04:30:00.000Z" and
       w["first_kickoff_utc"] == "2026-12-25T01:15:00.000Z" and
       w["last_kickoff_utc"] == "2026-12-29T01:15:00.000Z" and
       w["earliest_score_capture_utc"] == "2026-12-29T04:30:00.000Z" and
       w["evidence_must_be_strictly_before_lock"] is True and
       w["lock_must_be_strictly_before_cutoff"] is True and
       w["no_2027"] is True and w["status"] == "NO BET")
    ids = readiness["week16_game_ids"]
    ok("readiness_16_game_ids", len(ids) == 16 and len(set(ids)) == 16 and
       all(g.startswith("2026_16_") for g in ids))
    ok("readiness_slate", len(readiness["week16_slate"]) == 16 and
       {g["game_id"] for g in readiness["week16_slate"]} == set(ids) and
       all(g["source_retrieved_at_utc"] < "2026-12-23T16:00:00.000Z" and
           g["kickoff_utc"] > "2026-12-23T16:00:00.000Z"
           for g in readiness["week16_slate"]))
    ok("readiness_schedule", readiness["week16_schedule"]["verified"] is True and
       readiness["week16_schedule"]["game_count"] == 16 and
       readiness["week16_schedule"]["schedule_missing_weeks"] == [17, 18] and
       readiness["week16_schedule"]["all_espn_ids_match"] is True and
       readiness["week16_schedule"]["all_game_ids_match"] is True and
       readiness["week16_schedule"]["all_kickoffs_match"] is True)
    w15 = readiness["week15"]
    ok("readiness_week15", w15["week15_games"] == 16 and
       w15["week15_completed_games"] == 3 and w15["week15_complete"] is False and
       w15["window_state"] == "NOT_OPEN" and w15["no_retrospective_lock"] is True and
       w15["deadline_extended"] is False and
       w15["earliest_evidence_window_utc"] == "2026-12-22T04:30:00.000Z" and
       w15["week16_freeze_cutoff_utc"] == "2026-12-23T16:00:00.000Z")
    ev = readiness["evidence"]
    ok("readiness_evidence", ev["missing_classes"] == [] and
       set(ev["captured_classes"]) == CLASSES and len(ev["sources"]) == 8 and
       {s["source_id"] for s in ev["sources"]} == EVIDENCE_SOURCES and
       all(s["in_prospective_window"] is False for s in ev["sources"]))
    ok("readiness_store_head", readiness["store"]["head_sha256"] == LIVE_HEAD)
    blockers = "\n".join(readiness["blockers"])
    ok("readiness_blockers", "before the Week 16 evidence window" in blockers and
       "Week 15 is incomplete" in blockers and "pre-window" in blockers and
       "No independent human evidence review" in blockers and
       "No verified executable multi-book odds or true CLV" in blockers)
    # Isolated refresh.
    ok("refresh_flags", ref["no_bet"] is True and ref["no_real_lock_created"] is True and
       ref["no_2027_rows"] is True and ref["locked_files_unchanged"] is True and
       ref["locked_inputs_max_week"] == 14 and ref["locked_features_max_week"] == 14 and
       ref["locked_features33_max_week"] == 14 and
       ref["refreshed_completed_week15_count"] == 3)
    ok("refresh_week15_rows",
       {r["game"] for r in ref["refreshed_completed_week15_rows"]} ==
       {"2026_15_SF_LAC", "2026_15_SEA_PHI", "2026_15_CHI_BUF"})
    ok("refresh_preview", len(ref["week16_market_preview"]) == 16 and
       all(r["pre_window"] is True and r["eligible_for_lock"] is False
           for r in ref["week16_market_preview"]))
    ok("refresh_schedule_state", ref["week16_schedule"]["verified"] is True and
       ref["week16_schedule"]["schedule_missing_weeks"] == [17, 18])
    csv_rows = load_csv(ART / "dev_ats35/isolated_inputs/inputs_refreshed.csv")
    ok("refresh_csv_rows", len(csv_rows) == 1027 and
       [r["game"] for r in csv_rows[-3:]] ==
       ["2026_15_SF_LAC", "2026_15_SEA_PHI", "2026_15_CHI_BUF"])
    ok("refresh_csv_pending_early_blank", csv_rows[-1]["early"] == "" and
       csv_rows[-2]["early"] == "" and csv_rows[-3]["early"] == "")
    ok("refresh_csv_matches_dev",
       (ART / "isolated_inputs/inputs_refreshed.csv").read_bytes() ==
       (ART / "dev_ats35/isolated_inputs/inputs_refreshed.csv").read_bytes())
    return readiness, ref


# ---------------- synthetic rehearsal collector / manifest / lock / custody ----------------
def audit_rehearsal_collector():
    lines = [json.loads(x) for x in
             (REH / "collector_store/captures.jsonl").read_text().splitlines() if x.strip()]
    ok("rehearsal_records_count", len(lines) == 9, str(len(lines)))
    evidence = [r for r in lines if r["source_id"] in EVIDENCE_SOURCES]
    scores = [r for r in lines if r["source_id"] == "synthetic_final_scores"]
    ok("rehearsal_evidence_count", len(evidence) == 8)
    ok("rehearsal_score_count", len(scores) == 1)
    ok("rehearsal_source_set", {r["source_id"] for r in evidence} == EVIDENCE_SOURCES)
    head = verify_record_chain(REH / "collector_store", lines)
    verify_record_chain(REH / "collector_store", evidence,
                        cutoff="2026-12-23T16:00:00.000Z", evidence_only=True)
    ok("rehearsal_classes",
       set(c for r in evidence for c in r["evidence_classes"]) == CLASSES)
    return evidence, scores, head


def audit_rehearsal_evidence_and_lock(scores):
    m = load(REH / "evidence_manifest.json")
    manifest_sha = sha_bytes(canonical_bytes({k: v for k, v in m.items()
                                              if k != "manifest_sha256"}))
    ok("manifest_self_digest", manifest_sha == m["manifest_sha256"])
    ok("manifest_summary_digest",
       manifest_sha == load(REH / "rehearsal_summary.json")["evidence"]["manifest_sha256"])
    lock_path = REH / "archive/2026/week-16/lock.json"
    lock_bytes = lock_path.read_bytes()
    lock_sha = sha_bytes(lock_bytes)
    lock = json.loads(lock_bytes)
    ok("rehearsal_lock_sha", lock_sha == SYNTH_LOCK_SHA, lock_sha)
    ok("manifest_lock_digest", lock["evidence_manifest_sha256"] == manifest_sha)
    all_chain = [json.loads(x) for x in
                 (REH / "collector_store/captures.jsonl").read_text().splitlines() if x.strip()]
    last_evidence = [r for r in all_chain if r["source_id"] in EVIDENCE_SOURCES][-1]
    ok("manifest_store_head", m["store_head_sha256"] == last_evidence["record_sha256"])
    ok("manifest_counts", m["records_considered"] == 8 and m["missing_classes"] == [] and
       m.get("rejected", []) == [] and m["cutoff_utc"] == "2026-12-23T16:00:00.000Z" and
       set(m["captured_classes"]) == CLASSES and
       m["collector_owned_timestamps"] is True and m["independent_custody"] is False)
    lock_dt, cutoff_dt = parse_utc(lock["locked_at_utc"]), parse_utc(lock["cutoff_utc"])
    as_of = parse_utc(m["as_of_utc"])
    ok("manifest_strict_as_of", as_of <= lock_dt and as_of < cutoff_dt)
    store_lines = {r["record_sha256"]: r for r in
                   [json.loads(x) for x in
                    (REH / "collector_store/captures.jsonl").read_text().splitlines() if x.strip()]}
    ok("manifest_entries_count", len(m["entries"]) == 8)
    seen_sources = set()
    for e in m["entries"]:
        ok("manifest_entry_in_store_" + e["source_id"], e["record_sha256"] in store_lines)
        r = store_lines[e["record_sha256"]]
        seen_sources.add(e["source_id"])
        for key in ("source_id", "sha256", "bytes", "retrieved_at_utc",
                    "requested_at_utc", "snapshot_path", "http_status",
                    "evidence_classes", "collector_owned_timestamp",
                    "independent_timestamp"):
            ok("manifest_field_" + e["source_id"] + "_" + key, e[key] == r[key])
        ok("manifest_strict_evidence_" + e["source_id"],
           parse_utc(e["retrieved_at_utc"]) < lock_dt and
           parse_utc(e["retrieved_at_utc"]) < cutoff_dt)
        ok("manifest_evidence_flags_" + e["source_id"],
           e["collector_owned_timestamp"] is True and e["independent_timestamp"] is False and
           e["first_publication_proven"] is False)
    ok("manifest_sources", seen_sources == EVIDENCE_SOURCES)
    ok("lock_schema_status", lock["version"] == "ats34-lock-1.0" and
       lock["status"] == "NO BET" and lock["season"] == 2026 and lock["week"] == 16 and
       lock["research_only"] is True and lock["primary_validation_untouched"] is True and
       lock["no_2027"] is True and lock["synthetic_rehearsal"] is True and
       tuple(lock["models"]) == FIXED_MODELS)
    ok("lock_strict_deadline", lock_dt < cutoff_dt and
       lock["cutoff_utc"] == "2026-12-23T16:00:00.000Z" and
       lock["locked_at_utc"] == "2026-12-20T09:00:00.000Z")
    games = lock["games"]
    ok("lock_games", len(games) == 16 and len({g["game_id"] for g in games}) == 16)
    game_by_id = {}
    for g in games:
        gid = g["game_id"]
        parts = gid.split("_")
        ok("game_id_fmt_" + gid, len(parts) == 4 and parts[0] == "2026" and
           parts[1] == "16" and g["away"] == parts[2] and g["home"] == parts[3])
        ok("game_kick_after_" + gid, parse_utc(g["kickoff_utc"]) > cutoff_dt)
        ok("game_prices_" + gid,
           math.isfinite(float(g["market_line"])) and
           all(float(g[k]).is_integer() and abs(float(g[k])) >= 100
               for k in ("home_price", "away_price")))
        game_by_id[gid] = g
    schedule = [dict(game_id=g["game_id"], home=g["home"], away=g["away"],
                     kickoff_utc=g["kickoff_utc"]) for g in games]
    ok("lock_schedule_digest",
       sha_bytes(canonical_bytes(schedule)) == lock["schedule_sha256"])
    preds = lock["predictions"]
    ok("lock_predictions_count", len(preds) == 128)
    combos = set()
    for p in preds:
        ok("pred_model_" + p["game_id"], p["model"] in FIXED_MODELS)
        ok("pred_mode_" + p["game_id"], p["mode"] in MODES)
        ok("pred_side_" + p["game_id"], p["side"] in ("HOME", "AWAY", "PASS"))
        ok("pred_p_" + p["game_id"], 0.0 <= p["p"] <= 1.0)
        combos.add((p["game_id"], p["model"], p["mode"]))
    ok("lock_predictions_complete", combos ==
       {(gid, m, md) for gid in game_by_id for m in FIXED_MODELS for md in MODES})
    # Archive manifest sole lock, no 2027 paths.
    man_lines = [json.loads(x) for x in
                 (REH / "archive/archive_manifest.jsonl").read_text().splitlines() if x.strip()]
    ok("archive_manifest_one", len(man_lines) == 1)
    rec = man_lines[0]
    ok("archive_manifest_chain", rec["seq"] == 1 and
       rec["prev_record_sha256"] == "0" * 64 and
       canonical_hash(rec) == rec["record_sha256"] and
       rec["lock_path"] == "2026/week-16/lock.json" and
       rec["lock_sha256"] == lock_sha)
    locks = sorted(str(p.relative_to(REH / "archive"))
                   for p in (REH / "archive").rglob("lock.json"))
    ok("archive_single_lock", locks == ["2026/week-16/lock.json"])
    ok("archive_no_2027", not any("2027" in str(p.relative_to(REH / "archive"))
                                  for p in (REH / "archive").rglob("*")))
    # Feature snapshot.
    feat = load(REH / "synthetic_feature_snapshot.json")
    ok("feature_digest", sha_bytes(canonical_bytes(feat)) == lock["feature_snapshot_sha256"])
    ok("feature_manifest", feat["evidence_manifest_sha256"] == manifest_sha and
       len(feat["rows"]) == 16 and "SYNTHETIC REHEARSAL ONLY" in feat.get("warning", ""))
    ok("manifest_self_digest_repeat", manifest_sha == m["manifest_sha256"])
    return lock, lock_sha, manifest_sha, game_by_id


def audit_synthetic_custody(lock, lock_sha, manifest_sha):
    bundle = load(REH / "archive/2026/week-16/timestamps.json")
    receipts_doc = load(REH / "synthetic_tsa_receipts.json")
    anchors_doc = load(REH / "synthetic_tsa_anchors.json")
    anchors = {}
    for a in anchors_doc["anchors"]:
        sid = a["authority_id"]
        ca = Path(a["ca_file"])
        if not ca.exists():
            ca = REH / (sid + "_ca.pem")
        ok("synth_anchor_ca_" + sid, ca.exists())
        ca_pem = REH / (sid + "_ca.pem")
        ok("synth_anchor_ca_artifact_" + sid, ca_pem.exists())
        der = openssl(["x509", "-in", str(ca_pem), "-outform", "DER"]).stdout
        anchors[sid] = dict(authority_id=sid, operator=a["operator"],
                            endpoint=a["endpoint"], ca_path=str(ca_pem),
                            root_der_sha256=sha_bytes(der))
    ok("synth_anchors_two_ops", len(anchors) == 2 and
       len({a["operator"] for a in anchors.values()}) == 2 and
       "SYNTHETIC" in anchors_doc.get("warning", ""))
    binding = dict(version="ats35-tsa-binding-1.0", purpose="PROSPECTIVE_PREDICTION_LOCK",
                   status="NO BET", season=2026, week=16, lock_sha256=lock_sha,
                   evidence_manifest_sha256=manifest_sha,
                   locked_at_utc=lock["locked_at_utc"], cutoff_utc=lock["cutoff_utc"])
    bdig = sha_bytes(canonical_bytes(binding))
    ok("bundle_binding_recompute",
       bundle["binding"] == binding and bundle["binding_sha256"] == bdig and
       receipts_doc["binding"] == binding and receipts_doc["binding_sha256"] == bdig)
    body = {k: v for k, v in bundle.items() if k != "bundle_sha256"}
    ok("bundle_self_hash", sha_bytes(canonical_bytes(body)) == bundle["bundle_sha256"])
    ok("bundle_lock_sha", bundle["lock_sha256"] == lock_sha and
       bundle["lock_path"] == "2026/week-16/lock.json" and
       bundle["season"] == 2026 and bundle["week"] == 16 and
       bundle["locked_at_utc"] == lock["locked_at_utc"] and
       bundle["cutoff_utc"] == lock["cutoff_utc"] and
       bundle["evidence_manifest"] == load(REH / "evidence_manifest.json"))
    ok("bundle_flags", bundle["independent_timestamp_proof"] is True and
       bundle["independent_human_evidence_review"] is False and
       bundle["human_evidence_review_status"] == "NOT_PERFORMED")
    lock_dt, cutoff_dt = parse_utc(lock["locked_at_utc"]), parse_utc(lock["cutoff_utc"])
    summary = verify_custody_audit(
        bundle["receipts"], anchors, bdig, lock_dt, cutoff_dt,
        "PROSPECTIVE_PREDICTION_LOCK", cutoff_dt)
    ok("bundle_receipts_match_doc",
       [r["receipt_sha256"] for r in bundle["receipts"]] ==
       [r["receipt_sha256"] for r in receipts_doc["receipts"]])
    ok("bundle_custody_summary", bundle["custody"]["distinct_authorities"] == 2 and
       bundle["custody"]["distinct_operators"] == 2 and
       bundle["custody"]["receipt_count"] == 2 and
       bundle["custody"]["independent_timestamp_proof"] is True and
       bundle["custody"]["independent_human_evidence_review"] is False and
       bundle["custody"]["human_evidence_review_status"] == "NOT_PERFORMED" and
       bundle["custody"]["verified"] is True and bundle["custody"]["binding_sha256"] == bdig)
    ok("bundle_no_extra_ts", sorted(str(p.relative_to(REH / "archive"))
                                   for p in (REH / "archive").rglob("timestamps.json")) ==
       ["2026/week-16/timestamps.json"])
    return bundle, summary


# ---------------- independent grading ----------------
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


def independent_grade(lock, lock_sha, game_by_id, scores):
    g = load(REH / "archive/2026/week-16/grade.json")
    ok("grade_sha", sha(REH / "archive/2026/week-16/grade.json") == SYNTH_GRADE_SHA)
    ok("grade_self_sha", g["lock_sha256"] == lock_sha and
       g["version"] == "ats34-grade-1.0" and g["status"] == "NO BET")
    ok("grade_flags", g["season"] == 2026 and g["week"] == 16 and
       g["primary_validation_untouched"] is True and g["no_2027"] is True and
       g["executable_odds_verified"] is False and g["clv"] == "unavailable" and
       g["completion_buffer_minutes"] == 195)
    ok("grade_note", "NO BET" in g["note"] and "CLV is unavailable" in g["note"])
    scores_data = load(REH / "synthetic_scores_snapshot.json")
    ok("scores_warning", str(scores_data.get("warning", "")).startswith("SYNTHETIC REHEARSAL ONLY"))
    ok("scores_games", set(scores_data["scores"]) == set(game_by_id) and
       len(scores_data["scores"]) == 16)
    r = scores[0]
    meta = g["scores_meta"]
    chain_head = r["record_sha256"]
    ok("scores_meta_chain", meta["chain_head_sha256"] ==
       [json.loads(x) for x in (REH / "collector_store/captures.jsonl").read_text().splitlines()
        if x.strip()][-1]["record_sha256"] and
       meta["source_id"] == "synthetic_final_scores" and
       meta["record_sha256"] == r["record_sha256"] and meta["sha256"] == r["sha256"] and
       meta["bytes"] == r["bytes"] and meta["retrieved_at_utc"] == r["retrieved_at_utc"])
    snap = load(REH / "collector_store" / r["snapshot_path"])
    ok("scores_snapshot", snap["scores"] == scores_data["scores"])
    last_kick = max(parse_utc(x["kickoff_utc"]) for x in lock["games"])
    retrieved = parse_utc(meta["retrieved_at_utc"])
    graded = parse_utc(g["graded_at_utc"])
    ok("grade_timing", retrieved >= last_kick + timedelta(minutes=195) and graded >= retrieved)
    rows = []
    for pred in lock["predictions"]:
        gid = pred["game_id"]
        game = game_by_id[gid]
        hs = int(scores_data["scores"][gid]["home"])
        as_ = int(scores_data["scores"][gid]["away"])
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
    rows.sort(key=lambda x: (x["kick"], x["model"], x["mode"], x["game"]))
    ok("grade_results_exact", len(g["results"]) == 128 and g["results"] == rows)
    groups = defaultdict(list)
    for row in rows:
        groups[row["model"], row["mode"]].append(row)
    metrics = [dict(model=m, mode=md, status="NO BET", **stats_independent(groups[m, md]))
               for m in FIXED_MODELS for md in MODES]
    ok("grade_metrics_exact", g["metrics"] == metrics and len(metrics) == 8)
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
    ok("grade_comparative_exact", g["comparative"] == comparative and len(comparative) == 6)
    ok("grade_no_bet_all", all(m["status"] == "NO BET"
                              for m in g["metrics"] + g["results"] + g["comparative"]))
    ok("grade_no_path", all("path" not in m["model"]
                            for m in g["metrics"] + g["comparative"]))
    ok("grade_clv_na", all(m["clv"] == "NA" for m in g["metrics"]))
    return g, rows, metrics, comparative


# ---------------- logs / summaries / main ----------------
def audit_logs_summaries(live, ots, av, readiness):
    summary = load(REH / "rehearsal_summary.json")
    checks = summary["checks"]
    ok("rehearsal_pass", summary["status"] == "PASS" and len(checks) == 19 and
       all(checks.values()) and checks.get("custody_verified") is True and
       checks.get("archive_verified") is True and checks.get("two_authorities") is True and
       checks.get("two_operators") is True and checks.get("duplicate_lock_rejected") is True and
       checks.get("forged_receipt_rejected") is True and
       checks.get("duplicate_authority_rejected") is True and
       checks.get("replaced_receipt_rejected") is True and
       checks.get("missing_receipt_rejected") is True and
       checks.get("bad_manifest_rejected") is True and
       checks.get("pending_ots_not_completed") is True and
       checks.get("human_review_not_claimed") is True and
       checks.get("late_receipt_rejected") is True and
       checks.get("future_clock_rejected") is True and
       checks.get("post_cutoff_capture_rejected") is True and
       checks.get("duplicate_grade_rejected") is True and
       checks.get("grade_verified") is True and
       checks.get("evidence_manifest_verified") is True)
    dev_summary = load(ART / "rehearsal_synthetic.json")
    ok("dev_rehearsal_summary", dev_summary["status"] == "PASS" and
       dev_summary["checks"] == checks and
       dev_summary["lock"]["lock_sha256"] == SYNTH_LOCK_SHA and
       dev_summary["grade"]["grade_sha256"] == SYNTH_GRADE_SHA and
       "SYNTHETIC REHEARSAL ONLY" in dev_summary["warning"])
    ok("summary_custody_claims",
       summary["timestamp_custody"]["independent_timestamp_proof"] is True and
       summary["timestamp_custody"]["independent_human_evidence_review"] is False and
       summary["timestamp_custody"]["distinct_operators"] == 2 and
       summary["grade"]["executable_odds_verified"] is False and
       summary["grade"]["clv"] == "unavailable")
    log = (LOG / "ats35_unittest.log").read_text()
    ok("test_log_total_92", "Ran 92 tests" in log and "\nOK\n" in log and "FAILED" not in log)
    ok("test_log_ats35_eleven",
       sum(1 for line in log.splitlines() if "(ats35.test_ats35." in line and " ... ok" in line) == 11)
    ok("test_log_existing_81",
       sum(1 for line in log.splitlines()
           if " ... ok" in line and "test_ats35" not in line) == 81)
    ok("source_manifest_live_probe",
       load(ART / "source_manifest.json")["live_timestamp_probe"]["receipt_count"] == 4 and
       live["receipt_count"] == 4)
    ok("source_manifest_live_ots",
       load(ART / "source_manifest.json")["live_ots_probe"]["completed_independent_timestamp_count"] == 0 and
       ots["completed_independent_timestamp_count"] == 0)
    ok("source_manifest_readiness",
       load(ART / "source_manifest.json")["week16_readiness"]["status"] == "NOT_READY_PRE_WINDOW" and
       live["no_lock_created"] is True and readiness["ready_for_real_lock"] is False)
    ok("source_manifest_availability",
       load(ART / "source_manifest.json")["tsa_availability"]["pinned_authorities_verified"] == 4 and
       av["pinned_authorities_verified"] == 4)


def main():
    locked, source_manifest = audit_locked_dev_source_manifest()
    anchors, live, ots, av = audit_live_tsa_and_ots()
    readiness, refreshed = audit_week16()
    evidence, scores, chain_head = audit_rehearsal_collector()
    lock, lock_sha, manifest_sha, game_by_id = audit_rehearsal_evidence_and_lock(scores)
    bundle, custody_summary = audit_synthetic_custody(lock, lock_sha, manifest_sha)
    grade, rows, metrics, comparative = independent_grade(lock, lock_sha, game_by_id, scores)
    audit_logs_summaries(live, ots, av, readiness)
    result = dict(
        status="PASS",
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
            anchors_json_sha256=sha(ART / "anchors.json"),
            live_tsa_receipts_sha256=sha(ART / "live_tsa_receipts.json"),
            live_ots_proofs_sha256=sha(ART / "live_ots_proofs.json"),
            tsa_availability_sha256=sha(ART / "tsa_availability.json"),
            week16_readiness_sha256=sha(ART / "week16_readiness.json"),
            refreshed_inputs_sha256=sha(ART / "isolated_inputs/refreshed_inputs.json"),
            refreshed_csv_sha256=sha(ART / "isolated_inputs/inputs_refreshed.csv"),
            live_head_sha256=LIVE_HEAD,
            evidence_manifest_sha256=manifest_sha,
            lock_sha256=lock_sha,
            bundle_sha256=bundle["bundle_sha256"],
            grade_sha256=SYNTH_GRADE_SHA,
            rehearsal_summary_sha256=sha(REH / "rehearsal_summary.json"),
        ),
        findings=dict(
            synthetic_rehearsal_status="PASS",
            real_week16_status="NOT_READY_PRE_WINDOW",
            real_week16_window_state="NOT_OPEN",
            real_week16_lock_created=False,
            real_week16_grade_created=False,
            real_week15_or_earlier_lock_created=False,
            real_2027_accessed=False,
            live_verified_tsa_receipts=4,
            live_distinct_tsa_operators=4,
            independent_timestamp_proof_live=True,
            independent_human_evidence_review=False,
            pending_ots_completed_certification=0,
            executable_multi_book_odds_verified=False,
            true_clv_available=False,
            week16_game_ids_verified=16,
            week15_completed_games=3,
            tests_total=92,
            ats35_tests=11,
            existing_regression_tests=81,
            rows_graded=len(rows),
            metrics=len(metrics),
            comparative=len(comparative),
            remaining_schedule_missing_weeks=[17, 18],
        ),
    )
    (OUT / "independent_audit_results.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(dict(status=result["status"], check_count=len(CHECKS),
                          lock_sha256=lock_sha,
                          grade_sha256=SYNTH_GRADE_SHA,
                          live_receipts=live["receipt_count"],
                          live_operators=live["custody"]["distinct_operators"],
                          findings=result["findings"]),
                     indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
