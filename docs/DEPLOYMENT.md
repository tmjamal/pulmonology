# Deploying PulmoHub in a hospital

> PulmoHub is **not a certified medical device** and has had no clinical validation or security review (see GAPS.md).
> Treat a first installation as a **pilot in shadow mode**: it runs beside the existing vendor systems (integration
> mode A) and nobody acts on its output until your clinical safety process has signed it off.

## 1. Layout

```
 Users' browsers ──HTTPS 443──> [ reverse proxy (TLS) ] ──127.0.0.1:8000──> pulmohub serve
                                                                             pulmohub mllp         <── HL7 from HIS / interface engine (2575)
 Lab PCs next to devices                                                     pulmohub outbox-worker ──> HIS / FHIR / webhooks
   [ edge gateway ] ──HTTPS 443 (outbound only)──> proxy                     PostgreSQL (5432, internal only)
 Vendor PFT servers (Ascent, ExpAir, SentrySuite) <──read-only SQL── aggregator host (a PulmoHub process)
```

| Port | From -> to | Purpose | Rule |
|---|---|---|---|
| 443 | users, edge gateways -> proxy | web, API, DICOMweb, FHIR | the only port users see |
| 8000 | proxy -> app | plain HTTP between proxy and app | bind to 127.0.0.1 only |
| 2575 | HIS / interface engine -> app | HL7 v2 over MLLP (`pulmohub mllp`) | allow only the HIS addresses |
| (HIS port) | app -> HIS | outgoing results (destination type `hl7_mllp`) | allow app server -> HIS only |
| 1433 or vendor port | aggregator host -> vendor DB | read-only SQL extraction | read-only account, that host only |
| 5432 | app -> PostgreSQL | database | internal only, never exposed |

DICOM C-STORE (port 104) and DICOM Modality Worklist are **not implemented**; imaging uses DICOMweb over 443.

## 2. Install (Linux server, example)
```bash
sudo useradd -r -m pulmohub && sudo -u pulmohub -i
python3 -m venv ~/venv && . ~/venv/bin/activate
git clone https://github.com/tmjamal/pulmonology app && cd app
pip install ".[postgres]"
```
Environment file `/etc/pulmohub.env` (readable only by the service user):
```
PULMOHUB_ENV=prod
PULMOHUB_SECRET=<48+ random characters; keep it stable, changing it signs everyone out>
PULMOHUB_DB_URL=postgresql+psycopg://pulmohub:<password>@dbhost/pulmohub
PULMOHUB_EVIDENCE_DIR=/srv/pulmohub/evidence       # original device files, never edited
PULMOHUB_WAVEFORM_DIR=/srv/pulmohub/waveforms
PULMOHUB_REFERENCE_DIR=/srv/pulmohub/reference     # GLI etc. CSV files YOU supply
PULMOHUB_MLLP_PORT=2575
```
Three services (systemd `EnvironmentFile=/etc/pulmohub.env`, `Restart=always`):
`pulmohub serve --host 127.0.0.1`, `pulmohub mllp`, `pulmohub outbox-worker`.
On Windows run the same three commands as services with NSSM. Put nginx (or IIS ARR) in front for TLS.

First run: `pulmohub init-db`, then `pulmohub create-user <name> --roles admin`.
Create separate people for separate duties: administer, sign and export roles must not be held by one user.

**Backups (you must set these up):** the database, `EVIDENCE_DIR` and `WAVEFORM_DIR` together, on a schedule, with a tested restore.
The evidence folder is the legal record of what each device sent.

## 3. Bring devices in (what the admin does)
1. **Devices & system** tab shows the HL7 listener, queue, disk and every device with a status badge:
   *OK*, *No data yet*, *Silent* (no data within the limit you set), *Errors*, *Disabled*.
2. **Manage -> Register device from catalog**: pick the device, enter its serial and location. It starts **disabled**.
3. Open the device in the console: save its host/port/protocol, expected-silence limit, firmware list, clock offset.
   **Test connection** proves the port is reachable (not that the data is valid).
4. Get a **sample export** from the device, strip identifiers, load it on a test system and compare every value with the vendor's own report.
   Only then **Enable device** (your name is recorded).
5. Watch **Open errors**. Rejected files (unknown device, firmware not on the list, unreadable file) are quarantined, never lost.
   Fix the cause, re-send, then *Mark handled*.
6. Record calibrations. Overdue or missing calibration is flagged.

Vendor databases (Ascent / ExpAir / SentrySuite): get written permission from the vendor, a read-only database account,
and the schema, then fill `docs/sql-source-example.json`. Never point it at a live vendor database with a writable account.

## 4. Connect the HIS
- Inbound: ask the HIS team to send ADT (patients), ORM (orders) and, if wanted, ORU to `host:2575`. A merge (A40) is queued for a person, never applied automatically.
- Outbound: Manage -> Add destination (HL7 MLLP, FHIR REST or webhook). Use **Test** before relying on it. Failed sends retry with backoff, then raise an alert.
- Test every message type against the HIS **test** environment first.

## 5. Before anyone relies on it
- [ ] Clinical safety review and sign-off by your own governance process.
- [ ] Security review and penetration test; TLS in place; database and disk encryption; backups restored once successfully.
- [ ] Single sign-on / MFA: **not built in**. Decide how users authenticate (reverse-proxy SSO is the usual route).
- [ ] Load your reference equations (GLI) as CSV and check the results against a known case.
- [ ] Verify every LOINC/unit mapping (`/api/v1/terminology?unverified=true`). All defaults ship unverified.
- [ ] Shadow run: weeks of parallel results compared with the vendor systems, differences explained.
- [ ] Downtime procedure: what staff do when PulmoHub is down (the vendor systems keep working in mode A).
- [ ] Monitoring: someone watches the Devices & system tab, or you script `GET /api/v1/system/status`.

## 6. Known limits that matter operationally
No schema migration tool (a tiny automatic "add missing column" step exists, nothing more); PostgreSQL support is untested at load;
no pager/SMS for alerts; no PDF/A; share links have no lockout. Full list in GAPS.md.
