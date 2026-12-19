"""Auth, users, patients, orders, ingest, studies, waveforms."""
from __future__ import annotations

from array import array
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .. import audit, evidence
from ..models import (EvidenceFile, Observation, Order, Patient, Study, StudySource, StudyStatusEvent, User,
                      WaveformChannel)
from ..security import hash_password, make_token, validate_roles, verify_password
from ..services import ingest, orders, reports
from .deps import Principal, clinical, current, get_db, get_settings, require

router = APIRouter()


class Login(BaseModel):
    username: str
    password: str


@router.post("/auth/login")
def login(body: Login, request: Request, db: Session = Depends(get_db)):
    from datetime import timedelta
    from ..db import utcnow
    s = request.app.state.settings
    u = db.execute(select(User).where(User.username == body.username)).scalar_one_or_none()
    now = utcnow()
    if u and u.locked_until and u.locked_until > now:
        audit.log(db, body.username, "login.locked")
        db.commit()
        raise HTTPException(423, "account temporarily locked after repeated failed sign-ins; try later or ask an administrator")
    if not u or not u.active or not verify_password(body.password, u.password_hash):
        audit.log(db, body.username, "login.failed")
        if u:
            u.failed_attempts = (u.failed_attempts or 0) + 1
            if u.failed_attempts >= s.max_failed_logins:
                u.locked_until, u.failed_attempts = now + timedelta(minutes=s.lockout_minutes), 0
                audit.log(db, body.username, "login.lockout", "user", u.id)
        db.commit()
        raise HTTPException(401, "bad credentials")
    u.failed_attempts, u.locked_until = 0, None
    audit.log(db, u.username, "login")
    return {"token": make_token(s.secret, u.username, s.token_ttl_s), "roles": u.roles, "expires_in": s.token_ttl_s,
            "must_change_password": bool(u.must_change_password), "username": u.username}


class PwChange(BaseModel):
    old_password: str
    new_password: str


@router.post("/auth/change-password")
def change_password(body: PwChange, db: Session = Depends(get_db), p: Principal = Depends(current)):
    u = db.execute(select(User).where(User.username == p.username)).scalar_one()
    if not verify_password(body.old_password, u.password_hash):
        raise HTTPException(403, "current password is wrong")
    if len(body.new_password) < 12 or body.new_password == body.old_password:
        raise HTTPException(422, "new password must be at least 12 characters and different from the old one")
    u.password_hash, u.must_change_password = hash_password(body.new_password), False
    audit.log(db, p.username, "user.change_password", "user", u.id)
    return {"changed": True}


class NewUser(BaseModel):
    username: str
    password: str
    roles: list[str]


@router.post("/users", status_code=201)
def create_user(body: NewUser, db: Session = Depends(get_db), p: Principal = Depends(require("admin"))):
    try:
        validate_roles(body.roles)
    except ValueError as e:
        raise HTTPException(422, str(e))
    if len(body.password) < 12:
        raise HTTPException(422, "password must be at least 12 characters")
    u = User(username=body.username, password_hash=hash_password(body.password), roles=body.roles)
    db.add(u)
    db.flush()
    audit.log(db, p.username, "user.create", "user", u.id, detail={"roles": body.roles})
    return {"id": u.id, "username": u.username, "roles": u.roles}


@router.get("/users")
def list_users(db: Session = Depends(get_db), p: Principal = Depends(require("admin", "auditor"))):
    from ..db import utcnow
    now = utcnow()
    return [{"id": u.id, "username": u.username, "roles": u.roles, "active": u.active,
             "locked": bool(u.locked_until and u.locked_until > now),
             "must_change_password": bool(u.must_change_password)} for u in db.execute(select(User).order_by(User.id)).scalars()]


class UserPatch(BaseModel):
    active: Optional[bool] = None
    roles: Optional[list[str]] = None
    temp_password: Optional[str] = None
    unlock: bool = False


@router.patch("/users/{uid}")
def patch_user(uid: int, body: UserPatch, db: Session = Depends(get_db), p: Principal = Depends(require("admin"))):
    """Disable a leaver, change roles, set a temporary password (user must change it), or unlock."""
    u = db.get(User, uid)
    if not u:
        raise HTTPException(404)
    changes = {}
    if body.active is not None:
        if u.username == p.username and body.active is False:
            raise HTTPException(422, "you cannot disable your own account")
        u.active = body.active
        changes["active"] = body.active
    if body.roles is not None:
        try:
            validate_roles(body.roles)
        except ValueError as e:
            raise HTTPException(422, str(e))
        if u.username == p.username and "admin" not in body.roles:
            raise HTTPException(422, "you cannot remove your own admin role")
        changes["roles"] = {"old": u.roles, "new": body.roles}
        u.roles = body.roles
    if body.temp_password is not None:
        if len(body.temp_password) < 12:
            raise HTTPException(422, "temporary password must be at least 12 characters")
        u.password_hash, u.must_change_password = hash_password(body.temp_password), True
        changes["password"] = "reset"
    if body.unlock:
        u.locked_until, u.failed_attempts = None, 0
        changes["unlocked"] = True
    audit.log(db, p.username, "user.update", "user", uid, detail=changes)
    return {"id": u.id, "username": u.username, "roles": u.roles, "active": u.active}


class PatientIn(BaseModel):
    mrn: Optional[str] = None
    family: str = ""
    given: str = ""
    birth_date: Optional[date] = None
    sex: Optional[str] = None
    height_cm: Optional[float] = None
    weight_kg: Optional[float] = None


def _pat(p: Patient) -> dict:
    return {"id": p.id, "mrn": p.mrn, "family": p.family, "given": p.given,
            "birth_date": p.birth_date.isoformat() if p.birth_date else None, "sex": p.sex,
            "height_cm": p.height_cm, "weight_kg": p.weight_kg,
            "opt_out_research": p.opt_out_research, "opt_out_sharing": p.opt_out_sharing}


@router.post("/patients", status_code=201)
def create_patient(body: PatientIn, db: Session = Depends(get_db),
                   p: Principal = Depends(require("admin", "scheduler", "technologist", "clinician", "pulmonologist"))):
    if body.mrn and db.execute(select(Patient).where(Patient.mrn == body.mrn)).scalar_one_or_none():
        raise HTTPException(409, "MRN already exists")
    pt = Patient(**body.model_dump())
    db.add(pt)
    db.flush()
    audit.log(db, p.username, "patient.create", "patient", pt.id, pt.id)
    return _pat(pt)


@router.get("/patients")
def search_patients(q: str = "", db: Session = Depends(get_db), p: Principal = Depends(current)):
    """With no query: the 50 most recent patients. With a query: match name or MRN."""
    qry = select(Patient).order_by(Patient.id.desc()).limit(50)
    if q.strip():
        if len(q.strip()) < 2:
            raise HTTPException(422, "type at least 2 characters")
        like = f"%{q.strip()}%"
        qry = select(Patient).where(or_(Patient.family.ilike(like), Patient.given.ilike(like),
                                        Patient.mrn.ilike(like))).order_by(Patient.family).limit(50)
    rows = db.execute(qry).scalars().all()
    audit.log(db, p.username, "patient.search", detail={"q": q, "n": len(rows)})
    return [_pat(x) for x in rows]


@router.get("/patients/{pid}")
def patient_chart(pid: int, db: Session = Depends(get_db), p: Principal = Depends(current)):
    """Patient chart: demographics, orders, studies and report status."""
    pt = db.get(Patient, pid)
    if not pt:
        raise HTTPException(404)
    clinical(db, p, pid, "patient", pid)
    from ..models import Report
    audit.log(db, p.username, "patient.read", "patient", pid, pid)
    orders_ = db.execute(select(Order).where(Order.patient_id == pid).order_by(Order.id.desc())).scalars().all()
    studies = db.execute(select(Study).where(Study.patient_id == pid).order_by(Study.id.desc())).scalars().all()
    reps = {}
    for r in db.execute(select(Report).where(Report.study_id.in_([x.id for x in studies] or [0])).order_by(Report.version)).scalars():
        reps[r.study_id] = {"id": r.id, "status": r.status, "version": r.version}
    return {"patient": _pat(pt), "orders": [_ord(o) for o in orders_],
            "studies": [{**_study(x), "report": reps.get(x.id)} for x in studies]}


def _ord(o: Order) -> dict:
    return {"id": o.id, "accession": o.accession, "modality": o.modality, "urgency": o.urgency, "status": o.status,
            "scheduled_at": o.scheduled_at.isoformat() if o.scheduled_at else None, "room": o.room,
            "duration_min": o.duration_min, "staff": o.staff, "unscheduled": o.unscheduled,
            "patient_id": o.patient_id, "patient": f"{o.patient.family}, {o.patient.given}", "mrn": o.patient.mrn}


@router.get("/orders")
def list_orders(status: Optional[str] = None, day: Optional[date] = None, db: Session = Depends(get_db),
                p: Principal = Depends(current)):
    q = select(Order).order_by(Order.scheduled_at.is_(None), Order.scheduled_at, Order.id.desc()).limit(300)
    if status:
        q = q.where(Order.status == status)
    rows = db.execute(q).scalars().all()
    if day:
        rows = [o for o in rows if o.scheduled_at and o.scheduled_at.date() == day]
    audit.log(db, p.username, "order.list", detail={"status": status, "n": len(rows)})
    return [_ord(o) for o in rows]


class StatusIn(BaseModel):
    status: str


@router.post("/orders/{oid}/status")
def order_status(oid: int, body: StatusIn, db: Session = Depends(get_db),
                 p: Principal = Depends(require("admin", "scheduler", "technologist", "sleep_technologist",
                                                 "respiratory_therapist", "pulmonologist"))):
    o = db.get(Order, oid)
    if not o:
        raise HTTPException(404)
    try:
        orders.set_status(db, p.username, o, body.status)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return _ord(o)


class Correction(BaseModel):
    family: Optional[str] = None
    given: Optional[str] = None
    birth_date: Optional[date] = None
    sex: Optional[str] = None
    height_cm: Optional[float] = None
    weight_kg: Optional[float] = None
    opt_out_research: Optional[bool] = None
    opt_out_sharing: Optional[bool] = None
    reason: str


@router.patch("/patients/{pid}")
def correct_patient(pid: int, body: Correction, db: Session = Depends(get_db),
                    p: Principal = Depends(require("admin", "pulmonologist", "technologist", "clinician"))):
    """FR-008: corrections are logged with old and new values; signed reports are untouched (snapshots)."""
    pt = db.get(Patient, pid)
    if not pt:
        raise HTTPException(404)
    changes = {}
    for k, v in body.model_dump(exclude={"reason"}).items():
        if v is not None and getattr(pt, k) != v:
            old = getattr(pt, k)
            changes[k] = {"old": str(old), "new": str(v)}
            setattr(pt, k, v)
    audit.log(db, p.username, "patient.correct", "patient", pid, pid, detail={"changes": changes, "reason": body.reason})
    return _pat(pt)


@router.get("/patients/{pid}/export")
def patient_export(pid: int, db: Session = Depends(get_db), p: Principal = Depends(current)):
    """FR-054: data subject access, a structured bundle of everything held for one patient."""
    clinical(db, p, pid, "patient", pid)
    pt = db.get(Patient, pid)
    if not pt:
        raise HTTPException(404)
    studies = db.execute(select(Study).where(Study.patient_id == pid)).scalars().all()
    audit.log(db, p.username, "patient.export", "patient", pid, pid)
    return {"patient": _pat(pt), "studies": [{
        "id": s.id, "modality": s.modality, "acquired_at": s.acquired_at.isoformat() if s.acquired_at else None,
        "observations": [{"code": o.code, "display": o.display, "value": o.value_num, "unit": o.unit}
                         for o in db.execute(select(Observation).where(Observation.study_id == s.id,
                                                                      Observation.active.is_(True))).scalars()]}
        for s in studies]}


class OrderIn(BaseModel):
    patient_id: int
    modality: str
    procedure_code: str = ""
    urgency: str = "routine"
    ordering_provider: str = ""


@router.post("/orders", status_code=201)
def create_order(body: OrderIn, db: Session = Depends(get_db),
                 p: Principal = Depends(require("admin", "scheduler", "clinician", "pulmonologist"))):
    try:
        o = orders.create_order(db, p.username, **body.model_dump())
    except ValueError as e:
        raise HTTPException(422, str(e))
    return {"id": o.id, "accession": o.accession}


class ScheduleIn(BaseModel):
    at: datetime
    duration_min: int = 30
    room: Optional[str] = None
    device_id: Optional[int] = None
    staff: Optional[str] = None


@router.post("/orders/{oid}/schedule")
def schedule(oid: int, body: ScheduleIn, db: Session = Depends(get_db),
             p: Principal = Depends(require("admin", "scheduler"))):
    o = db.get(Order, oid)
    if not o:
        raise HTTPException(404)
    try:
        w = orders.schedule(db, p.username, o, at=body.at, duration_min=body.duration_min, room=body.room,
                            device_id=body.device_id, staff=body.staff)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return {"status": o.status, "warnings": w}


@router.get("/worklist")
def worklist(device_id: Optional[int] = None, db: Session = Depends(get_db), p: Principal = Depends(current)):
    return orders.worklist(db, device_id=device_id)


@router.post("/ingest", status_code=202)
async def upload(request: Request, file: UploadFile = File(...), adapter: Optional[str] = Form(None),
                 device_serial: Optional[str] = Form(None), modality: Optional[str] = Form(None),
                 evidence_only: bool = Form(False), db: Session = Depends(get_db),
                 p: Principal = Depends(require("admin", "technologist", "sleep_technologist",
                                                "respiratory_therapist", "biomedical"))):
    data = await file.read()
    ctx = {k: v for k, v in {"device_serial": device_serial, "modality": modality}.items() if v}
    if evidence_only:
        ctx["evidence_only"] = True
    r = ingest.ingest_bytes(db, request.app.state.settings, data, source="upload", adapter_name=adapter,
                            original_name=file.filename or "", media_type=file.content_type or "application/octet-stream",
                            user=p.username, ctx=ctx)
    return {"evidence_id": r.evidence_id, "status": r.status, "study_ids": r.study_ids, "reasons": r.reasons}


def _study(s: Study) -> dict:
    pt = s.patient
    return {"id": s.id, "patient_id": s.patient_id, "patient": f"{pt.family}, {pt.given}" if pt else "(not matched)",
            "mrn": pt.mrn if pt else None, "modality": s.modality, "status": s.status,
            "evidence_only": s.evidence_only, "acquired_at": s.acquired_at.isoformat() if s.acquired_at else None,
            "accession": s.accession, "qc_flags": s.qc_flags, "stage_counts": s.stage_counts}


@router.get("/studies")
def list_studies(status: Optional[str] = None, modality: Optional[str] = None, patient_id: Optional[int] = None,
                 limit: int = 100, db: Session = Depends(get_db), p: Principal = Depends(current)):
    q = select(Study).order_by(Study.id.desc()).limit(min(limit, 500))
    if status:
        q = q.where(Study.status == status)
    if modality:
        q = q.where(Study.modality == modality)
    if patient_id:
        q = q.where(Study.patient_id == patient_id)
    rows = db.execute(q).scalars().all()
    for s in rows[:1]:
        clinical(db, p, s.patient_id, "study", "list")
    return [_study(s) for s in rows]


@router.get("/studies/{sid}")
def get_study(sid: int, db: Session = Depends(get_db), p: Principal = Depends(current)):
    s = db.get(Study, sid)
    if not s:
        raise HTTPException(404)
    clinical(db, p, s.patient_id, "study", sid)
    audit.log(db, p.username, "study.read", "study", sid, s.patient_id)
    obs = db.execute(select(Observation).where(Observation.study_id == sid, Observation.active.is_(True))
                     .order_by(Observation.id)).scalars().all()
    chans = db.execute(select(WaveformChannel).where(WaveformChannel.study_id == sid)).scalars().all()
    hist = db.execute(select(StudyStatusEvent).where(StudyStatusEvent.study_id == sid)
                      .order_by(StudyStatusEvent.id)).scalars().all()
    srcs = db.execute(select(EvidenceFile).join(StudySource, StudySource.evidence_id == EvidenceFile.id)
                      .where(StudySource.study_id == sid)).scalars().all()
    return {**_study(s),
            "observations": [{"id": o.id, "code": o.code, "display": o.display, "local_code": o.local_code,
                              "value": o.value_num, "text": o.value_str, "unit": o.unit, "source": o.source,
                              "original_value": o.original_value, "original_unit": o.original_unit,
                              "mapped": o.mapped, "mapping_version": o.mapping_version} for o in obs],
            "waveforms": [{"id": c.id, "label": c.label, "hz": c.sampling_hz, "n": c.n_samples, "unit": c.unit}
                          for c in chans],
            "history": [{"status": h.status, "at": h.at.isoformat(), "by": h.by} for h in hist],
            "evidence": [{"id": e.id, "sha256": e.sha256, "name": e.original_name, "size": e.size} for e in srcs]}


@router.get("/studies/{sid}/waveforms/{cid}")
def waveform_tile(sid: int, cid: int, start: int = 0, count: int = 2000, step: int = 1,
                  db: Session = Depends(get_db), p: Principal = Depends(current)):
    """NFR-004: windowed access so the browser never loads a whole recording."""
    c = db.get(WaveformChannel, cid)
    s = db.get(Study, sid)
    if not c or not s or c.study_id != sid:
        raise HTTPException(404)
    clinical(db, p, s.patient_id, "waveform", cid)
    count, step = max(1, min(count, 20000)), max(1, step)
    arr = array("f")
    with open(c.path, "rb") as f:
        f.seek(max(0, start) * 4)
        arr.frombytes(f.read(count * step * 4))
    vals = list(arr)[::step][:count]
    return {"label": c.label, "hz": c.sampling_hz, "unit": c.unit, "start": start, "step": step,
            "total": c.n_samples, "samples": vals}


class EditObs(BaseModel):
    value: float
    reason: str = ""


@router.post("/observations/{oid}/edit")
def edit_observation(oid: int, body: EditObs, db: Session = Depends(get_db),
                     p: Principal = Depends(require("pulmonologist", "technologist", "sleep_technologist"))):
    o = db.get(Observation, oid)
    if not o or not o.active:
        raise HTTPException(404)
    try:
        n = reports.edit_measurement(db, o, body.value, p.username, body.reason)
    except reports.ConflictError as e:
        raise HTTPException(409, str(e))
    return {"id": n.id, "value": n.value_num, "supersedes": oid}


@router.get("/evidence/{eid}")
def evidence_meta(eid: int, verify: bool = False, db: Session = Depends(get_db), p: Principal = Depends(current)):
    e = db.get(EvidenceFile, eid)
    if not e:
        raise HTTPException(404)
    out = {"id": e.id, "sha256": e.sha256, "size": e.size, "name": e.original_name, "source": e.source}
    if verify:
        try:
            evidence.read(e)
            out["verified"] = True
        except evidence.IntegrityError:
            out["verified"] = False
    return out
