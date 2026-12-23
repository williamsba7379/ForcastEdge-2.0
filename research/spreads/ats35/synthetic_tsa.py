"""Ephemeral OpenSSL test TSA and synthetic receipts for offline tests.

Clearly synthetic. These keys/certificates are generated in a temporary
directory and are not pinned production anchors and are not independent
custody of any real prediction. Used only to exercise cryptographic
verification and negative cases without network access.
"""
import hashlib
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from ats35 import tsa
from ats35.protocol import parse_utc, zulu

WARNING = "SYNTHETIC TEST TSA ONLY. NOT AN INDEPENDENT TIMESTAMP AUTHORITY."


def _run(args, **kw):
    proc = subprocess.run(args, capture_output=True, timeout=60, **kw)
    if proc.returncode != 0:
        raise RuntimeError("openssl failed: " + proc.stderr.decode("utf-8", "replace")[:300])
    return proc


class SyntheticTSA:
    def __init__(self, authority_id, operator, endpoint="https://synthetic.invalid/tsr",
                 directory=None):
        self.authority_id = authority_id
        self.operator = operator
        self.endpoint = endpoint
        self._td = None
        if directory is None:
            self._td = tempfile.TemporaryDirectory()
            directory = self._td.name
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.ca_cert = self.dir / "ca.crt"
        self.ca_key = self.dir / "ca.key"
        self.tsa_cert = self.dir / "tsa.crt"
        self.tsa_key = self.dir / "tsa.key"
        self.config = self.dir / "tsa.cnf"
        self._build()
        raw = self.ca_cert.read_bytes()
        der = _run(["openssl", "x509", "-in", str(self.ca_cert), "-outform", "DER"]).stdout
        self.anchor = dict(
            authority_id=authority_id,
            operator=operator,
            endpoint=endpoint,
            ca_path=str(self.ca_cert),
            ca_file_sha256=hashlib.sha256(raw).hexdigest(),
            root_der_sha256=hashlib.sha256(der).hexdigest(),
        )

    def _build(self):
        d = str(self.dir)
        _run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
              "-keyout", str(self.ca_key), "-out", str(self.ca_cert), "-days", "3650",
              "-subj", "/CN=ATS35 Synthetic Test Root CA",
              "-addext", "basicConstraints=critical,CA:TRUE",
              "-addext", "keyUsage=critical,keyCertSign,cRLSign"])
        csr = self.dir / "tsa.csr"
        _run(["openssl", "req", "-new", "-newkey", "rsa:2048", "-nodes",
              "-keyout", str(self.tsa_key), "-out", str(csr),
              "-subj", "/CN=ATS35 Synthetic Test TSA " + self.authority_id])
        ext = self.dir / "ext.cnf"
        ext.write_text("[tsa_ext]\nbasicConstraints=critical,CA:FALSE\n"
                       "keyUsage=critical,digitalSignature\n"
                       "extendedKeyUsage=critical,timeStamping\n")
        _run(["openssl", "x509", "-req", "-in", str(csr), "-CA", str(self.ca_cert),
              "-CAkey", str(self.ca_key), "-CAcreateserial", "-out", str(self.tsa_cert),
              "-days", "3650", "-extfile", str(ext), "-extensions", "tsa_ext"])
        (self.dir / "tsaserial").write_text("01\n")
        self.config.write_text(
            "[ tsa ]\ndefault_tsa = tsa_config1\n[ tsa_config1 ]\n"
            f"dir = {d}\nserial = $dir/tsaserial\n"
            f"crypto_device = builtin\n"
            f"signer_cert = $dir/tsa.crt\ncerts = $dir/ca.crt\nsigner_key = $dir/tsa.key\n"
            "signer_digest = sha256\ndefault_policy = 1.2.3.4.1\n"
            "other_policies = 1.2.3.4.5.6\ndigests = sha256\n"
            "accuracy = secs:1, millisecs:500, microsecs:100\n"
            "clock_precision_digits = 0\nordering = yes\ntsa_name = yes\n"
            "ess_cert_id_chain = no\ness_cert_id_alg = sha256\n")

    def close(self):
        if self._td is not None:
            self._td.cleanup()
            self._td = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def anchors(self):
        return {self.authority_id: self.anchor}

    def sign_query(self, query_bytes):
        q = self.dir / "query.tsq"
        out = self.dir / "reply.tsr"
        q.write_bytes(query_bytes)
        if out.exists():
            out.unlink()
        proc = _run(["openssl", "ts", "-reply", "-config", str(self.config),
                     "-section", "tsa_config1", "-queryfile", str(q), "-out", str(out)])
        if not out.exists():
            raise RuntimeError("synthetic TSA did not create reply")
        return out.read_bytes()

    def make_receipt(self, binding_sha256, not_before_utc, cutoff_utc,
                     purpose="PROSPECTIVE_PREDICTION_LOCK", now_utc=None):
        query, _ = tsa.build_query(binding_sha256)
        reply = self.sign_query(query)
        now = parse_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
        meta = tsa.verify_reply(
            self.authority_id, query, reply, binding_sha256,
            not_before_utc, cutoff_utc, self.anchors(), now_utc=now, enforce_time=True)
        return tsa.make_receipt(
            self.authority_id, query, reply, meta,
            now_utc or zulu(now), now_utc or zulu(now), binding_sha256, purpose,
            http_status=200, endpoint=self.endpoint)


def fresh_receipt(synth, binding_sha256, purpose="PROSPECTIVE_PREDICTION_LOCK",
                  not_before_utc=None, cutoff_utc=None, now_utc=None):
    explicit = parse_utc(now_utc) if now_utc is not None else None
    now = explicit if explicit is not None else datetime.now(timezone.utc)
    nb = parse_utc(not_before_utc) if not_before_utc else now.replace(microsecond=0)
    cut = parse_utc(cutoff_utc) if cutoff_utc else now.replace(microsecond=0) + \
        __import__("datetime").timedelta(minutes=10)
    # Synthetic TSA genTime has second precision. Allow one second before now.
    nb = min(nb, now.replace(microsecond=0))
    query, _ = tsa.build_query(binding_sha256)
    reply = synth.sign_query(query)
    actual_after_sign = datetime.now(timezone.utc)
    verify_now = (max(explicit, actual_after_sign) if explicit is not None
                  else actual_after_sign)
    meta = tsa.verify_reply(
        synth.authority_id, query, reply, binding_sha256,
        nb - __import__("datetime").timedelta(seconds=1), cut,
        synth.anchors(), now_utc=verify_now, enforce_time=True)
    requested = explicit if explicit is not None else actual_after_sign
    retrieved = (max(explicit, actual_after_sign) if explicit is not None
                 else actual_after_sign)
    gen_dt = parse_utc(meta["gen_time_utc"])
    if retrieved < gen_dt:
        retrieved = gen_dt
    if requested > retrieved:
        requested = retrieved
    return tsa.make_receipt(
        synth.authority_id, query, reply, meta,
        zulu(requested), zulu(retrieved), binding_sha256, purpose,
        http_status=200, endpoint=synth.endpoint)
