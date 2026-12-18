# bfo_research26 migrations (4.7 additive guard layer)

Research only. **NO BET.** Apply only to the isolated staging Supabase archive
project after separate approval. Never apply to production.

Existing 4.5 migrations 001-005 and 4.6 migration 006 are unchanged. 4.7 adds
one additive file:

- `007_research47_source_auth.sql`
  - Creates `bfo_research26.source_manifest` (RLS enabled, no API grants) and
    seeds approved hosts: nflverse-data GitHub releases, Open-Meteo Previous
    Runs, and official NFL team news hosts.
  - Creates `guard47_source_ok()` and triggers `guard47_evidence` and
    `guard47_card` on `evidence` and `archive_cards`. Existing 4.6
    `guard46_*` triggers remain first and unchanged.
  - Rejects unauthenticated sources (`example.invalid`), publisher mismatch,
    pinned digest/length mismatch, unverified binary bytes, and official team
    pages without `raw_text`.
  - Rejects prospective evidence committed at/after `freeze_at` and cards
    without pre-freeze verified authenticated evidence. The Week 15 staging
    envelope (`week=15`, `staging_only=true`, slot prefix
    `u44stage-delivery-w15-`) keeps its explicit 4.6 cutoff/segregation.
  - Adds `get_research_evidence(uuid)` granted only to
    `bfo_research_worker`. No broad role gets EXECUTE. No table or schema
    privilege is granted to any API role.

`007` is additive and idempotent: it creates a new locked table, new functions
with `create or replace`, `drop trigger if exists` only for its own triggers,
and uses `on conflict do nothing` for manifest seeds. It never drops, alters,
truncates, updates, or deletes existing archive rows or columns.

Local verification commands and logs:

```bash
PGLITE_SCRATCH=/tmp/pglite-test node ../tools/verify_migrations_47.mjs
PGLITE_SCRATCH=/tmp/pglite-test node ../tools/verify_upgrade_006_to_007.mjs
PGLITE_SCRATCH=/tmp/pglite-test node ../tools/verify_46_compat_47.mjs
```

Results: fresh 001-007 36/36; upgrade 001-006 with historical rows -> 007
18/18; 4.6 guards/rollback compatibility 6/6. Historical rows are byte-for-byte
unchanged, append-only triggers hold, no schema exposure, and zero test rows
remain after rollback checks.
