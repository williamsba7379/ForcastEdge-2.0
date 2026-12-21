# Run the approved runner sign-in page locally

Research only. **NO BET.** This page does not change accounts, reset passwords,
create reservations or touch production.

## Approved source

- Commit: `7dae54fdbc0c022a223c30ab461c6f5e85ba7ae3`
- Directory: `research/pareto32/runner_login/`
- Launcher: `research/pareto32/tools/run_runner_login_verified.py`

The launcher reads these files from the local Git object store at the approved
commit. It does not serve files from the working tree.

| File | SHA-256 |
| --- | --- |
| `index.html` | `5860e0e379bd4019e6644347bedb06ca10c053dee2ef70786068642c7a1469ed` |
| `app.js` | `b47a5761dd215f1b77a702736457306b48a5edb8627e5ba55af36bac03df219a` |
| `style.css` | `cc7ec33fc3a80f48bcc5efd3a41098f3bbf4f365c6a85e206c6b56869fdfde80` |
| `serve.py` | `0c650c588fa6064b9262740919b01e44178bfa19bd937fb8607aa9164739a531` |
| `robots.txt` | `331ea9090db0c9f6f597bd9840fd5b171830f6e0b3ba1cb24dfa91f0c95aedc1` |
| `README.md` | `9cd06225150267b8c3db33fc7a53f1d74c5ea087d1356257678659447cde019b` |

## Check the source only

Run this from the repository root:

```sh
python3 research/pareto32/tools/run_runner_login_verified.py --verify-only
```

The command prints every verified SHA-256 value and `VERIFY_RESULT=PASS`. It
stops without passing if any file does not match. It starts no server.

## Run the page

Run this from the repository root on the same computer where you will enter the
credentials:

```sh
python3 research/pareto32/tools/run_runner_login_verified.py
```

Open the printed `RUNNER_LOGIN_URL`. The default is
`http://127.0.0.1:3000/`. Enter the public `sb_publishable_...` key, the existing
runner email and password, then select **Sign in and verify**.

Use `--port 0` to choose a free port. The launcher has no host option and binds
only to `127.0.0.1`. Press Ctrl+C to stop it.

## What the launcher does

1. Reads the six pinned files directly from the approved Git commit.
2. Compares every SHA-256 value with the pinned value in the launcher.
3. Stops with `INTEGRITY_ERROR` and starts no server if any check fails.
4. Writes the verified bytes to a private temporary directory.
5. Starts the approved `serve.py` in isolated Python mode on `127.0.0.1`.
6. Deletes the temporary directory when the server stops.

The launcher holds no key, email or password. It sends no request to Supabase.
The browser sends credentials only to the pinned Auth endpoint in `app.js`.

## If the commit is missing

A clone or fetch of branch `research/pareto32-final-pilot-integration` includes
the approved commit. To fetch it:

```sh
git fetch origin research/pareto32-final-pilot-integration
```

Do not paste and run the page with a key or password if `VERIFY_RESULT` is not
`PASS` or if an `INTEGRITY_ERROR` appears.
