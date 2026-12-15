# NFL 3.2 • Week 15 private staging only

Requires the isolated 3.1 database. Apply schema.sql then dispatch.sql once there.
The Dec 16 timer invokes tick each minute. It stops at 11:35 Eastern.
No public access, pool changes, grade writes or production routes.

Build using Python 3.11+ with zoneinfo and the original 193-game 2026
history through Week 13 serialized as compact JSON with no trailing newline.
The worker checks its SHA-256. Keep inputs and output outside Git.

    python ops/nfl32/package.py history13.json worker.pyz
    python -I worker.pyz --preview < board.json > preview.json
    python ops/nfl32/test_worker.py worker.pyz board.json
    python ops/nfl32/replay.py worker.pyz board.json disposable.json

For the single scheduled staging run, the existing hourly watch retrieves
the private week15.pyz from runtime32, verifies the deployment digest,
and executes python -I worker.pyz with nfl_stage.input32() as JSON on stdin.
It passes the result to nfl_stage.accept32(jsonb) via the private database
connection. The publication job uses its own clock and rechecks the live
matchups before releasing the staged receipt. The watch may run late.
Never substitute a preview, replay or previous week. The scoring baseline
has no optional QB declarations in this run. C-QB therefore follows C.

Run negative.sql only with a recent test preview in the isolated database.
The transaction rolls back. Append-only triggers do not protect against
privileged administrative removal or loss of the provider account.
