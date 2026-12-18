import datetime as dt
from pathlib import Path

from sqlalchemy import select

from pulmohub import evidence
from pulmohub.models import (Alert, EvidenceFile, Observation, Order, Patient, QuarantineItem,
                             ReconciliationItem, Study, StudySource, StudyStatusEvent, WaveformChannel)
from pulmohub.services.ingest import ingest_bytes
from tests.conftest import spiro_csv


def test_ingest_links_patient_normalises_and_keeps_original(db, settings, patient, device):
    data = spiro_csv()
    r = ingest_bytes(db, settings, data, source="test", original_name="a.csv")
    db.commit()
    assert r.status == "ingested" and len(r.study_ids) == 1
    s = db.get(Study, r.study_ids[0])
    assert s.patient_id == patient.id
    # DF-012: stored in UTC; 09:30 at +03:00 is 06:30 UTC; source offset kept
    assert s.acquired_at == dt.datetime(2026, 12, 1, 6, 30)
    assert s.source_offset_min == 180 and s.source_local_time.startswith("2026-12-01T09:30")
    obs = {o.local_code: o for o in db.execute(select(Observation).where(Observation.study_id == s.id)).scalars()}
    assert obs["FEV1"].code == "20150-9" and obs["FEV1"].unit == "L"           # DF-002 / DF-013
    assert obs["FEV1"].original_value == 3.10 and obs["FEV1"].original_unit == "L"
    # DF-007: original bytes unchanged and hash-verified
    ev = db.get(EvidenceFile, r.evidence_id)
    assert evidence.read(ev) == data


def test_evidence_tamper_is_detected(db, settings, patient, device):
    r = ingest_bytes(db, settings, spiro_csv(), source="t")
    ev = db.get(EvidenceFile, r.evidence_id)
    p = Path(ev.path)
    p.chmod(0o644)
    p.write_bytes(b"corrupted")
    try:
        evidence.read(ev)
        assert False, "expected IntegrityError"
    except evidence.IntegrityError:
        pass


def test_unit_conversion_keeps_original(db, settings, patient, device):
    data = spiro_csv().replace(b"FVC,FVC,4.20,L", b"FVC,FVC,4200,mL")
    r = ingest_bytes(db, settings, data, source="t")
    o = db.execute(select(Observation).where(Observation.study_id == r.study_ids[0],
                                             Observation.local_code == "FVC")).scalar_one()
    assert abs(o.value_num - 4.2) < 1e-9 and o.unit == "L" and o.original_value == 4200 and o.original_unit == "mL"


def test_duplicate_keeps_one_study_with_both_sources(db, settings, patient, device):
    a = ingest_bytes(db, settings, spiro_csv(), source="a")
    b = ingest_bytes(db, settings, spiro_csv() + b"\n", source="b")  # different bytes, same content
    db.commit()
    assert b.status == "duplicate" and a.study_ids == b.study_ids
    assert len(db.execute(select(Study)).scalars().all()) == 1
    assert len(db.execute(select(StudySource).where(StudySource.study_id == a.study_ids[0])).scalars().all()) == 2


def test_corrupt_file_is_quarantined_with_evidence_and_alert(db, settings):
    r = ingest_bytes(db, settings, b"#format=pulmohub-csv-1\nthis is not valid", source="t", adapter_name="pulmohub-csv")
    db.commit()
    assert r.status == "quarantined"
    assert db.execute(select(QuarantineItem)).scalars().all()
    assert db.get(EvidenceFile, r.evidence_id) is not None
    assert db.execute(select(Alert).where(Alert.kind == "quarantine")).scalars().all()


def test_unsupported_firmware_and_unknown_device_quarantined(db, settings, patient, device):
    r1 = ingest_bytes(db, settings, spiro_csv(firmware="9.9"), source="t")
    r2 = ingest_bytes(db, settings, spiro_csv(serial="UNKNOWN"), source="t")
    assert r1.status == r2.status == "quarantined"
    assert "DI-017" in r1.reasons[0] and "DI-001" in r2.reasons[0]


def test_unknown_patient_goes_to_reconciliation_with_reason(db, settings, device):
    r = ingest_bytes(db, settings, spiro_csv(mrn="NOPE", family="Nobody"), source="t")
    db.commit()
    s = db.get(Study, r.study_ids[0])
    assert s.patient_id is None
    item = db.execute(select(ReconciliationItem).where(ReconciliationItem.study_id == s.id)).scalar_one()
    assert "not found" in item.reason


def test_mrn_with_different_demographics_is_never_linked_silently(db, settings, patient, device):
    r = ingest_bytes(db, settings, spiro_csv(dob="1999-01-01", family="Totally"), source="t")
    s = db.get(Study, r.study_ids[0])
    assert s.patient_id is None
    item = db.execute(select(ReconciliationItem).where(ReconciliationItem.study_id == s.id)).scalar_one()
    assert "differ" in item.reason


def test_unscheduled_exam_creates_flagged_order(db, settings, patient, device):
    r = ingest_bytes(db, settings, spiro_csv(), source="t")
    s = db.get(Study, r.study_ids[0])
    order = db.get(Order, s.order_id)
    assert order.unscheduled
    item = db.execute(select(ReconciliationItem).where(ReconciliationItem.study_id == s.id)).scalar_one()
    assert item.due_at is not None


def test_scheduled_order_is_matched_by_accession_and_status_tracked(db, settings, patient, device):
    o = Order(patient_id=patient.id, accession="ACC-9", modality="PFT", status="scheduled",
              scheduled_at=dt.datetime(2026, 12, 1, 6, 0))
    db.add(o)
    db.commit()
    r = ingest_bytes(db, settings, spiro_csv(accession="ACC-9"), source="t")
    s = db.get(Study, r.study_ids[0])
    assert s.order_id == o.id and not db.get(Order, o.id).unscheduled
    events = [e.status for e in db.execute(select(StudyStatusEvent).where(StudyStatusEvent.study_id == s.id)).scalars()]
    assert events == ["ordered", "scheduled", "acquired"]


def test_waveform_integrity_and_quality_flags(db, settings, patient, device):
    wave = "\n".join(["0.0"] * 50)
    data = spiro_csv(extra=f"#waveform label=flow hz=100 unit=L/s n=60\n{wave}\n")
    r = ingest_bytes(db, settings, data, source="t")
    s = db.get(Study, r.study_ids[0])
    kinds = " ".join(f["issue"] for f in s.qc_flags)
    assert "mismatch" in kinds and "flat signal" in kinds       # NFR-015 + FR-012
    assert db.execute(select(Alert).where(Alert.kind == "integrity")).scalars().all()
    ch = db.execute(select(WaveformChannel).where(WaveformChannel.study_id == s.id)).scalar_one()
    assert ch.n_samples == 50


def test_unmapped_code_is_kept_local_and_flagged(db, settings, patient, device):
    data = spiro_csv(extra="ZZZ,mystery,1.5,furlongs\n")
    r = ingest_bytes(db, settings, data, source="t")
    o = db.execute(select(Observation).where(Observation.study_id == r.study_ids[0],
                                             Observation.local_code == "ZZZ")).scalar_one()
    assert not o.mapped and o.unit == "furlongs" and o.value_num == 1.5
    assert db.execute(select(Alert).where(Alert.kind == "unmapped_code")).scalars().all()


def test_evidence_only_capture(db, settings, patient):
    r = ingest_bytes(db, settings, b"%PDF-1.4 fake", source="t", original_name="report.pdf",
                     media_type="application/pdf",
                     ctx={"patient": {"mrn": "MRN001", "family": "Hassan", "birth_date": dt.date(1970, 5, 17)},
                          "modality": "PFT"})
    s = db.get(Study, r.study_ids[0])
    assert s.evidence_only and s.patient_id == patient.id
    assert db.execute(select(Observation).where(Observation.study_id == s.id)).scalars().all() == []
