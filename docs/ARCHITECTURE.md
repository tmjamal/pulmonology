# Architecture

```
devices / vendor DBs / HIS
        |  (files, HL7 v2 over MLLP, DICOM, SQL read-only)
   [ edge gateway: spool + retry ]            <- edge/gateway.py
        |
   adapters (parse only)                      <- pulmohub/adapters/*
        |
   ingest pipeline                            <- services/ingest.py
     evidence store (SHA-256, write-once)  -> original bytes never change
     device registry / firmware / clock    -> DI-001, DI-017, DF-012
     patient + order matching              -> never auto-merges patients
     terminology + units (versioned)       -> original value kept beside converted
     waveform store (float32 + counts)     -> NFR-015 integrity counts
     advisory QC, alert rules              -> never blocks, never silently fixes
        |
   canonical store (SQLAlchemy)               <- models.py
        |
   reports (draft -> signed snapshot -> amended v+1)
        |
   one report document ──> HL7 ORU | FHIR Bundle | HTML | PDF     <- services/outputs.py
        |
   outbox (retry, backoff, dead-letter alert) <- services/distribution.py
```

Principles
- Adapters only translate; all rules live in the pipeline.
- Every format is rendered from the same signed snapshot, and a test proves HL7, FHIR and the document carry identical values.
- Quarantine instead of loss; flag instead of fix.
- Naive UTC datetimes in the database; the source's local time and offset are kept on the study.
- No clinical reference data and no guessed vendor schemas are shipped.
