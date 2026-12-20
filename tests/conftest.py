import datetime as dt

import pytest

from pulmohub import terminology
from pulmohub.config import Settings
from pulmohub.db import Database
from pulmohub.models import Device, Patient


@pytest.fixture()
def settings(tmp_path):
    return Settings(db_url="sqlite://", evidence_dir=str(tmp_path / "ev"), waveform_dir=str(tmp_path / "wf"),
                    secret="test-secret", reference_set_dir=str(tmp_path / "ref"))


@pytest.fixture()
def database(settings):
    d = Database("sqlite://")
    d.create_all()
    with d.session() as s:
        terminology.seed_defaults(s)
        s.commit()
    return d


@pytest.fixture()
def db(database):
    with database.session() as s:
        yield s
        s.rollback()


@pytest.fixture()
def patient(db):
    p = Patient(mrn="MRN001", family="Hassan", given="Omar", birth_date=dt.date(1970, 5, 17), sex="male",
                height_cm=178.0)
    db.add(p)
    db.commit()
    return p


@pytest.fixture()
def device(db):
    d = Device(model="TestSpiro", serial="SN-1", adapter="pulmohub-csv", enabled=True, supported_firmware=["1.2"])
    db.add(d)
    db.commit()
    return d


def spiro_csv(mrn="MRN001", family="Hassan", dob="1970-05-17", serial="SN-1", firmware="1.2",
              acquired="2026-12-01T09:30:00", fev1="3.10", accession="", extra=""):
    return (
        f"#format=pulmohub-csv-1\n#modality=PFT\n#mrn={mrn}\n#family={family}\n#given=Omar\n#dob={dob}\n"
        f"#sex=male\n#height_cm=178\n#device_serial={serial}\n#firmware={firmware}\n#acquired={acquired}\n"
        f"#tz_offset_min=180\n#accession={accession}\ncode,name,value,unit\nFVC,FVC,4.20,L\n"
        f"FEV1,FEV1,{fev1},L\nFEV1_FVC,ratio,73.8,%\n{extra}"
    ).encode()
