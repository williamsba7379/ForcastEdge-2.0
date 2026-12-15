#!/usr/bin/env python3
"""Off-site content-addressed archive mirror. Standard library only.

Purpose: keep sealed cards outside the Supabase database and the primary
application host. The store is write-once by content hash, with an append-only
JSON Lines ledger. A duplicate store verifies the existing bytes. Corruption
or a missing ledger entry is reported and blocks restore.

This module does not prove provider-loss recovery by itself. Run it on a
separate host or storage account, then test restore from a clean machine.
"""
import argparse
import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re

SHA_RE = re.compile(r"^[0-9a-f]{64}$")


class MirrorError(ValueError):
    pass


class MirrorCorruption(MirrorError):
    pass


class MirrorConflict(MirrorError):
    pass


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _utcnow(now=None):
    if now is None:
        return dt.datetime.now(dt.timezone.utc).isoformat()
    if isinstance(now, str):
        return now
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    return now.astimezone(dt.timezone.utc).isoformat()


@contextlib.contextmanager
def _lock(root):
    root.mkdir(parents=True, exist_ok=True)
    lock_path = root / ".lock"
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _fsync_dir(path):
    try:
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def _ledger_entries(root):
    ledger = root / "ledger.jsonl"
    entries = []
    errors = []
    if not ledger.exists():
        return entries, errors
    for number, line in enumerate(ledger.read_text().splitlines(), 1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            errors.append(f"ledger line {number}: invalid JSON")
            continue
        if not isinstance(item, dict) or not SHA_RE.match(str(item.get("sha256", ""))):
            errors.append(f"ledger line {number}: invalid sha256")
            continue
        entries.append(item)
    return entries, errors


def _append_ledger(root, entry):
    ledger = root / "ledger.jsonl"
    line = (json.dumps(entry, sort_keys=True, separators=(",", ":")) + "\n").encode()
    fd = os.open(ledger, os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
    try:
        os.write(fd, line)
        os.fsync(fd)
    finally:
        os.close(fd)
    _fsync_dir(root)


def store(root, data, source="unknown", metadata=None, now=None):
    """Store bytes once. Return digest and duplicate flag. Raise on corruption."""
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("Archive mirror stores bytes")
    data = bytes(data)
    digest = sha256_bytes(data)
    root = Path(root)
    blobs = root / "blobs"
    blobs.mkdir(parents=True, exist_ok=True)
    blob_path = blobs / (digest + ".bin")
    with _lock(root):
        duplicate = blob_path.exists()
        if duplicate:
            existing = blob_path.read_bytes()
            if sha256_bytes(existing) != digest:
                raise MirrorCorruption("Existing blob does not match its digest: " + digest)
        else:
            temp = blobs / ("." + digest + "." + str(os.getpid()) + ".tmp")
            fd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                try:
                    os.link(temp, blob_path)
                except FileExistsError:
                    duplicate = True
            finally:
                if temp.exists():
                    temp.unlink()
            _fsync_dir(blobs)
        entries, errors = _ledger_entries(root)
        if errors:
            raise MirrorCorruption("Ledger is corrupt: " + "; ".join(errors))
        if not any(item.get("sha256") == digest for item in entries):
            _append_ledger(root, {
                "sha256": digest,
                "bytes": len(data),
                "storedAt": _utcnow(now),
                "source": source,
                "metadata": metadata or {},
            })
    return {"sha256": digest, "bytes": len(data), "path": str(blob_path),
            "duplicate": duplicate, "ledger": str(root / "ledger.jsonl")}


def verify(root):
    """Verify every ledger entry and every blob. Return a report, never raise."""
    root = Path(root)
    blobs = root / "blobs"
    errors = []
    entries, ledger_errors = _ledger_entries(root)
    errors.extend(ledger_errors)
    ledger_shas = {}
    for item in entries:
        digest = item["sha256"]
        if digest in ledger_shas:
            errors.append("duplicate ledger entry: " + digest)
        ledger_shas[digest] = item
        blob = blobs / (digest + ".bin")
        if not blob.exists():
            errors.append("missing blob for ledger entry: " + digest)
            continue
        try:
            actual = sha256_bytes(blob.read_bytes())
        except OSError as exc:
            errors.append("unreadable blob " + digest + ": " + str(exc))
            continue
        if actual != digest:
            errors.append("corrupt blob: " + digest)
    if blobs.exists():
        for blob in sorted(blobs.iterdir()):
            if not blob.is_file():
                continue
            name = blob.name
            if not name.endswith(".bin"):
                errors.append("unexpected blob file: " + name)
                continue
            digest = name[:-4]
            if not SHA_RE.match(digest):
                errors.append("invalid blob name: " + name)
                continue
            if digest not in ledger_shas:
                errors.append("blob missing from ledger: " + digest)
                continue
            if sha256_bytes(blob.read_bytes()) != digest:
                errors.append("corrupt blob: " + digest)
    return {"ok": not errors, "blobs": len(list(blobs.glob("*.bin"))) if blobs.exists() else 0,
            "ledgerEntries": len(entries), "errors": errors,
            "checkedAt": dt.datetime.now(dt.timezone.utc).isoformat()}


def restore(root, digest, destination, overwrite=False):
    """Verify the mirror, then restore one blob to a local path."""
    root = Path(root)
    report = verify(root)
    if not report["ok"]:
        raise MirrorCorruption("Mirror verification failed: " + "; ".join(report["errors"]))
    if not SHA_RE.match(str(digest)):
        raise MirrorError("Invalid digest")
    blob = root / "blobs" / (digest + ".bin")
    if not blob.exists():
        raise MirrorError("Blob not found: " + digest)
    data = blob.read_bytes()
    if sha256_bytes(data) != digest:
        raise MirrorCorruption("Blob changed during restore: " + digest)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        if destination.read_bytes() == data:
            return {"restored": str(destination), "sha256": digest, "duplicate": True}
        if not overwrite:
            raise MirrorConflict("Destination exists with different bytes: " + str(destination))
    temp = destination.with_name("." + destination.name + ".restore.tmp")
    with open(temp, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, destination)
    return {"restored": str(destination), "sha256": digest, "bytes": len(data), "duplicate": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p_store = sub.add_parser("store")
    p_store.add_argument("--root", type=Path, required=True)
    p_store.add_argument("--file", type=Path, required=True)
    p_store.add_argument("--source", default="manual")
    p_verify = sub.add_parser("verify")
    p_verify.add_argument("--root", type=Path, required=True)
    p_restore = sub.add_parser("restore")
    p_restore.add_argument("--root", type=Path, required=True)
    p_restore.add_argument("--sha", required=True)
    p_restore.add_argument("--out", type=Path, required=True)
    p_restore.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "store":
        result = store(args.root, args.file.read_bytes(), source=args.source)
        print(json.dumps(result, sort_keys=True))
        return 0
    if args.command == "verify":
        report = verify(args.root)
        print(json.dumps(report, sort_keys=True))
        return 0 if report["ok"] else 1
    result = restore(args.root, args.sha, args.out, args.overwrite)
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
