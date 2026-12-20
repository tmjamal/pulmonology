# Known gaps and honest limits

PulmoHub v0.2.0 is a reference implementation of the SRS v0.2. It is **not a certified medical device** and has
had no clinical validation, penetration test or regulatory review. Do not use it for patient care until your
organisation has done that work.

| Area | State |
|---|---|
| Clinical reference data | None shipped. GLI (or other) tables must be loaded from CSV into `PULMOHUB_REFERENCE_DIR`. `apply-reference` returns 404 until you do. |
| LOINC mappings | Defaults in `pulmohub/data/terminology_defaults.json` are all `verified=false`. A clinician or terminologist must verify each before reliance. |
| Vendor SQL (Ascent / ExpAir / SentrySuite) | The extraction mechanism, read-only guard and watermarking are implemented and tested against SQLite. **No vendor table or column names are shipped** (SRS Q10); `docs/sql-source-example.json` is a placeholder. |
| Vendor device parsers | Generic adapters only (HL7 v2, GDT, EDF/EDF+, DICOM, pulmohub-csv). Per-model export formats (BodyBox, HypAir, etc.) need sample files and an adapter each. |
| DICOM Modality Worklist | Worklist is available as JSON (`/worklist`). A DICOM MWL SCP (pynetdicom) is **not implemented**; FR-004 is therefore Partial. |
| PDF output | Plain reportlab PDF, Latin text. **No PDF/A, no Arabic or other RTL shaping in PDF.** HTML output sets `dir=rtl` for RTL languages. |
| Authentication | Local users with scrypt hashes and HMAC tokens. SSO/LDAP/MFA are integration points only (the token carries an `mfa` flag but nothing enforces a second factor). |
| TLS / encryption at rest | Deployment responsibility (reverse proxy, disk or database encryption). Not done in code. |
| Evidence integrity | SHA-256 write-once store and hash-chained audit log. The chain detects tampering; it does not prevent a DBA with write access from rewriting the whole chain. Ship audit entries to an external WORM store for stronger guarantees. |
| Database | SQLite by default. PostgreSQL is supported via SQLAlchemy but not load-tested; there is no migration tool (Alembic) yet. |
| Performance | NFR targets have not been measured. |
| Research export | Safe-harbor style rules are a best effort (dates shifted, ages 90+ aggregated, free text scrubbed by pattern). Free-text scrubbing is not guaranteed to catch every identifier; review exports manually. DICOM burned-in pixels are flagged, not removed. |
| Share links | Token plus one-time code; no rate limiting or lockout on the code yet. |
| Alert delivery | Alerts are rows shown in the UI and webhooks; no pager/SMS integration. |
