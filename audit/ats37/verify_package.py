"""Verify audit/ats37/results/package_sha256.txt against package files."""
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / "results/package_sha256.txt"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    lines = [x for x in MANIFEST.read_text().splitlines() if x.strip()]
    bad = []
    seen = set()
    for line in lines:
        digest, rel = line.split("  ", 1)
        seen.add(rel)
        path = ROOT / rel
        if not path.exists():
            bad.append(("missing", rel))
        elif sha(path) != digest:
            bad.append(("mismatch", rel))
    actual = {str(p.relative_to(ROOT)).replace("\\", "/")
              for p in ROOT.rglob("*")
              if p.is_file() and p.name not in ("package_sha256.txt",)
              and "__pycache__" not in p.parts}
    extra = sorted(actual - seen)
    if bad or extra:
        print({"bad": bad[:20], "extra": extra[:20], "entries": len(lines)})
        return 1
    print({"verified": len(lines), "bad": 0, "extra": 0})
    return 0


if __name__ == "__main__":
    sys.exit(main())
