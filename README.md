# PulmoHub Starter (v0.1)

Vendor-neutral pulmonology integration platform starter implementing the SRS:
- Edge-style device adapters (spirometry, blood gas, FeNO, CPAP, sleep, ventilator, DICOM)
- Canonical FHIR R4 model with LOINC coding
- Evidence storage with SHA-256
- FHIR DiagnosticReport/Observation read API
- HL7 v2 ORU outbox + builder
- De-identified research export

## Quick start (Windows PowerShell)

    cd C:\pulmonology
    python -m venv .venv
    .\.venv\Scripts\Activate.ps1
    pip install -r requirements.txt
    uvicorn pulmohub.main:app --reload --port 8000

Open http://localhost:8000/docs for Swagger UI.

## Try an ingest

     = Get-Content sample_data\spirometry_sample.json -Raw
    Invoke-RestMethod -Uri http://localhost:8000/api/ingest/ -Method Post -ContentType "application/json" -Body 

## Test

    pytest -q

## Scope note
This is a starter implementing the SRS architecture (adapters -> canonical -> distribution)
and the priority formats from SRS 5.2. It omits persistent DB, real DICOMweb, PSG waveform viewer,
Modality Worklist broker, IHE DEC, SSO/LDAP, audit log, and regulatory certification.
