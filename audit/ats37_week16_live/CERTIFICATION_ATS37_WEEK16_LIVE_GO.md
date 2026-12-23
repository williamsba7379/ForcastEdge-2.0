# Certification - ATS 3.7 Week 16 Live Execution GO

Research only. **NO BET.** No paid services. No production merge, deployment,
scheduling change or force push. No 2027 outcomes. Original 2027 blind
validation protocol, locked algorithms, five schedules and existing projects are
preserved.

## Certification status

- **Live Week 16 secondary prediction lock: GO.**
- **Separate 32-row Path research archive: GO.**
- **Early grading: NOT_RUN / NOT_STARTED (NO-GO before 2026-12-29T04:30:00.000Z).**
- **Independent human evidence review: NOT_PERFORMED.**
- **Execution time: inside the official window and before target and cutoff.**

The live run executed on 2026-12-23 at lock time
`2026-12-23T08:56:10.000Z` and published at
`2026-12-23T08:56:39.000Z` and `2026-12-23T08:56:55.000Z`. The official window
opened at `2026-12-22T04:30:00.000Z`, target completion was
`2026-12-23T15:30:00.000Z`, and the hard cutoff was
`2026-12-23T16:00:00.000Z`. The run completed early (`target_state=BEFORE_TARGET`)
and strictly before cutoff. No backdating, deadline extension or retrospective
lock was used.

## Basis for GO

- Development base unchanged at
  `56172bc365918d6ad22f077d93dd3721d8e86c8e`; audit base unchanged at
  `779781895536046dd4216cc318888cae88144534`. Live evidence is recorded on a
  new isolated branch based on the audit commit.
- Existing real reservation namespaces and local archive roots were empty before
  publication. No existing lock, reservation or archive was overwritten.
- Live in-window evidence: 8 free sources, all 6 required classes, 16 capture
  records in the manifest, all retrieved inside the window before lock. Latest
  capture seq 10 retrieved at `2026-12-23T08:55:38.415Z`; store head
  `705ba6920a7aaee73658b59b7597942d92c907c190044f9910ce1032ae498691`.
- Week 15 complete: 16/16 final, 16/16 with player stats and 16/16 with team
  stats, 0 pending, no deadline extension.
- All 16 verified `2026_16_*` games are present.
- Secondary lock: 16 games, **128** predictions, four models with 32 rows each:
  `ats32_market_trenches`, `ats33_market_agreement_only`,
  `ats33_market_disruption`, `movement`.
- Separate Path archive: **32** Path predictions on the same 16 games, outside
  the locked ATS 3.4 secondary archive rows, `graded=false`,
  `included_in_grading=false`, original 2027 protocol preserved.
- Feature provenance: 16 feature rows derived deterministically from the locked
  ATS 3.1-3.4 pipeline using the in-window late nfldata consensus snapshot,
  archived nfldata Monday/early snapshots, locked 2022-2025 nflverse raw files
  and live in-window 2026 captures. Reproduction against all 29 locked Week
  13-14 games passed (`all_passed=true`). Independent human evidence review was
  not performed and is not claimed.
- Real remote atomic reservations were created before archive writes, with
  independent `ls-remote` and reservation readback. No local-only reservation
  was used for the final lock.
- Real RFC 3161 timestamp custody: two distinct authorities/operators and two
  receipts for the secondary lock, and two distinct authorities/operators and
  two receipts for the Path archive. All four raw receipts passed OpenSSL
  timestamp and CMS verification against pinned roots.
- Both archives passed the strict independent verification commands on disk:
  `complete_binding_verified=true` for the secondary lock and full Path archive
  verification for the separate Path archive.

## Actual lock and archive hashes

| Item | SHA-256 |
| --- | --- |
| Actual secondary lock SHA (`lock.json`) | `c881477172ecea5c7111993c27f7d12989df1b371f550b7673082a50d21c77d9` |
| Secondary binding | `6f6b92d3c4fcba1b789371db113412eb21c7065b375df44ca70d3ccda9301cc3` |
| Secondary Path shadow | `d9fb2632d2b16af83f5f003a6f2288e031ed56d17f032fcacd729e1a12f747db` |
| Secondary timestamp bundle | `0c000fe59929c99e6b8370f8f02999ad28817a8d3d97985de7f8bcc1f275b064` |
| Path archive SHA | `f1b40577f5d43482ff1181479da73ab1463c3a1f87624aef1402eba707c6abf5` |
| Path binding | `2a573ae1142047f231aebed4a292f55481fdf397cd7eea41ef7b74ad3cccf835` |
| Path timestamp bundle | `3d2672757ec1d5a9b89cfdaaaf2cf8d85027b46bac88938c1da74e597849dcd1` |
| Reviewed feature rows file | `5d177de4199e57d34d3fe15339706e5c907508c48960466d557612f9ee2a077c` |
| Evidence manifest digest | `68d29948861990b3062ee3d7d0ca1adadb0e48bda761482795d8c090fdd02de2` |

## Remote reservation references

| Purpose | Remote ref | Remote ref commit SHA | Holder | Reserved at UTC |
| --- | --- | --- | --- | --- |
| Secondary lock | `refs/ats37-reservations/2026/week-16` | `fd1884e75276a830dfe93934c7ccd769dcff0f5d` | `ats37-week16-primary` | `2026-12-23T08:56:39.000Z` |
| Path archive | `refs/ats37-path-archive-reservations/2026/week-16` | `9733a6f9cf42d4b91471b1764e5d5d71ec5f2310` | `ats37-path-week16` | `2026-12-23T08:56:55.000Z` |

Both remote reservations reported `created=true`, `conflict=false`,
`retry=false`. Remote `reservation.json` readbacks match the published
reservation records and digest bindings.

## Real RFC 3161 receipts

| Archive | Authority | Operator | genTime UTC | Serial | Response SHA-256 |
| --- | --- | --- | --- | --- | --- |
| Secondary | FreeTSA | Free TSA | `2026-12-23T08:56:41.364Z` | `0B118C52` | `22eaaf1aa18f0b3425596c053327344a7dee478b48707979479287958a07ecd7` |
| Secondary | DigiCert | DigiCert, Inc. | `2026-12-23T08:56:41.000Z` | `EB218D4B1705207B6723F378D93CF4C6` | `c928c3fe534310d623ae539a5d53315d4865a971765344d4abb465f2b5920a7a` |
| Path | FreeTSA | Free TSA | `2026-12-23T08:56:57.509Z` | `0B118C9B` | `b1519b4041b3fce3d6df14f1f0e5c8cb9866aa407d464b55d5c6a6a4783d56a4` |
| Path | DigiCert | DigiCert, Inc. | `2026-12-23T08:56:57.000Z` | `A67E7FC0417690EF755BAFD1C0E5BD9B` | `2c31257f1ad290f1a717e9792cd2662dbbfdd2ed10de5250ad7462f97078541c` |

All receipt genTimes are after the lock/binding time and strictly before cutoff.
Raw `.tsq`, `.tsr`, extracted token and OpenSSL verification results are in
`artifacts/receipts/` and `artifacts/archive/2026/week-16/timestamps.json` /
`artifacts/path_archive/2026/week-16/timestamps.json`.

## Archive locations

- Secondary immutable archive (workspace):
  `scratch/ats37_week16_archive/2026/week-16/` with `lock.json`,
  `path_shadow.json`, `timestamps.json`, plus
  `scratch/ats37_week16_archive/archive_manifest.jsonl`.
- Path immutable archive (workspace):
  `scratch/ats37_week16_path_archive/2026/week-16/` with `path_archive.json`
  and `timestamps.json`.
- Package copies: `artifacts/archive/` and `artifacts/path_archive/`.
- Raw outputs, logs, evidence store, feature provenance and receipts are under
  `artifacts/`; the summary and package hash manifest are under `results/`.

## Preserved constraints and grading

No score capture or grading command was run. Earliest final-score capture is
`2026-12-29T04:30:00.000Z`; grading remains NOT_STARTED. When grading is later
allowed, it must use only the four locked secondary models and report `NO BET`
and `clv=unavailable`; Path must remain ungraded. No executable multi-book odds
or true CLV are claimed. No 2027 outcome was accessed, and no production branch,
schedule, deployment or existing project was modified.

## Honest limitations

- Independent human evidence review is **NOT_PERFORMED**; deterministic feature
  reconstruction and historical reproduction are not human review. RFC 3161
  receipts prove timestamp integrity only.
- Market evidence is a single consensus proxy. No verified executable multi-book
  odds and no true CLV exist (`clv=unavailable`).
- The production schedule snapshot lacks Weeks 17-18; isolated coverage was
  prepared but the production schedule was not modified.
- One physical host was used; no physical two-host test is claimed.
- DigiCert timestamp endpoints use pinned HTTP transport; receipts and signer
  chains are cryptographically verified, and transport is not HTTPS. FreeTSA
  endpoints are HTTPS.
