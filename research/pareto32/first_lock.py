"""Local first-attempt reservation. Never release or overwrite after failure."""
import os
from pathlib import Path
import json

def reserve(root, week, digest):
    if type(week) is not int or week not in (16,17,18):
        raise ValueError("invalid week")
    if len(digest)!=64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("invalid digest")
    root=Path(root)
    root.mkdir(parents=True, exist_ok=True)
    path=root/f"2026-week-{week}.json"
    data=json.dumps({"week":week,"digest":digest},sort_keys=True).encode()
    with path.open("xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    fd=os.open(root,os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    return path

def require(root,week,digest):
    path=Path(root)/f"2026-week-{week}.json"
    if json.loads(path.read_text())!={"week":week,"digest":digest}:
        raise ValueError("first-lock reservation mismatch")
    return path


def reserve_binding(root, week, attempt, digest):
    require(root, week, attempt)
    return reserve(Path(root)/"bindings", week, digest)

def require_binding(root, week, attempt, digest):
    require(root, week, attempt)
    return require(Path(root)/"bindings", week, digest)
