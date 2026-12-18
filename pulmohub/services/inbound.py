"""Inbound HL7 v2 from the HIS: ADT demographics, ORM orders, ORU results (FR-001, FR-003, API-002)."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..adapters.hl7v2 import build_ack, parse_message, patient_from_pid
from ..config import Settings
from ..models import Alert, Order, Patient
from . import ingest, orders


def upsert_patient(db: Session, demo: dict, user: str = "hl7") -> Patient:
    p = db.execute(select(Patient).where(Patient.mrn == demo["mrn"])).scalar_one_or_none() if demo.get("mrn") else None
    if p is None:
        p = Patient(mrn=demo.get("mrn"))
        db.add(p)
    for k in ("family", "given", "birth_date", "sex"):
        if demo.get(k):
            setattr(p, k, demo[k])
    db.flush()
    audit.log(db, user, "patient.upsert", "patient", p.id, p.id, source="hl7")
    return p


def handle(db: Session, settings: Settings, raw: bytes) -> str:
    """Process one inbound message and return the ACK text. Never raises to the transport."""
    try:
        msg = parse_message(raw)
    except Exception as e:  # noqa: BLE001
        return "MSH|^~\\&|PULMOHUB|HOSPITAL|||||ACK|0|P|2.5.1\rMSA|AR|0|unparseable message\r"
    mtype = msg.type
    try:
        if mtype.startswith("ADT^A40"):
            # Merge: never automatic. A person decides (FR-008 spirit, patient-safety).
            db.add(Alert(kind="merge_request", role="admin",
                         message="ADT A40 merge requested by the HIS; patients are never merged automatically"))
            audit.log(db, "hl7", "adt.merge_refused", "patient", "", source="hl7")
            db.commit()
            return build_ack(msg, "AA", "merge queued for manual review")
        if mtype.startswith("ADT"):
            pid = msg.seg("PID")
            if pid is None:
                return build_ack(msg, "AE", "PID missing")
            upsert_patient(db, patient_from_pid(pid))
            db.commit()
            return build_ack(msg)
        if mtype.startswith("ORM"):
            pid, orc, obr = msg.seg("PID"), msg.seg("ORC"), msg.seg("OBR")
            if pid is None or obr is None:
                return build_ack(msg, "AE", "PID or OBR missing")
            p = upsert_patient(db, patient_from_pid(pid))
            acc = (orc.f(2) if orc else "") or obr.f(2) or None
            if acc and db.execute(select(Order).where(Order.accession == acc)).scalar_one_or_none():
                return build_ack(msg, "AA", "order already known")
            modality = ingest_modality(obr.f(4, 1), obr.f(4, 2))
            orders.create_order(db, "hl7", p.id, modality, procedure_code=obr.f(4, 1), accession=acc)
            db.commit()
            return build_ack(msg)
        if mtype.startswith("ORU"):
            r = ingest.ingest_bytes(db, settings, raw if isinstance(raw, bytes) else raw.encode(), source="hl7-inbound",
                                    adapter_name="hl7v2", user="hl7")
            db.commit()
            if r.status == "quarantined":
                return build_ack(msg, "AE", "quarantined: " + "; ".join(r.reasons)[:100])
            return build_ack(msg)
        return build_ack(msg, "AR", f"unsupported message type {mtype}")
    except Exception as e:  # noqa: BLE001
        db.rollback()
        return build_ack(msg, "AE", f"{type(e).__name__}")


def ingest_modality(code: str, text: str) -> str:
    from ..adapters.hl7v2 import _modality_from_service
    return _modality_from_service(code, text)
