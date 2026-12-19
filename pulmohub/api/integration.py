"""FHIR, DICOMweb, destinations/outbox, research, share links, audit."""
from __future__ import annotations

import hashlib
import json
import secrets
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..adapters import dicomad
from ..db import utcnow
from ..models import (AuditEntry, Destination, EvidenceFile, Observation, OutboxMessage, Order, Patient, Report,
                      ShareLink, Study, StudySource)
from ..services import distribution, ingest, outputs, reports, research
from .deps import Principal, clinical, current, get_db, require

router = APIRouter()


# ---- FHIR R4 read API (API-004)
@router.get("/fhir/metadata")
def capability():
    return {"resourceType": "CapabilityStatement", "status": "active", "fhirVersion": "4.0.1", "kind": "instance",
            "format": ["json"], "software": {"name": "PulmoHub"},
            "rest": [{"mode": "server", "resource": [{"type": t, "interaction": [{"code": "read"}, {"code": "search-type"}]}
                                                      for t in ("Patient", "Observation", "DiagnosticReport", "ServiceRequest")]}]}


def _fpat(p: Patient) -> dict:
    return {"resourceType": "Patient", "id": str(p.id), "identifier": [{"system": "urn:hospital:mrn", "value": p.mrn}],
            "name": [{"family": p.family, "given": [p.given]}], "gender": p.sex or "unknown",
            "birthDate": p.birth_date.isoformat() if p.birth_date else None}


def _bundle(items: list[dict]) -> dict:
    return {"resourceType": "Bundle", "type": "searchset", "total": len(items), "entry": [{"resource": i} for i in items]}


@router.get("/fhir/Patient/{pid}")
def fhir_patient(pid: int, db: Session = Depends(get_db), p: Principal = Depends(current)):
    clinical(db, p, pid, "fhir.Patient", pid)
    pt = db.get(Patient, pid)
    if not pt:
        raise HTTPException(404)
    audit.log(db, p.username, "fhir.read", "Patient", pid, pid, source="fhir")
    return _fpat(pt)


@router.get("/fhir/Observation")
def fhir_obs(patient: int, code: Optional[str] = None, db: Session = Depends(get_db), p: Principal = Depends(current)):
    clinical(db, p, patient, "fhir.Observation", patient)
    q = select(Observation).where(Observation.patient_id == patient, Observation.active.is_(True))
    if code:
        q = q.where(Observation.code == code)
    items = []
    for o in db.execute(q.limit(500)).scalars():
        r = {"resourceType": "Observation", "id": str(o.id), "status": "final",
             "code": {"coding": [{"system": o.code_system, "code": o.code, "display": o.display}]},
             "subject": {"reference": f"Patient/{patient}"},
             "effectiveDateTime": o.effective_at.isoformat() if o.effective_at else None}
        if o.value_num is not None:
            r["valueQuantity"] = {"value": o.value_num, "unit": o.unit, "system": "http://unitsofmeasure.org", "code": o.unit}
        items.append(r)
    audit.log(db, p.username, "fhir.search", "Observation", patient, patient, source="fhir")
    return _bundle(items)


@router.get("/fhir/DiagnosticReport")
def fhir_reports(patient: int, db: Session = Depends(get_db), p: Principal = Depends(current)):
    clinical(db, p, patient, "fhir.DiagnosticReport", patient)
    items = []
    for r in db.execute(select(Report).join(Study, Study.id == Report.study_id)
                        .where(Study.patient_id == patient, Report.status == "signed")).scalars():
        b = outputs.build_fhir_bundle(r.snapshot)
        items.append(next(e["resource"] for e in b["entry"] if e["resource"]["resourceType"] == "DiagnosticReport"))
    audit.log(db, p.username, "fhir.search", "DiagnosticReport", patient, patient, source="fhir")
    return _bundle(items)


@router.get("/fhir/ServiceRequest")
def fhir_sr(patient: int, db: Session = Depends(get_db), p: Principal = Depends(current)):
    clinical(db, p, patient, "fhir.ServiceRequest", patient)
    return _bundle([{"resourceType": "ServiceRequest", "id": str(o.id), "status": "active", "intent": "order",
                     "identifier": [{"value": o.accession}], "code": {"text": o.modality},
                     "subject": {"reference": f"Patient/{patient}"}, "priority": o.urgency}
                    for o in db.execute(select(Order).where(Order.patient_id == patient)).scalars()])


# ---- DICOMweb (API-005): STOW-RS store, QIDO-RS search, WADO-RS retrieve
@router.post("/dicomweb/studies", status_code=200)
async def stow(request: Request, db: Session = Depends(get_db),
               p: Principal = Depends(require("admin", "technologist", "biomedical"))):
    data = await request.body()
    try:
        dicomad.read_dataset(data)
    except Exception:
        raise HTTPException(400, "body is not a DICOM Part 10 instance")
    r = ingest.ingest_bytes(db, request.app.state.settings, data, source="dicomweb", adapter_name="dicom",
                            original_name="stow.dcm", media_type="application/dicom", user=p.username)
    if r.status == "quarantined":
        raise HTTPException(409, "; ".join(r.reasons))
    return {"status": r.status, "studies": r.study_ids}


@router.get("/dicomweb/studies")
def qido(PatientID: Optional[str] = None, db: Session = Depends(get_db), p: Principal = Depends(current)):
    q = select(Study).where(Study.study_uid.is_not(None))
    out = []
    for s in db.execute(q).scalars():
        pt = db.get(Patient, s.patient_id) if s.patient_id else None
        if PatientID and (not pt or pt.mrn != PatientID):
            continue
        clinical(db, p, s.patient_id, "dicomweb", s.id)
        out.append({"0020000D": {"vr": "UI", "Value": [s.study_uid]}, "00080050": {"vr": "SH", "Value": [s.accession or ""]}})
    return out


@router.get("/dicomweb/studies/{uid}")
def wado(uid: str, db: Session = Depends(get_db), p: Principal = Depends(current)):
    from .. import evidence
    s = db.execute(select(Study).where(Study.study_uid == uid)).scalars().first()
    if not s:
        raise HTTPException(404)
    clinical(db, p, s.patient_id, "dicomweb", s.id)
    ev = db.execute(select(EvidenceFile).join(StudySource, StudySource.evidence_id == EvidenceFile.id)
                    .where(StudySource.study_id == s.id, EvidenceFile.media_type == "application/dicom")).scalars().first()
    if not ev:
        raise HTTPException(404, "no DICOM instance stored for this study")
    audit.log(db, p.username, "dicomweb.retrieve", "study", s.id, s.patient_id)
    return Response(evidence.read(ev), media_type="application/dicom")


# ---- destinations / outbox / interface monitor (FR-033, API-001, API-008)
class DestIn(BaseModel):
    name: str
    kind: str
    address: str
    modalities: list[str] = []
    events: list[str] = []
    secret: str = ""


@router.post("/destinations", status_code=201)
def add_dest(body: DestIn, db: Session = Depends(get_db), p: Principal = Depends(require("admin", "biomedical"))):
    try:
        d = distribution.add_destination(db, p.username, body.name, body.kind, body.address,
                                         modalities=body.modalities, events=body.events or None, secret=body.secret)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return {"id": d.id}


@router.post("/destinations/{did}/test")
def test_dest(did: int, db: Session = Depends(get_db), p: Principal = Depends(require("admin", "biomedical"))):
    """TCP check of a destination. For http(s) addresses the port defaults to 443/80."""
    from urllib.parse import urlparse
    from ..services import devices as dsvc
    d = db.get(Destination, did)
    if not d:
        raise HTTPException(404)
    if d.kind == "hl7_mllp":
        host, _, port = d.address.rpartition(":")
    else:
        u = urlparse(d.address)
        host, port = u.hostname or "", str(u.port or (443 if u.scheme == "https" else 80))
    if not host or not port.isdigit():
        raise HTTPException(422, "destination address is not host:port or a URL")
    r = dsvc.tcp_check(host, int(port))
    audit.log(db, p.username, "destination.test", "destination", did, detail={"host": host, "port": port, **r})
    return {**r, "host": host, "port": int(port)}


@router.get("/interfaces")
def interfaces(db: Session = Depends(get_db), p: Principal = Depends(require("admin", "biomedical"))):
    return {"outbox": distribution.monitor(db),
            "destinations": [{"id": d.id, "name": d.name, "kind": d.kind, "active": d.active}
                             for d in db.execute(select(Destination)).scalars()]}


@router.get("/outbox")
def outbox(status: str = "dead", db: Session = Depends(get_db), p: Principal = Depends(require("admin", "biomedical"))):
    return [{"id": m.id, "destination_id": m.destination_id, "event": m.event, "attempts": m.attempts,
             "last_error": m.last_error, "status": m.status}
            for m in db.execute(select(OutboxMessage).where(OutboxMessage.status == status).limit(200)).scalars()]


@router.post("/outbox/{mid}/requeue")
def requeue(mid: int, db: Session = Depends(get_db), p: Principal = Depends(require("admin", "biomedical"))):
    m = db.get(OutboxMessage, mid)
    if not m:
        raise HTTPException(404)
    distribution.requeue(db, m, p.username)
    return {"id": mid, "status": m.status}


@router.post("/outbox/process")
def process(request: Request, db: Session = Depends(get_db), p: Principal = Depends(require("admin", "biomedical"))):
    return distribution.process_outbox(db, request.app.state.settings)


# ---- research (FR-050..FR-055)
class ResIn(BaseModel):
    approval_ref: str
    purpose: str = ""
    profile: str = "safe_harbor"
    modality: Optional[str] = None
    codes: Optional[list[str]] = None
    format: str = "csv"


@router.post("/research/export")
def research_export(body: ResIn, request: Request, db: Session = Depends(get_db),
                    p: Principal = Depends(require("researcher", "registry"))):
    try:
        r = research.build_export(db, request.app.state.settings, p.username, p.roles, approval_ref=body.approval_ref,
                                  purpose=body.purpose, profile=body.profile, modality=body.modality, codes=body.codes)
    except research.ExportRefused as e:
        raise HTTPException(422, str(e))
    if body.format == "fhir-ndjson":
        return PlainTextResponse(research.fhir_ndjson(r["csv"]), media_type="application/x-ndjson")
    return {"csv": r["csv"], "dictionary": r["dictionary"], "n_patients": r["n_patients"], "n_rows": r["n_rows"],
            "excluded_opt_out": r["excluded_opt_out"], "warning": r["warning"]}


# ---- share links (FR-043)
@router.post("/studies/{sid}/share", status_code=201)
def share(sid: int, request: Request, db: Session = Depends(get_db),
          p: Principal = Depends(require("pulmonologist", "clinician", "admin"))):
    st = db.get(Study, sid)
    if not st or not st.patient_id:
        raise HTTPException(404)
    if db.get(Patient, st.patient_id).opt_out_sharing:
        raise HTTPException(403, "patient has opted out of sharing")
    token, otp = secrets.token_urlsafe(24), f"{secrets.randbelow(10**6):06d}"
    db.add(ShareLink(token_hash=hashlib.sha256(token.encode()).hexdigest(), otp_hash=hashlib.sha256(otp.encode()).hexdigest(),
                     study_id=sid, created_by=p.username,
                     expires_at=utcnow() + timedelta(days=request.app.state.settings.share_link_ttl_days)))
    audit.log(db, p.username, "share.create", "study", sid, st.patient_id)
    return {"token": token, "otp": otp, "note": "give the one-time code to the recipient through a different channel"}


class Open(BaseModel):
    otp: str


@router.post("/share/{token}")
def open_share(token: str, body: Open, db: Session = Depends(get_db)):
    l = db.execute(select(ShareLink).where(ShareLink.token_hash == hashlib.sha256(token.encode()).hexdigest())).scalar_one_or_none()
    ok = l and not l.revoked and l.expires_at > utcnow() and l.otp_hash == hashlib.sha256(body.otp.encode()).hexdigest()
    if not ok:
        audit.log(db, "anonymous", "share.denied", "share", l.id if l else "")
        db.commit()
        raise HTTPException(403, "invalid, expired or revoked link")
    rep = db.execute(select(Report).where(Report.study_id == l.study_id, Report.status == "signed")).scalars().first()
    if not rep:
        raise HTTPException(404, "no signed report")
    st = db.get(Study, l.study_id)
    audit.log(db, "share-link", "share.open", "study", l.study_id, st.patient_id)
    return {"report": rep.snapshot["report"], "observations": rep.snapshot["observations"]}


@router.post("/share-links/{lid}/revoke")
def revoke(lid: int, db: Session = Depends(get_db), p: Principal = Depends(require("pulmonologist", "clinician", "admin"))):
    l = db.get(ShareLink, lid)
    if not l:
        raise HTTPException(404)
    l.revoked = True
    audit.log(db, p.username, "share.revoke", "share", lid)
    return {"revoked": True}


# ---- audit (FR-040, SEC-004)
@router.get("/audit")
def audit_list(patient_id: Optional[int] = None, limit: int = 200, db: Session = Depends(get_db),
               p: Principal = Depends(require("auditor", "admin"))):
    q = select(AuditEntry).order_by(AuditEntry.id.desc()).limit(min(limit, 1000))
    if patient_id:
        q = q.where(AuditEntry.patient_id == patient_id)
    return [{"id": a.id, "ts": a.ts.isoformat(), "user": a.user, "action": a.action, "resource": a.resource,
             "resource_id": a.resource_id, "patient_id": a.patient_id, "detail": a.detail} for a in db.execute(q).scalars()]


@router.get("/audit/verify")
def audit_verify(db: Session = Depends(get_db), p: Principal = Depends(require("auditor", "admin"))):
    return audit.verify_chain(db)
