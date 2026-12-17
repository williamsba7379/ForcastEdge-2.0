#!/usr/bin/env bash
set -euo pipefail

ROOT="${1:-$(git rev-parse --show-toplevel 2>/dev/null || pwd)}"
ARCH_DIR="$ROOT/research/model-b-first-order-1/package/research-2.0"
if [ ! -d "$ARCH_DIR" ]; then
  echo "Archive directory not found: $ARCH_DIR" >&2
  exit 1
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# Single-file base64 archives (archive 13).
for b64 in "$ARCH_DIR"/modelb-r2-*.tar.xz.b64; do
  [ -e "$b64" ] || continue
  base64 -d "$b64" > "$TMP/$(basename "$b64" .b64)"
done

# Split base64 archives (archives 01-12): concatenate parts, then decode.
for first in "$ARCH_DIR"/modelb-r2-*.tar.xz.b64.part1; do
  [ -e "$first" ] || continue
  stem="${first%.part1}"
  cat "${stem}".part* | base64 -d > "$TMP/$(basename "$stem" .b64)"
done

count="$(find "$TMP" -maxdepth 1 -type f -name 'modelb-r2-*.tar.xz' | wc -l | tr -d ' ')"
if [ "$count" -ne 13 ]; then
  echo "Expected 13 decoded archives, found $count" >&2
  exit 1
fi

for f in "$TMP"/modelb-r2-*.tar.xz; do
  tar -xJf "$f" -C "$ROOT"
done

if [ ! -f "$ROOT/scripts/model_b_research2.py.part1" ] || [ ! -f "$ROOT/scripts/model_b_research2.py.part2" ]; then
  echo "Missing split engine parts after extraction" >&2
  exit 1
fi
cat "$ROOT/scripts/model_b_research2.py.part1" "$ROOT/scripts/model_b_research2.py.part2" > "$ROOT/scripts/model_b_research2.py"
rm -f "$ROOT/scripts/model_b_research2.py.part1" "$ROOT/scripts/model_b_research2.py.part2"

echo "Extracted Research 2.0 source, tests, logs, provenance, results, and audit package."
echo "Next:"
echo "  python3 \"$ROOT/scripts/model_b_research2_verify.py\" --package-root \"$ROOT/research/model-b-first-order-1/research-2.0\""
echo "  (cd \"$ROOT\" && python3 -m unittest tests.test_model_b_research2 -v)"
