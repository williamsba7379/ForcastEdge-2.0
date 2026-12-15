#!/usr/bin/env python3
"""Replicate the content-addressed archive mirror to a second offline location.

The second copy is write-once for blobs and append-only for the ledger. It
never overwrites conflicting bytes. Run it on a different host, disk or
provider from the source mirror. This tool proves the copy bytes match; it
does not provision a new provider.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ops/nfl34"))
import archive_mirror  # noqa: E402


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _fsync_dir(path):
    try:
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def _lock(directory):
    directory.mkdir(parents=True, exist_ok=True)
    lock = directory / ".backup.lock"
    fd = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
    import fcntl
    fcntl.flock(fd, fcntl.LOCK_EX)
    return fd


def _files(root):
    root = Path(root)
    result = {}
    blobs = root / "blobs"
    if blobs.exists():
        for path in sorted(blobs.glob("*.bin")):
            data = path.read_bytes()
            result["blobs/" + path.name] = {"sha256": _sha(data), "bytes": len(data)}
    ledger = root / "ledger.jsonl"
    if ledger.exists():
        data = ledger.read_bytes()
        result["ledger.jsonl"] = {"sha256": _sha(data), "bytes": len(data)}
    return result


def _append_missing_ledger(source, destination):
    src = Path(source) / "ledger.jsonl"
    if not src.exists():
        return 0
    existing = set()
    dst = Path(destination) / "ledger.jsonl"
    if dst.exists():
        existing = set(line for line in dst.read_text().splitlines() if line.strip())
    added = 0
    with open(dst, "a", encoding="utf-8") as out:
        for line in src.read_text().splitlines():
            if not line.strip() or line in existing:
                continue
            out.write(line + "\n")
            existing.add(line)
            added += 1
        out.flush()
        os.fsync(out.fileno())
    if added:
        _fsync_dir(Path(destination))
    return added


def backup(source, destination, now=None):
    source, destination = Path(source), Path(destination)
    report = archive_mirror.verify(source)
    if not report["ok"]:
        raise ValueError("Source mirror failed verification: " + "; ".join(report["errors"]))
    copied = present = 0
    fd = _lock(destination)
    try:
        blobs = destination / "blobs"
        blobs.mkdir(parents=True, exist_ok=True)
        for path in sorted((source / "blobs").glob("*.bin")):
            data = path.read_bytes()
            digest = path.name[:-4]
            if _sha(data) != digest:
                raise ValueError("Source blob changed during backup: " + path.name)
            target = blobs / path.name
            if target.exists():
                if target.read_bytes() != data:
                    raise ValueError("Destination conflict for " + path.name)
                present += 1
                continue
            temp = blobs / ("." + path.name + "." + str(os.getpid()) + ".tmp")
            handle = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            try:
                with os.fdopen(handle, "wb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                try:
                    os.link(temp, target)
                    copied += 1
                except FileExistsError:
                    if target.read_bytes() != data:
                        raise ValueError("Destination conflict for " + path.name)
                    present += 1
            finally:
                if temp.exists():
                    temp.unlink()
        _fsync_dir(blobs)
        _append_missing_ledger(source, destination)
        checked = archive_mirror.verify(destination)
        if not checked["ok"]:
            raise ValueError("Destination failed verification: " + "; ".join(checked["errors"]))
        manifest = {"createdAt": (now or dt.datetime.now(dt.timezone.utc)).isoformat(),
                    "source": str(source), "files": _files(destination)}
        raw = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
        tmp = destination / ".MANIFEST.tmp"
        with open(tmp, "wb") as out:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, destination / "MANIFEST.json")
        _fsync_dir(destination)
        return {"ok": True, "copied": copied, "present": present,
                "blobs": checked["blobs"], "ledgerEntries": checked["ledgerEntries"],
                "manifestSHA256": _sha(raw)}
    finally:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def verify_backup(destination):
    destination = Path(destination)
    report = dict(archive_mirror.verify(destination))
    errors = list(report.get("errors", []))
    manifest_path = destination / "MANIFEST.json"
    if not manifest_path.exists():
        errors.append("missing MANIFEST.json")
    else:
        try:
            manifest = json.loads(manifest_path.read_text())
            expected = manifest.get("files")
            actual = _files(destination)
            if expected != actual:
                errors.append("manifest does not match destination files")
        except (ValueError, TypeError, KeyError) as exc:
            errors.append("invalid MANIFEST.json: " + str(exc))
    report["errors"] = errors
    report["ok"] = not errors
    return report


def restore(destination, digest, output, overwrite=False):
    report = verify_backup(destination)
    if not report["ok"]:
        raise ValueError("Backup verification failed: " + "; ".join(report["errors"]))
    return archive_mirror.restore(destination, digest, output, overwrite=overwrite)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p_backup = sub.add_parser("backup")
    p_backup.add_argument("--source", type=Path, required=True)
    p_backup.add_argument("--destination", type=Path, required=True)
    p_verify = sub.add_parser("verify")
    p_verify.add_argument("--destination", type=Path, required=True)
    p_restore = sub.add_parser("restore")
    p_restore.add_argument("--destination", type=Path, required=True)
    p_restore.add_argument("--sha", required=True)
    p_restore.add_argument("--out", type=Path, required=True)
    p_restore.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "backup":
        print(json.dumps(backup(args.source, args.destination), sort_keys=True))
        return 0
    if args.command == "verify":
        report = verify_backup(args.destination)
        print(json.dumps(report, sort_keys=True))
        return 0 if report["ok"] else 1
    print(json.dumps(restore(args.destination, args.sha, args.out, args.overwrite), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
