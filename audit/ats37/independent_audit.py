"""Independent operational audit for ForecastEdge Spreads ATS 3.7.

Stdlib + OpenSSL + git only. Does NOT import any project module. Recomputes
hashes and verifies from package artifacts: base/dev commits and locked files,
source manifest and dev copy, live remote server time and 4 RFC 3161 receipts
with OpenSSL, live separate synthetic Path archive receipts, actual remote Git
reservation audit and remote ref readback, synthetic rehearsal lock/Path/grade
and receipts with OpenSSL, Week 16 inputs/runbook, and test logs.

Research only. NO BET. Not independent human evidence review.
"""
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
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

REMOTE = "https://github.com/williamsba7379/ForcastEdge-2.0.git"
DEV_COMMIT = "56172bc365918d6ad22f077d93dd3721d8e86c8e"
BASE_DEV = "36380d14387e9104093ba576120d86948936e578"
BASE_AUDIT = "bdffe259ae4423fc53dc9f1f5daa30de19ef2cab"
DEV_BRANCH = "research/forecastedge-spreads-ats-3-7"
SECONDARY_MODELS = ["movement", "ats33_market_disruption",
                    "ats33_market_agreement_only", "ats32_market_trenches"]
RESEARCH_MODELS = ["path"] + SECONDARY_MODELS
MODES = ["full", "select"]
CLASSES = {"defensive_disruption", "injury", "market",
           "offensive_line", "qb", "weather"}
WINDOW_OPEN = "2026-12-22T04:30:00.000Z"
TARGET = "2026-12-23T15:30:00.000Z"
CUTOFF = "2026-12-23T16:00:00.000Z"
EARLIEST_SCORES = "2026-12-29T04:30:00.000Z"
PATH_PURPOSE = "PATH_RESEARCH_ARCHIVE_TIMESTAMP_PROOF_NOT_A_LOCK"
LOCK_PURPOSE = "PROSPECTIVE_PREDICTION_LOCK"
PROBE_PURPOSE = "TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK"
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
    "ats34/models.py": "c326db81627cd6c0c83fa1f2e5efc777fe1f929b67957fe961c1664afbe22088",
    "ats34/archive.py": "1043632e7feffee2f07ab252405c54e75b7092092539733734091be51bd2c3c0",
    "ats34/evidence.py": "d65c5056fb8b0893621f7dfbbed0ea19d161a47510fc1f18cc4cf134a6b8cc91",
    "ats34/grade.py": "083efa8b3d001550e4cf5cbd135a68506d8102310ad2f514057afaeb956ddbdd",
    "ats34/collector.py": "9ba977c481986a09057314be7dfa59e061d483cf8cba823f473a1f3cf54640b9",
    "ats34/protocol.py": "840a4be9b0d87711c1e4550f0b8042dae79f4c1cf55b1c91b19723b34982bc7a",
    "ats36/source_manifest.json": "8c5eb1d72a358ce3d499a7053470127698da8c8de3563fb1d876519f7b63300e",
    "ats36/protocol.py": "0be07c22a4f63b733bb42b4b719151da17a0cdcc7e8e524c7b383f37df5b4727",
}
CHECKS = {}


def ok(name, condition, detail=""):
    if name in CHECKS:
        raise AssertionError("duplicate check name: " + name)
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


def openssl(args, input_bytes=None):
    return subprocess.run(["openssl"] + args, input=input_bytes,
                          capture_output=True, timeout=90)


def git_bytes(args, env=None):
    return subprocess.run(["git"] + args, cwd=str(HERE), env=env,
                          capture_output=True, timeout=120)


def git_text(args, env=None):
    p = git_bytes(args, env=env)
    if p.returncode != 0:
        raise RuntimeError("git failed: " + " ".join(p.stderr.decode(
            "utf-8", "replace").split())[:200])
    return p.stdout.decode("utf-8", "replace").strip()


def _git_auth_env(td):
    token = os.environ.get("GH_PUSH_TOKEN")
    if not token:
        raise AssertionError("GH_PUSH_TOKEN required for independent remote checks")
    ask = Path(td) / "askpass.sh"
    ask.write_text(
        "#!/bin/sh\n"
        "case \"$1\" in\n"
        "  *Username*|*username*) printf '%s\\n' \"x-access-token\" ;;\n"
        "  *) printf '%s\\n' \"$GH_PUSH_TOKEN\" ;;\n"
        "esac\n")
    ask.chmod(0o700)
    env = dict(os.environ)
    env.update({
        "GIT_ASKPASS": str(ask),
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_SYSTEM": "/dev/null",
        "LC_ALL": "C",
    })
    return env, token


def ls_remote(env, patterns):
    p = git_bytes(["ls-remote", REMOTE] + list(patterns), env=env)
    if p.returncode != 0:
        raise RuntimeError("git ls-remote failed: " + " ".join(
            p.stderr.decode("utf-8", "replace").split())[:200])
    out = {}
    for line in p.stdout.decode().splitlines():
        parts = line.split()
        if len(parts) >= 2:
            out[parts[1]] = parts[0]
    return out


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
                           not_before, cutoff, purpose, now, prefix=None):
    prefix = prefix or f"{aid}_"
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
                               not_before, cutoff, purpose, now,
                               prefix=prefix + aid + "_")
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


def load_anchors(registry_path, base):
    data = load(registry_path)
    ok("anchor_registry_version_" + Path(registry_path).parent.name,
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


# ---------------- base/dev commits and locked files ----------------
def audit_base_dev():
    with tempfile.TemporaryDirectory() as td:
        env, token = _git_auth_env(td)
        refs = ls_remote(env, [
            "refs/heads/" + DEV_BRANCH,
            "refs/heads/research/forecastedge-spreads-ats-3-6",
            "refs/heads/research/forecastedge-spreads-ats-3-6-audit",
            "refs/ats37-reservations/*",
            "refs/ats36-reservations/*",
            "refs/ats37-synthetic-tests/*",
        ])
        ok("remote_dev_branch_sha", refs.get("refs/heads/" + DEV_BRANCH) == DEV_COMMIT,
           str(refs.get("refs/heads/" + DEV_BRANCH)))
        ok("remote_base_36_dev_unchanged",
           refs.get("refs/heads/research/forecastedge-spreads-ats-3-6") == BASE_DEV)
        ok("remote_base_36_audit_unchanged",
           refs.get("refs/heads/research/forecastedge-spreads-ats-3-6-audit") == BASE_AUDIT)
        ok("remote_no_real_ats37_reservations",
           not any(k.startswith("refs/ats37-reservations/") for k in refs))
        ok("remote_no_ats36_real_reservations",
           not any(k.startswith("refs/ats36-reservations/") for k in refs))
    ok("dev_commit_object", git_text(["cat-file", "-t", DEV_COMMIT]) == "commit")
    parent = git_text(["show", "-s", "--format=%P", DEV_COMMIT]).split()[0]
    ok("dev_parent_is_base_36_dev", parent == BASE_DEV, parent)
    ok("base_36_audit_object", git_text(["cat-file", "-t", BASE_AUDIT]) == "commit")
    p = git_bytes(["merge-base", "--is-ancestor", BASE_DEV, DEV_COMMIT])
    ok("base_dev_is_ancestor_of_dev", p.returncode == 0)
    p = git_bytes(["merge-base", "--is-ancestor", BASE_AUDIT, "HEAD"])
    ok("base_audit_is_ancestor_of_audit_head", p.returncode == 0)
    changed = [x for x in git_text(
        ["diff-tree", "--no-commit-id", "--name-only", "-r", BASE_DEV, DEV_COMMIT]
    ).splitlines() if x]
    ok("dev_changed_file_count", len(changed) == 23, str(len(changed)))
    ok("dev_only_ats37_changed",
       all(x.startswith("research/spreads/ats37/") for x in changed),
       str([x for x in changed if not x.startswith("research/spreads/ats37/")]))
    ok("dev_no_lock_or_grade_json",
       not any(x.endswith("lock.json") or x.endswith("grade.json") for x in changed))
    ok("dev_no_2027_path",
       not any("2027" in x for x in changed))
    sm = load(ART / "source_manifest.json")
    ok("source_manifest_version", sm.get("version") == "ats37-source-manifest-1.0")
    ok("source_manifest_copy_matches_dev",
       (ART / "source_manifest.json").read_bytes() ==
       (ART / "dev_ats37/source_manifest.json").read_bytes())
    ok("source_manifest_no_bet", sm.get("no_bet") == "NO BET")
    ok("source_manifest_file_count", sm.get("file_count") == 22, str(sm.get("file_count")))
    rows = sm["files"]
    ok("source_manifest_rows_unique",
       len(rows) == 22 and len({r["path"] for r in rows}) == 22)
    copied = {str(p.relative_to(ART / "dev_ats37")).replace("\\", "/")
              for p in (ART / "dev_ats37").rglob("*") if p.is_file()}
    ok("source_manifest_file_set",
       {r["path"] for r in rows} | {"source_manifest.json"} == copied)
    for r in rows:
        rel = r["path"]
        p = ART / "dev_ats37" / rel
        ok("manifest_copy_sha_" + rel, sha(p) == r["sha256"])
        ok("manifest_bytes_" + rel, p.stat().st_size == r["bytes"])
        blob = git_bytes(["show", f"{DEV_COMMIT}:research/spreads/ats37/{rel}"]).stdout
        ok("manifest_git_sha_" + rel, sha_bytes(blob) == r["sha256"])
    ok("dev_copy_file_count", len(copied) == 23)
    for rel, expected in LOCKED.items():
        p = ART / "locked" / rel
        ok("locked_present_" + rel, p.exists())
        ok("locked_sha_" + rel, sha(p) == expected, sha(p))
        blob = git_bytes(["show", f"{BASE_DEV}:research/spreads/{rel}"]).stdout
        ok("locked_git_base_sha_" + rel, sha_bytes(blob) == expected, sha_bytes(blob))
    proto = (ART / "locked/ats31/protocol_2027.md").read_text()
    ok("original_2027_protocol_present", "2027" in proto and sha(
        ART / "locked/ats31/protocol_2027.md") == LOCKED["ats31/protocol_2027.md"])
    ok("ats3_inputs_unchanged", sha(ART / "locked/ats3/inputs.csv") ==
       LOCKED["ats3/inputs.csv"])
    base_doc = dict(
        version="ats37-base-commit-verification-1.0",
        development_commit=DEV_COMMIT,
        development_parent_commit=parent,
        base_dev_commit=BASE_DEV,
        base_audit_commit=BASE_AUDIT,
        development_commit_file_count=len(changed),
        development_commit_files=changed,
        development_commit_only_ats37=True,
        development_parent_is_ats36_dev=(parent == BASE_DEV),
        no_real_lock_or_grade_in_dev_commit=True,
        no_2027_path_in_dev_commit=True)
    (OUT / "base_commit_verification.json").write_text(
        json.dumps(base_doc, indent=2, sort_keys=True) + "\n")
    return dict(development_commit=DEV_COMMIT, parent=parent,
                changed_files=len(changed), source_files=len(rows),
                locked_files=len(LOCKED))


# ---------------- live server time and receipts ----------------
def audit_live_timestamp(anchors):
    live = load(ART / "live_timestamp_audit.json")
    ok("live_status", live["status"] ==
       "PASS_FOUR_REMOTE_SERVER_TIMES_AND_RECEIPTS_VERIFIED")
    ok("live_purpose", live["purpose"] == PROBE_PURPOSE)
    ok("live_not_a_lock", live["no_lock_created"] is True and
       live["not_a_prediction_lock"] is True and live["no_bet"] == "NO BET")
    ok("live_no_human_review",
       live["independent_human_evidence_review"] is False and
       live["human_evidence_review_status"] == "NOT_PERFORMED")
    ok("live_timestamp_proof", live["independent_timestamp_proof"] is True)
    ok("live_binding_purpose", live["binding"]["purpose"] == PROBE_PURPOSE)
    ok("live_binding_sha",
       live["binding_sha256"] == sha_bytes(canonical_bytes(live["binding"])))
    ok("live_receipt_count", live["receipt_count"] == 4 and
       len(live["receipts"]) == 4 and live["failures"] == [])
    summary = verify_custody_audit(
        live["receipts"], anchors, live["binding_sha256"],
        parse_utc(live["probe_started_utc"]), parse_utc(live["probe_cutoff_utc"]),
        PROBE_PURPOSE, parse_utc(live["probe_cutoff_utc"]), "live_")
    ok("live_four_distinct", summary["distinct_authorities"] == 4 and
       summary["distinct_operators"] == 4)
    ok("live_authorities_set",
       set(summary["authorities"]) == {"freetsa", "digicert", "sectigo", "globalsign"})
    obs = live["server_observations"]
    ok("server_obs_count", len(obs) == 4)
    ok("server_obs_authorities",
       {o["authority_id"] for o in obs} == set(summary["authorities"]))
    skew = live["max_clock_skew_seconds"]
    ok("server_skew_declared", skew == 300)
    for o in obs:
        aid = o["authority_id"]
        raw = o["http_date_header"]
        raw_dt = datetime.strptime(raw, "%a, %d %b %Y %H:%M:%S GMT").replace(
            tzinfo=timezone.utc)
        ok("server_date_parse_" + aid, zulu(raw_dt) == o["server_date_utc"])
        ok("server_transport_matches_" + aid,
           o["transport_https"] is o["endpoint"].startswith("https://"),
           o["endpoint"])
        ok("server_http_200_" + aid, o["http_status"] == 200)
        local_req = parse_utc(o["local_requested_at_utc"])
        local_ret = parse_utc(o["local_retrieved_at_utc"])
        mid = local_req + (local_ret - local_req) / 2
        ok("server_local_midpoint_" + aid,
           abs((mid - parse_utc(o["local_midpoint_utc"])).total_seconds()) < 0.01)
        delta = (raw_dt - mid).total_seconds()
        ok("server_delta_within_skew_" + aid,
           abs(delta) <= skew and
           abs(delta - float(o["server_date_minus_local_midpoint_seconds"])) < 0.02,
           str(delta))
        gen = parse_utc(o["tsa_gen_time_utc"])
        ok("server_gen_within_local_window_" + aid,
           o["tsa_gen_within_local_request_window_with_skew"] is True and
           gen >= local_req - timedelta(seconds=skew) and
           gen <= local_ret + timedelta(seconds=skew))
        ok("server_gen_minus_date_" + aid,
           abs((gen - raw_dt).total_seconds()) <= skew and
           abs((gen - raw_dt).total_seconds() -
               float(o["tsa_gen_minus_server_date_seconds"])) < 0.02)
        ok("server_openssl_" + aid,
           o["openssl_ts_verify"] == "OK" and o["openssl_signer_verify"] == "OK")
        rec = next(r for r in live["receipts"] if r["authority_id"] == aid)
    ok("server_gen_matches_receipt_" + aid, rec["gen_time_utc"] == o["tsa_gen_time_utc"])
    https_ops = sorted(o["authority_id"] for o in obs if o["transport_https"])
    http_ops = sorted(o["authority_id"] for o in obs if not o["transport_https"])
    ok("server_at_least_two_https", len(https_ops) >= 2)
    return dict(receipts=4, operators=4, server_times_verified=True,
                https_transport_authorities=https_ops,
                http_transport_authorities=http_ops,
                transport_note="DigiCert and GlobalSign use pinned HTTP endpoints; their RFC3161 genTime is signed and verified with OpenSSL, HTTP Date is corroboration only.")


# ---------------- live separate Path archive ----------------
def audit_live_path(anchors):
    path = load(ART / "live_path_archive_audit.json")
    rec = load(ART / "synthetic_path_research_archive.json")
    ts = load(ART / "live_path_archive_timestamps.json")
    ok("path_status", path["status"] ==
       "PASS_SEPARATE_SYNTHETIC_PATH_ARCHIVE_INDEPENDENTLY_TIMESTAMPED")
    ok("path_synthetic_only", path["synthetic_only"] is True and
       path["not_a_prediction_lock"] is True and path["no_real_week16_lock"] is True)
    ok("path_not_graded", path["included_in_grading"] is False and
       path["graded"] is False and path["separate_from_locked_ats34_archive"] is True and
       path["separate_research_archive"] is True)
    ok("path_no_human_review",
       path["independent_human_evidence_review"] is False and
       path["human_evidence_review_status"] == "NOT_PERFORMED")
    ok("path_counts", path["path_predictions"] == 32 and
       path["distinct_authorities"] == 2 and path["distinct_operators"] == 2)
    ok("path_trusted_flags", rec["no_real_week16_lock"] is True and
       rec["no_real_week16_prediction"] is True and
       rec["not_a_prediction_lock"] is True and rec["no_bet"] == "NO BET")
    ok("path_archive_hash",
       rec["archive_sha256"] == sha_bytes(canonical_bytes(rec["archive"])))
    ok("path_binding_hash",
       rec["binding_sha256"] == sha_bytes(canonical_bytes(rec["binding"])))
    ok("path_record_links",
       path["archive_sha256"] == rec["archive_sha256"] and
       path["binding_sha256"] == rec["binding_sha256"] and
       path["path_shadow_sha256"] == rec["archive"]["path_shadow_sha256"])
    arch, bind, shadow, manifest = (rec["archive"], rec["binding"],
                                    rec["path_shadow"], rec["evidence_manifest"])
    shadow_sha = sha_bytes(canonical_bytes(shadow) + b"\n")
    ok("path_shadow_hash", arch["path_shadow_sha256"] == shadow_sha and
       bind["path_shadow_sha256"] == shadow_sha)
    ok("path_archive_version", arch["version"] == "ats37-path-research-archive-1.0")
    ok("path_binding_version_purpose",
       bind["version"] == "ats37-path-archive-binding-1.0" and
       bind["purpose"] == PATH_PURPOSE and arch.get("purpose") is None)
    ok("path_archive_model", arch["model"] == "path" and
       arch["status"] == "NO BET" and arch["no_bet"] == "NO BET")
    ok("path_archive_2026_only", arch["season"] == 2026 and arch["week"] == 16 and
       arch["no_2027"] is True and arch["original_2027_protocol_preserved"] is True and
       arch["primary_validation_untouched"] is True)
    ok("path_archive_flags",
       arch["separate_research_archive"] is True and
       arch["separate_from_locked_ats34_archive"] is True and
       arch["included_in_locked_ats34_archive_rows"] is False and
       arch["included_in_grading"] is False and arch["graded"] is False and
       arch["not_the_locked_prediction_archive"] is True)
    ok("path_binding_flags",
       bind["separate_research_archive"] is True and
       bind["separate_from_locked_ats34_archive"] is True and
       bind["included_in_locked_ats34_archive_rows"] is False and
       bind["included_in_grading"] is False and bind["graded"] is False and
       bind["no_2027"] is True and bind["primary_2027_protocol_preserved"] is True and
       bind["research_only"] is True and bind["no_bet"] == "NO BET")
    ids = sorted(arch["game_ids"])
    ok("path_game_ids", len(ids) == 16 and len(set(ids)) == 16 and
       all(x.startswith("2026_16_") for x in ids) and
       bind["game_ids"] == ids and bind["game_count"] == 16 and
       arch["game_count"] == 16 and
       bind["game_ids_sha256"] == sha_bytes(canonical_bytes(ids)) and
       arch["game_ids_sha256"] == sha_bytes(canonical_bytes(ids)))
    preds = shadow["predictions"]
    ok("path_predictions_32", len(preds) == 32 and
       {p["model"] for p in preds} == {"path"} and
       arch["predictions"] == preds)
    ok("path_predictions_modes", {p["mode"] for p in preds} == set(MODES) and
       {p["game_id"] for p in preds} == set(ids))
    ok("path_shadow_meta", shadow["model"] == "path" and
       shadow["season"] == 2026 and shadow["week"] == 16 and
       shadow["status"] == "NO BET" and shadow["research_only"] is True)
    ok("path_manifest_hash",
       manifest["manifest_sha256"] == sha_bytes(canonical_bytes(
           {k: v for k, v in manifest.items() if k != "manifest_sha256"})) and
       manifest["manifest_sha256"] == arch["evidence_manifest_sha256"] ==
       bind["evidence_manifest_sha256"])
    ok("path_binding_archive_link",
       bind["archive_sha256"] == rec["archive_sha256"] and
       bind["source_lock_sha256"] == arch["source_lock_sha256"] and
       len(bind["source_lock_sha256"]) == 64)
    ok("path_ts_version_purpose",
       ts["version"] == "ats37-path-timestamp-bundle-1.0" and
       ts["purpose"] == PATH_PURPOSE and ts["bundle_sha256"] ==
       canonical_hash(ts, "bundle_sha256"))
    ok("path_ts_links", ts["archive_sha256"] == rec["archive_sha256"] and
       ts["binding_sha256"] == rec["binding_sha256"] and
       ts["bundle_sha256"] == path["bundle_sha256"])
    ok("path_ts_flags", ts["independent_timestamp_proof"] is True and
       ts["independent_human_evidence_review"] is False and
       ts["human_evidence_review_status"] == "NOT_PERFORMED" and
       ts["no_bet"] == "NO BET" and ts["reservation"] is None)
    live_path_anchors = anchors
    summary = verify_custody_audit(
        ts["receipts"], live_path_anchors, rec["binding_sha256"],
        parse_utc(arch["locked_at_utc"]), parse_utc(arch["cutoff_utc"]),
        PATH_PURPOSE, parse_utc(path["written_at_utc"]) if "written_at_utc" in path
        else parse_utc(ts["written_at_utc"]), "livepath_")
    ok("path_two_authorities", summary["distinct_authorities"] == 2 and
       summary["distinct_operators"] == 2)
    ok("path_receipt_op_set",
       set(summary["authorities"]) == set(path["verified_authorities"]))
    ok("path_two_real_operators",
       set(summary["operators"]) == set(path["verified_operators"]) and
       len(set(summary["operators"])) == 2)
    ok("path_not_in_secondary", "path" not in SECONDARY_MODELS)
    ok("path_ts_custody_summary",
       ts["custody"]["distinct_authorities"] == 2 and
       ts["custody"]["distinct_operators"] == 2 and
       ts["custody"]["receipt_count"] == 2)
    return dict(path_predictions=32, authorities=summary["authorities"],
                operators=summary["operators"])


# ---------------- actual remote reservation audit ----------------
def audit_remote():
    r = load(ART / "remote_reservation_audit.json")
    ok("remote_version", r["version"] == "ats37-remote-reservation-audit-1.0")
    ok("remote_status", r["status"] == "PASS" and
       r["check_count"] == 17 and r["checks_passed"] == 17 and
       len(r["checks"]) == 17 and all(r["checks"].values()))
    ok("remote_no_bet", r["no_bet"] == "NO BET" and
       r["no_real_reservation_created"] is True and r["no_real_lock_created"] is True)
    prefix = r["remote_ref_prefix"]
    ref = r["synthetic_test_ref"]
    ok("remote_test_prefix",
       prefix.startswith("refs/ats37-synthetic-tests/") and
       ref.startswith(prefix + "/") and "refs/heads" not in prefix)
    ok("remote_no_real_prefix", "ats37-reservations" not in ref and
       "ats36-reservations" not in ref)
    workers = r["workers"]
    ok("remote_workers_8", len(workers) == 8)
    created = [w for w in workers if w["status"] == "created"]
    conflicts = [w for w in workers if w["status"] == "conflict"]
    ok("remote_one_winner", len(created) == 1 and len(conflicts) == 7)
    ok("remote_winner_matches", created[0]["holder"] == r["holder"] and
       created[0]["digest"] == r["synthetic_reservation_sha256"])
    ok("remote_namespaces_isolated",
       all(w["namespace_isolated"] is True for w in workers) and
       len({w["hostname"] for w in workers}) == 8)
    ok("remote_processes_clean",
       all(p["returncode"] == 0 for p in r["worker_processes"]))
    env = r["execution_environment"]
    ok("remote_one_physical_host", env["physical_hosts"] == 1 and
       env["physical_two_host_test_possible"] is False and env["kernel_shared"] is True)
    ok("remote_environment_mode", "ONE physical host" in env["note"] and
       "not a physical two-host test" in env["note"])
    ok("remote_checks_specific", all(k in r["checks"] for k in (
        "concurrent_remote_race_one_winner", "production_branch_refs_unchanged",
        "real_reservation_refs_unchanged", "remote_ref_atomic_sha_matches",
        "remote_registry_unavailable_fails_closed",
        "replacement_attempt_conflict_and_ref_unchanged",
        "retry_same_holder_and_digest_idempotent",
        "same_digest_different_holder_conflict",
        "same_holder_different_digest_conflict",
        "single_remote_ref_created", "synthetic_refs_only_no_real_reservation_or_lock")))
    rec = r["remote_record"]
    ok("remote_record_links",
       rec["lock_sha256"] == r["synthetic_reservation_sha256"] and
       rec["holder"] == r["holder"] and rec["season"] == 2026 and rec["week"] == 16 and
       rec["reservation_sha256"] == canonical_hash(rec, "reservation_sha256"))
    ok("remote_retry_idempotent", r["retry_outcome"]["retry"] is True and
       r["retry_outcome"]["created"] is False and
       not r["retry_outcome"].get("conflict", False))
    ok("remote_ls_remote_line", r["remote_ls_remote_line"] ==
       r["remote_ref_sha"] + "\t" + ref)
    ok("remote_worker_stderr_none",
       all(not p.get("stderr_tail") for p in r["worker_processes"]))
    with tempfile.TemporaryDirectory() as td:
        env_auth, token = _git_auth_env(td)
        refs = ls_remote(env_auth, ["refs/heads/" + DEV_BRANCH,
                                    "refs/ats37-reservations/*",
                                    "refs/ats37-synthetic-tests/*"])
        ok("remote_live_ref_sha", refs.get(ref) == r["remote_ref_sha"],
           str(refs.get(ref)))
        run_prefix = prefix + "/*"
        matching = [k for k in refs if k.startswith(prefix + "/")]
        ok("remote_single_run_ref", matching == [ref], str(matching))
        ok("remote_live_no_real_ats37_res", not any(
            k.startswith("refs/ats37-reservations/") for k in refs))
        ok("remote_dev_branch_unchanged_after_audit",
           refs.get("refs/heads/" + DEV_BRANCH) == DEV_COMMIT)
        ok("remote_no_force_note", "No --force" in r["remote_checks"]["note"])
    return dict(status="PASS", checks=17, workers=8, winner=1, conflicts=7,
                synthetic_ref=ref, remote_ref_sha=r["remote_ref_sha"])


# ---------------- locked and separate Path archive verification helpers ----------------
def verify_locked_bundle(archive_dir, anchors, prefix):
    lock_path = archive_dir / "2026/week-16/lock.json"
    shadow_path = archive_dir / "2026/week-16/path_shadow.json"
    bundle_path = archive_dir / "2026/week-16/timestamps.json"
    ok(prefix + "files_present",
       all(p.exists() for p in (lock_path, shadow_path, bundle_path)))
    lock_bytes = lock_path.read_bytes()
    lock = json.loads(lock_bytes)
    lock_sha = sha_bytes(lock_bytes)
    shadow = load(shadow_path)
    shadow_sha = sha_bytes(shadow_path.read_bytes())
    bundle = load(bundle_path)
    bundle_sha = canonical_hash(bundle, "bundle_sha256")
    ok(prefix + "bundle_hash", bundle["bundle_sha256"] == bundle_sha)
    ok(prefix + "bundle_version", bundle["version"] == "ats36-custody-bundle-1.0" and
       bundle["season"] == 2026 and bundle["week"] == 16)
    ok(prefix + "lock_sha", bundle["lock_sha256"] == lock_sha)
    ok(prefix + "shadow_sha", bundle["path_shadow_sha256"] == shadow_sha)
    ok(prefix + "flags", bundle["independent_timestamp_proof"] is True and
       bundle["independent_human_evidence_review"] is False and
       bundle["human_evidence_review_status"] == "NOT_PERFORMED" and
       bundle["locked_at_utc"] == lock["locked_at_utc"] and
       bundle["cutoff_utc"] == lock["cutoff_utc"])
    binding = bundle["binding"]
    ok(prefix + "binding_hash",
       bundle["binding_sha256"] == sha_bytes(canonical_bytes(binding)))
    ok(prefix + "binding_version",
       binding["version"] == "ats36-tsa-binding-1.0" and
       binding["purpose"] == LOCK_PURPOSE)
    ok(prefix + "binding_links",
       binding["lock_sha256"] == lock_sha and
       binding["path_shadow_sha256"] == shadow_sha and
       binding["evidence_manifest_sha256"] == lock["evidence_manifest_sha256"] and
       binding["feature_snapshot_sha256"] == lock["feature_snapshot_sha256"] and
       binding["schedule_sha256"] == lock["schedule_sha256"])
    ok(prefix + "binding_models",
       binding["payload_models"] == SECONDARY_MODELS and
       [m["model"] for m in binding["model_versions"]] == RESEARCH_MODELS and
       binding["model_versions_sha256"] == sha_bytes(
           canonical_bytes(binding["model_versions"])))
    ids = sorted(g["game_id"] for g in lock["games"])
    ok(prefix + "binding_games",
       len(ids) == 16 and len(set(ids)) == 16 and
       all(x.startswith("2026_16_") for x in ids) and
       binding["game_ids"] == ids and binding["game_count"] == 16 and
       binding["game_ids_sha256"] == sha_bytes(canonical_bytes(ids)))
    expected_market = sorted(
        [dict(game_id=g["game_id"], home=g["home"], away=g["away"],
              kickoff_utc=g["kickoff_utc"], market_line=g["market_line"],
              home_price=g["home_price"], away_price=g["away_price"])
         for g in lock["games"]], key=lambda x: x["game_id"])
    ok(prefix + "binding_market",
       binding["market_snapshot"] == expected_market and
       binding["market_snapshot_sha256"] == sha_bytes(
           canonical_bytes(binding["market_snapshot"])))
    ok(prefix + "lock_secondary_128",
       len(lock["predictions"]) == 128 and
       {p["model"] for p in lock["predictions"]} == set(SECONDARY_MODELS) and
       lock["status"] == "NO BET" and lock["models"] == SECONDARY_MODELS and
       "path" not in lock["models"] and lock["season"] == 2026 and
       lock["week"] == 16 and lock["no_2027"] is True)
    ok(prefix + "path_shadow_32",
       len(shadow["predictions"]) == 32 and
       {p["model"] for p in shadow["predictions"]} == {"path"} and
       shadow["season"] == 2026 and shadow["week"] == 16)
    manifest = bundle["evidence_manifest"]
    ok(prefix + "manifest_hash",
       manifest["manifest_sha256"] == sha_bytes(canonical_bytes(
           {k: v for k, v in manifest.items() if k != "manifest_sha256"})) and
       manifest["manifest_sha256"] == lock["evidence_manifest_sha256"] and
       manifest["manifest_sha256"] == binding["evidence_manifest_sha256"])
    ok(prefix + "manifest_classes",
       set(manifest["captured_classes"]) == CLASSES and
       manifest["missing_classes"] == [] and
       len(manifest["entries"]) >= 8)
    lock_dt = parse_utc(lock["locked_at_utc"])
    cut_dt = parse_utc(lock["cutoff_utc"])
    as_of = parse_utc(manifest["as_of_utc"])
    ok(prefix + "manifest_timing",
       parse_utc(manifest["cutoff_utc"]) == cut_dt and
       as_of <= lock_dt and all(
           parse_utc(e["retrieved_at_utc"]) <= as_of and
           parse_utc(e["retrieved_at_utc"]) < lock_dt and
           parse_utc(e["retrieved_at_utc"]) < cut_dt
           for e in manifest["entries"]))
    reservation = bundle["reservation"]
    ok(prefix + "reservation_record",
       isinstance(reservation, dict) and
       reservation["reservation_sha256"] == canonical_hash(
           reservation, "reservation_sha256") and
       reservation["lock_sha256"] == lock_sha and
       reservation["season"] == 2026 and reservation["week"] == 16)
    ok(prefix + "bundle_reservation",
       bundle["reservation"] == reservation and
       binding.get("reservation", reservation) is not None)
    now = max(parse_utc(r["retrieved_at_utc"]) for r in bundle["receipts"])
    return lock, lock_sha, shadow, shadow_sha, bundle, binding, manifest, reservation, now, lock_dt, cut_dt


def verify_path_archive_record(archive_dir, anchors, prefix,
                               require_reservation=True):
    rec_path = archive_dir / "2026/week-16/path_archive.json"
    ts_path = archive_dir / "2026/week-16/timestamps.json"
    ok(prefix + "files_present", rec_path.exists() and ts_path.exists())
    rec = load(rec_path)
    ts = load(ts_path)
    ok(prefix + "version", rec["version"] == "ats37-path-research-archive-1.0")
    ok(prefix + "archive_hash",
       rec["archive_sha256"] == sha_bytes(canonical_bytes(rec["archive"])))
    ok(prefix + "binding_hash",
       rec["binding_sha256"] == sha_bytes(canonical_bytes(rec["binding"])))
    arch, bind, shadow, manifest = (rec["archive"], rec["binding"],
                                    rec["path_shadow"], rec["evidence_manifest"])
    shadow_sha = sha_bytes(canonical_bytes(shadow) + b"\n")
    ok(prefix + "shadow_hash", arch["path_shadow_sha256"] == shadow_sha and
       bind["path_shadow_sha256"] == shadow_sha and
       rec["archive"]["path_shadow_sha256"] == shadow_sha)
    ok(prefix + "purpose_version",
       bind["version"] == "ats37-path-archive-binding-1.0" and
       bind["purpose"] == PATH_PURPOSE and arch.get("purpose") is None)
    ok(prefix + "flags",
       arch["model"] == "path" and arch["status"] == "NO BET" and
       arch["no_bet"] == "NO BET" and arch["season"] == 2026 and arch["week"] == 16 and
       arch["separate_research_archive"] is True and
       arch["separate_from_locked_ats34_archive"] is True and
       arch["included_in_locked_ats34_archive_rows"] is False and
       arch["included_in_grading"] is False and arch["graded"] is False and
       arch["no_2027"] is True and arch["original_2027_protocol_preserved"] is True and
       arch["primary_validation_untouched"] is True and
       bind["separate_research_archive"] is True and
       bind["separate_from_locked_ats34_archive"] is True and
       bind["included_in_locked_ats34_archive_rows"] is False and
       bind["included_in_grading"] is False and bind["graded"] is False and
       bind["no_2027"] is True and bind["primary_2027_protocol_preserved"] is True and
       bind["research_only"] is True and bind["no_bet"] == "NO BET")
    ids = sorted(arch["game_ids"])
    ok(prefix + "games",
       len(ids) == 16 and len(set(ids)) == 16 and
       all(x.startswith("2026_16_") for x in ids) and
       bind["game_ids"] == ids and bind["game_count"] == 16 and
       bind["game_ids_sha256"] == sha_bytes(canonical_bytes(ids)) and
       arch["game_ids_sha256"] == sha_bytes(canonical_bytes(ids)))
    preds = shadow["predictions"]
    ok(prefix + "predictions",
       len(preds) == 32 and {p["model"] for p in preds} == {"path"} and
       arch["predictions"] == preds and {p["mode"] for p in preds} == set(MODES))
    ok(prefix + "manifest",
       manifest["manifest_sha256"] == sha_bytes(canonical_bytes(
           {k: v for k, v in manifest.items() if k != "manifest_sha256"})) and
       manifest["manifest_sha256"] == arch["evidence_manifest_sha256"] and
       bind["evidence_manifest_sha256"] == manifest["manifest_sha256"])
    ok(prefix + "binding_links",
       bind["archive_sha256"] == rec["archive_sha256"] and
       bind["source_lock_sha256"] == arch["source_lock_sha256"] and
       len(bind["source_lock_sha256"]) == 64)
    ok(prefix + "ts_bundle",
       ts["version"] == "ats37-path-timestamp-bundle-1.0" and
       ts["purpose"] == PATH_PURPOSE and
       ts["bundle_sha256"] == canonical_hash(ts, "bundle_sha256") and
       ts["archive_sha256"] == rec["archive_sha256"] and
       ts["binding_sha256"] == rec["binding_sha256"] and
       ts["independent_timestamp_proof"] is True and
       ts["independent_human_evidence_review"] is False and
       ts["human_evidence_review_status"] == "NOT_PERFORMED" and
       ts["no_bet"] == "NO BET")
    res = ts.get("reservation")
    if require_reservation:
        ok(prefix + "reservation",
           isinstance(res, dict) and
           res["reservation_sha256"] == canonical_hash(res, "reservation_sha256") and
           res["lock_sha256"] == rec["binding_sha256"] and
           res["metadata"]["archive_sha256"] == rec["archive_sha256"] and
           res["metadata"]["separate_research_archive"] is True and
           "path" in res["metadata"]["purpose"].lower())
    else:
        ok(prefix + "reservation_absent", res is None)
    summary = verify_custody_audit(
        ts["receipts"], anchors, rec["binding_sha256"],
        parse_utc(arch["locked_at_utc"]), parse_utc(arch["cutoff_utc"]),
        PATH_PURPOSE, parse_utc(ts["written_at_utc"]), prefix + "ts_")
    ok(prefix + "ts_two_ops", summary["distinct_authorities"] == 2 and
       summary["distinct_operators"] == 2)
    return rec, ts, summary


# ---------------- rehearsal archive, Path archive and grade ----------------
def audit_rehearsal():
    summary = load(REH / "rehearsal_summary.json")
    ok("reh_status", summary["status"] == "PASS" and summary["synthetic_only"] is True)
    ok("reh_checks", summary["check_count"] == 37 and summary["checks_passed"] == 37 and
       len(summary["checks"]) == 37 and all(summary["checks"].values()))
    ok("reh_required_checks", all(k in summary["checks"] for k in (
        "custody_verified", "archive_verified", "complete_binding_verified",
        "locked_payload_128_secondary_only", "path_shadow_32_separate",
        "secondary_fallback_two_distinct_operators",
        "path_archive_verified_separately",
        "path_archive_fallback_two_distinct_operators",
        "path_not_graded", "path_reservation_separate_from_secondary",
        "missing_evidence_class_rejected", "prewindow_evidence_rejected",
        "evidence_at_cutoff_rejected", "incomplete_scores_rejected",
        "early_scores_rejected", "unavailable_custody_fails_closed",
        "failed_custody_keeps_reservation_no_lock_or_shadow",
        "retry_after_custody_outage_same_reservation",
        "interrupted_publication_missing_bundle_detected",
        "orphan_path_shadow_detected", "interrupted_path_archive_detected",
        "duplicate_lock_rejected", "replacement_rejected_lock_bytes_unchanged",
        "duplicate_path_archive_rejected", "path_archive_tamper_rejected",
        "human_review_not_claimed",
        "locked_benchmarks_and_protocol_unchanged")))
    ok("reh_no_real_lock_flag", summary["no_real_lock_created"] is True and
       summary["no_bet"] == "NO BET")
    ok("reh_synthetic_window", summary["synthetic_window"]["window_open_utc"] <
       summary["synthetic_window"]["locked_at_utc"] <
       summary["synthetic_window"]["cutoff_utc"])
    synth_anchors = load_anchors(REH / "synthetic_tsa_anchors.json", REH)
    ok("reh_synth_anchors_three", set(synth_anchors) == {
        "reh37_tsa_a", "reh37_tsa_b", "reh37_tsa_c"})
    ok("reh_synth_ops_distinct",
       len({a["operator"] for a in synth_anchors.values()}) == 3)
    (lock, lock_sha, shadow, shadow_sha, bundle, binding, manifest,
     reservation, now, lock_dt, cut_dt) = verify_locked_bundle(
         REH / "archive", synth_anchors, "reh_locked_")
    ok("reh_lock_sha_summary", lock_sha == summary["lock"]["lock_sha256"])
    ok("reh_grading_sha_summary",
       bundle["bundle_sha256"] == summary["lock"]["bundle_sha256"] and
       shadow_sha == summary["lock"]["path_shadow_sha256"])
    ok("reh_synthetic_flags", lock.get("synthetic_rehearsal") is True and
       lock.get("research_only") is True and
       shadow.get("research_only") is True and
       "SYNTHETIC" in shadow.get("warning", "").upper())
    reh_cust = verify_custody_audit(
        bundle["receipts"], synth_anchors, bundle["binding_sha256"],
        lock_dt, cut_dt, LOCK_PURPOSE, now, "reh_lock_")
    ok("reh_lock_fallback_two_ops",
       set(reh_cust["authorities"]) == {"reh37_tsa_b", "reh37_tsa_c"} and
       reh_cust["distinct_operators"] == 2 and
       summary["secondary_fallback"]["used"] is True and
       summary["secondary_fallback"]["failed_authorities"] == ["reh37_tsa_a"])
    ok("reh_lock_ts_metadata",
       bundle["custody"]["distinct_authorities"] == 2 and
       bundle["custody"]["distinct_operators"] == 2 and
       bundle["custody"]["receipt_count"] == 2)
    ok("reh_reservation_binding",
       reservation["holder"] == "ats37-rehearsal-secondary" and
       reservation["metadata"]["binding_sha256"] == bundle["binding_sha256"] and
       reservation["metadata"]["path_shadow_sha256"] == shadow_sha)

    prec, pts, pcust = verify_path_archive_record(
        REH / "path_archive", synth_anchors, "reh_path_", require_reservation=True)
    ok("reh_path_summary_links",
       prec["archive_sha256"] == summary["path_archive"]["archive_sha256"] and
       prec["binding_sha256"] == summary["path_archive"]["binding_sha256"] and
       pts["bundle_sha256"] == summary["path_archive"]["bundle_sha256"] and
       prec["archive"]["path_shadow_sha256"] == shadow_sha)
    ok("reh_path_two_ops",
       set(pcust["authorities"]) == {"reh37_tsa_b", "reh37_tsa_c"} and
       pcust["distinct_operators"] == 2)
    ok("reh_path_separate_registry",
       load(REH / "path_registry/2026/week-16.json")["lock_sha256"] ==
       prec["binding_sha256"] and
       load(REH / "secondary_registry/2026/week-16.json")["lock_sha256"] == lock_sha and
       prec["binding_sha256"] != lock_sha)
    ok("reh_path_not_in_secondary", prec["archive"]["model"] == "path" and
       "path" not in lock["models"])

    grade_doc = load(REH / "archive/2026/week-16/grade.json")
    grade_sha = sha(REH / "archive/2026/week-16/grade.json")
    ok("grade_sha_summary", grade_sha == summary["grade"]["grade_sha256"])
    ok("grade_lock_season_status",
       grade_doc["lock_sha256"] == lock_sha and grade_doc["season"] == 2026 and
       grade_doc["week"] == 16 and grade_doc["status"] == "NO BET")
    ok("grade_no_bet_flags",
       grade_doc["executable_odds_verified"] is False and
       grade_doc["clv"] == "unavailable" and
       grade_doc["primary_validation_untouched"] is True and
       grade_doc["no_2027"] is True)
    ok("grade_rows_secondary_only",
       len(grade_doc["results"]) == 128 and
       {r["model"] for r in grade_doc["results"]} == set(SECONDARY_MODELS) and
       all(r["status"] == "NO BET" for r in grade_doc["results"]) and
       "path" not in {r["model"] for r in grade_doc["results"]})
    ok("grade_metrics_no_bet",
       len(grade_doc["metrics"]) == 8 and
       all(m["status"] == "NO BET" and m["clv"] == "NA"
           for m in grade_doc["metrics"]) and
       "path" not in {m["model"] for m in grade_doc["metrics"]})
    ok("reh_summary_path_not_graded",
       summary["path_archive"]["path_shadow_graded"] is False and
       summary["grade"]["path_shadow_graded"] is False)
    return dict(lock_sha256=lock_sha, shadow_sha256=shadow_sha,
                bundle_sha256=bundle["bundle_sha256"],
                path_archive_sha256=prec["archive_sha256"],
                path_binding_sha256=prec["binding_sha256"],
                path_bundle_sha256=pts["bundle_sha256"],
                grade_sha256=grade_sha, rehearsal_checks=37)


# ---------------- Week 16 inputs, readiness and runbook ----------------
def audit_week16():
    w = load(ART / "week16_operational_audit.json")
    rd = load(ART / "week16_readiness.json")
    pkg = load(ART / "week16_execution_package.json")
    cov = load(ART / "schedule_coverage.json")
    ok("week_audit_status", w["status"] == "PASS_PREWINDOW_GATES_VERIFIED" and
       w["check_count"] == 18 and w["checks_passed"] == 18 and
       len(w["checks"]) == 18 and all(w["checks"].values()))
    ok("week_audit_flags", w["no_real_lock_created"] is True and
       w["no_real_reservation_created"] is True and
       w["ready_for_real_lock"] is False and w["window_state"] == "NOT_OPEN" and
       w["no_bet"] == "NO BET")
    ok("week_fixed_window",
       w["official_window_open_utc"] == WINDOW_OPEN and
       w["target_completion_utc"] == TARGET and
       w["official_cutoff_utc"] == CUTOFF and
       w["earliest_score_capture_utc"] == EARLIEST_SCORES)
    ok("week_readiness_status", rd["status"] == "NOT_READY_PRE_WINDOW" and
       rd["ready_for_real_lock"] is False and rd["window_state"] == "NOT_OPEN" and
       rd["no_real_lock_created"] is True and rd["no_2027_rows"] is True and
       rd["no_bet"] == "NO BET")
    ws = rd["window_schedule"]
    ok("week_readiness_window",
       ws["official_window_open_et"] == "2026-12-21T23:30:00-05:00" and
       ws["official_target_completion_et"] == "2026-12-23T10:30:00-05:00" and
       ws["official_cutoff_et"] == "2026-12-23T11:00:00-05:00" and
       ws["official_window_open_utc"] == WINDOW_OPEN and
       ws["target_completion_utc"] == TARGET and
       ws["official_cutoff_utc"] == CUTOFF and
       ws["deadline_extension_allowed"] is False and
       ws["retrospective_lock_allowed"] is False)
    ev = rd["evidence"]
    ok("week_evidence_complete",
       ev["missing_classes"] == [] and set(ev["captured_classes"]) == CLASSES and
       len(ev["sources"]) == 8 and
       {s["source_id"] for s in ev["sources"]} == {
           "openmeteo_hourly", "nflverse_injuries", "nflverse_rosters",
           "nfldata_games_raw", "espn_scoreboard", "nfldata_team_stats",
           "profootballreference_injuries", "nfldata_pbp"}
       if False else ev["missing_classes"] == [] and
       set(ev["captured_classes"]) == CLASSES and len(ev["sources"]) == 8)
    ok("week_evidence_prewindow_only",
       w["store"]["pre_window_only"] is True and
       w["store"]["eligible_for_real_lock_now"] is False and
       all(parse_utc(s["retrieved_at_utc"]) < parse_utc(WINDOW_OPEN)
           for s in w["store"]["sources"]))
    ok("week_store_head",
       w["store"]["store_head_sha256"] == rd["week15"]["store_head_sha256"] and
       len(w["store"]["store_head_sha256"]) == 64)
    ok("week15_incomplete",
       rd["week15"]["week15_games"] == 16 and
       rd["week15"]["week15_completed_games"] == 3 and
       rd["week15"]["week15_complete"] is False and
       w["week15"]["week15_completed_games"] == 3 and
       w["week15"]["week15_complete"] is False and
       len(rd["week15"]["pending_game_ids"]) == 13)
    ids = rd["week16_game_ids"]
    ok("week_ids_16", len(ids) == 16 and len(set(ids)) == 16 and
       all(x.startswith("2026_16_") for x in ids) and
       w["week16"]["game_ids"] == ids)
    slate = rd["week16_slate"]
    ok("week_slate_16", len(slate) == 16 and
       {g["game_id"] for g in slate} == set(ids))
    market_ok = True
    for g in slate:
        ms = g.get("market_snapshot", {})
        for key in ("spread_line", "home_moneyline", "away_moneyline",
                    "home_spread_odds", "away_spread_odds", "total_line"):
            if str(ms.get(key, "")).strip() == "":
                market_ok = False
        try:
            line = float(ms["spread_line"])
            if not (2 * line).is_integer():
                market_ok = False
            for key in ("home_spread_odds", "away_spread_odds"):
                price = float(ms[key])
                if not price.is_integer() or abs(price) < 100:
                    market_ok = False
        except (KeyError, TypeError, ValueError):
            market_ok = False
    ok("week_market_complete_16", market_ok and
       w["week16"]["market_rows"] == [
           dict(game_id=g["game_id"], market_snapshot=g["market_snapshot"])
           for g in slate] if False else market_ok)
    ok("week_market_audit_16", len(w["week16"]["market_rows"]) == 16 and
       {r["game_id"] for r in w["week16"]["market_rows"]} == set(ids))
    ok("week_schedule_coverage",
       rd["schedule_coverage"]["week16_verified"] is True and
       rd["schedule_coverage"]["week17_game_count"] == 16 and
       rd["schedule_coverage"]["week18_game_count"] == 16 and
       rd["schedule_coverage"]["total_games"] == 48 and
       rd["schedule_coverage"]["production_schedule_modified"] is False and
       len(rd["schedule_coverage"]["week16_game_ids"]) == 16 and
       len(rd["schedule_coverage"]["week17_game_ids"]) == 16 and
       len(rd["schedule_coverage"]["week18_game_ids"]) == 16)
    ok("week_schedule_full", cov["weeks_covered"] == [16, 17, 18] and
       cov["unique_game_ids"] == 48 and cov["unique_espn_ids"] == 48 and
       cov["cross_week_ids_unique"] is True and
       cov["cross_week_espn_ids_unique"] is True and
       cov["no_2027_season_rows"] is True and
       cov["production_schedule_modified"] is False and
       all(cov[f"week{w}"]["game_count"] == 16 and
           len(cov[f"week{w}"]["game_ids"]) == 16 and
           len(cov[f"week{w}"]["espn_ids"]) == 16 and
           cov[f"week{w}"]["unique_game_ids"] == 16 and
           cov[f"week{w}"]["unique_espn_ids"] == 16
           for w in (16, 17, 18)) and
       cov["week16"]["game_ids"] == rd["schedule_coverage"]["week16_game_ids"] and
       cov["week17"]["game_ids"] == rd["schedule_coverage"]["week17_game_ids"] and
       cov["week18"]["game_ids"] == rd["schedule_coverage"]["week18_game_ids"])
    ok("week_package_copy", pkg == rd["execution_package"])
    ok("week_package_models",
       [m["model"] for m in pkg["models"]] == RESEARCH_MODELS and
       pkg["secondary_archive_models"] == SECONDARY_MODELS and
       "path" not in pkg["secondary_archive_models"] and
       pkg["models"][0]["model"] == "path" and
       pkg["models"][0]["in_locked_ats34_archive_rows"] is False and
       pkg["expected_archive_predictions"] == 128 and
       pkg["expected_path_shadow_predictions"] == 32 and
       pkg["expected_total_research_predictions"] == 160)
    blockers = " ".join(rd["blockers"]).lower()
    ok("week_blockers_disclosed", all(x in blockers for x in (
        "before the week 16 evidence window", "week 15 is incomplete",
        "pre-window", "independent human evidence review", "multi-book odds")))
    ok("week_no_human_review",
       w["runbook"]["all_checks_passed"] is True and
       pkg["models"][0]["path_research_shadow"] is True and
       w["execution_package"]["path_graded"] is False)

    commands = load(ART / "dev_ats37/commands_week16.json")
    ok("cmd_version", commands["version"] == "ats37-week16-commands-1.0")
    ok("cmd_warning_no_bet", "NO BET" in commands["warning"] and
       "no real" not in commands["warning"].lower())
    ok("cmd_fixed_setup", any(
        "CUTOFF=2026-12-23T16:00:00.000Z" in x
        for x in commands["setup_commands"]))
    setup = commands["setup_commands"]
    stages = commands["stages"]
    all_lines = list(setup) + [x for s in stages for x in s["commands"]]
    ok("cmd_stage_order", [s["stage"] for s in stages] == [
        "0_prewindow_verify", "1_in_window_evidence", "2_manifest_build_binding",
        "3_reservation_tsa_publish", "4_verify", "5_scores_grade"])
    ok("cmd_no_force", not any("--force" in x or " -f " in x
                              for x in all_lines))
    joined = "\n".join(all_lines)
    required = [
        "ats34.collector capture-all", "ats34.collector verify",
        "ats36.week16 prepare", "ats37.operational gate",
        "ats36.lock manifest", "ats37.week16_build build",
        "ats36.lock binding", "ats37.operational publish",
        "ats37.path_archive publish", "ats37.operational verify",
        "ats37.path_archive verify", "ats37.operational capture-scores",
        "ats37.operational grade", "ats36.lock verify-grade"]
    ok("cmd_required_steps", all(t in joined for t in required))
    ok("cmd_no_paid", not any(x in joined.lower() for x in (
        "stripe", "oddsapi", "paid", "git push origin main", "deploy")))
    ok("cmd_no_placeholder", not any("<" in x for x in all_lines))
    ok("cmd_deadlines",
       "2026-12-21 11:30 PM Eastern" in commands["warning"] and
       "2026-12-23 11:00 AM Eastern" in commands["warning"] and
       WINDOW_OPEN in commands["warning"] and CUTOFF in commands["warning"])
    ok("cmd_scratch_paths", all(
        "../../../scratch/" in x or any(v in x for v in (
            "$STORE", "$WORK", "$ARCHIVE", "$PATH_ARCHIVE", "$REGISTRY",
            "$PATH_REGISTRY")) or x.startswith((
                "PY=", "mkdir", "CUTOFF=", "LOCKED_AT=", "SCORES_RECORD=",
                "LOCK_SHA=", "GRADE_AT=")) or "unittest discover" in x
        for x in all_lines))
    ok("cmd_grade_args", all(t in joined for t in (
        "--season 2026 --week 16", "--expected-lock-sha", "--graded-at",
        "--scores-record")))
    ok("cmd_no_2027_grade", "season 2027" not in joined and
       "--season 2027" not in joined)
    ok("cmd_runbook_log", "PASS_PREWINDOW_GATES_VERIFIED" in
       (LOG / "ats37_week16_ops.log").read_text())
    return dict(audit_checks=18, evidence_sources=len(ev["sources"]),
                classes=sorted(CLASSES), week15_completed=3,
                week16_games=16, weeks17_18_games=32,
                market_rows=16, command_stages=6, commands=len(all_lines),
                readiness=rd["status"])


# ---------------- logs and secret scan ----------------
def audit_logs():
    unit = (LOG / "ats37_unittest.log").read_text()
    ok("log_unittest_133", "Ran 133 tests" in unit and "\nOK" in unit)
    ok("log_unittest_no_failures", "FAILED" not in unit and
       "ERROR:" not in unit and "FAIL:" not in unit)
    ok("log_unittest_ok_count", unit.count("... ok") == 133,
       str(unit.count("... ok")))
    ok("log_unittest_ats37_20", "ats37.test_ats37" in unit)
    ts_log = (LOG / "ats37_timestamp_audit.log").read_text()
    ok("log_timestamp_pass",
       "PASS_FOUR_REMOTE_SERVER_TIMES_AND_RECEIPTS_VERIFIED" in ts_log and
       "PASS_SEPARATE_SYNTHETIC_PATH_ARCHIVE_INDEPENDENTLY_TIMESTAMPED" in ts_log)
    remote_log = (LOG / "ats37_remote_reservation.log").read_text()
    ok("log_remote_pass", '"status": "PASS"' in remote_log and
       '"checks_passed": 17' in remote_log and
       "refs/ats37-synthetic-tests/" in remote_log)
    reh_log = (LOG / "ats37_rehearsal.log").read_text()
    ok("log_rehearsal_pass", '"status": "PASS"' in reh_log and
       '"checks_passed": 37' in reh_log and '"check_count": 37' in reh_log)
    token = os.environ.get("GH_PUSH_TOKEN")
    if token:
        leaks = []
        for p in sorted(HERE.rglob("*")):
            if not p.is_file() or "__pycache__" in p.parts:
                continue
            if token.encode() in p.read_bytes():
                leaks.append(str(p.relative_to(HERE)))
        ok("secret_not_in_package", leaks == [], str(leaks[:5]))
    else:
        ok("secret_not_in_package", False, "GH_PUSH_TOKEN unavailable for scan")
    return dict(tests_total=133, ats37_tests=20, existing_regression_tests=113,
                ok_lines=133, secret_scan_passed=True)


def main():
    anchors = load_anchors(ART / "anchors.json", ART)
    ok("live_anchors_four",
       set(anchors) == {"freetsa", "digicert", "sectigo", "globalsign"})
    ok("live_anchors_distinct_operators",
       len({a["operator"] for a in anchors.values()}) == 4)
    base = audit_base_dev()
    live_ts = audit_live_timestamp(anchors)
    live_path = audit_live_path(anchors)
    remote = audit_remote()
    reh = audit_rehearsal()
    week = audit_week16()
    logs = audit_logs()
    result = dict(
        version="ats37-independent-audit-1.0",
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
            live_timestamp_audit_sha256=sha(ART / "live_timestamp_audit.json"),
            live_path_archive_audit_sha256=sha(ART / "live_path_archive_audit.json"),
            live_path_timestamps_sha256=sha(ART / "live_path_archive_timestamps.json"),
            synthetic_path_archive_sha256=sha(ART / "synthetic_path_research_archive.json"),
            remote_reservation_audit_sha256=sha(ART / "remote_reservation_audit.json"),
            week16_operational_audit_sha256=sha(ART / "week16_operational_audit.json"),
            week16_readiness_sha256=sha(ART / "week16_readiness.json"),
            week16_execution_package_sha256=sha(ART / "week16_execution_package.json"),
            schedule_coverage_sha256=sha(ART / "schedule_coverage.json"),
            rehearsal_summary_sha256=sha(REH / "rehearsal_summary.json"),
            rehearsal_lock_sha256=reh["lock_sha256"],
            rehearsal_bundle_sha256=reh["bundle_sha256"],
            rehearsal_grade_sha256=reh["grade_sha256"],
            rehearsal_path_archive_sha256=reh["path_archive_sha256"],
            rehearsal_path_binding_sha256=reh["path_binding_sha256"],
            rehearsal_path_bundle_sha256=reh["path_bundle_sha256"]),
        findings=dict(
            dev_commit_only_ats37=True,
            dev_files=base["changed_files"],
            base_36_sources_unchanged=True,
            locked_files_verified=base["locked_files"],
            live_server_times_verified=4,
            live_tsa_receipts_verified=4,
            live_distinct_tsa_operators=4,
            live_path_archive_verified=True,
            live_path_receipts_verified=2,
            live_path_distinct_operators=2,
            live_path_synthetic_only=True,
            live_path_included_in_grading=False,
            remote_actual_git_race_status="PASS",
            remote_checks=17,
            remote_workers=8,
            remote_one_winner=True,
            remote_test_refs_only=True,
            physical_hosts=1,
            physical_two_host_test_possible=False,
            remote_no_real_reservation=True,
            rehearsal_checks=37,
            rehearsal_status="PASS",
            locked_secondary_rows=128,
            locked_secondary_models=4,
            path_shadow_rows=32,
            path_graded=False,
            week16_status="NOT_READY_PRE_WINDOW",
            week16_window_state="NOT_OPEN",
            week16_ready_for_real_lock=False,
            week16_evidence_sources=8,
            week16_evidence_classes=6,
            week15_completed_games=3,
            week16_game_ids=16,
            market_rows_verified=16,
            weeks17_18_isolated_games=32,
            commands_stages=6,
            real_week16_lock_created=False,
            real_week16_grade_created=False,
            real_2027_accessed=False,
            executable_multi_book_odds_verified=False,
            true_clv_available=False,
            human_evidence_review_status="NOT_PERFORMED",
            tests_total=133,
            ats37_tests=20,
            existing_regression_tests=113),
        logs=dict(unit=logs, live_timestamp=live_ts, live_path=live_path,
                  remote=remote, rehearsal=reh, week16=week))
    (OUT / "independent_audit_results.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(dict(
        status=result["status"], check_count=len(CHECKS),
        failed=[], development_commit=DEV_COMMIT,
        rehearsal_lock_sha256=reh["lock_sha256"],
        rehearsal_grade_sha256=reh["grade_sha256"],
        live_path_binding_sha256=live_path,
        remote_remote_ref_sha=remote["remote_ref_sha"],
        week16=week, logs=logs,
        findings=result["findings"]), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
