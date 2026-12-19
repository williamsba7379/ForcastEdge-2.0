# 4.8 targeted readiness — HOLD, research only, NO BET

Base 57b0538bf70b141d5332d9cb3f3a8c1909f6e99d. No live changes authorized.
Use 008_structural_candidate.sql only as a review candidate, NOT an approved migration.
The original 008 includes global pg_net ACL changes and unconditional research cron
replacement even when the owner transfer/revokes fail. The candidate removes all of
section 8. Do not apply both variants; do not apply either until reviewed and approved.

## Live observations (read only)
- Render srv-dcikenqvcj2c7385cbe0 is on 4.5, free, auto deploy off. Failed
  dep-dcikeo2vcj2c7385cc2g built successfully, exited CONFIG: ARCHIVE_CONFIG.
  Direct names omit RESEARCH45_WORKER_KEY, RESEARCH42_RECEIPT_KEY,
  RESEARCH42_WORKER_HMAC. Linked groups are not included in the connector listing.
  Confirm group metadata before provisioning; no new Render API key needed.
- Supabase lsedvcyicbsjtehtnqox: postgres is not superuser or member of
  supabase_admin; pg_net and net owned by supabase_admin; no schema grant option.
  007 and 008 objects absent. Seven active cron jobs, last database runs succeeded;
  this is not proof of delivery. Two historical archive hashes match.
- Managed role limitations: https://supabase.com/docs/guides/database/postgres/roles-superuser
  Request supported owner-level ACL remedy from Supabase support, not elevation,
  extension removal, or broad revocation. Ask whether PUBLIC grants can be removed
  while retaining exact scheduler execution roles and managed platform dependencies.
  If unavailable on current plan, stop; no paid upgrade or security exception.
  Alternative design: separate restricted direct DB connection/role with no net
  privileges only if owner-level PUBLIC grants can be removed; otherwise evaluate
  isolated database or non-DB research scheduler under separately approved scope.
  Keeping net unexposed reduces HTTP reachability but does not remove SQL privileges.

## Independent attestation and input binding
Current worker48 constructs SourceAttestor from RESEARCH48_ATTESTATION_KEY.
SourceAuthenticator validates supplied URL/publisher/bytes, not independent fetch.
Separate acquisition/verifier process must own signing key and independently fetch
allowlisted HTTPS sources, validate redirects, publication and retrieval timestamps,
coverage against an independently verified slate, and derive the exact model document.
It must not accept arbitrary worker-supplied digest/document as a signing request.
Store verifier key only in independent verifier and protected DB verifier custody
(or use asymmetric signatures and a public verification key after compatibility tests).
Publication worker must have neither signing key nor enqueuer credential; it reads
sealed input bundles and cannot insert new attestations. Separate intake role and
RPCs; revoke intake RPCs from publisher. Current 4.8 roles do not enforce this.
Bind canonical model document bytes, full slate, timestamps, engine revision and
source manifest to signature; use unambiguous canonical encoding, not delimiter
concatenation of unconstrained strings. Current guard48_bundle checks declared
snapshots_sha256 and hashes of declared manifests, not recomputation of the exact
document consumed by the engine. 4.5 live acquisition hashes pretty-printed file
bytes; fixture uses canonical JSON. Define a versioned document hash and test both.
Current local lifecycle uses injected fixture, not live acquisition. No actual
independent verifier implementation or live source run certified here.

## Acceptance sequence (approval required before any live change)
1. Read-only baseline: seven scheduler IDs, owners, schedule and command hashes,
   last run statuses, archive counts/hashes, ACL matrix, Render branch/revision,
   environment names including linked groups. Do not read credential values.
2. Verify the supported `pg_net` isolation requirement (`pgnet_isolation_verified`)
   instead of an owner-remedy gate: leave `net` ownership, platform grants and
   ACLs untouched, inventory all dependencies, and prove in a disposable local
   database that the structural migration makes no `net` ACL changes and keeps
   official scheduler execution privileges. Do not replace existing research
   cron as part of structural migration.
3. Complete independent verifier, canonical document binding, full-slate validation,
   restart-safe atomic intake and real acquisition tests in isolated branch. Run
   001-008 upgrade/regression against actual PostgreSQL locally; test missing
   input, forged digest, changed document, invalid redirect, late input, partial
   intake, duplicate publication, lease recovery, deadline and NO BET.
4. Obtain explicit approval for staging migrations, restricted API access and
   credential provisioning. Verify both restricted roles, denied cross-role RPCs,
   no direct table grants, no net access. No service_role credential in worker.
5. Obtain separate approval for Render staging deployment. Verify exact revision,
   health, real pre-freeze acquisition, sealed bundle before cutoff, restart
   and expired lease, publish from persisted inputs only, immutable receipt
   and complete coverage, no duplicate and no post-deadline archive.
6. Only after successful rehearsal and explicit approval, switch research tick
   separately with rollback to exact previous schedule. Verify all seven
   schedulers and actual iPhone failure and delivery receipts. Keep official
   A/B/C/C-QB, Model B, KILLA B, NO BET, frozen cards and archives unchanged.
7. Any failure => BLOCKED / NO BET; no fallback to synthetic or historical replay
   labeled live. Week 16 unattended research remains NO-GO.

## Tests
Eleven local Python readiness metadata tests passed; seven source transformation
assertions passed. These tests do not test live credentials, execute live SQL
or prove real acquisition. Full repo checkout blocked by container DNS; connector file
review is not independent end-to-end execution. No live writes or paid services.
