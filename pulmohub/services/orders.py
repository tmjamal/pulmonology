"""Orders, scheduling and a MWL-style worklist (FR-001..FR-005)."""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..models import Device, Order, Patient

STATUS_FLOW = ["ordered", "scheduled", "arrived", "in_progress", "completed", "cancelled"]


def new_accession(db: Session) -> str:
    while True:
        acc = "PH" + datetime.utcnow().strftime("%y%m%d") + secrets.token_hex(3).upper()
        if not db.execute(select(Order).where(Order.accession == acc)).scalar_one_or_none():
            return acc


def create_order(db: Session, user: str, patient_id: int, modality: str, *, procedure_code: str = "",
                 urgency: str = "routine", ordering_provider: str = "", accession: Optional[str] = None) -> Order:
    if db.get(Patient, patient_id) is None:
        raise ValueError("unknown patient")
    if accession and db.execute(select(Order).where(Order.accession == accession)).scalar_one_or_none():
        raise ValueError("accession already exists")
    o = Order(patient_id=patient_id, accession=accession or new_accession(db), modality=modality,
              procedure_code=procedure_code, urgency=urgency, ordering_provider=ordering_provider)
    db.add(o)
    db.flush()
    audit.log(db, user, "order.create", "order", o.id, patient_id, detail={"accession": o.accession})
    return o


def conflicts(db: Session, *, start: datetime, duration_min: int, room: Optional[str], device_id: Optional[int],
              staff: Optional[str], exclude_id: Optional[int] = None) -> list[str]:
    """FR-002: warn (never block) on room, device or staff overlap."""
    end = start + timedelta(minutes=duration_min)
    warnings: list[str] = []
    for o in db.execute(select(Order).where(Order.scheduled_at.is_not(None),
                                            Order.status.in_(["scheduled", "arrived", "in_progress"]))).scalars():
        if o.id == exclude_id:
            continue
        o_end = o.scheduled_at + timedelta(minutes=o.duration_min)
        if not (start < o_end and o.scheduled_at < end):
            continue
        if room and o.room == room:
            warnings.append(f"room {room} double-booked with {o.accession}")
        if device_id and o.device_id == device_id:
            warnings.append(f"device {device_id} double-booked with {o.accession}")
        if staff and o.staff == staff:
            warnings.append(f"staff {staff} double-booked with {o.accession}")
    return warnings


def schedule(db: Session, user: str, order: Order, *, at: datetime, duration_min: int = 30, room: Optional[str] = None,
             device_id: Optional[int] = None, staff: Optional[str] = None) -> list[str]:
    if device_id is not None and db.get(Device, device_id) is None:
        raise ValueError("unknown device")
    w = conflicts(db, start=at, duration_min=duration_min, room=room, device_id=device_id, staff=staff,
                  exclude_id=order.id)
    order.scheduled_at, order.duration_min, order.room, order.device_id, order.staff = at, duration_min, room, device_id, staff
    order.status = "scheduled"
    order.unscheduled = False
    audit.log(db, user, "order.schedule", "order", order.id, order.patient_id,
              detail={"at": at.isoformat(), "warnings": w})
    return w


def set_status(db: Session, user: str, order: Order, status: str) -> Order:
    if status not in STATUS_FLOW:
        raise ValueError("unknown status")
    order.status = status
    audit.log(db, user, "order.status", "order", order.id, order.patient_id, detail={"status": status})
    return order


def worklist(db: Session, *, device_id: Optional[int] = None, day: Optional[datetime] = None) -> list[dict]:
    """JSON worklist for a device or console (FR-004). A DICOM MWL SCP would serve the same rows."""
    q = select(Order).where(Order.status.in_(["scheduled", "arrived"]))
    if device_id is not None:
        q = q.where(Order.device_id == device_id)
    out = []
    for o in db.execute(q.order_by(Order.scheduled_at)).scalars():
        if day and (o.scheduled_at is None or o.scheduled_at.date() != day.date()):
            continue
        p = o.patient
        out.append({"accession": o.accession, "modality": o.modality, "scheduled_at": o.scheduled_at.isoformat() if o.scheduled_at else None,
                    "room": o.room, "urgency": o.urgency,
                    "patient": {"mrn": p.mrn, "family": p.family, "given": p.given,
                                "birth_date": p.birth_date.isoformat() if p.birth_date else None, "sex": p.sex,
                                "height_cm": p.height_cm, "weight_kg": p.weight_kg}})
    return out
