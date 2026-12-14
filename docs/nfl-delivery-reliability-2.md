# NFL Delivery Reliability 2.0 staging record

## Week 14 evidence (December 9, 2026)
- The GitHub repository-wide main Actions query (created December 9–10 UTC)
  returned 11 records, six schedule events. None of the six belonged to the
  Wednesday review workflow (ID 391889444). Its sole visible run in the query
  was manual run 48355320398, started at 16:56:14 UTC. Its artifact 16311205768
  is the review-only recovery and is not an on-time delivery receipt.
- The production Wednesday slots were 15:17, 15:37, 16:00, 16:07, 16:15 and
  16:30 UTC. No December 9 scheduled Wednesday run or job log is exposed.
  We cannot conclude why the scheduler did not produce a visible run.
- In the comparison case, scheduled run 47165437331 started December 3 at
  17:42:22 UTC; job 144464114888 failed at the Wednesday review window gate,
  with downstream steps skipped. The configured single December 2 slot at
  that revision was Wednesday 16:00 UTC. This is evidence of a prior late
  start, not a root-cause finding for December 9.

## Staging, not production
- Native preparation opens at 10:00 Eastern. An independently hosted scheduler
  can call the checked-in dispatch client with an explicit repository and ref,
  using a dedicated installation identity with repository Actions write access.
  Set FORECASTEDGE_RECOVERY_ACTOR only after approving the service identity and
  environment. Use America/New_York for 10:40 prepare, 11:07 deliver, and 11:30
  verify. The client validates the slot and binds the request to the local date.
  An accepted dispatch is not evidence of job execution or delivery.
- The official cutoff is still 11:00. Eligible archive recovery searches every
  preparation slot, including after a timeout or corrupt receipt. Publication
  jobs are serialized and do not overwrite a verified archive. A missing
  eligible archive on the backup triggers a separately named late review.
  Late review is never a successful official delivery; it does not change picks.
- Verification checks artifact provenance, transport SHA-256, member hashes,
  the printable report, four-model/NO BET coverage, and receipt time strictly
  before 11:30 Eastern and the earliest kickoff. Artifact integrity and
  upload time are evidence of publication, not a recipient read receipt.
- At 11:30 the independently hosted client can run `check-receipt` directly,
  without waiting for Actions to schedule a job. It must pair a failed check
  with its out-of-band alert (and alert when the check cannot reach GitHub),
  and distinguish a late-review artifact from on-time publication. No scheduler,
  app, secret, external alert, live dispatch, production merge or deploy is
  configured or performed by this branch. An isolated live rehearsal remains
  necessary before production use.

Run the acceptance suite:
```sh
python -m unittest discover -s tests -p 'test_nfl_delivery_reliability_2.py' -v
```
