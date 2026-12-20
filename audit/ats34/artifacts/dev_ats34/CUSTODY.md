# ATS 3.4 independent timestamp and digest custody investigation

Research only. NO BET. No paid service. No account was created.

## Bottom line

ATS 3.4 does not treat a collector-owned timestamp or a local hash chain as
independent proof. The local collector chain and archive manifest are integrity
controls only. Independent custody requires an external server-timestamped
anchor of the lock digest, and collector-owned accounts or repositories are
rejected when independence is required.

## Evaluated free resources

1. **GitHub commit comment in a reviewer-owned public repository (supported).**
   The verifier in `ats34/custody.py` requires:
   - a receipt containing the exact lock SHA256, season, week, reviewer and repo;
   - a commit in a public repository owned by the reviewer, authored/committed
     by the reviewer;
   - an unedited server-timestamped commit comment whose body equals the exact
     canonical receipt JSON;
   - comment author = reviewer, comment time at/after the lock and strictly
     before cutoff, and within 300 seconds of the receipt timestamp;
   - repository owner and reviewer outside collector control. Collector account
     `williamsba7379` and repository `williamsba7379/ForcastEdge-2.0` are
     rejected as independent custody.
   This was tested with mock commit/comment responses for valid, forged,
   collector-owned, wrong-reviewer, edited, late, early, missing, duplicate and
   unavailable cases.

2. **Live GitHub identity probe (2026-12-20).**
   - `GH_PUSH_TOKEN` is present for the collector.
   - `GET /user` returned account `williamsba7379` (id 341920399, type User).
   - Organizations: 0. Repositories: 1, `williamsba7379/ForcastEdge-2.0`.
   - `GH_RECEIPT_TOKEN` is not set. No independent reviewer-owned account or
     repository is available. No account was created.
   - A real independent reviewer must supply their own GitHub account and
     repository, commit the receipt file, and post the exact comment with a
     server timestamp before the cutoff. No real independent receipt exists.

3. **Free RFC 3161 timestamp authorities (tested, unavailable).**
   - `https://freetsa.org/tsr` returned HTTP 403 from this workspace.
   - `timestamp.digicert.com` was unreachable (connection failed).
   - Not used and not claimed.

4. **nflverse/nfldata Git commit time (source archive timestamp only).**
   This is an external archive timestamp for a consensus market snapshot. It is
   not a prediction-lock anchor, not proof of first sportsbook publication and
   not evidence of executable multi-book quotes or CLV.

5. **Local collector/archive hash chains (not independent).**
   They detect tampering and accidental modification but can be rewritten by
   the collector. They never satisfy independent custody.

## Synthetic rehearsal

The complete synthetic rehearsal uses a clearly labelled mock reviewer
`reviewer-synthetic/ats34-receipts` and a mock GitHub API response. It is not a
real receipt or real independence. The synthetic result is kept separate from
any real 2026 or 2027 result.
