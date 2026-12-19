# Hospital readiness: what exists and what does not

Honest checklist of what a hospital normally expects. "Built" means implemented and exercised by a test or a browser run.
Nothing here replaces clinical safety sign-off, a security review or validation against your own devices.

## Built
| Area | What there is |
|---|---|
| Patients | Create, search, recent list, chart with orders, studies and report status; corrections audited |
| Orders and schedule | Create, schedule with room/device/staff clash warnings, arrived/in progress/completed/cancelled, walk-in flagged |
| Results | Device files in (HL7, GDT, EDF, DICOM, CSV, vendor SQL), original kept, unmatched results held for a person to link |
| Reporting | Structured findings per test type, device interpretation kept separate, sign, amend as new version, HTML/PDF/HL7/FHIR from one snapshot |
| Safety | Critical-result rules that stay inactive until a safety officer approves, escalation, code mappings that must be verified |
| Users | Roles, role separation, lockout after 5 failures, unlock, disable leavers, temporary password with forced change, sliding 15-minute idle session |
| Audit | Tamper-evident chain, viewer with integrity check, break-glass access with reason |
| Devices | Status console, settings, connection test, error queue, calibration history |
| Operations | System status, `pulmohub backup / verify-backup / restore-backup`, Docker files, deployment guide |
| Integration | HL7 MLLP in and out with retry, FHIR read, DICOMweb store/query/retrieve, webhooks |

## Not built (decide before go-live)
| Gap | Why it matters | Workaround today |
|---|---|---|
| Single sign-on, LDAP, MFA | Hospitals require central accounts | Put an SSO reverse proxy in front |
| Arabic interface and Arabic PDF reports | Needed in many Gulf hospitals | HTML report sets right-to-left; PDF is Latin only |
| Vendor-specific adapters (Ascent, ExpAir, SentrySuite, BodyBox, HypAir) | No real device has been tested | Needs sample files and schemas; see DEVICE_SUPPORT.md |
| DICOM Modality Worklist and C-STORE | Imaging devices that cannot use DICOMweb | None |
| PostgreSQL migrations (Alembic), high availability, failover | Upgrades and uptime | Single server plus tested backups |
| Backup for PostgreSQL | Built-in backup covers SQLite only | `pg_dump` plus copy the evidence and waveform folders |
| E-mail, SMS or pager for critical alerts | Alerts are visible only in the screen | Staff must watch the Admin and safety tab |
| Research export screen | The export exists as an API only | Call `/api/v1/research/export` |
| Report layout/branding editor, hospital logo, multi-site | Presentation | Edit `outputs.py` |
| Load and failover testing, penetration test | Unknown limits | Do before production |
| Regulatory file (intended use, risk file, validation) | Medical device rules | Your organisation's process |
