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
    s = request.app.state.settings
    u = db.execute(select(User).where(User.username == body.username)).scalar_one_or_none()
    if not u or not u.active or not verify_password(body.password, u.password_hash):
        audit.log(db, body.username, "login.failed")
        db.commit()
        raise HTTPException(401, "bad credentials")
    audit.log(db, u.username, "login")
    return {"token": make_token(s.secret, u.username, s.token_ttl_s), "roles": u.roles, "expires_in": s.token_ttl_s}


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
def search_patients(q: str = Query(min_length=2), db: Session = Depends(get_db), p: Principal = Depends(current)):
    like = f"%{q}%"
    rows = db.execute(select(Patient).where(or_(Patient.family.ilike(like), Patient.given.ilike(like),
                                                Patient.mrn.ilike(like))).limit(50)).scalars().all()
    audit.log(db, p.username, "patient.search", detail={"q": q, "n": len(rows)})
    return [_pat(x) for x in rows]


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
    return {"id": s.id, "patient_id": s.patient_id, "modality": s.modality, "status": s.status,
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
