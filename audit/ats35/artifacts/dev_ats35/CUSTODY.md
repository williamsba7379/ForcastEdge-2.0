# ATS 3.5 Timestamp Custody Evidence and Live Results

All live probes were executed on 2026-12-20 from this workspace with real HTTP
submissions and OpenSSL 3.0.13. No paid service was used. Probe receipts are
bound with purpose `TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK`; they are **not** a
prediction lock.

## Pinned trust anchors

`anchors.json` pins four roots from four distinct operators:

| Authority | Operator | Endpoint | Transport | Root DER SHA-256 |
| --- | --- | --- | --- | --- |
| `freetsa` | Free TSA | `https://freetsa.org/tsr` | HTTPS | `a6379e7cecc05faa3cbf076013d745e327bbbaa38c0b9af22469d4701d18aabc` |
| `digicert` | DigiCert, Inc. | `http://timestamp.digicert.com` | HTTP | `552f7bdcf1a7af9e6ce672017f4f12abf77240c78e761ac203d1d9d20ac89988` |
| `sectigo` | Sectigo Limited | `https://timestamp.sectigo.com` | HTTPS | `e793c9b02fd8aa13e21c31228accb08119643b749c898964b1746d46c3d4cbd2` |
| `globalsign` | GlobalSign nv-sa | `http://timestamp.globalsign.com/tsa/r6advanced1` | HTTP | `2cabeafe37d06ca22aba7391c0033d25982952c453647349763a3ab5ad6ccf69` |

Root certs are stored in `anchors/*.pem`. `tsa.load_anchors()` checks the
anchor JSON schema, distinct operators, DER fingerprint and certificate parse;
any modification fails closed. For Sectigo, the pinned USERTrust root verifies
the cross-signed Sectigo R46 chain returned inside the token. GlobalSign pins
the official Root R6. FreeTSA uses its pinned root and HTTPS. DigiCert's HTTPS
port 443 is unreachable from this environment; HTTP POST returns a valid
RFC 3161 token verified against the pinned DigiCert root (signature and digest
integrity are still cryptographically checked, transport confidentiality is not
available on that endpoint).

## Live verified probe receipts

`live_tsa_receipts.json` (probe 2026-12-20T10:33:43Z, cutoff
2026-12-20T10:48:43Z) contains 4 real receipts, all `Granted`, all verified
against their pinned roots, distinct signers and operators:

| Authority | Operator | genTime | Serial | Signer |
| --- | --- | --- | --- | --- |
| DigiCert | DigiCert, Inc. | 2026-12-20T10:33:43.000Z | `54EF58E5EAE0A07B4AF0CB784A496451` | DigiCert SHA256 RSA4096 Timestamp Responder |
| FreeTSA | Free TSA | 2026-12-20T10:33:43.404Z | `0AFCFFBD` | Free TSA TSA certificate |
| GlobalSign | GlobalSign nv-sa | 2026-12-20T10:33:44.000Z | `06CBFA3C1B6112F5426A947CFBDDD6B3F5A60AA2` | GlobalSign R45 TSA for CodeSign |
| Sectigo | Sectigo Limited | 2026-12-20T10:33:44.000Z | `2F07C422D466E5D6E9E11556F55504AED8F1FA1B` | Sectigo Public Time Stamping Signer |

Custody summary: `receipt_count=4`, `distinct_authorities=4`,
`distinct_operators=4`, `independent_timestamp_proof=true`,
`independent_human_evidence_review=false`. Raw query/response bytes, record
hashes and the full custody summary are in the JSON file. Verification was
done with `openssl ts -verify` against each pinned root, plus `openssl cms
-verify` over the extracted token content and `openssl x509` signer checks.

Refresh the probe later with:

```bash
../../../venv/bin/python -m ats35.probe
```

## Free TSA availability investigation

`tsa_availability.json` records the reproducible live check
(`python -m ats35.availability`, HTTP probes on 2026-12-20):

| Endpoint / service | Result | ATS use |
| --- | --- | --- |
| FreeTSA `GET https://freetsa.org/tsr` | HTTP 403; GET unsupported | — |
| FreeTSA `POST https://freetsa.org/tsr` | HTTP 200, Granted, verified with pinned root | **Pinned, verified** |
| DigiCert `POST https://timestamp.digicert.com` | connection failed (port 443 unreachable) | — |
| DigiCert `POST http://timestamp.digicert.com` | HTTP 200, Granted, verified with pinned root | **Pinned, verified** |
| Sectigo `POST https://timestamp.sectigo.com` | HTTP 200, Granted, verified with pinned root | **Pinned, verified** |
| Sectigo `POST http://timestamp.sectigo.com` | HTTP 200, Granted | Fallback transport |
| GlobalSign `POST http://.../tsa/r6advanced1` | HTTP 200, Granted, verified with pinned root | **Pinned, verified** |
| Entrust `POST http://timestamp.entrust.net/TSS/RFC3161sha2TS` | HTTP 200, Granted; signer `O = Sectigo Limited, CN = Sectigo Public Time Stamping Signer R37` | **Rejected as independent**: same operator as Sectigo |
| Certum `POST http://time.certum.pl` | HTTP 200, Granted; signer Asseco/Certum; system-CA OpenSSL verify passed | Informational only, not pinned |
| Apple `POST http://timestamp.apple.com/ts01` | HTTP 200, Granted; signer Apple Inc.; system-CA verify failed (Apple root not in system store) | Informational only, not pinned |
| SSL.com `POST http://ts.ssl.com` | HTTP 200, Granted; signer SSL.com; system-CA verify passed | Informational only, not pinned |
| Starfield `POST http://tsa.starfieldtech.com` | DNS failure | unavailable here |
| OpenTimestamps 4 calendars | HTTP 200, pending proofs only | **Not completed certification** |

`openssl_verify_system_ca_informational` in `tsa_availability.json` is an
informational system-store check only. Only pinned-root verification counts for
ATS custody. Requiring two independent operators is feasible and satisfied by
4 live verified receipts.

## OpenTimestamps

`live_ots_proofs.json` records live submissions of a probe digest to four
calendars: `alice.btc.calendar.opentimestamps.org`,
`bob.btc.calendar.opentimestamps.org`,
`finney.calendar.eternitywall.com`, `btc.calendar.catallaxy.com`. Each returned
HTTP 200 with a proof containing only pending calendar attestations. `ots.py`
parses the varbytes proof, reports pending calendar URLs, and classifies it
`PENDING_CALENDAR_RECEIPT_NOT_COMPLETED` with
`completed_independent_timestamp=false`. Bitcoin attestations are parsed but
reported `BITCOIN_ATTESTATION_UNVERIFIED_NOT_ACCEPTED`; no Bitcoin block-header
verification is implemented. OTS proofs cannot satisfy the RFC 3161 custody
requirement and are rejected where an RFC 3161 receipt is required.

## Negative tests in `test_ats35.py`

Covered against real live receipts and ephemeral synthetic TSAs:

- forged/tampered CMS signature bytes, invalid DER, bad base64, record-hash
  mismatch, metadata tamper, wrong digest field — rejected;
- unknown/unpinned authority, wrong root fingerprint, operator mismatch,
  endpoint mismatch, wrong Scheme (`opentimestamps`) — rejected;
- replaced receipt (response bytes from another TSA), wrong binding digest —
  rejected;
- missing receipts, single receipt, duplicate authority, two authorities with
  the same operator, duplicate response bytes — rejected;
- late genTime at cutoff, genTime before lock, delayed retrieval at cutoff,
  request at/after cutoff, future-clock `now` manipulation — rejected;
- pinned anchor file bit flip — rejected at load;
- network outage (`URLError`) during query submission and receipt issuing —
  fails closed, no receipt accepted;
- pending OTS and Bitcoin-attestation proof — never completed certification;
- tampered lock bytes, tampered receipt bundle, missing receipt bundle, extra
  unlisted receipt bundle, tampered archive manifest, first-lock duplicate
  write, manifest content mismatch, evidence entry at cutoff/lock time,
  `as_of` at cutoff, missing market class — rejected.

Synthetic TSA keys are generated in temporary directories by
`synthetic_tsa.py` and are test-only. The synthetic rehearsal in
`rehearsal_synthetic.json` creates ephemeral test TSAs, a synthetic Week 16
archive, evidence store, scores and grade; all 19 checks pass. It is not real
2026 data or custody.

## Independence boundaries

- **Independent timestamp proof:** satisfied by pinned-root RFC 3161 verified
  receipts from distinct operators over the same binding digest. It proves the
  digest existed and was signed at the TSA genTime.
- **Not independent human review:** no second human reviewed evidence captures,
  source accuracy or model inputs. All evidence was collected under one
  collector account; collector timestamps and the local hash chain are not
  independent proof.
- **No verified executable odds or true CLV:** market snapshot is one consensus
  proxy.
