# PulmoHub

Vendor-neutral integration and reporting platform for a pulmonology department (spirometry, body box, DLCO,
FeNO, ABG, polysomnography, ventilator and imaging data), implementing the PulmoHub SRS v0.2.

> **Not a certified medical device.** No clinical validation, penetration test or regulatory review has been
> done. Read [docs/GAPS.md](docs/GAPS.md) before you rely on anything here.

## What it does
- Ingests device output (HL7 v2, GDT, EDF/EDF+, DICOM, CSV, and read-only vendor SQL such as Ascent/ExpAir) through adapters.
- Keeps the original file untouched (SHA-256, write-once), then stores a canonical record: patient, order, study, observations (UCUM units, versioned code mappings), waveforms.
- Never merges patients automatically; uncertain matches go to a reconciliation queue. Unparseable files go to quarantine.
- Reports: draft, sign (pulmonologist only), amend as a new version. HL7 ORU, FHIR Bundle, HTML and PDF come from one signed snapshot.
- Outbox with retry, backoff and dead-letter alert. HL7 MLLP server and client. FHIR read API. DICOMweb STOW/QIDO/WADO.
- Hash-chained audit log, break-glass access, role separation, share links, research export with de-identification.
- Edge gateway that buffers files locally when the server is unreachable.

## Run
```bash
pip install -e ".[dev]"
pytest
export PULMOHUB_SECRET="$(python -c 'import secrets;print(secrets.token_urlsafe(48))')"
pulmohub init-db
pulmohub create-user admin --roles admin
pulmohub serve            # http://127.0.0.1:8000  (UI)  /docs (API)
pulmohub mllp --port 2575 # HL7 listener
pulmohub outbox-worker
pulmohub edge ./dropfolder --url http://hub:8000 --token <token> --adapter pulmohub-csv
```
Also see [docs/HOSPITAL_READINESS.md](docs/HOSPITAL_READINESS.md). Hospital install: see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). Docker: `docker compose up` (set `PULMOHUB_SECRET`; put TLS in front).

## Layout
`pulmohub/adapters` parsers · `pulmohub/services` pipeline, reports, distribution · `pulmohub/api` FastAPI · `pulmohub/web` UI ·
`edge/` gateway · `docs/` architecture, traceability, gaps · `tests/`.

Configuration is by `PULMOHUB_*` environment variables (see `pulmohub/config.py`).
