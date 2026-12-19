# Missing Vendor Checksum Investigation

**Investigation date:** 19 December 2026  
**Upstream commit:** `294357f604455b4e1e9998dd5f6a604fc24960bc`  
**Repair commit:** `7665f37685d0bdbe3636c978644c5b204670d31a`

## Question

The pilot audit could not check the vendor verification package. This note records what was searched, what was recovered, what cannot be recovered, and the correction to the earlier "52 vendor checksums" wording.

## Findings

1. **No Pareto 3 vendor archive or vendor manifest exists in the workspace.**
   - `find` over the workspace for names containing `vendor`, `SHA256SUMS` or `COMMITS.txt` found only Buffy-generated package files and other audit packages. It found no Pareto 3 vendor ZIP.
   - A full scan of **173** `.zip`, `.tar.gz`, `.tar.xz` and `.tgz` archives in the workspace found **0** Pareto 3 vendor archives. The 9 archive hits were unrelated recovery-audit manifests and Buffy's own earlier verification ZIP. See `logs/vendor_archive_scan.log`.
   - `git log --all --name-only -- research/pareto3` lists only the ten tracked files in the `research/pareto3` directory. No `SHA256SUMS`, `COMMITS.txt`, vendor ZIP or raw extract is tracked there.

2. **The vendor README describes a ZIP that was not supplied.**
   - `research/pareto3/README.md` says to use the supplied ZIP, run `sha256sum -c SHA256SUMS`, and compare with `COMMITS.txt`.
   - It also says: "The original ZIP's 42 entries were file hashes." That 42-entry list is not present. It cannot be reconciled with the 50 reconstructed content files because the original package bytes and entry list are missing.
   - It says raw extracts are ZIP-only. The branch therefore does not contain them.

3. **The 50 reconstructed content files verify internally.**
   - `SHA256SUMS.reconstructed` contains 12 files under `research/pareto2`, 10 under `research/pareto3`, 19 under `research/selective-cohort-2.1`, 2 under `research/causal-factor-attribution-2.3`, and 7 under `raw/` (total 50).
   - On upstream `294357f`, `sha256sum -c` reports **50/50 OK** for `SHA256SUMS.reconstructed`. See `logs/reconstructed_manifest_check.log`. On repair `7665f37`, `SHA256SUMS.reconstructed.repair` updates the three repaired file hashes and also reports **50/50 OK** (`logs/reconstructed_manifest_repair_check.log`). The base manifest correctly shows three by-design differences on the repair commit.
   - The seven `raw/` copies are reconstructed inputs from the earlier audit workspace. Their file modification time is 2026-12-19 15:59 UTC, not a vendor ZIP extraction time.
   - These hashes prove current workspace consistency only. They do not prove that the reconstructed bytes equal the missing vendor package.

4. **Correction to earlier wording.**
   - An earlier audit draft called these "claimed 52 vendor checksums". That count was **inferred**, not stated by the vendor: 50 reconstructed content files plus two possible metadata entries (`SHA256SUMS` and `COMMITS.txt`) would make 52 ZIP entries.
   - No accessible vendor text claims 52 checksums. The earlier report and this package now state only what is verified: 50 reconstructed files hash correctly; the vendor manifest is missing.

## Evidence that cannot be recovered

The following items cannot be rebuilt from this workspace or the repository history:

- The original vendor verification ZIP bytes, ZIP entry list, timestamps, metadata and any archive-level checksum.
- The vendor `SHA256SUMS` file and its exact path list and hashes.
- The vendor `COMMITS.txt` file and the exact revisions it named.
- The "original ZIP's 42 entries" list mentioned in the vendor README.
- Any vendor signature, delivery receipt or attestation of when or how the raw extracts were produced.
- Proof that the seven reconstructed `raw/` files or the 50 content files are byte-identical to the vendor package.

## What can be recovered

- The 50 current content files and their SHA-256 hashes, listed in `SHA256SUMS.reconstructed`.
- The seven reconstructed raw input files and their hashes, available only in the local audit workspace and not in the branch.
- The seven new pilot tests and the 55-test repaired tree, with their logs.

## Required unblock

Supply the original vendor ZIP through a trusted channel, together with its expected SHA-256 if available. Then:

1. Verify the supplied ZIP checksum against the trusted value.
2. Run `sha256sum -c SHA256SUMS` from the ZIP root and record the result.
3. Confirm the entry count, `COMMITS.txt` revisions and any 42-entry list.
4. Compare every vendor file hash with `SHA256SUMS.reconstructed`.
5. Record any mismatch and do not overwrite prior audit evidence.

Until then, the vendor manifest check stays **FAIL/UNVERIFIED**, and no claim is made that vendor provenance is established.
