# Traceability (SRS v0.2 -> code)

Status values: **Implemented** (code + test), **Partial**, **Not implemented**, **Deployment** (left to the site).
Only requirements I verified against code are listed individually. Anything not listed has **not** been individually
checked, and should be treated as unverified until you review it against the SRS.

| Req | Status | Where |
|---|---|---|
| FR-001 orders (API and HL7 ORM) | Implemented | services/orders.py, inbound.py, test_api |
| FR-002 scheduling conflict warnings | Implemented (no dedicated test) | orders.conflicts |
| FR-003 HL7 ADT/ORM/ORU inbound over MLLP | Implemented | mllp.py, inbound.py, test_mllp_roundtrip |
| FR-004 device worklist | Partial: JSON only, no DICOM MWL | orders.worklist |
| FR-005..008 matching, reconciliation, correction | Implemented | matching.py, clinical.recon_*, core.correct_patient |
| FR-012 advisory QC flags | Implemented | ingest._store_waveforms |
| FR-017 quarantine, no loss | Implemented | ingest.ingest_bytes, test_ingest |
| FR-022 physician measurement edit with original kept | Implemented (no dedicated test) | reports.edit_measurement |
| FR-027 device vs physician interpretation separate | Implemented | models.Report, reports.update_draft |
| FR-028 reference equations recorded | Implemented (needs data you supply) | pft.py |
| FR-030/031 sign, immutable, amend | Implemented | reports.py, test_api |
| FR-032 same content in every format | Implemented | outputs.clinical_digest_*, test_report_sign_distribute |
| FR-033 distribution with retry and dead letter | Implemented | distribution.py, test_outbox_retry |
| FR-036 corrected message "C" on amendment | Implemented | outputs.build_oru, test_amendment |
| FR-040 audit | Implemented | audit.py, test_audit_chain |
| FR-041 clinical read role + break-glass | Implemented | deps.clinical, test_clinical_read |
| FR-043 expiring share link with one-time code | Implemented (no lockout) | integration.share |
| FR-045 discrete results to HIS | Implemented (HL7 OBX, FHIR) | outputs.py |
| FR-050..055 research export / alert approval | Implemented in part; see docs/GAPS.md | research.py, alerts.py |
| DI-001 device onboarding before enable | Implemented | clinical.enable_device |
| DI-014 evidence-only capture | Implemented | evidence_only.py |
| DI-017 firmware / schema allow-list | Implemented | ingest._persist, sqlsource |
| DI-019 read-only vendor SQL extraction | Implemented mechanism, no vendor schema | adapters/sqlsource.py |
| DF-009 versioned mappings | Implemented | terminology.py |
| DF-012 device clock offset | Implemented | ingest._to_utc |
| DF-013/014 UCUM units, derivation record | Implemented | terminology.py, pft.py |
| API-002 HL7 inbound | Implemented | inbound.py |
| API-004 FHIR read | Implemented (read/search only) | api/integration.py |
| API-005 DICOMweb | Partial: STOW, QIDO (study level), WADO study fetch | api/integration.py |
| NFR-004 windowed waveform access | Implemented | core.waveform_tile |
| NFR-010 edge buffering | Implemented (spool); 72 h not load-tested | edge/gateway.py |
| NFR-015 sample count integrity | Implemented | ingest, test_ingest |
| SEC-004 tamper-evident audit | Implemented (see GAPS) | audit.py |
| SEC-005 break-glass | Implemented | deps.py |
| SEC-006 role separation | Implemented | security.validate_roles, test_sec006 |
| SEC-007 session timeout | Implemented (token expiry) | security.read_token |
| SSO / MFA / TLS / at-rest encryption | Deployment | docs/GAPS.md |
| CMP-* regulatory | Not implemented (organisational) | n/a |
