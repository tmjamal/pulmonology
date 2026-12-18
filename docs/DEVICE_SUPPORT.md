# Device support

Honest status: **no device-specific adapter exists yet, and no vendor route has been verified against a real device.**
PulmoHub ships generic adapters (HL7 v2, GDT, EDF/EDF+, DICOM, CSV) and a read-only SQL extractor. A device works when
its vendor software can export in one of those forms, or (for Ascent / ExpAir / SentrySuite) when you have vendor
permission and the database schema.

`GET /api/v1/device-catalog` lists every known device, the routes that could carry its data, and for each route
whether this build implements it and whether it is verified. `POST /api/v1/devices/from-catalog` registers a device
from a catalog entry; it stays disabled until onboarding is recorded.

| Device (from the site document) | Candidate routes | Needed before use |
|---|---|---|
| MGC AscentConnect (or Vyaire SentrySuite) | read-only SQL, HL7 if licensed | vendor permission, schema export (Q10) |
| MGC Diagnostics BodyBox | via PFT software DB, GDT | sample export |
| Medisoft HypAir (x3) | GDT, CSV file drop | sample export |
| PFT Data Aggregator (Ascent / ExpAir SQL) | `adapters/sqlsource.py` | table and column mapping per site |

Other device classes (spirometers, DLCO/CPET, FeNO, blood gas, PSG, oximetry, ventilators, imaging) are listed as
generic entries with example vendors. Examples are not claims of compatibility.

## To add a real device
1. Get a sample export (and the vendor's interface or conformance document).
2. Add the code mappings in `terminology` and, if the format is new, an adapter in `pulmohub/adapters/`.
3. Add a test with the sample file (strip identifiers first).
4. Set the route's `verified` to true in `pulmohub/data/device_catalog.json` only after that test passes and a clinician has checked the values against the vendor's own report.
