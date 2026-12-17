#!/usr/bin/env bash
set -euo pipefail
ROOT="${1:-$(git rev-parse --show-toplevel 2>/dev/null || pwd)}"
ARCH_DIR="$ROOT/research/model-b-first-order-1/package/research-2.0"
if [ ! -d "$ARCH_DIR" ]; then
  echo "Archive directory not found: $ARCH_DIR" >&2
  exit 1
fi
for f in "$ARCH_DIR"/modelb-r2-*.tar.xz; do
  tar -xJf "$f" -C "$ROOT"
done
cat "$ROOT/scripts/model_b_research2.py.part1" "$ROOT/scripts/model_b_research2.py.part2" > "$ROOT/scripts/model_b_research2.py"
rm -f "$ROOT/scripts/model_b_research2.py.part1" "$ROOT/scripts/model_b_research2.py.part2"
echo "Extracted Research 2.0 source, tests, logs, provenance, results, and audit package."
echo "Next:"
echo "  python3 \"$ROOT/scripts/model_b_research2_verify.py\" --package-root \"$ROOT/research/model-b-first-order-1/research-2.0\""
echo "  (cd \"$ROOT\" && python3 -m unittest tests.test_model_b_research2 -v)"
