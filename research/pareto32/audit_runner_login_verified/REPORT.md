# Verified local runner login launch

- Date: 2026-12-21 UTC
- Approved page commit: `7dae54fdbc0c022a223c30ab461c6f5e85ba7ae3`
- Approved page path: `research/pareto32/runner_login/`
- Launcher: `research/pareto32/tools/run_runner_login_verified.py`
- Launcher test: `research/pareto32/tools/test_runner_login_launcher.py`
- Result: **6/6 tests PASS** and `VERIFY_RESULT=PASS FILES=6`.
- Live credential sign-in: **NOT RUN** — no publishable key or runner credentials exist in this environment.
- Live Supabase requests: **none**. No account changes, password resets, reservations, writes, production changes or paid services.

## What is pinned

The launcher holds the approved commit SHA and the SHA-256 value of every file in
the approved `runner_login` directory. It reads the files directly from the
local Git object store with `git cat-file`, not from the working tree. It checks
every hash before it creates a server. A mismatch or missing commit prints
`INTEGRITY_ERROR`, prints `VERIFY_RESULT=FAIL SERVER_NOT_STARTED`, and exits
with code 2.

| File | SHA-256 |
| --- | --- |
| `index.html` | `5860e0e379bd4019e6644347bedb06ca10c053dee2ef70786068642c7a1469ed` |
| `app.js` | `b47a5761dd215f1b77a702736457306b48a5edb8627e5ba55af36bac03df219a` |
| `style.css` | `cc7ec33fc3a80f48bcc5efd3a41098f3bbf4f365c6a85e206c6b56869fdfde80` |
| `serve.py` | `0c650c588fa6064b9262740919b01e44178bfa19bd937fb8607aa9164739a531` |
| `robots.txt` | `331ea9090db0c9f6f597bd9840fd5b171830f6e0b3ba1cb24dfa91f0c95aedc1` |
| `README.md` | `9cd06225150267b8c3db33fc7a53f1d74c5ea087d1356257678659447cde019b` |

## How Brian runs the verified source locally

Run these commands from the repository root on the same computer where he will
enter the credentials:

```sh
python3 research/pareto32/tools/run_runner_login_verified.py --verify-only
python3 research/pareto32/tools/run_runner_login_verified.py
```

The first command starts no server. The second command prints the verified
hashes, then `RUNNER_LOGIN_URL=http://127.0.0.1:3000/`. Brian opens that URL,
enters the public `sb_publishable_...` key and the existing runner credentials,
and selects **Sign in and verify**.

The launcher writes the verified bytes to a private temporary directory and runs
the approved `serve.py` with `python3 -I`. It binds only to `127.0.0.1`. It does
not accept a host override. It holds no credentials and sends no request to
Supabase. It deletes the temporary directory on stop.

Full instructions: `research/pareto32/runner_login/RUN_VERIFIED.md`.

## Test checks

1. Pinned hashes equal the blobs in approved commit `7dae54f...`.
2. `--verify-only` prints all six hashes and `VERIFY_RESULT=PASS FILES=6`.
3. A changed hash raises `IntegrityError` with `hash_mismatch`.
4. A missing approved commit raises `IntegrityError` with `approved_blob_unavailable`.
5. The launcher rejects a `--host 0.0.0.0` option.
6. The running server uses `http://127.0.0.1:<port>/`, serves bytes that match
   the pinned hashes for `index.html`, `app.js`, `style.css` and `robots.txt`,
   sends the approved CSP and security headers, rejects POST with 405 without a
   cookie, and returns 404 for `README.md`.

## Evidence

- `launcher_audit.log` — verify-only receipt and 6/6 PASS test log.
- `../tools/run_runner_login_verified.py` — pinned launcher.
- `../tools/test_runner_login_launcher.py` — launcher tests.
- `../runner_login/RUN_VERIFIED.md` — operator steps and hash table.

The approved page files in `research/pareto32/runner_login/` were not changed.

Research only. **NO BET.** No ATS work, account edits, password resets, real
reservations or production changes.
