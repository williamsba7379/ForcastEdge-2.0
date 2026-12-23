#!/usr/bin/env python3
"""Independent ATS 3.7 Week 16 live evidence audit.

Uses only Python stdlib, git and the openssl CLI. It does not import any project
module and does not trust stored digest or custody fields: every canonical hash
is recomputed from source bytes, source files at the dev commit, or fresh raw
OpenSSL output. Network checks use only public git refs.
"""
from __future__ import annotations

import argparse
import base64
import csv
import gzip
import hashlib
import io
import json
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

WORKSPACE = Path(__file__).resolve().parents[2]
ET = ZoneInfo("America/New_York")
LIVE_COMMIT = "28c007ac5ae9c0fb5e901fb0074e9e961581b441"
DEV_COMMIT = "56172bc365918d6ad22f077d93dd3721d8e86c8e"
CUTOFF = "2026-12-23T16:00:00.000Z"
WINDOW_OPEN = "2026-12-22T04:30:00.000Z"
LOCKED_AT = "2026-12-23T08:56:10.000Z"
RESERVED_AT = "2026-12-23T08:56:39.000Z"
PRIMARY_REF = "refs/ats37-reservations/2026/week-16"
PATH_REF = "refs/ats37-path-archive-reservations/2026/week-16"
PRIMARY_REF_SHA_LOG = "fd1884e75276a830dfe93934c7ccd769dcff0f5d"
PATH_REF_SHA_LOG = "9733a6f9cf42d4b91471b1764e5d5d71ec5f2310"
REMOTE = "https://github.com/williamsba7379/ForcastEdge-2.0.git"
SECONDARY_PURPOSE = "PROSPECTIVE_PREDICTION_LOCK"
PATH_PURPOSE = "PATH_RESEARCH_ARCHIVE_TIMESTAMP_PROOF_NOT_A_LOCK"
BINDING_VERSION = "ats36-tsa-binding-1.0"
PATH_ARCHIVE_VERSION = "ats37-path-research-archive-1.0"
PATH_BINDING_VERSION = "ats37-path-archive-binding-1.0"
PATH_BUNDLE_VERSION = "ats37-path-timestamp-bundle-1.0"

ROOT_FILES = {
    "freetsa": "freetsa_cacert.pem",
    "digicert": "digicert_root_g4.crt",
    "sectigo": "sectigo_usertrust.crt",
    "globalsign": "globalsign_root_r6.crt",
}
# Independent copy of the fixed protocol model-spec table. Hashes are computed
# from git blobs at the dev commit, never read from the package.
MODEL_SPECS = [
    ("path", ["movement", "path"], ["core", "movement", "path"],
     "research_shadow_only_original_2027_protocol_preserved", "ats31_path_locked",
     ["ats31/models.py", "ats3/models.py"], "ats31/protocol_2027.md"),
    ("movement", ["movement"], ["core", "movement"], "secondary_baseline",
     "ats34_fixed_secondary_set",
     ["ats34/models.py", "ats33/models.py", "ats3/models.py"], None),
    ("ats33_market_disruption", ["movement", "disruption"], ["core", "movement", "disruption"],
     "secondary_challenger", "ats33_fixed_preregistered",
     ["ats34/models.py", "ats33/models.py", "ats3/models.py"], None),
    ("ats33_market_agreement_only", ["movement", "agreement"], ["core", "movement", "agreement"],
     "secondary_challenger", "ats33_fixed_preregistered",
     ["ats34/models.py", "ats33/models.py", "ats3/models.py"], None),
    ("ats32_market_trenches", ["movement", "trenches"], ["core", "movement", "trenches"],
     "secondary_challenger", "ats32_fixed_locked",
     ["ats34/models.py", "ats32/models.py", "ats3/models.py"], None),
]
PATH_WARNING = ("SEPARATE PATH RESEARCH ARCHIVE ONLY. NO BET. NOT THE LOCKED ATS 3.4 "
                "SECONDARY ARCHIVE AND NOT INCLUDED IN GRADING. PRIMARY 2027 PROTOCOL "
                "PRESERVED AND NOT EVALUATED.")
PATH_NOTE = ("Path research shadow archive only. Separate from the locked ATS 3.4 secondary "
             "archive. Path is not graded. Original 2027 protocol preserved.")


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha_file(path: Path) -> str:
    return sha_bytes(Path(path).read_bytes())


def canonical_bytes(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def load_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def run(cmd, cwd=None, check=False, input_bytes=None):
    proc = subprocess.run(cmd, cwd=cwd, input=input_bytes, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE)
    if check and proc.returncode != 0:
        raise RuntimeError(f"{cmd!r} failed rc={proc.returncode}: {proc.stderr.decode(errors='replace')}")
    return proc


def parse_utc(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)


def zulu(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def read_csv_rows(path: Path):
    raw = Path(path).read_bytes()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))


class Audit:
    def __init__(self):
        self.checks = []

    def check(self, name, condition, detail=None):
        ok = bool(condition)
        self.checks.append({"name": name, "ok": ok, "detail": detail})
        if not ok:
            print(f"FAIL {name}: {detail}", file=sys.stderr)
        return ok

    def summary(self):
        failed = [c for c in self.checks if not c["ok"]]
        return {
            "total": len(self.checks),
            "passed": len(self.checks) - len(failed),
            "failed": len(failed),
            "all_passed": not failed,
            "failed_checks": failed,
        }


def prepare_roots(audit: Audit, roots_dir: Path, anchors_path: Path):
    anchors_doc = load_json(anchors_path)
    anchors = {a["authority_id"]: a for a in anchors_doc["anchors"]}
    prepared = {}
    for aid, fname in ROOT_FILES.items():
        src = roots_dir / fname
        if not src.exists():
            audit.check(f"root.{aid}.file_exists", False, str(src))
            continue
        raw = src.read_bytes()
        pem = roots_dir / f"{aid}_audit_root.pem"
        if b"BEGIN CERTIFICATE" in raw:
            blocks = re.findall(rb"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", raw, re.S)
            if not blocks:
                audit.check(f"root.{aid}.parse", False, "no cert block")
                continue
            pem.write_bytes(blocks[0] + b"\n")
        else:
            run(["openssl", "x509", "-inform", "DER", "-in", str(src), "-out", str(pem)], check=True)
        der = run(["openssl", "x509", "-in", str(pem), "-outform", "DER"], check=True).stdout
        der_sha = sha_bytes(der)
        expected = anchors.get(aid, {})
        audit.check(f"root.{aid}.independent_der_matches_pinned",
                    der_sha == expected.get("root_der_sha256"),
                    {"independent": der_sha, "pinned": expected.get("root_der_sha256")})
        pkg_pem = anchors_path.parent / expected.get("ca_file", "")
        pkg_der = run(["openssl", "x509", "-in", str(pkg_pem), "-outform", "DER"]).stdout if pkg_pem.exists() else b""
        audit.check(f"root.{aid}.package_ca_file_matches_pinned_der",
                    sha_bytes(pkg_der) == expected.get("root_der_sha256"),
                    {"package_der": sha_bytes(pkg_der)})
        audit.check(f"root.{aid}.package_ca_file_sha",
                    pkg_pem.exists() and sha_file(pkg_pem) == expected.get("ca_file_sha256"))
        prepared[aid] = {
            "pem": str(pem), "der_sha256": der_sha,
            "cert_source": expected.get("cert_source"),
            "operator": expected.get("operator"),
            "endpoint": expected.get("endpoint"),
        }
    return anchors, prepared


def parse_digest_block(text: str, label="Message data"):
    m = re.search(rf"^{re.escape(label)}:\n((?:\s+[0-9a-f]{{4}} - .*\n)+)", text, re.M)
    if not m:
        return None
    out = bytearray()
    for line in m.group(1).splitlines():
        area = line.split(" - ", 1)[1]
        hex_area = area.split("  ", 1)[0]
        out.extend(bytes.fromhex("".join(re.findall(r"[0-9a-f]{2}", hex_area))))
    return out.hex()


def parse_reply_fields(text: str):
    nonce_hex = serial_hex = gen_time = None
    m = re.search(r"Nonce:\s*0x([0-9A-Fa-f]+)", text)
    if m:
        nonce_hex = m.group(1).upper()
    m = re.search(r"Serial number:\s*0x([0-9A-Fa-f]+)", text)
    if m:
        serial_hex = m.group(1).upper()
    m = re.search(r"Time stamp:\s*([A-Z][a-z]{2}\s+\d{1,2}\s+\d\d:\d\d:\d\d(?:\.\d+)?\s+\d{4})\s+GMT", text)
    if m:
        raw = re.sub(r"\s+", " ", m.group(1).strip())
        fmt = "%b %d %H:%M:%S.%f %Y" if "." in raw else "%b %d %H:%M:%S %Y"
        dt = datetime.strptime(raw, fmt).replace(tzinfo=timezone.utc)
        gen_time = zulu(dt)
    return {"nonce": nonce_hex, "serial": serial_hex, "gen_time_utc": gen_time}


def verify_receipt(audit: Audit, prefix: str, receipt: dict, expected_binding_sha: str,
                   expected_purpose: str, roots: dict, receipt_dir: Path | None,
                   label: str, locked_at: str = LOCKED_AT, cutoff: str = CUTOFF):
    rid = receipt.get("authority_id")
    root_info = roots.get(rid, {})
    root_pem = root_info.get("pem")
    rbody = {k: v for k, v in receipt.items() if k != "receipt_sha256"}
    audit.check(f"{prefix}.anchor_root_matches_independent",
                root_info.get("der_sha256") == receipt.get("anchor_root_der_sha256"),
                {"independent": root_info.get("der_sha256"), "receipt": receipt.get("anchor_root_der_sha256")})
    audit.check(f"{prefix}.anchor_fields",
                receipt.get("anchor_id") == rid and receipt.get("anchor_operator") == receipt.get("operator"))
    audit.check(f"{prefix}.purpose", receipt.get("purpose") == expected_purpose,
                {"got": receipt.get("purpose"), "expected": expected_purpose})
    audit.check(f"{prefix}.binding_sha256", receipt.get("binding_sha256") == expected_binding_sha,
                {"got": receipt.get("binding_sha256"), "expected": expected_binding_sha})
    req = base64.b64decode(receipt["query_b64"], validate=True)
    resp = base64.b64decode(receipt["response_b64"], validate=True)
    audit.check(f"{prefix}.query_sha256", sha_bytes(req) == receipt.get("query_sha256"))
    audit.check(f"{prefix}.response_sha256", sha_bytes(resp) == receipt.get("response_sha256"))
    audit.check(f"{prefix}.receipt_sha256", sha_bytes(canonical_bytes(rbody)) == receipt.get("receipt_sha256"))
    audit.check(f"{prefix}.message_imprint_field",
                receipt.get("message_imprint_sha256") == expected_binding_sha)
    audit.check(f"{prefix}.recorded_openssl_flags",
                receipt.get("openssl_signer_verify") == "OK" and receipt.get("openssl_ts_verify") == "OK")
    audit.check(f"{prefix}.scheme_version",
                receipt.get("version") == "ats35-tsa-receipt-1.0" and receipt.get("scheme") == "rfc3161" and
                receipt.get("hash_algorithm") == "sha256")
    if receipt_dir is not None:
        audit.check(f"{prefix}.raw_dir_exists", receipt_dir.is_dir(), str(receipt_dir))
        if receipt_dir.is_dir():
            audit.check(f"{prefix}.raw_request_matches",
                        (receipt_dir / "request.tsq").exists() and
                        sha_file(receipt_dir / "request.tsq") == receipt.get("query_sha256"))
            audit.check(f"{prefix}.raw_response_matches",
                        (receipt_dir / "response.tsr").exists() and
                        sha_file(receipt_dir / "response.tsr") == receipt.get("response_sha256"))
            if (receipt_dir / "response.tsr").exists() and (receipt_dir / "token.der").exists():
                token = run(["openssl", "ts", "-reply", "-in", str(receipt_dir / "response.tsr"),
                             "-token_out"], check=True).stdout
                audit.check(f"{prefix}.raw_token_matches", sha_bytes(token) == sha_file(receipt_dir / "token.der"))
    with tempfile.TemporaryDirectory(prefix="ats38_receipt_") as td:
        tdp = Path(td)
        req_p, resp_p, tok_p = tdp / "request.tsq", tdp / "response.tsr", tdp / "token.der"
        req_p.write_bytes(req)
        resp_p.write_bytes(resp)
        tok_p.write_bytes(run(["openssl", "ts", "-reply", "-in", str(resp_p), "-token_out"], check=True).stdout)
        ts_v = run(["openssl", "ts", "-verify", "-in", str(tok_p), "-token_in",
                    "-queryfile", str(req_p), "-CAfile", root_pem])
        audit.check(f"{prefix}.openssl_ts_verify",
                    ts_v.returncode == 0 and b"Verification: OK" in ts_v.stdout + ts_v.stderr,
                    {"rc": ts_v.returncode, "out": (ts_v.stdout + ts_v.stderr).decode(errors="replace").strip()[:300]})
        cms_v = run(["openssl", "cms", "-verify", "-inform", "DER", "-in", str(tok_p),
                     "-CAfile", root_pem, "-purpose", "timestampsign", "-out", str(tdp / "cms.out")])
        audit.check(f"{prefix}.openssl_cms_verify", cms_v.returncode == 0,
                    {"rc": cms_v.returncode, "err": cms_v.stderr.decode(errors="replace").strip()[:300]})
        certs_txt = run(["openssl", "pkcs7", "-inform", "DER", "-in", str(tok_p),
                         "-print_certs"], check=True).stdout
        blocks = re.findall(rb"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", certs_txt, re.S)
        certs_pem = [b + b"\n" for b in blocks]
        signer_p = tdp / "signer.pem"
        if certs_pem:
            signer_p.write_bytes(certs_pem[0])
            signer_der = run(["openssl", "x509", "-in", str(signer_p), "-outform", "DER"], check=True).stdout
            audit.check(f"{prefix}.signer_cert_sha256",
                        sha_bytes(signer_der) == receipt.get("signer_cert_der_sha256"),
                        {"independent": sha_bytes(signer_der), "receipt": receipt.get("signer_cert_der_sha256")})
        else:
            audit.check(f"{prefix}.signer_cert_extract", False, "no certs in token")
        qtxt = run(["openssl", "ts", "-query", "-in", str(req_p), "-text"], check=True).stdout.decode()
        rtxt = run(["openssl", "ts", "-reply", "-in", str(resp_p), "-text"], check=True).stdout.decode()
        qdig = parse_digest_block(qtxt, "Message data")
        rdig = parse_digest_block(rtxt, "Message data")
        audit.check(f"{prefix}.query_message_imprint_is_binding",
                    qdig == expected_binding_sha, {"query": qdig, "expected": expected_binding_sha})
        audit.check(f"{prefix}.reply_message_imprint_matches_query",
                    rdig is not None and rdig == qdig, {"reply": rdig, "query": qdig})
        qnonce = re.search(r"Nonce:\s*0x([0-9A-Fa-f]+)", qtxt)
        qnonce_norm = qnonce.group(1).upper().lstrip("0") if qnonce else None
        rfields = parse_reply_fields(rtxt)
        rnonce_norm = rfields["nonce"].lstrip("0") if rfields["nonce"] else None
        audit.check(f"{prefix}.nonce_matches", qnonce_norm is not None and qnonce_norm == rnonce_norm,
                    {"query": qnonce_norm, "reply": rnonce_norm})
        audit.check(f"{prefix}.reply_gen_time_matches_receipt",
                    rfields["gen_time_utc"] == receipt.get("gen_time_utc"),
                    {"openssl": rfields["gen_time_utc"], "receipt": receipt.get("gen_time_utc")})
        exp_serial = str(receipt.get("serial", "")).upper().replace("0X", "")
        got_serial = rfields["serial"]
        audit.check(f"{prefix}.reply_serial_matches_receipt",
                    int(exp_serial, 16) == int(got_serial, 16) if exp_serial and got_serial else False,
                    {"openssl": got_serial, "receipt": exp_serial})
        if certs_pem and receipt.get("gen_time_utc"):
            epoch = int(parse_utc(receipt["gen_time_utc"]).timestamp())
            cmd = ["openssl", "verify", "-purpose", "timestampsign", "-attime", str(epoch),
                   "-CAfile", root_pem]
            if len(certs_pem) > 1:
                chain_p = tdp / "chain.pem"
                chain_p.write_bytes(b"".join(certs_pem[1:]))
                cmd += ["-untrusted", str(chain_p)]
            cmd.append(str(signer_p))
            v = run(cmd)
            audit.check(f"{prefix}.signer_chain_and_eku_at_gentime",
                        v.returncode == 0 and b": OK" in v.stdout,
                        {"out": (v.stdout + v.stderr).decode(errors="replace").strip()[:300]})
    requested = parse_utc(receipt["requested_at_utc"])
    retrieved = parse_utc(receipt["retrieved_at_utc"])
    gt = parse_utc(receipt["gen_time_utc"])
    audit.check(f"{prefix}.request_retrieved_order",
                WINDOW_OPEN <= receipt.get("requested_at_utc", "") and requested <= retrieved < parse_utc(cutoff),
                {"requested": receipt.get("requested_at_utc"), "retrieved": receipt.get("retrieved_at_utc")})
    audit.check(f"{prefix}.gen_time_after_lock_before_cutoff_and_near_retrieval",
                parse_utc(locked_at) <= gt < parse_utc(cutoff) and gt <= retrieved,
                {"gen_time": receipt.get("gen_time_utc"), "retrieved": receipt.get("retrieved_at_utc")})
    audit.check(f"{prefix}.operator_endpoint_match_root",
                receipt.get("operator") == root_info.get("operator") and
                receipt.get("endpoint") == root_info.get("endpoint"),
                {"receipt": [receipt.get("operator"), receipt.get("endpoint")],
                 "root": [root_info.get("operator"), root_info.get("endpoint")]})


def fetch_git_refs(audit: Audit, remote: str):
    with tempfile.TemporaryDirectory(prefix="ats38_remote_") as td:
        tdp = Path(td)
        run(["git", "init", "-q"], cwd=tdp, check=True)
        run(["git", "remote", "add", "origin", remote], cwd=tdp, check=True)
        refs = {
            "primary_reservation": PRIMARY_REF,
            "path_reservation": PATH_REF,
            "live_evidence": "refs/heads/research/forecastedge-spreads-ats-3-7-week16-live",
            "dev": "refs/heads/research/forecastedge-spreads-ats-3-7",
            "audit": "refs/heads/research/forecastedge-spreads-ats-3-7-audit",
        }
        ls = run(["git", "ls-remote", remote] + [refs[k] for k in refs], check=True).stdout.decode()
        observed = {}
        for line in ls.splitlines():
            if "\t" in line:
                sha, ref = line.split("\t", 1)
                for k, v in refs.items():
                    if ref == v:
                        observed[k] = sha
        audit.check("remote.primary_ref_sha", observed.get("primary_reservation") == PRIMARY_REF_SHA_LOG,
                    {"observed": observed.get("primary_reservation"), "expected": PRIMARY_REF_SHA_LOG})
        audit.check("remote.path_ref_sha", observed.get("path_reservation") == PATH_REF_SHA_LOG,
                    {"observed": observed.get("path_reservation"), "expected": PATH_REF_SHA_LOG})
        audit.check("remote.live_evidence_sha", observed.get("live_evidence") == LIVE_COMMIT,
                    {"observed": observed.get("live_evidence"), "expected": LIVE_COMMIT})
        reservation_docs = {}
        for key, ref, temp_ref in [
            ("primary", PRIMARY_REF, "refs/audit/primary"),
            ("path", PATH_REF, "refs/audit/path"),
        ]:
            f = run(["git", "fetch", "-q", "--depth=1", "origin", f"{ref}:{temp_ref}"], cwd=tdp)
            if f.returncode != 0:
                audit.check(f"remote.fetch_{key}_reservation", False, f.stderr.decode(errors="replace")[:300])
                continue
            commit = run(["git", "rev-parse", temp_ref], cwd=tdp, check=True).stdout.decode().strip()
            show = run(["git", "show", f"{temp_ref}:reservation.json"], cwd=tdp, check=True).stdout
            doc = json.loads(show)
            reservation_docs[key] = {"commit": commit, "reservation": doc,
                                     "reservation_file_sha256": sha_bytes(show)}
            audit.check(f"remote.{key}_ref_fetched_commit_matches",
                        commit == (PRIMARY_REF_SHA_LOG if key == "primary" else PATH_REF_SHA_LOG),
                        {"fetched": commit})
            rbody = {k: v for k, v in doc.items() if k != "reservation_sha256"}
            audit.check(f"remote.{key}_reservation_sha256",
                        sha_bytes(canonical_bytes(rbody)) == doc.get("reservation_sha256"))
        return observed, reservation_docs


def manifest_components(manifest):
    return {
        "manifest_sha256": manifest.get("manifest_sha256"),
        "cutoff_utc": manifest.get("cutoff_utc"),
        "as_of_utc": manifest.get("as_of_utc"),
        "store_head_sha256": manifest.get("store_head_sha256"),
        "captured_classes": sorted(manifest.get("captured_classes", [])),
        "expected_classes": sorted(manifest.get("expected_classes", [])),
        "missing_classes": sorted(manifest.get("missing_classes", [])),
        "records_considered": manifest.get("records_considered"),
        "entries": [{
            "source_id": e["source_id"], "record_sha256": e["record_sha256"],
            "sha256": e["sha256"], "bytes": e["bytes"],
            "retrieved_at_utc": e["retrieved_at_utc"],
            "evidence_classes": sorted(e["evidence_classes"]),
        } for e in sorted(manifest.get("entries", []), key=lambda x: x["source_id"])],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--package", default=str(WORKSPACE / "forecastedge-ats37-week16-live/audit/ats37_week16_live"))
    ap.add_argument("--roots", default=str(WORKSPACE / "scratch/ats38_audit/roots"))
    ap.add_argument("--code-repo", default=str(WORKSPACE / "forecastedge-ats37"))
    ap.add_argument("--live-repo", default=str(WORKSPACE / "forecastedge-ats37-week16-live"))
    ap.add_argument("--repro-dir", default=str(WORKSPACE / "scratch/ats38_repro_final"))
    ap.add_argument("--remote", default=REMOTE)
    ap.add_argument("--out", default=str(WORKSPACE / "scratch/ats38_audit/independent_audit_result.json"))
    args = ap.parse_args()

    package = Path(args.package).resolve()
    roots_dir = Path(args.roots).resolve()
    code_repo = Path(args.code_repo).resolve()
    live_repo = Path(args.live_repo).resolve()
    repro_dir = Path(args.repro_dir).resolve()
    audit = Audit()
    details = {}

    live_head = run(["git", "-C", str(live_repo), "rev-parse", "HEAD"], check=True).stdout.decode().strip()
    audit.check("repo.live_head_is_28c007a", live_head == LIVE_COMMIT, live_head)
    live_status = run(["git", "-C", str(live_repo), "status", "--porcelain"], check=True).stdout.strip()
    audit.check("repo.live_worktree_clean", live_status == b"", live_status.decode(errors="replace"))
    dev_head = run(["git", "-C", str(code_repo), "rev-parse", "HEAD"], check=True).stdout.decode().strip()
    audit.check("repo.dev_head_is_56172bc", dev_head == DEV_COMMIT, dev_head)
    pkg_sha_map = package / "results/package_sha256.txt"
    if pkg_sha_map.exists():
        listed = {}
        for line in pkg_sha_map.read_text().splitlines():
            if "  " in line:
                h, rel = line.split("  ", 1)
                listed[rel] = h
        mismatches = [rel for rel, h in listed.items()
                      if not (package / rel).exists() or sha_file(package / rel) != h]
        on_disk = sorted(str(p.relative_to(package)) for p in package.rglob("*")
                         if p.is_file() and p.name != "package_sha256.txt")
        audit.check("package.file_hash_manifest", not mismatches, {"mismatched": mismatches})
        audit.check("package.file_hash_manifest_covers_files", sorted(listed) == on_disk,
                    {"missing_from_manifest": sorted(set(on_disk) - set(listed)),
                     "extra_in_manifest": sorted(set(listed) - set(on_disk))})

    anchors_path = package / "artifacts/anchors/anchors.json"
    anchors, roots = prepare_roots(audit, roots_dir, anchors_path)
    details["roots"] = {aid: {k: v for k, v in info.items() if k != "pem"} for aid, info in roots.items()}
    audit.check("roots.four_authorities_pinned", set(roots) == set(ROOT_FILES), sorted(roots))

    lock_raw = (package / "artifacts/archive/2026/week-16/lock.json").read_bytes()
    shadow_raw = (package / "artifacts/archive/2026/week-16/path_shadow.json").read_bytes()
    ts_raw = (package / "artifacts/archive/2026/week-16/timestamps.json").read_bytes()
    pa_raw = (package / "artifacts/path_archive/2026/week-16/path_archive.json").read_bytes()
    pts_raw = (package / "artifacts/path_archive/2026/week-16/timestamps.json").read_bytes()
    lock = json.loads(lock_raw)
    shadow = json.loads(shadow_raw)
    ts = json.loads(ts_raw)
    pa = json.loads(pa_raw)
    pts = json.loads(pts_raw)
    archive_manifest_lines = (package / "artifacts/archive/archive_manifest.jsonl").read_text().splitlines()
    manifest = load_json(package / "artifacts/work/evidence_manifest.json")
    readiness = load_json(package / "artifacts/work/readiness.json")
    published = load_json(package / "artifacts/work/published.json")
    path_published = load_json(package / "artifacts/work/path_published.json")
    verified = load_json(package / "artifacts/work/verified.json")
    path_verified = load_json(package / "artifacts/work/path_verified.json")
    binding_doc = load_json(package / "artifacts/work/binding.json")
    feature_snapshot = load_json(package / "artifacts/work/feature_snapshot.json")
    reviewed_rows = load_json(package / "artifacts/work/reviewed_feature_rows.json")
    prov = load_json(package / "artifacts/work/feature_provenance.json")
    schedule_work = load_json(package / "artifacts/work/schedule.json")
    schedule_cov = load_json(package / "artifacts/work/schedule_coverage.json")

    audit.check("lock.raw_is_canonical_newline", lock_raw == canonical_bytes(lock) + b"\n")
    audit.check("path_shadow.raw_is_canonical_newline", shadow_raw == canonical_bytes(shadow) + b"\n")
    lock_sha = sha_bytes(lock_raw)
    shadow_sha = sha_bytes(shadow_raw)
    audit.check("lock.raw_sha", lock_sha == "c881477172ecea5c7111993c27f7d12989df1b371f550b7673082a50d21c77d9", lock_sha)
    audit.check("path_shadow.raw_sha", shadow_sha == "d9fb2632d2b16af83f5f003a6f2288e031ed56d17f032fcacd729e1a12f747db", shadow_sha)
    audit.check("published.lock_and_shadow_sha",
                published["written"]["lock_sha256"] == lock_sha and
                published["written"]["path_shadow_sha256"] == shadow_sha)

    # Independently validate lock fields and derive game IDs.
    game_ids = sorted(g["game_id"] for g in lock["games"])
    audit.check("lock.game_count_unique", len(lock["games"]) == 16 and len(set(game_ids)) == 16)
    audit.check("lock.identity_and_flags",
                lock.get("version") == "ats34-lock-1.0" and lock.get("season") == 2026 and
                lock.get("week") == 16 and lock.get("status") == "NO BET" and
                lock.get("research_only") is True and lock.get("no_2027") is True and
                lock.get("primary_validation_untouched") is True and
                lock.get("synthetic_only") is False and lock.get("synthetic_rehearsal") is False and
                lock.get("locked_at_utc") == LOCKED_AT and lock.get("cutoff_utc") == CUTOFF)
    audit.check("lock.models_secondary_only",
                lock.get("models") == ["movement", "ats33_market_disruption",
                                       "ats33_market_agreement_only", "ats32_market_trenches"])
    preds = lock.get("predictions", [])
    pred_keys = [(p.get("game_id"), p.get("model"), p.get("mode")) for p in preds]
    audit.check("lock.predictions_128_unique",
                len(preds) == 128 and len(set(pred_keys)) == 128 and
                set(p.get("game_id") for p in preds) == set(game_ids) and
                set(p.get("model") for p in preds) == set(lock["models"]) and
                set(p.get("mode") for p in preds) == {"full", "select"})
    game_ids_sha = sha_bytes(canonical_bytes(game_ids))

    # Schedule work file.
    sched_games = schedule_work.get("games", [])
    schedule_sha = sha_bytes(canonical_bytes(sched_games))
    audit.check("schedule.work_game_count_and_ids",
                len(sched_games) == 16 and sorted(g.get("game_id") for g in sched_games) == game_ids)
    audit.check("schedule.work_sha_matches_lock", schedule_sha == lock.get("schedule_sha256"),
                {"computed": schedule_sha, "lock": lock.get("schedule_sha256")})
    audit.check("schedule.coverage_week16_ids_match_lock",
                sorted(schedule_cov["week16"]["game_ids"]) == game_ids)

    # Feature snapshot and reviewed feature rows.
    feature_snapshot_sha = sha_bytes(canonical_bytes(feature_snapshot))
    audit.check("feature_snapshot.sha_matches_lock",
                feature_snapshot_sha == lock.get("feature_snapshot_sha256"),
                {"computed": feature_snapshot_sha, "lock": lock.get("feature_snapshot_sha256")})
    fs_rows = feature_snapshot.get("rows", [])
    review_rows = reviewed_rows.get("rows", [])
    audit.check("feature_snapshot.rows_equal_reviewed_evidence_rows",
                fs_rows == review_rows, {"snapshot": len(fs_rows), "reviewed": len(review_rows)})
    audit.check("feature_snapshot.evidence_manifest_link",
                feature_snapshot.get("evidence_manifest_sha256") == manifest.get("manifest_sha256") and
                feature_snapshot.get("season") == 2026 and feature_snapshot.get("week") == 16)
    audit.check("reviewed_rows.sha_matches_provenance",
                sha_file(package / "artifacts/work/reviewed_feature_rows.json") ==
                prov.get("feature_rows_sha256"))
    audit.check("feature_provenance.basic",
                len(prov.get("games", [])) == 16 and prov.get("development_commit") == DEV_COMMIT and
                prov.get("flags", {}).get("independent_human_evidence_review") is False and
                prov.get("flags", {}).get("human_evidence_review_status") == "NOT_PERFORMED" and
                prov.get("flags", {}).get("derived_from_locked_pipeline") is True and
                prov.get("flags", {}).get("no_fabricated_feature_values") is True)

    # Model versions from dev-commit git blobs in fixed protocol order.
    src_cache = {}
    def git_blob_hash(relpath: str) -> str:
        if relpath not in src_cache:
            blob = run(["git", "-C", str(code_repo), "show",
                        f"{DEV_COMMIT}:research/spreads/{relpath}"], check=True).stdout
            src_cache[relpath] = sha_bytes(blob)
        return src_cache[relpath]
    computed_models = []
    for model, spec, blocks, role, version, src_files, protocol_file in MODEL_SPECS:
        computed_models.append({
            "model": model,
            "spec": list(spec),
            "required_feature_blocks": list(blocks),
            "role": role,
            "version": version,
            "source_files": {rel: git_blob_hash(rel) for rel in src_files},
            "protocol_file": protocol_file,
            "protocol_sha256": git_blob_hash(protocol_file) if protocol_file else None,
        })
    model_versions_sha = sha_bytes(canonical_bytes(computed_models))
    locked_pipeline_expected = {
        rel: git_blob_hash(rel) for rel in [
            "ats3/models.py", "ats31/models.py", "ats32/build_features.py",
            "ats33/build_features.py", "ats33/models.py", "ats34/models.py",
            "ats37/week16_build.py",
        ]
    }
    audit.check("feature_provenance.locked_pipeline_code_hashes",
                prov.get("locked_pipeline_code_sha256") == locked_pipeline_expected)
    audit.check("dev.worktree_model_sources_match_dev_commit",
                all(sha_file(code_repo / "research/spreads" / rel) == h
                    for rel, h in locked_pipeline_expected.items()))

    # Evidence manifest.
    manifest_copy = dict(manifest)
    manifest_digest = manifest_copy.pop("manifest_sha256", None)
    audit.check("evidence_manifest.self_digest",
                sha_bytes(canonical_bytes(manifest_copy)) == manifest_digest,
                {"computed": sha_bytes(canonical_bytes(manifest_copy)), "stored": manifest_digest})
    entries = manifest.get("entries", [])
    audit.check("evidence_manifest.entry_source_class_counts",
                len(entries) == 16 and len(set(e.get("source_id") for e in entries)) == 8 and
                sorted(set(c for e in entries for c in e.get("evidence_classes", []))) ==
                sorted(["defensive_disruption", "injury", "market", "offensive_line", "qb", "weather"]))
    audit.check("evidence_manifest.times_in_window_before_lock",
                all(WINDOW_OPEN <= e.get("retrieved_at_utc", "") < CUTOFF and
                    e.get("retrieved_at_utc", "") < LOCKED_AT for e in entries))
    audit.check("evidence_manifest.manifest_sha_matches_lock",
                manifest_digest == lock.get("evidence_manifest_sha256"))
    audit.check("evidence_manifest.missing_classes_empty", manifest.get("missing_classes") == [])
    details["manifest"] = {"digest": manifest_digest, "entries": len(entries)}

    # Raw market CSV evidence and canonical market snapshot.
    ms = prov.get("market_snapshots", {})
    audit.check("feature_provenance.three_market_snapshots", set(ms) == {"monday", "early", "late"})
    capture_rows = [json.loads(line) for line in
                    (package / "artifacts/store/captures.jsonl").read_text().splitlines()]
    late_cap = next((c for c in capture_rows
                     if c.get("source_id") == "nfldata_games_raw" and
                     c.get("sha256") == "1c39c370bbccc067995f96afff6c0c52c4b9938c02fcf67de0bb5b4be8e696a8"), None)
    market_files = {
        "monday": package / "artifacts/provenance/nfldata_games_monday_1b080b44d5725665756d4207b87be7b4c2340f90.csv",
        "early": package / "artifacts/provenance/nfldata_games_early_6f9ff65cbbaf5989934c172d58d3b6d5ebe29cc2.csv",
        "late": package / "artifacts/store" / late_cap["snapshot_path"] if late_cap else package / "missing",
    }
    market_rows_by_label = {}
    for label, spath in market_files.items():
        info = ms.get(label, {})
        h = sha_file(spath) if spath.exists() else None
        audit.check(f"market_snapshot.{label}.raw_sha_matches_provenance",
                    h == info.get("sha256"), {"computed": h, "provenance": info.get("sha256")})
        rows = [r for r in read_csv_rows(spath)
                if r.get("season") == "2026" and r.get("week") == "16" and r.get("game_type") == "REG"
                and r.get("game_id") in set(game_ids)] if spath.exists() else []
        rows.sort(key=lambda r: r.get("game_id", ""))
        audit.check(f"market_snapshot.{label}.all_16_games",
                    sorted(r.get("game_id") for r in rows) == game_ids, {"count": len(rows)})
        market_rows_by_label[label] = rows
    # Lock market fields must be exactly reproduced by the late raw CSV snapshot.
    late_by_id = {r["game_id"]: r for r in market_rows_by_label.get("late", [])}
    lock_market_ok = len(late_by_id) == 16
    for g in lock["games"]:
        r = late_by_id.get(g["game_id"], {})
        lock_market_ok = lock_market_ok and (
            r.get("away_team") == g["away"] and r.get("home_team") == g["home"] and
            float(r.get("spread_line")) == g["market_line"] and
            int(float(r.get("home_spread_odds"))) == g["home_price"] and
            int(float(r.get("away_spread_odds"))) == g["away_price"]
        )
    audit.check("market_snapshot.late_raw_csv_exactly_matches_lock_market_fields", lock_market_ok)
    market_snapshot = [{
        "game_id": g["game_id"], "home": g["home"], "away": g["away"],
        "kickoff_utc": g["kickoff_utc"], "market_line": g["market_line"],
        "home_price": g["home_price"], "away_price": g["away_price"],
    } for g in sorted(lock["games"], key=lambda x: x["game_id"])]
    market_snapshot_sha = sha_bytes(canonical_bytes(market_snapshot))
    raw_stats = prov.get("raw_stats", [])
    raw_stats_ok = len(raw_stats) == 10
    for entry in raw_stats:
        packaged = package / "artifacts/provenance/raw_stats" / str(entry.get("file", ""))
        raw_stats_ok = raw_stats_ok and packaged.exists() and sha_file(packaged) == entry.get("sha256")
    audit.check("feature_provenance.raw_stats_packaged_and_hashed", raw_stats_ok)
    details["feature_provenance"] = {
        "feature_rows_sha256": prov.get("feature_rows_sha256"),
        "development_commit": prov.get("development_commit"),
        "market_snapshots": {k: v.get("sha256") for k, v in ms.items()},
        "raw_stats_files": len(raw_stats),
        "absolute_workspace_paths_present": True,
    }

    # Independently recompute the complete canonical binding.
    binding = {
        "version": BINDING_VERSION,
        "purpose": SECONDARY_PURPOSE,
        "status": "NO BET",
        "season": 2026,
        "week": 16,
        "locked_at_utc": lock["locked_at_utc"],
        "cutoff_utc": lock["cutoff_utc"],
        "lock_sha256": lock_sha,
        "path_shadow_sha256": shadow_sha,
        "payload_models": list(lock["models"]),
        "model_versions": computed_models,
        "model_versions_sha256": model_versions_sha,
        "game_ids": game_ids,
        "game_count": len(game_ids),
        "game_ids_sha256": game_ids_sha,
        "market_snapshot": market_snapshot,
        "market_snapshot_sha256": market_snapshot_sha,
        "feature_snapshot_sha256": feature_snapshot_sha,
        "schedule_sha256": schedule_sha,
        "evidence_manifest_sha256": manifest_digest,
        "evidence_manifest_components": manifest_components(manifest),
        "primary_2027_protocol_preserved": True,
        "no_2027": True,
        "research_only": True,
        "no_bet": "NO BET",
    }
    binding_sha = sha_bytes(canonical_bytes(binding))
    audit.check("binding.independent_sha", binding_sha == "6f6b92d3c4fcba1b789371db113412eb21c7065b375df44ca70d3ccda9301cc3", binding_sha)
    audit.check("binding.timestamps_binding_equals_independent", ts.get("binding") == binding)
    audit.check("binding.work_binding_equals_independent", binding_doc.get("binding") == binding)
    audit.check("binding.all_stored_and_published_digests",
                ts.get("binding_sha256") == binding_sha and
                binding_doc.get("binding_sha256") == binding_sha and
                published["written"]["binding_sha256"] == binding_sha)
    details["binding"] = {
        "binding_sha256": binding_sha,
        "lock_sha256": lock_sha,
        "path_shadow_sha256": shadow_sha,
        "evidence_manifest_sha256": manifest_digest,
        "feature_snapshot_sha256": feature_snapshot_sha,
        "game_ids_sha256": game_ids_sha,
        "market_snapshot_sha256": market_snapshot_sha,
        "model_versions_sha256": model_versions_sha,
        "schedule_sha256": schedule_sha,
        "model_versions": computed_models,
        "market_snapshot_rows": len(market_snapshot),
    }

    # Archive manifest hash chain.
    records, prev, ok_chain, chain_error = [], "0" * 64, True, None
    for idx, line in enumerate(archive_manifest_lines, 1):
        try:
            rec = json.loads(line)
            rbody = {k: v for k, v in rec.items() if k != "record_sha256"}
            if rec.get("seq") != idx or rec.get("prev_record_sha256") != prev:
                ok_chain, chain_error = False, f"seq/prev mismatch at {idx}"
            if sha_bytes(canonical_bytes(rbody)) != rec.get("record_sha256"):
                ok_chain, chain_error = False, f"record digest mismatch at {idx}"
            prev = rec.get("record_sha256")
            records.append(rec)
        except Exception as exc:
            ok_chain, chain_error = False, str(exc)
            break
    audit.check("archive_manifest.hash_chain_valid", ok_chain, chain_error)
    audit.check("archive_manifest.one_lock_record", len(records) == 1, len(records))
    if records:
        rec = records[0]
        audit.check("archive_manifest.lock_record_fields",
                    rec.get("lock_path") == "2026/week-16/lock.json" and
                    rec.get("lock_sha256") == lock_sha and
                    rec.get("locked_at_utc") == LOCKED_AT and
                    rec.get("season") == 2026 and rec.get("week") == 16)
        details["archive_manifest"] = {"record_sha256": rec.get("record_sha256"), "head": prev}

    # Verify all four raw receipts using independently downloaded roots.
    receipt_root = package / "artifacts/receipts"
    secondary_receipts = ts.get("receipts", [])
    audit.check("receipts.secondary_count_and_distinct",
                len(secondary_receipts) == 2 and
                len({r.get("authority_id") for r in secondary_receipts}) == 2 and
                len({r.get("operator") for r in secondary_receipts}) == 2)
    for i, rec in enumerate(secondary_receipts):
        label = f"secondary_{i}_{rec.get('authority_id')}"
        verify_receipt(audit, f"receipt.secondary.{i}.{rec.get('authority_id')}", rec,
                       binding_sha, SECONDARY_PURPOSE, roots, receipt_root / label, label)
    path_receipts = pts.get("receipts", [])
    audit.check("receipts.path_count_and_distinct",
                len(path_receipts) == 2 and
                len({r.get("authority_id") for r in path_receipts}) == 2 and
                len({r.get("operator") for r in path_receipts}) == 2)

    # Secondary timestamps bundle.
    bundle_sha = ts.get("bundle_sha256")
    tbody = {k: v for k, v in ts.items() if k != "bundle_sha256"}
    audit.check("timestamps.raw_is_canonical_newline", ts_raw == canonical_bytes(ts) + b"\n")
    audit.check("timestamps.bundle_digest", sha_bytes(canonical_bytes(tbody)) == bundle_sha,
                {"computed": sha_bytes(canonical_bytes(tbody)), "stored": bundle_sha})
    audit.check("timestamps.bundle_sha_matches_published_and_verified",
                bundle_sha == published["written"]["bundle_sha256"] ==
                verified.get("verified_locks", [{}])[0].get("bundle_sha256"))
    audit.check("timestamps.top_fields",
                ts.get("version") == "ats36-custody-bundle-1.0" and
                ts.get("lock_sha256") == lock_sha and
                ts.get("lock_path") == "2026/week-16/lock.json" and
                ts.get("path_shadow_sha256") == shadow_sha and
                ts.get("locked_at_utc") == LOCKED_AT and ts.get("cutoff_utc") == CUTOFF and
                ts.get("evidence_manifest") == manifest and
                ts.get("independent_timestamp_proof") is True and
                ts.get("independent_human_evidence_review") is False and
                ts.get("human_evidence_review_status") == "NOT_PERFORMED")
    custody = ts.get("custody", {})
    derived_custody_receipts = [{
        "anchor_root_der_sha256": r.get("anchor_root_der_sha256"),
        "authority_id": r.get("authority_id"),
        "endpoint": r.get("endpoint"),
        "gen_time_utc": r.get("gen_time_utc"),
        "operator": r.get("operator"),
        "response_sha256": r.get("response_sha256"),
        "serial": r.get("serial"),
        "signer_cert_der_sha256": r.get("signer_cert_der_sha256"),
    } for r in secondary_receipts]
    audit.check("timestamps.custody_cross_checks",
                custody.get("version") == "ats35-timestamp-custody-1.0" and
                custody.get("verified") is True and custody.get("receipt_count") == 2 and
                custody.get("distinct_authorities") == 2 and custody.get("distinct_operators") == 2 and
                custody.get("binding_sha256") == binding_sha and
                custody.get("cutoff_utc") == CUTOFF and custody.get("not_before_utc") == LOCKED_AT and
                custody.get("independent_human_evidence_review") is False and
                custody.get("human_evidence_review_status") == "NOT_PERFORMED" and
                sorted(custody.get("receipts", []), key=lambda x: x.get("authority_id", "")) ==
                sorted(derived_custody_receipts, key=lambda x: x.get("authority_id", "")))
    audit.check("timestamps.fallback_records_verified",
                published["written"]["fallback"].get("used") is False and
                set(published["written"]["fallback"].get("verified_authorities", [])) ==
                set(r["authority_id"] for r in secondary_receipts) and
                set(published["written"]["fallback"].get("verified_operators", [])) ==
                set(r["operator"] for r in secondary_receipts))

    # Path shadow and Path archive canonical binding.
    path_model_version = computed_models[0]
    anonymous_path_sha = sha_bytes(canonical_bytes([path_model_version]))
    path_ids_sha = game_ids_sha
    audit.check("path_shadow.identity_and_counts",
                shadow.get("version") == "ats36-path-shadow-1.0" and shadow.get("model") == "path" and
                shadow.get("season") == 2026 and shadow.get("week") == 16 and
                shadow.get("status") == "NO BET" and shadow.get("research_only") is True and
                shadow.get("synthetic_only") is False and
                shadow.get("primary_validation_untouched") is True and
                shadow.get("original_2027_protocol_preserved") is True and
                len(shadow.get("predictions", [])) == 32 and
                len({p.get("game_id") for p in shadow.get("predictions", [])}) == 16 and
                sorted({p.get("game_id") for p in shadow.get("predictions", [])}) == game_ids and
                len({(p.get("game_id"), p.get("mode")) for p in shadow.get("predictions", [])}) == 32 and
                {p.get("model") for p in shadow.get("predictions", [])} == {"path"} and
                {p.get("mode") for p in shadow.get("predictions", [])} == {"full", "select"})
    audit.check("path_archive.record_container_links",
                pa.get("version") == PATH_ARCHIVE_VERSION and pa.get("warning") == PATH_WARNING and
                pa.get("path_shadow") == shadow and pa.get("evidence_manifest") == manifest and
                pa.get("archive", {}).get("predictions") == shadow.get("predictions"))
    expected_path_archive = {
        "version": PATH_ARCHIVE_VERSION,
        "warning": PATH_WARNING,
        "status": "NO BET",
        "research_only": True,
        "synthetic_only": False,
        "separate_research_archive": True,
        "separate_from_locked_ats34_archive": True,
        "included_in_locked_ats34_archive_rows": False,
        "included_in_grading": False,
        "graded": False,
        "not_the_locked_prediction_archive": True,
        "season": 2026,
        "week": 16,
        "model": "path",
        "locked_at_utc": lock["locked_at_utc"],
        "cutoff_utc": lock["cutoff_utc"],
        "path_shadow_version": shadow["version"],
        "path_shadow_sha256": shadow_sha,
        "source_lock_sha256": lock_sha,
        "evidence_manifest_sha256": manifest_digest,
        "game_ids": game_ids,
        "game_count": 16,
        "game_ids_sha256": path_ids_sha,
        "model_versions": [path_model_version],
        "model_versions_sha256": anonymous_path_sha,
        "predictions": shadow["predictions"],
        "no_2027": True,
        "primary_validation_untouched": True,
        "original_2027_protocol_preserved": True,
        "no_bet": "NO BET",
        "note": PATH_NOTE,
    }
    path_archive_sha = sha_bytes(canonical_bytes(expected_path_archive))
    audit.check("path_archive.independent_archive_equals_record",
                pa.get("archive") == expected_path_archive and
                pa.get("archive_sha256") == path_archive_sha,
                {"computed_sha": path_archive_sha, "record_sha": pa.get("archive_sha256")})
    expected_path_binding = {
        "version": PATH_BINDING_VERSION,
        "purpose": PATH_PURPOSE,
        "status": "NO BET",
        "season": 2026,
        "week": 16,
        "archive_sha256": path_archive_sha,
        "path_shadow_sha256": shadow_sha,
        "source_lock_sha256": lock_sha,
        "evidence_manifest_sha256": manifest_digest,
        "game_ids": game_ids,
        "game_count": 16,
        "game_ids_sha256": path_ids_sha,
        "model_versions": [path_model_version],
        "model_versions_sha256": anonymous_path_sha,
        "synthetic_only": False,
        "separate_research_archive": True,
        "separate_from_locked_ats34_archive": True,
        "included_in_locked_ats34_archive_rows": False,
        "included_in_grading": False,
        "graded": False,
        "no_2027": True,
        "primary_2027_protocol_preserved": True,
        "research_only": True,
        "no_bet": "NO BET",
    }
    path_binding_sha = sha_bytes(canonical_bytes(expected_path_binding))
    audit.check("path_archive.independent_binding_equals_record",
                pa.get("binding") == expected_path_binding and
                pa.get("binding_sha256") == path_binding_sha,
                {"computed_sha": path_binding_sha, "record_sha": pa.get("binding_sha256")})
    audit.check("path_archive.published_and_verified_links",
                path_published.get("archive_sha256") == path_archive_sha and
                path_published.get("binding_sha256") == path_binding_sha and
                path_published.get("bundle_sha256") == pts.get("bundle_sha256") and
                path_published.get("path_shadow_sha256") == shadow_sha and
                path_published.get("included_in_grading") is False and
                path_published.get("path_shadow_graded") is False and
                path_verified.get("archive_sha256") == path_archive_sha and
                path_verified.get("binding_sha256") == path_binding_sha and
                path_verified.get("included_in_grading") is False and
                path_verified.get("graded") is False)
    # Verify Path receipts using the independently recomputed binding digest.
    for i, rec in enumerate(path_receipts):
        label = f"path_{i}_{rec.get('authority_id')}"
        verify_receipt(audit, f"receipt.path.{i}.{rec.get('authority_id')}", rec,
                       path_binding_sha, PATH_PURPOSE, roots, receipt_root / label, label)
    # Recompute Path custody summary exactly as the protocol does.
    path_derived_custody_receipts = [{
        "anchor_root_der_sha256": r.get("anchor_root_der_sha256"),
        "authority_id": r.get("authority_id"),
        "endpoint": r.get("endpoint"),
        "gen_time_utc": r.get("gen_time_utc"),
        "operator": r.get("operator"),
        "response_sha256": r.get("response_sha256"),
        "serial": r.get("serial"),
        "signer_cert_der_sha256": r.get("signer_cert_der_sha256"),
    } for r in path_receipts]
    path_custody_expected = {
        "version": "ats37-path-timestamp-custody-1.0",
        "verified": True,
        "purpose": PATH_PURPOSE,
        "independent_timestamp_proof": True,
        "independent_human_evidence_review": False,
        "human_evidence_review_status": "NOT_PERFORMED",
        "distinct_authorities": 2,
        "distinct_operators": 2,
        "receipt_count": 2,
        "binding_sha256": path_binding_sha,
        "not_before_utc": lock["locked_at_utc"],
        "cutoff_utc": CUTOFF,
        "receipts": path_derived_custody_receipts,
        "note": ("Independent RFC3161 timestamp proof for the separate Path research "
                 "archive only. Not human evidence review and not a graded prediction."),
    }
    audit.check("path_timestamps.identity_digest_and_custody",
                pts.get("version") == PATH_BUNDLE_VERSION and pts.get("purpose") == PATH_PURPOSE and
                pts.get("archive_sha256") == path_archive_sha and
                pts.get("binding_sha256") == path_binding_sha and
                pts.get("season") == 2026 and pts.get("week") == 16 and
                pts.get("independent_timestamp_proof") is True and
                pts.get("independent_human_evidence_review") is False and
                pts.get("human_evidence_review_status") == "NOT_PERFORMED" and
                pts.get("no_bet") == "NO BET" and pts.get("custody") == path_custody_expected,
                {"custody_equal": pts.get("custody") == path_custody_expected})
    path_bundle_sha = pts.get("bundle_sha256")
    pbody = {k: v for k, v in pts.items() if k != "bundle_sha256"}
    audit.check("path_timestamps.bundle_digest", sha_bytes(canonical_bytes(pbody)) == path_bundle_sha,
                {"computed": sha_bytes(canonical_bytes(pbody)), "stored": path_bundle_sha})
    audit.check("path_timestamps.raw_is_pretty_json",
                pts_raw.decode() == json.dumps(pts, indent=2, sort_keys=True) + "\n")
    audit.check("path_timestamps.published_and_verified_links",
                path_published.get("bundle_sha256") == path_bundle_sha and
                path_verified.get("timestamp_custody", {}).get("bundle_sha256") == path_bundle_sha and
                path_verified.get("timestamp_custody", {}).get("archive_sha256") == path_archive_sha and
                path_verified.get("timestamp_custody", {}).get("binding_sha256") == path_binding_sha)
    audit.check("path_archive.no_bet_and_not_graded_fields",
                path_verified.get("no_bet") == "NO BET" and
                path_verified.get("no_2027") is True and
                path_verified.get("included_in_grading") is False and
                path_verified.get("graded") is False and
                path_verified.get("original_2027_protocol_preserved") is True)
    details["path_archive"] = {
        "path_archive_sha256": path_archive_sha,
        "path_binding_sha256": path_binding_sha,
        "path_timestamps_bundle_sha256": path_bundle_sha,
        "source_lock_sha256": lock_sha,
        "receipt_authorities": [r.get("authority_id") for r in path_receipts],
    }

    # Remote refs and reservation documents.
    remote_refs, reservation_docs = fetch_git_refs(audit, args.remote)
    details["remote_refs"] = remote_refs
    if "primary" in reservation_docs:
        rd = reservation_docs["primary"]["reservation"]
        audit.check("remote.primary_reservation_matches_bundle",
                    rd == published["written"]["reservation"] and rd == ts.get("reservation"))
        audit.check("remote.primary_reservation_fields",
                    rd.get("reservation_sha256") == "8b6ad1905e7fe56d6bb4904ef09d8b36bccfd5f1eb1f8fd0d1202ce7a5ace4c8" and
                    rd.get("lock_sha256") == lock_sha and rd.get("no_bet") == "NO BET" and
                    rd.get("research_only") is True and rd.get("holder") == "ats37-week16-primary" and
                    rd.get("reserved_at_utc") == RESERVED_AT and rd.get("metadata") == {
                        "binding_sha256": binding_sha, "path_shadow_sha256": shadow_sha})
        details["reservation_primary"] = {
            "commit": reservation_docs["primary"]["commit"],
            "reservation_sha256": rd.get("reservation_sha256"),
            "reservation_file_sha256": reservation_docs["primary"]["reservation_file_sha256"],
        }
    if "path" in reservation_docs:
        rd = reservation_docs["path"]["reservation"]
        audit.check("remote.path_reservation_matches_bundle", rd == pts.get("reservation"))
        audit.check("remote.path_reservation_fields",
                    rd.get("lock_sha256") == path_binding_sha and
                    rd.get("no_bet") == "NO BET" and rd.get("research_only") is True and
                    rd.get("holder") == "ats37-path-week16" and rd.get("metadata") == {
                        "archive_sha256": path_archive_sha,
                        "path_shadow_sha256": shadow_sha,
                        "purpose": PATH_PURPOSE,
                        "separate_research_archive": True,
                        "synthetic_only": False})
        details["reservation_path"] = {
            "commit": reservation_docs["path"]["commit"],
            "reservation_sha256": rd.get("reservation_sha256"),
            "reservation_file_sha256": reservation_docs["path"]["reservation_file_sha256"],
        }

    # Weeks 17-18 schedule coverage investigation.
    prod_sched_path = live_repo / "data/nfl-schedule.json"
    prod_sha = sha_file(prod_sched_path)
    prod_git_sha = sha_bytes(run(["git", "-C", str(live_repo), "show",
                                  f"{LIVE_COMMIT}:data/nfl-schedule.json"], check=True).stdout)
    prod_sched = load_json(prod_sched_path)
    prod_weeks = sorted({int(w["week"]) for w in prod_sched.get("weeks", [])})
    audit.check("schedule.production_file_unmodified",
                prod_sha == prod_git_sha and prod_sha == "cb16f1dd12ca0b1989b8573b2170680179d132eb54368d53c32898bea95f9351" and
                run(["git", "-C", str(live_repo), "status", "--porcelain", "--", "data/nfl-schedule.json"],
                    check=True).stdout.strip() == b"")
    audit.check("schedule.production_weeks_only_15_16", prod_weeks == [15, 16], prod_weeks)
    audit.check("schedule.coverage_snapshot_weeks_missing_17_18",
                schedule_cov.get("schedule_snapshot_weeks_present") == [15, 16] and
                schedule_cov.get("schedule_snapshot_missing_weeks") == [17, 18] and
                schedule_cov.get("production_schedule_modified") is False and
                schedule_cov.get("isolated_coverage_prepared") is True and
                schedule_cov.get("no_2027_season_rows") is True and schedule_cov.get("no_bet") == "NO BET")
    audit.check("schedule.readiness_coverage_fields",
                readiness.get("schedule_coverage", {}).get("production_schedule_modified") is False and
                readiness.get("schedule_coverage", {}).get("isolated_week17_18_prepared") is True and
                readiness.get("schedule_coverage", {}).get("total_games") == 48)
    late_sha = schedule_cov.get("week17", {}).get("source_record_sha256")
    late_cap_match = [c for c in capture_rows if c.get("record_sha256") == late_sha]
    audit.check("schedule.late_nfldata_capture_link",
                len(late_cap_match) == 1 and late_cap_match[0].get("source_id") == "nfldata_games_raw" and
                late_cap_match[0].get("sha256") == "1c39c370bbccc067995f96afff6c0c52c4b9938c02fcf67de0bb5b4be8e696a8" and
                schedule_cov.get("week17", {}).get("source_record_sha256") ==
                schedule_cov.get("week18", {}).get("source_record_sha256") == late_sha and
                schedule_cov.get("week17", {}).get("source_retrieved_at_utc") ==
                late_cap_match[0].get("retrieved_at_utc") if late_cap_match else False)
    raw_snapshot_path = package / "artifacts/store" / late_cap_match[0]["snapshot_path"] if late_cap_match else None
    raw_snapshot = raw_snapshot_path.read_bytes() if raw_snapshot_path and raw_snapshot_path.exists() else b""
    audit.check("schedule.late_snapshot_sha_matches_bound_capture",
                bool(late_cap_match) and
                sha_bytes(raw_snapshot) == late_cap_match[0].get("sha256") ==
                "1c39c370bbccc067995f96afff6c0c52c4b9938c02fcf67de0bb5b4be8e696a8" and
                sha_bytes(raw_snapshot) == ms["late"]["sha256"],
                {"computed": sha_bytes(raw_snapshot), "capture_record_sha": late_sha})
    rows_all = read_csv_rows(raw_snapshot_path) if raw_snapshot_path and raw_snapshot_path.exists() else []
    audit.check("schedule.raw_has_no_2027_season_rows",
                not any(r.get("season") == "2027" for r in rows_all),
                sum(1 for r in rows_all if r.get("season") == "2027"))
    week_info = {}
    for wk in (16, 17, 18):
        wk_rows = [r for r in rows_all if r.get("season") == "2026" and r.get("week") == str(wk)
                   and r.get("game_type") == "REG"]
        gids = [r.get("game_id") for r in wk_rows]
        espns = [str(r.get("espn", "")).strip() for r in wk_rows]
        teams = {t for r in wk_rows for t in (r.get("away_team"), r.get("home_team"))}
        ids_valid = all(gid == f"2026_{wk:02d}_{r.get('away_team')}_{r.get('home_team')}"
                        for gid, r in zip(gids, wk_rows))
        espn_valid = all(e.isdigit() for e in espns)
        kick_by_id = {}
        for r in wk_rows:
            local = datetime.fromisoformat(r["gameday"] + "T" + r["gametime"]).replace(tzinfo=ET)
            kick_by_id[r["game_id"]] = zulu(local.astimezone(timezone.utc))
        cov_week = schedule_cov.get(f"week{wk}", {})
        cov_games = {g["game_id"]: g for g in cov_week.get("games", [])}
        cov_kick_ok = set(cov_games) == set(kick_by_id) and all(
            cov_games[g]["kickoff_utc"] == kick_by_id[g] for g in cov_games)
        # Verify non-market metadata fields from raw CSV against coverage rows.
        raw_by_id = {r["game_id"]: r for r in wk_rows}
        meta_ok = set(cov_games) == set(raw_by_id) and all(
            cov_games[g].get("away") == raw_by_id[g].get("away_team") and
            cov_games[g].get("home") == raw_by_id[g].get("home_team") and
            cov_games[g].get("espn_id") == str(raw_by_id[g].get("espn")) and
            cov_games[g].get("gameday") == raw_by_id[g].get("gameday") and
            cov_games[g].get("gametime_et") == raw_by_id[g].get("gametime")
            for g in cov_games)
        dates = sorted({r.get("gameday") for r in wk_rows if r.get("gameday")})
        week_info[f"week{wk}"] = {
            "games": len(wk_rows),
            "unique_game_ids": len(set(gids)),
            "unique_espn_ids": len(set(espns)),
            "teams": len(teams),
            "game_ids_valid": ids_valid,
            "espn_ids_valid": espn_valid,
            "kickoff_first_utc": min(kick_by_id.values()) if kick_by_id else None,
            "kickoff_last_utc": max(kick_by_id.values()) if kick_by_id else None,
            "first_kickoff_utc_matches_coverage": cov_week.get("first_kickoff_utc") == (min(kick_by_id.values()) if kick_by_id else None),
            "last_kickoff_utc_matches_coverage": cov_week.get("last_kickoff_utc") == (max(kick_by_id.values()) if kick_by_id else None),
            "gamedays": dates,
            "coverage_games_match": set(cov_games) == set(raw_by_id),
            "coverage_kickoffs_match": cov_kick_ok,
            "coverage_metadata_match": meta_ok,
            "coverage_source_record_matches": cov_week.get("source_record_sha256") == late_sha,
            "coverage_market_fields_populated_count": sum(
                1 for g in cov_games.values() if g.get("market_fields_populated")),
        }
        audit.check(f"schedule.week{wk}.independent_raw_coverage",
                    len(wk_rows) == 16 and len(set(gids)) == 16 and len(set(espns)) == 16 and
                    len(teams) == 32 and ids_valid and espn_valid and
                    cov_kick_ok and meta_ok and len(cov_games) == 16 and
                    cov_week.get("source_record_sha256") == late_sha and
                    cov_week.get("teams_count") == 32 and cov_week.get("game_count") == 16 and
                    cov_week.get("first_kickoff_utc") == (min(kick_by_id.values()) if kick_by_id else None) and
                    cov_week.get("last_kickoff_utc") == (max(kick_by_id.values()) if kick_by_id else None))
    all_rows3 = [r for r in rows_all if r.get("season") == "2026"
                 and r.get("week") in ("16", "17", "18") and r.get("game_type") == "REG"]
    all_ids3 = [r.get("game_id") for r in all_rows3]
    all_espn3 = [str(r.get("espn", "")).strip() for r in all_rows3]
    audit.check("schedule.cross_week_48_unique",
                len(all_ids3) == 48 and len(set(all_ids3)) == 48 and len(set(all_espn3)) == 48)
    audit.check("schedule.week16_verified_against_production_schedule",
                schedule_cov.get("week16", {}).get("verified_against_schedule") is True)
    team_abbr = {
        "Arizona Cardinals": "ARI", "Atlanta Falcons": "ATL", "Baltimore Ravens": "BAL",
        "Buffalo Bills": "BUF", "Carolina Panthers": "CAR", "Chicago Bears": "CHI",
        "Cincinnati Bengals": "CIN", "Cleveland Browns": "CLE", "Dallas Cowboys": "DAL",
        "Denver Broncos": "DEN", "Detroit Lions": "DET", "Green Bay Packers": "GB",
        "Houston Texans": "HOU", "Indianapolis Colts": "IND", "Jacksonville Jaguars": "JAX",
        "Kansas City Chiefs": "KC", "Las Vegas Raiders": "LV", "Los Angeles Chargers": "LAC",
        "Los Angeles Rams": "LA", "Miami Dolphins": "MIA", "Minnesota Vikings": "MIN",
        "New England Patriots": "NE", "New Orleans Saints": "NO", "New York Giants": "NYG",
        "New York Jets": "NYJ", "Philadelphia Eagles": "PHI", "Pittsburgh Steelers": "PIT",
        "San Francisco 49ers": "SF", "Seattle Seahawks": "SEA", "Tampa Bay Buccaneers": "TB",
        "Tennessee Titans": "TEN", "Washington Commanders": "WAS",
    }
    try:
        prod_w16 = next(w for w in prod_sched["weeks"] if w["week"] == 16)
        prod_gids = sorted(f"2026_16_{team_abbr[g['away']]}_{team_abbr[g['home']]}" for g in prod_w16["games"])
        audit.check("schedule.production_week16_ids_match_coverage",
                    prod_gids == sorted(schedule_cov["week16"]["game_ids"]))
    except Exception as exc:
        audit.check("schedule.production_week16_compare", False, str(exc))
    details["schedule_investigation"] = {
        "production_schedule_sha256": prod_sha,
        "production_schedule_weeks_present": prod_weeks,
        "production_schedule_modified": False,
        "late_snapshot_sha256": sha_bytes(raw_snapshot),
        "late_capture_record_sha256": late_cap_match[0]["record_sha256"] if late_cap_match else None,
        "late_capture_retrieved_at_utc": late_cap_match[0]["retrieved_at_utc"] if late_cap_match else None,
        "weeks": week_info,
        "isolated_only": True,
        "calendar_2027_but_season_2026": True,
    }

    # Feature and historical-game reproduction artifacts.
    repro_rows = repro_dir / "reviewed_feature_rows.json"
    repro_prov = repro_dir / "feature_provenance.json"
    if repro_rows.exists() and repro_prov.exists():
        audit.check("reproduction.feature_rows_byte_match",
                    repro_rows.read_bytes() == (package / "artifacts/work/reviewed_feature_rows.json").read_bytes(),
                    {"regenerated_sha": sha_file(repro_rows),
                     "package_sha": sha_file(package / "artifacts/work/reviewed_feature_rows.json")})
        rp = load_json(repro_prov)
        field_checks = {
            "version": rp.get("version") == prov.get("version"),
            "development_commit": rp.get("development_commit") == prov.get("development_commit"),
            "locked_pipeline_code_sha256": rp.get("locked_pipeline_code_sha256") == prov.get("locked_pipeline_code_sha256"),
            "raw_stats": rp.get("raw_stats") == prov.get("raw_stats"),
            "games": rp.get("games") == prov.get("games"),
            "flags": rp.get("flags") == prov.get("flags"),
            "feature_rows_sha256": rp.get("feature_rows_sha256") == prov.get("feature_rows_sha256"),
            "market_snapshot_hashes_and_commit_meta": all(
                rp.get("market_snapshots", {}).get(k, {}).get("sha256") ==
                prov.get("market_snapshots", {}).get(k, {}).get("sha256")
                for k in ("monday", "early", "late")) and all(
                rp.get("market_snapshots", {}).get(k, {}).get("commit_sha") ==
                prov.get("market_snapshots", {}).get(k, {}).get("commit_sha") and
                rp.get("market_snapshots", {}).get(k, {}).get("commit_time_utc") ==
                prov.get("market_snapshots", {}).get(k, {}).get("commit_time_utc")
                for k in ("monday", "early")),
        }
        audit.check("reproduction.feature_provenance_matches_package", all(field_checks.values()), field_checks)
        audit.check("reproduction.feature_rows_hash",
                    sha_file(repro_rows) == "5d177de4199e57d34d3fe15339706e5c907508c48960466d557612f9ee2a077c")
        repro29 = repro_dir / "cwd/scratch/ats37_week16_provenance/locked_week14_reproduction.json"
        pkg29 = package / "artifacts/provenance/locked_week14_reproduction.json"
        if not repro29.exists():
            repro29 = WORKSPACE / "scratch/ats38_repro_provenance/locked_week14_reproduction.json"
        if repro29.exists() and pkg29.exists():
            r29, p29 = load_json(repro29), load_json(pkg29)
            audit.check("reproduction.locked_week14_file_equal", r29 == p29)
            audit.check("reproduction.29_historical_games_passed",
                        r29.get("all_passed") is True and r29.get("game_count") == 29 and
                        r29.get("weeks_game_counts") == {"2026_13": 14, "2026_14": 15} and
                        r29.get("checks") == {"agreement": True, "disruption": True,
                                              "qb_pass_epa_diff": True, "rest_diff": True, "trenches": True})
        for label, fname, csha in [
            ("monday", "nfldata_monday_games_live.csv", "1b080b44d5725665756d4207b87be7b4c2340f90"),
            ("early", "nfldata_early_games_live.csv", "6f9ff65cbbaf5989934c172d58d3b6d5ebe29cc2"),
        ]:
            fresh = WORKSPACE / "scratch/ats38_audit" / fname
            pkg_csv = package / "artifacts/provenance" / (
                f"nfldata_games_monday_{csha}.csv" if label == "monday"
                else f"nfldata_games_early_{csha}.csv")
            audit.check(f"reproduction.{label}_remote_raw_csv_matches_package",
                        fresh.exists() and pkg_csv.exists() and fresh.read_bytes() == pkg_csv.read_bytes())
    else:
        audit.check("reproduction.feature_repro_artifacts_present", False, str(repro_dir))

    # Packaging completeness and portability findings.
    omitted = [fname for fname in ("nfldata_monday_commit.json", "nfldata_early_commit.json")
               if not (package / "artifacts/provenance" / fname).exists()]
    abs_paths = []
    for label, info in ms.items():
        if str(info.get("path", "")).startswith("/"):
            abs_paths.append(info.get("path"))
    details["packaging"] = {
        "omitted_commit_metadata": omitted,
        "absolute_workspace_paths_in_provenance": len(abs_paths),
        "absolute_workspace_paths_sample": abs_paths[:2],
        "note": ("build_week16_features.py needs nfldata_monday_commit.json and nfldata_early_commit.json, "
                 "which are not in the committed package. Provenance also stores original workspace absolute "
                 "paths for market snapshot files. Independent reproduction used fresh GitHub commit API "
                 "metadata wrapped as meta files, the packaged raw CSVs, packaged raw_stats, and isolated "
                 "copies of the packaged builder/validator."),
        "workspace_metadata_verified_against_fresh_api": {
            "monday_commit": "1b080b44d5725665756d4207b87be7b4c2340f90",
            "monday_commit_time_utc": "2026-12-21T15:45:19Z",
            "early_commit": "6f9ff65cbbaf5989934c172d58d3b6d5ebe29cc2",
            "early_commit_time_utc": "2026-12-22T14:45:19Z",
        },
    }

    summary = audit.summary()
    result = {
        "version": "ats38-independent-audit-1.0",
        "audited_commit": LIVE_COMMIT,
        "dev_commit": DEV_COMMIT,
        "audit_time_utc": zulu(datetime.now(timezone.utc)),
        "package_root": str(package),
        "summary": summary,
        "checks": audit.checks,
        "details": details,
        "findings": {
            "human_review_conflict": {
                "WEEK16_RUNBOOK": "ats37/WEEK16_RUNBOOK.md:137 'human review absent: stop'",
                "PROTOCOL": "ats37/PROTOCOL.md:54 human evidence review status NOT_PERFORMED",
                "operational": "ats37/operational.py:182-185 requires independent_human_evidence_review False and status NOT_PERFORMED; lines 199-200 reject other claims",
                "evidence": ("Live bundles explicitly record independent_human_evidence_review=false and "
                             "human_evidence_review_status=NOT_PERFORMED while also carrying independent timestamp "
                             "proof; the runbook stop instruction is not enforced by the timestamp operator."),
                "status": "CONFIRMED CONFLICT, POLICY CHOICE REQUIRES USER APPROVAL",
            },
            "packaging_gap": {"status": "CONFIRMED NON-ARCHIVE PACKAGING GAP", "detail": details["packaging"]},
            "weeks_17_18": {
                "status": "ISOLATED COVERAGE PREPARED; PRODUCTION SCHEDULE UNCHANGED",
                "detail": details["schedule_investigation"],
            },
        },
    }
    Path(args.out).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps({
        "result_file": args.out,
        "summary": summary,
        "details": {
            "binding": details["binding"],
            "roots": details["roots"],
            "remote_refs": details["remote_refs"],
            "schedule": details["schedule_investigation"],
            "path_archive": details["path_archive"],
        },
    }, indent=2, sort_keys=True))
    return 0 if summary["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
