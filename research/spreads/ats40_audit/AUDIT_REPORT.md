# Independent Certification Audit — ATS 4.0 Recovery Deadline Repair

**Audited commit:** `88c03483caa2846db6c55791335163b93ddce3a3`
**Audit branch:** `research/forecastedge-spreads-ats-4-0-certification-audit`
**Audit base:** `88c03483caa2846db6c55791335163b93ddce3a3` (fresh isolated checkout)
**Report date:** 2026-12-23 (UTC)
**Research only. NO BET.** No ATS 4.1. No paid services. No production
deployment. No premature locks. No early grading.

## Independence disclosure

**The same AI provider performed development and this audit.** This is not an
organizational independent audit and must not be described as one. The audit
used a fresh isolated checkout and independently written adversarial tests,
but it shares the same AI provider as the development work.

## Audit rules followed

- Audited only; did not repair or modify the frozen implementation.
- Fresh checkout at `88c0348`; implementation diff versus the audited commit is empty.
- No changes to Week 16 frozen package, frozen predictions, schedules, Model B,
  KILLA B, Pareto, Agent Bridge, existing projects, or 2027 blind validation.
- Only audit scripts, raw evidence and this report were added under
  `research/spreads/ats40_audit/`.
- All adversarial test artifacts are ephemeral synthetic tests with temporary
  OpenSSL test TSAs. No real prediction, lock, receipt, grade, bet or 2027
  season outcome was created.

## Reproduction of reported checks and evidence checksums

Fresh-checkout raw execution logs are in `evidence/reproduced/`.

| Check group | Count | Result |
|---|---:|---|
| Prior checks (ATS 3.7/3.8/3.9 suites, original 64, live 31, audit 211, live Week 16 30, synthetic Week 17/18 27+27, rehearsals 76, ATS 4.0 suite 12) | 513 | PASS |
| Prior ATS 4.0 targeted checks | 104 | 104/104 PASS |
| Prior final-readiness tests | 11 | 11/11 OK |
| **Existing reported checks (reported 628)** | **628** | **PASS** |
| New recovery commitment/deadline checks | 52 | 52/52 PASS |
| New recovery repair tests | 6 | 6/6 OK |
| **Total reported checks (686)** | **686** | **686/686 PASS** |
| Frozen evidence checksum manifest | 34 | 34/34 verified |

- Evidence manifest SHA-256:
  `0a3acccebb08632b34ed8cdf654db352bd6b19db26d495c753cc4608890a84a4`.
- Legacy ATS 3.7 clock note: the fixed rehearsal fixture cutoff is
  `2026-12-23T16:00:00Z`. The real wall clock was past that cutoff during this
  audit, so `ats37.test_ats37` was run with a child-only `LD_PRELOAD` shim set
  to `2026-12-23T14:00:00Z` (20/20 OK). All other checks ran with the normal
  wall clock. The shim was not used for the adversarial cutoff/SIGKILL tests.
- Portable offline reproduction: PASS; network block probe blocked sockets;
  feature rows SHA-256 `5d177de4…077c`, historical games SHA-256
  `607aef94…475f` unchanged.
- Raw reproduction summary: `evidence/reproduction_summary.json`.
- Raw checksum verification: `evidence/checksum_verification_stdout.txt` and
  `evidence/evidence_checksum_verification.json`.

## Adversarial audit result

Independent adversarial harness: `adversarial_audit.py`, raw output
`evidence/adversarial_audit.json`.

**Raw harness result: 38/49 checks passed; 11 checks failed, all because the
following late-recovery protections failed open.** All 38 other checks passed.

## Finding-by-finding GO/NO-GO

### F1. Late recovery commitment creation using earlier prediction-binding receipts — **NO-GO**

**Test:** pre-cutoff prediction-binding receipts from two synthetic TSAs were
used to construct primary and Path journals and remote commitment refs only
after the real wall clock had crossed the cutoff. Recovery used system time,
not the legacy clock shim.

**Actual raw observations (final run):**

- Cutoff: `2026-12-23T18:22:18.000Z`
- Receipt genTimes: `2026-12-23T18:21:53Z` / `18:21:53Z` (primary) and
  `18:21:53Z` / `18:21:54Z` (Path), all before cutoff.
- Claimed publication time: `2026-12-23T18:22:01.000Z`.
- Remote commitment Git commit time: `2026-12-23T18:22:20+00:00`, **2 seconds
  after cutoff** for both primary and Path.
- Recovery after cutoff (`fresh_trusted_time_utc` `18:22:20.168Z` primary,
  `18:22:20.437Z` Path): `status: "recovered"`, `fresh_clock_after_cutoff: true`,
  `new_late_lock_created: false` reported.
- Frozen files written after cutoff:
  - Primary: `2026/week-17/lock.json`, `path_shadow.json`, `timestamps.json`,
    `archive_manifest.jsonl`; bundle `published_at_utc: "2026-12-23T18:22:01.000Z"`.
  - Path: `2026/week-17/path_archive.json`, `timestamps.json`; bundle
    `published_at_utc: "2026-12-23T18:22:01.000Z"`.

**Why it fails:** the implementation verifies receipt genTimes are pre-cutoff
and checks the self-asserted `publication_time_utc < cutoff`, but it has no
independent proof that the remote commitment record existed before cutoff and
does not reject a commitment whose creation time is after cutoff. The remote
commit was created after cutoff, yet recovery wrote late frozen files and
reported `new_late_lock_created: false`.

### F2. Actual SIGKILL between remote commitment creation and post-commitment deadline-abort handling — **NO-GO**

**Test:** two real child processes (primary and Path) used a remote Git
reservation registry and real wall-clock cutoff crossing. Each child pushed the
remote commitment only after the cutoff, then killed itself with `SIGKILL`
immediately after remote commit creation, before the operational post-commit
trusted-clock check/abort handling. Recovery then ran with system time.

**Actual raw observations (final run):**

- Child return codes: primary `-9`, Path `-9` (actual `SIGKILL`).
- Cutoff: `2026-12-23T18:22:39.000Z`; remote commit time:
  `2026-12-23T18:22:40+00:00` (after cutoff) for both.
- Remote refs: commitment ref present; **no `-abort` ref present**; reservation
  ref present. Local journals existed; archive roots were empty before recovery.
- Recovery after cutoff (`fresh_trusted_time_utc` `18:22:40.360Z` primary,
  `18:22:40.619Z` Path): `status: "recovered"`,
  `fresh_clock_after_cutoff: true`, `new_late_lock_created: false` reported.
- Late frozen files written with backdated bundle time
  `2026-12-23T18:22:32.000Z` (before cutoff):
  - Primary: lock, shadow, timestamps, manifest.
  - Path: path archive and timestamps.

**Why it fails:** the post-commit abort marker is only written if the process
survives to execute the post-commit check. A real kill in this window leaves a
remote commitment without an abort marker. Recovery accepts it after cutoff
and creates late frozen primary/Path files with a backdated publication time.

### F3. Commitment timestamp authenticity — **NO-GO**

**Test:** a journal and commitment were built with a self-asserted
`publication_time_utc` earlier than the RFC 3161 receipts that bind the
prediction. Recovery was invoked with a fresh after-cutoff clock.

**Actual raw observations:**

- Forged/claimed publication time: `2026-12-23T18:18:48.000Z`.
- Actual RFC 3161 receipt genTimes: `2026-12-23T18:22:40.000Z` (both
  authorities); requested/retrieved `2026-12-23T18:22:48.000Z`.
- Claimed publication is 3 minutes 52 seconds **before** receipt issuance.
- Recovery: `status: "recovered"`, error `null`; frozen bundle
  `published_at_utc: "2026-12-23T18:18:48.000Z"`.

**Why it fails:** the commitment timestamp is self-asserted. The implementation
checks only that the publication time lies inside `[locked_at, cutoff)` and
that receipts lie before cutoff; it never requires the publication time to be
at or after receipt issuance or proves when the commitment was made. The true
remote commit time in F1 was also after cutoff and was not authenticated.

### F4. Remote abort protection — **NO-GO**

**Test A (abort marker present):** an abort marker was written to the pinned
remote for a committed journal. Recovery was rejected with
`recovery journal expired or aborted: shared remote abort marker exists` and no
archive files were written. **This sub-check passes.**

**Test B (abort write failure):** a post-commit trusted-clock cutoff crossing
was simulated with a test clock. Remote abort writing was made to fail, and a
copy of the written journal was preserved. Publication rejected with
`primary publication post-commitment: trusted time crossed the hard cutoff;
deadline expired`; local journal was deleted; saved journal remained; remote
refs had the commitment but **no abort ref**. Recovery from the saved journal
with pinned remote and after-cutoff clock returned `status: "recovered"` and
wrote late lock/shadow/timestamps/manifest files.

**Why it fails:** abort marker enforcement works only when the abort marker is
already present. In the operational path an abort write exception is swallowed
and local journal is removed, so the failure is not fail-closed. A preserved
journal can still recover after cutoff with no abort ref.

### F5. Journal tampering — **GO**

Independently tested all of these; all rejected before immutable writes:

- Changed journal field without rehash: `recovery journal tampered:
  journal_sha256 mismatch`.
- Rehashed journal with changed schedule/game field: rejected
  (`lock payload validation failed: schedule matchup mismatch`) and no files.
- Tampered local commitment record: `recovery commitment read failed: recovery
  commitment record digest mismatch`.
- Tampered frozen timestamp bundle after a crash: `existing frozen timestamp
  bundle differs from expected bytes; refusing overwrite`; tampered bytes
  stayed unchanged and no files were written.

### F6. Pinned remote identity — **GO**

Independently tested wrong remote, missing pinned remote, relative-path alias
of the same remote, and journal remote-field tampering:

- Wrong remote rejected: `recovery journal shared remote destination differs
  from pinned remote`; no files.
- Missing pinned remote rejected: `recovery requires a pinned shared remote
  destination for remote commitment`; no files.
- Relative path resolving to the same bare remote normalized to the same
  identity and recovered successfully.
- Rehashed journal with changed remote field rejected: `recovery journal
  commitment mismatch or tampered frozen bytes`; no files.

**Limit:** pin identity is string/path normalization; this does not fix F1's
missing commitment-time proof.

### F7. Clock-shim isolation — **GO**

- Static scan of `ats40/*.py`: no `LD_PRELOAD`, `faketime`, shim or `FAKETIME`
  environment hooks.
- Parent wall clock and `trusted_time.system_clock()` matched real UTC
  (`2026-12-23T18:22:51.996Z`).
- Setting `FAKETIME` and `ATS40_NOW_UTC` to year 2000 did not change wall clock
  or `trusted_time.system_clock()`: both remained `2026-12-23T18:22:52Z`.
- Child process with the legacy ATS 37 shim saw fixed
  `2026-12-23T14:00:00Z`; parent after child remained real
  `2026-12-23T18:22:52.105Z`.
- F1/F2 real cutoff crossings used system time, not the shim.

**Note:** `recover_from_journal` accepts explicit `clock` and `now_utc`
arguments for tests. They are not environment shims, but callers can pass any
callable or timestamp; this should be treated as a trusted-code interface.

### F8. Week 17–18 operational readiness — **GO**

- Fixed Week 17 and Week 18 windows, cutoffs, kickoffs and score-capture
  deadlines matched the fixed protocol exactly.
- 2027 season config rejected.
- Both execution plans contain the seven required stages, mandatory recovery
  journal, NO BET and no premature lock.
- Before-window readiness for Weeks 17 and 18: `WAITING_FOR_PUBLICATION_WINDOW`,
  `ready_to_publish_now: false`, `premature_lock_created: false`,
  `files_created: []`.
- Evidence eligibility accepted in-window evidence and rejected pre-window,
  at-lock and at-cutoff evidence for both weeks; cutoff phase was
  `AWAITING_FINAL_SCORES`, not ready.
- Empty archive prior-week completion gate failed closed.
- Live archive readiness with real Week 16 frozen archive and pinned anchors:
  both weeks `WAITING_FOR_PUBLICATION_WINDOW`, no files, no lock, prior-week
  gate checked and blocked (`grade.json missing` / prior week absent).

### F9. Frozen Week 16 preservation and 2027 blind validation — **GO**

- Live Week 16 package manifest: 99 files checked, 0 mismatches.
- Frozen Week 16 lock SHA-256:
  `c881477172ecea5c7111993c27f7d12989df1b371f550b7673082a50d21c77d9`.
- Frozen Week 16 Path archive SHA-256:
  `3371da72972965d2304a9e45702cb13e53e8fc3d1948cc0c5c44fcd6977a12b5`.
- Five schedule files across ATS 3.6–4.0 and live package: identical SHA-256
  `cb16f1dd12ca0b1989b8573b2170680179d132eb54368d53c32898bea95f9351`.
- `ats31/protocol_2027.md` SHA-256 unchanged:
  `9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26`.
- No live Week 17/18 or 2027 artifacts; no 2027 season outcomes; `NO_2027`,
  `NO_2027_SEASON_OUTCOMES` and `ORIGINAL_2027_PROTOCOL_PRESERVED` true.
- Audit branch changed no implementation files; only audit files added.
- Frozen package manifest covers the existing Model B and Pareto research files;
  no existing project, schedule or frozen prediction was changed by this audit.

### R1. Reproduce all 686 reported checks — **GO**

All 686 reported checks were rerun in the fresh checkout and passed (see table).

### R2. Verify all 34 evidence checksums — **GO**

`sha256sum -c EVIDENCE_SHA256SUMS.txt` exited 0 with 34/34 OK; independent
Python verification also matched all 34 hashes.

## Overall certification: **NO-GO**

The repair closes the original tested bypass for journals created only after
the final pre-write check and correctly rejects many tamper/remote/readiness
cases. However, independent adversarial testing found four related fail-open
gaps in the central requirement that recovery after cutoff may only complete a
demonstrably committed pre-cutoff publication:

1. **F1:** a remote commitment created **after cutoff** from earlier
   prediction-binding receipts is accepted; late primary/Path frozen files are
   written and reported as `new_late_lock_created: false`.
2. **F2:** a real `SIGKILL` between remote commit creation and post-commitment
   abort handling leaves no abort marker; recovery after cutoff writes late
   primary/Path frozen files.
3. **F3:** publication timestamp is self-asserted and can be earlier than the
   RFC 3161 receipts; bundle timestamp authenticity is not enforced.
4. **F4:** abort marker is enforced when present, but abort write failures are
   swallowed and do not fail closed; a preserved journal recovers after cutoff
   with no abort marker.

**No repair was attempted during this audit.** The branch is audit-only and
records raw evidence, not implementation changes.

## Raw audit evidence (branch files)

- `research/spreads/ats40_audit/adversarial_audit.py`
- `research/spreads/ats40_audit/run_audit.py`
- `research/spreads/ats40_audit/evidence/adversarial_audit.json`
- `research/spreads/ats40_audit/evidence/adversarial_audit_stderr.log`
- `research/spreads/ats40_audit/evidence/reproduction_summary.json`
- `research/spreads/ats40_audit/evidence/evidence_checksum_verification.json`
- `research/spreads/ats40_audit/evidence/checksum_verification_stdout.txt`
- `research/spreads/ats40_audit/evidence/audit_summary.json`
- `research/spreads/ats40_audit/evidence/reproduced/` (raw logs and JSON)
- `research/spreads/ats40_audit/evidence/AUDIT_SHA256SUMS.txt`
