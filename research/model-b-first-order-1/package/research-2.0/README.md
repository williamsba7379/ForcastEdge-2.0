# Research 2.0 audit package archives

This directory holds the Research 2.0 source, tests, logs, provenance, and audit package
as 13 small standalone `.tar.xz` archives because the GitHub connector payload is limited.
Each archive contains exact repo-relative paths. The union extracts:

- `scripts/model_b_research2.py` (assembled from `.part1` + `.part2` after extraction)
- `scripts/model_b_research2_prepare.py`
- `scripts/model_b_research2_fetch.py`
- `scripts/model_b_research2_verify.py`
- `tests/test_model_b_research2.py`
- `research/model-b-first-order-1/research-2.0/**` (19 files including `manifest.json`, report, results, provenance, logs)

From the repository root, extract and reassemble with the included script:

```bash
bash research/model-b-first-order-1/package/research-2.0/extract.sh
```

Or manually:

```bash
for f in research/model-b-first-order-1/package/research-2.0/modelb-r2-*.tar.xz; do tar -xJf "$f"; done
cat scripts/model_b_research2.py.part1 scripts/model_b_research2.py.part2 > scripts/model_b_research2.py
rm scripts/model_b_research2.py.part1 scripts/model_b_research2.py.part2
```

Verify after extraction:

```bash
python3 scripts/model_b_research2_verify.py --package-root research/model-b-first-order-1/research-2.0
python3 -m unittest tests.test_model_b_research2 -v
```

Expected: verification `OK`, 23 manifest files verified (18 package files + 5 source/test files), 894 graded games, calibration
SHA-256 `e29c296c8073b8ed20264070b249a3cb2f8f7b82449589844ce46a38bb38ca11`,
and 22 unit tests passing. The raw input cache is not stored in git; pass
`--cache-dir` to verify raw-input digests when the fetched cache is available.
The 1.0 package files remain unchanged in the parent package directory on this branch.
