#!/usr/bin/env python3
"""Source snapshot hashing and fail-closed manifest verification.

The manifest format matches the Week 16 template:
source_id,team,game,evidence_type,source_url,source_published_utc,captured_utc,
snapshot_file,sha256,reviewer_id,reviewed_official,notes

Snapshot files stay in a dedicated directory. The manifest never contains
secrets. Every listed file hash is recomputed and unlisted files are rejected.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlsplit

HEADER = [
    "source_id", "team", "game", "evidence_type", "source_url",
    "source_published_utc", "captured_utc", "snapshot_file", "sha256",
    "reviewer_id", "reviewed_official", "notes",
]


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_time(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} is missing")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} is not an ISO timestamp: {value!r}") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{field} requires a timezone")
    return parsed.astimezone(timezone.utc)


def iso_z(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def valid_https_url(value: Any) -> bool:
    if not isinstance(value, str) or not value.startswith("https://") or any(c.isspace() for c in value):
        return False
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        parsed.port
    except ValueError:
        return False
    return (
        parsed.scheme == "https"
        and bool(parsed.netloc)
        and bool(host)
        and all(host.split("."))
        and any(c.isalnum() for c in host)
    )


def safe_relative(value: Any, field: str = "snapshot_file") -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} is missing")
    rel = value.strip()
    parts = Path(rel).parts
    if Path(rel).is_absolute() or not parts or any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"{field} must be a relative path inside the snapshot directory: {rel!r}")
    if "\\" in rel:
        raise ValueError(f"{field} must use forward slashes: {rel!r}")
    return rel


def bundle_hash(rows: Iterable[Dict[str, Any]]) -> str:
    """Deterministic hash over sorted (snapshot_file, sha256) pairs."""
    lines = [
        f"{safe_relative(row['snapshot_file'])}:{row['sha256'].strip().lower()}"
        for row in sorted(rows, key=lambda r: str(r["snapshot_file"]).strip())
    ]
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def validate_row(row: Dict[str, Any], snapshot_dir: Path, *,
                 window_start: Optional[datetime] = None,
                 cutoff: Optional[datetime] = None,
                 now: Optional[datetime] = None) -> Dict[str, Any]:
    if set(row) != set(HEADER):
        raise ValueError(f"manifest row has wrong columns: {sorted(row)}")
    if not str(row["source_id"]).strip():
        raise ValueError("source_id is blank")
    if not valid_https_url(row["source_url"]):
        raise ValueError(f"invalid source_url: {row['source_url']!r}")
    if not str(row["reviewer_id"]).strip():
        raise ValueError(f"{row['source_id']}: reviewer_id is blank")
    reviewed = str(row["reviewed_official"]).strip().lower()
    if reviewed not in ("true", "false"):
        raise ValueError(f"{row['source_id']}: reviewed_official must be true or false")
    rel = safe_relative(row["snapshot_file"])
    path = (snapshot_dir / rel).resolve()
    base = snapshot_dir.resolve()
    if base not in path.parents and path != base:
        raise ValueError(f"{row['source_id']}: snapshot path escapes snapshot directory")
    if not path.is_file():
        raise ValueError(f"{row['source_id']}: snapshot file missing: {rel}")
    actual = sha256_file(path)
    expected = str(row["sha256"]).strip().lower()
    if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
        raise ValueError(f"{row['source_id']}: malformed sha256")
    if actual != expected:
        raise ValueError(f"{row['source_id']}: snapshot hash mismatch for {rel}")
    captured = parse_time(row["captured_utc"], f"{row['source_id']}.captured_utc")
    if window_start is not None and captured < window_start:
        raise ValueError(f"{row['source_id']}: captured before the capture window")
    if cutoff is not None and captured >= cutoff:
        raise ValueError(f"{row['source_id']}: captured at or after cutoff")
    if now is not None and captured > now:
        raise ValueError(f"{row['source_id']}: captured in the future")
    published_raw = str(row["source_published_utc"]).strip()
    if published_raw:
        published = parse_time(published_raw, f"{row['source_id']}.source_published_utc")
        if published > captured:
            raise ValueError(f"{row['source_id']}: published after capture")
    return {
        "source_id": str(row["source_id"]).strip(),
        "snapshot_file": rel,
        "sha256": actual,
        "captured": iso_z(captured),
        "reviewed_official": reviewed == "true",
    }


def build_manifest(snapshot_dir: Path, entries: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Build manifest rows and compute each snapshot SHA-256."""
    rows: List[Dict[str, Any]] = []
    seen = set()
    for entry in entries:
        row = {key: str(entry.get(key, "") or "") for key in HEADER}
        if not row["source_id"].strip() or row["source_id"].strip() in seen:
            raise ValueError(f"duplicate or blank source_id: {row['source_id']!r}")
        seen.add(row["source_id"].strip())
        rel = safe_relative(row["snapshot_file"])
        path = (snapshot_dir / rel).resolve()
        base = snapshot_dir.resolve()
        if base not in path.parents and path != base:
            raise ValueError(f"snapshot path escapes directory: {rel}")
        if not path.is_file():
            raise ValueError(f"snapshot file missing: {rel}")
        row["snapshot_file"] = rel
        computed = sha256_file(path)
        supplied = row["sha256"].strip().lower()
        if supplied and supplied != computed:
            raise ValueError(f"{row['source_id']}: supplied sha256 does not match {rel}")
        row["sha256"] = computed
        rows.append(row)
    if not rows:
        raise ValueError("manifest must contain at least one source snapshot")
    return rows


def write_manifest_csv(path: Path, rows: List[Dict[str, Any]]) -> None:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=HEADER, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({key: row.get(key, "") for key in HEADER})
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="") as handle:
        handle.write(buf.getvalue())


def verify_manifest(manifest_path: Path, snapshot_dir: Path, *,
                    window_start: Optional[datetime] = None,
                    cutoff: Optional[datetime] = None,
                    now: Optional[datetime] = None,
                    allow_extra_files: bool = False) -> Dict[str, Any]:
    if not manifest_path.is_file():
        raise ValueError("source snapshot manifest is missing")
    with manifest_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != HEADER:
            raise ValueError(f"manifest header mismatch: {reader.fieldnames!r}")
        rows = list(reader)
    if not rows:
        raise ValueError("manifest has no rows")
    if not snapshot_dir.is_dir():
        raise ValueError("snapshot directory is missing")
    seen_ids = set()
    seen_files = set()
    normalized = []
    for row in rows:
        item = validate_row(row, snapshot_dir, window_start=window_start, cutoff=cutoff, now=now)
        sid = item["source_id"]
        if sid in seen_ids:
            raise ValueError(f"duplicate source_id: {sid}")
        seen_ids.add(sid)
        if item["snapshot_file"] in seen_files:
            raise ValueError(f"duplicate snapshot_file: {item['snapshot_file']}")
        seen_files.add(item["snapshot_file"])
        normalized.append(item)
    all_files = {
        str(p.relative_to(snapshot_dir.resolve())).replace("\\", "/")
        for p in snapshot_dir.resolve().rglob("*") if p.is_file()
    }
    extra = sorted(all_files - seen_files)
    if extra and not allow_extra_files:
        raise ValueError(f"unlisted snapshot files present: {extra}")
    final_rows = [{**row, "snapshot_file": row["snapshot_file"]} for row in rows]
    return {
        "status": "VERIFIED",
        "manifest_file": str(manifest_path),
        "manifest_sha256": sha256_file(manifest_path),
        "snapshot_dir": str(snapshot_dir),
        "bundle_sha256": bundle_hash(final_rows),
        "entry_count": len(normalized),
        "entries": normalized,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    verify = sub.add_parser("verify", help="Verify a snapshot manifest and directory")
    verify.add_argument("--manifest", type=Path, required=True)
    verify.add_argument("--snapshot-dir", type=Path, required=True)
    verify.add_argument("--window-start", default=None)
    verify.add_argument("--cutoff", default=None)
    verify.add_argument("--now", default=None)
    verify.add_argument("--allow-extra-files", action="store_true")
    args = parser.parse_args()
    if args.command == "verify":
        ws = parse_time(args.window_start, "window_start") if args.window_start else None
        cut = parse_time(args.cutoff, "cutoff") if args.cutoff else None
        now = parse_time(args.now, "now") if args.now else None
        result = verify_manifest(
            args.manifest, args.snapshot_dir, window_start=ws, cutoff=cut,
            now=now, allow_extra_files=args.allow_extra_files,
        )
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    raise ValueError(args.command)


if __name__ == "__main__":
    raise SystemExit(main())
