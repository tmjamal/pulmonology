"""Clearly fake demo data so the screens can be tried without a device. Never use with real patients."""
from __future__ import annotations

import math

from sqlalchemy import select

from .config import Settings
from .models import Device, Patient
from .services import ingest

DEMO_MRN, DEMO_SERIAL = "DEMO-0001", "DEMO-SPIRO-1"


def _csv() -> bytes:
    # A synthetic expiratory flow curve: fast rise, exponential decay. Not physiological reference data.
    flow = [round(8.0 * (1 - math.exp(-t / 3.0)) * math.exp(-t / 90.0), 3) for t in range(0, 400)]
    return (
        "#format=pulmohub-csv-1\n#modality=PFT\n"
        f"#mrn={DEMO_MRN}\n#family=DEMO\n#given=Patient\n#dob=1975-03-15\n#sex=male\n#height_cm=175\n"
        f"#device_serial={DEMO_SERIAL}\n#firmware=1.0\n#acquired=2026-12-01T09:30:00\n#tz_offset_min=180\n"
        "code,name,value,unit\nFVC,FVC,4.10,L\nFEV1,FEV1,3.00,L\nFEV1_FVC,FEV1/FVC,73.2,%\nPEF,PEF,8.1,L/s\n"
        f"#waveform label=flow hz=100 unit=L/s n={len(flow)}\n" + "\n".join(str(v) for v in flow) + "\n"
    ).encode()


def seed(db, settings: Settings) -> str:
    if not db.execute(select(Patient).where(Patient.mrn == DEMO_MRN)).scalar_one_or_none():
        db.add(Patient(mrn=DEMO_MRN, family="DEMO", given="Patient", sex="male", height_cm=175.0))
    if not db.execute(select(Device).where(Device.serial == DEMO_SERIAL)).scalar_one_or_none():
        db.add(Device(model="Demo spirometer (fake)", vendor="DEMO", serial=DEMO_SERIAL, adapter="pulmohub-csv",
                      device_class="spirometer", firmware="1.0", enabled=True,
                      onboarding={"demo": True}))
    db.flush()
    r = ingest.ingest_bytes(db, settings, _csv(), source="demo", adapter_name="pulmohub-csv", original_name="demo.csv")
    return f"demo data: study {r.status} {r.study_ids}. Patient MRN {DEMO_MRN} (fake). Sign in as a technologist or pulmonologist to view it."
