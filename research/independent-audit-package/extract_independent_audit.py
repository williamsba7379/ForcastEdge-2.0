#!/usr/bin/env python3
"""Verify and extract the independent-audit bundle into the repository root."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import tarfile
from pathlib import Path


def main() -> int:
    here = Path(__file__).resolve().parent
    repo_root = here.parents[1]
    manifest = json.loads((here / "BUNDLE_MANIFEST.json").read_text(encoding="utf-8"))
    b64 = "".join((here / name).read_text(encoding="utf-8") for name in manifest["parts"])
    b64 = "".join(b64.split())
    b64_sha = hashlib.sha256(b64.encode("ascii")).hexdigest()
    if b64_sha != manifest["b64_sha256"]:
        raise SystemExit(f"base64 payload hash mismatch: {b64_sha}")
    archive = base64.b64decode(b64)
    archive_sha = hashlib.sha256(archive).hexdigest()
    if archive_sha != manifest["archive_sha256"]:
        raise SystemExit(f"archive hash mismatch: {archive_sha}")
    written = 0
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:xz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            rel = Path(member.name)
            if rel.is_absolute() or ".." in rel.parts:
                raise SystemExit(f"unsafe archive member: {member.name}")
            target = repo_root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            data = tf.extractfile(member).read()
            if not target.exists() or target.read_bytes() != data:
                target.write_bytes(data)
            written += 1
    if written != manifest["member_count"]:
        raise SystemExit(f"member count mismatch: {written} != {manifest['member_count']}")
    print(f"extracted {written} files to {repo_root}")
    print(f"archive_sha256={archive_sha}")
    print(f"b64_sha256={b64_sha}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
