"""Download raw nflverse weekly assets listed in source_manifest.json and verify SHA256."""
import argparse
import hashlib
import json
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify_file(path, expected):
    got = sha256(path)
    if got != expected:
        raise ValueError(f"SHA256 mismatch for {path}: {got} != {expected}")
    return got


def fetch(raw_dir, manifest_path=None):
    manifest_path = Path(manifest_path or (ROOT / "source_manifest.json"))
    manifest = json.loads(manifest_path.read_text())
    raw_dir = Path(raw_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)
    fetched = []
    for name, meta in sorted(manifest["nflverse_assets"].items()):
        path = raw_dir / name
        if not path.exists():
            req = urllib.request.Request(meta["url"], headers={"User-Agent": "ForecastEdge-ATS32/1.0"})
            with urllib.request.urlopen(req, timeout=60) as r, path.open("wb") as f:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
            fetched.append(name)
        verify_file(path, meta["sha256"])
    verify_file(ROOT / "weather_raw.jsonl.gz", manifest["weather"]["raw_sha256"])
    verify_file(ROOT / "reference/airports.csv", manifest["reference"]["airports_sha256"])
    verify_file(ROOT / "features.csv", manifest["features_sha256"])
    return dict(assets=len(manifest["nflverse_assets"]), fetched=fetched,
                verified=True, raw_dir=str(raw_dir))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--raw-dir", required=True)
    a = p.parse_args()
    print(json.dumps(fetch(a.raw_dir), indent=2, sort_keys=True))
