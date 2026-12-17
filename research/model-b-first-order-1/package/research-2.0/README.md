# Research 2.0 audit package archives

This directory transports the Research 2.0 source, tests, logs, provenance, results, and audit
package as 13 standalone `.tar.xz` archives wrapped in base64 text to fit the GitHub connector
payload limit. Archive 13 is one `.b64` file; archives 01-12 are split into `.b64.part1`, `.part2`,
and so on. Each decoded archive contains exact repo-relative paths. The union extracts:

- `scripts/model_b_research2.py` (assembled from `.part1` + `.part2` after extraction)
- `scripts/model_b_research2_prepare.py`
- `scripts/model_b_research2_fetch.py`
- `scripts/model_b_research2_verify.py`
- `tests/test_model_b_research2.py`
- `research/model-b-first-order-1/research-2.0/**` (19 files: `manifest.json` plus 18 hashed package files including report, results, provenance, and logs)

From the repository root, decode, extract, and reassemble with the included script:

```bash
bash research/model-b-first-order-1/package/research-2.0/extract.sh
```

The script decodes each single `.b64` file and concatenates each archive's `.b64.part*` files
before `base64 -d`, requires 13 decoded `.tar.xz` archives, extracts them with `tar -xJf`, then
joins `scripts/model_b_research2.py.part1` + `.part2` and removes the part files.

Or manually from the repository root:

```bash
ARCH=research/model-b-first-order-1/package/research-2.0
for f in "$ARCH"/modelb-r2-*.tar.xz.b64; do base64 -d "$f" > "${f%.b64}"; done
for p in "$ARCH"/modelb-r2-*.tar.xz.b64.part1; do s="${p%.part1}"; cat "${s}".part* | base64 -d > "${s%.b64}"; done
for f in "$ARCH"/modelb-r2-*.tar.xz; do tar -xJf "$f"; done
rm -f "$ARCH"/modelb-r2-*.tar.xz
cat scripts/model_b_research2.py.part1 scripts/model_b_research2.py.part2 > scripts/model_b_research2.py
rm scripts/model_b_research2.py.part1 scripts/model_b_research2.py.part2
```

Verify after extraction:

```bash
python3 scripts/model_b_research2_verify.py --package-root research/model-b-first-order-1/research-2.0
python3 -m unittest tests.test_model_b_research2 -v
```

Expected: verification `OK`, 23 manifest entries verified (18 hashed package files plus 5
source/test files; the package has 19 files including `manifest.json`), 894 graded games in 4
compressed CSV parts, calibration SHA-256
`e29c296c8073b8ed20264070b249a3cb2f8f7b82449589844ce46a38bb38ca11`, and 22 unit tests passing.
The raw input cache is not stored in git; pass `--cache-dir` to verify raw-input digests when the
fetched cache is available. Model B control, the 1.0 package files, frozen predictions, KILLA B,
and NO BET are unchanged. NO-GO for production merge, deployment, or official-pick use.
