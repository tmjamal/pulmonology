"""Reconciliation, reports, alerts, devices, calibration, PFT reference, indicators."""
from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import audit
from ..models import (Alert, AlertRule, Device, DeviceCalibration, Observation, Patient, ReconciliationItem, Report,
                      Study, StudyStatusEvent, TerminologyMapping)
from ..services import alerts as alertsvc
from ..services import distribution, outputs, pft, reports
from .. import terminology
from .deps import Principal, clinical, current, get_db, require

router = APIRouter()


# ---- reconciliation (FR-005..FR-008)
@router.get("/reconciliation")
def recon_list(db: Session = Depends(get_db), p: Principal = Depends(require("admin", "technologist", "clinician", "pulmonologist"))):
    rows = db.execute(select(ReconciliationItem).where(ReconciliationItem.resolved.is_(False))).scalars().all()
    return [{"id": r.id, "study_id": r.study_id, "reason": r.reason, "candidates": r.candidates,
             "due_at": r.due_at.isoformat() if r.due_at else None} for r in rows]


class Resolve(BaseModel):
    patient_id: int


@router.post("/reconciliation/{rid}/resolve")
def recon_resolve(rid: int, body: Resolve, db: Session = Depends(get_db),
                  p: Principal = Depends(require("admin", "technologist", "clinician", "pulmonologist"))):
    """A person links the study. Never automatic, never merges patients."""
    r = db.get(ReconciliationItem, rid)
    if not r or r.resolved:
        raise HTTPException(404)
    if not db.get(Patient, body.patient_id):
        raise HTTPException(422, "unknown patient")
    st = db.get(Study, r.study_id)
    st.patient_id = body.patient_id
    for o in db.execute(select(Observation).where(Observation.study_id == st.id)).scalars():
        o.patient_id = body.patient_id
    r.resolved, r.resolved_by = True, p.username
    audit.log(db, p.username, "reconciliation.resolve", "study", st.id, body.patient_id)
    return {"study_id": st.id, "patient_id": body.patient_id}


# ---- reports
class Interp(BaseModel):
    findings: Optional[dict] = None
    free_text: Optional[str] = None
    physician_interpretation: Optional[str] = None
    diagnosis_codes: Optional[list] = None
    language: Optional[str] = None


def _rep(r: Report) -> dict:
    return {"id": r.id, "study_id": r.study_id, "version": r.version, "status": r.status, "template": r.template,
            "findings": r.findings, "free_text": r.free_text, "device_interpretation": r.device_interpretation,
            "physician_interpretation": r.physician_interpretation, "language": r.language,
            "signed_by": r.signed_by, "signed_at": r.signed_at.isoformat() if r.signed_at else None,
            "amendment_reason": r.amendment_reason, "diagnosis_codes": r.diagnosis_codes}


@router.get("/report-templates/{modality}")
def templates(modality: str, p: Principal = Depends(current)):
    return reports.template_for(modality)


@router.post("/studies/{sid}/reports", status_code=201)
def new_report(sid: int, db: Session = Depends(get_db), p: Principal = Depends(require("pulmonologist", "technologist", "sleep_technologist"))):
    st = db.get(Study, sid)
    if not st:
        raise HTTPException(404)
    return _rep(reports.create_draft(db, st, p.username))


@router.get("/studies/{sid}/reports")
def study_reports(sid: int, db: Session = Depends(get_db), p: Principal = Depends(current)):
    st = db.get(Study, sid)
    if not st:
        raise HTTPException(404)
    clinical(db, p, st.patient_id, "report", sid)
    return [_rep(r) for r in db.execute(select(Report).where(Report.study_id == sid).order_by(Report.version)).scalars()]


@router.put("/reports/{rid}")
def update_report(rid: int, body: Interp, db: Session = Depends(get_db),
                  p: Principal = Depends(require("pulmonologist", "technologist", "sleep_technologist"))):
    r = db.get(Report, rid)
    if not r:
        raise HTTPException(404)
    if body.physician_interpretation is not None and "pulmonologist" not in p.roles:
        raise HTTPException(403, "only a pulmonologist writes the physician interpretation")
    try:
        reports.update_draft(db, r, p.username, **body.model_dump())
    except reports.ConflictError as e:
        raise HTTPException(409, str(e))
    return _rep(r)


@router.post("/reports/{rid}/sign")
def sign_report(rid: int, db: Session = Depends(get_db), p: Principal = Depends(require("pulmonologist"))):
    r = db.get(Report, rid)
    if not r:
        raise HTTPException(404)
    try:
        reports.sign(db, r, p.username, p.roles)
    except reports.ConflictError as e:
        raise HTTPException(409, str(e))
    event = "report.amended" if r.version > 1 else "report.signed"
    n = distribution.enqueue_report(db, r, event)
    return {**_rep(r), "queued": len(n)}


class Amend(BaseModel):
    reason: str


@router.post("/reports/{rid}/amend", status_code=201)
def amend_report(rid: int, body: Amend, db: Session = Depends(get_db), p: Principal = Depends(require("pulmonologist"))):
    r = db.get(Report, rid)
    if not r:
        raise HTTPException(404)
    try:
        return _rep(reports.amend(db, r, p.username, body.reason))
    except reports.ConflictError as e:
        raise HTTPException(409, str(e))


@router.get("/reports/{rid}/render")
def render(rid: int, format: str = "html", db: Session = Depends(get_db), p: Principal = Depends(current)):
    r = db.get(Report, rid)
    if not r:
        raise HTTPException(404)
    st = db.get(Study, r.study_id)
    clinical(db, p, st.patient_id, "report", rid)
    doc = r.snapshot or reports.build_document(db, r)
    audit.log(db, p.username, "report.render", "report", rid, st.patient_id, detail={"format": format})
    if format == "pdf":
        return Response(outputs.render_pdf(doc), media_type="application/pdf")
    if format == "fhir":
        return Response(__import__("json").dumps(outputs.build_fhir_bundle(doc)), media_type="application/fhir+json")
    if format == "hl7":
        return Response(outputs.build_oru(doc, "PREVIEW"), media_type="text/plain")
    return HTMLResponse(outputs.render_html(doc))


# ---- alerts
class RuleIn(BaseModel):
    name: str
    code: str
    op: str
    threshold: float
    unit: str = ""
    role: str = "pulmonologist"
    escalate_to_role: str = "admin"
    escalate_after_min: int = 30


@router.post("/alert-rules", status_code=201)
def alert_rule(body: RuleIn, db: Session = Depends(get_db), p: Principal = Depends(require("admin"))):
    try:
        r = alertsvc.create_rule(db, **body.model_dump())
    except ValueError as e:
        raise HTTPException(422, str(e))
    audit.log(db, p.username, "alert_rule.create", "alert_rule", r.id)
    return {"id": r.id, "approved": False}


@router.get("/alert-rules")
def list_rules(db: Session = Depends(get_db), p: Principal = Depends(require("admin", "safety_officer", "pulmonologist"))):
    return [{"id": r.id, "name": r.name, "code": r.code, "op": r.op, "threshold": r.threshold, "unit": r.unit,
             "role": r.role, "escalate_to_role": r.escalate_to_role, "escalate_after_min": r.escalate_after_min,
             "approved_by": r.approved_by, "active": r.active} for r in db.execute(select(AlertRule)).scalars()]


@router.post("/alert-rules/{rid}/approve")
def approve_rule(rid: int, db: Session = Depends(get_db), p: Principal = Depends(require("safety_officer"))):
    """FR-051: a rule fires only after a named safety officer approves its threshold."""
    r = db.get(AlertRule, rid)
    if not r:
        raise HTTPException(404)
    alertsvc.approve_rule(db, r, p.username)
    return {"id": r.id, "approved_by": r.approved_by}


@router.get("/alerts")
def list_alerts(open: bool = True, db: Session = Depends(get_db), p: Principal = Depends(current)):
    q = select(Alert).order_by(Alert.id.desc()).limit(200)
    if open:
        q = q.where(Alert.acked_at.is_(None))
    return [{"id": a.id, "study_id": a.study_id, "kind": a.kind, "message": a.message, "role": a.role,
             "level": a.level, "created": a.created.isoformat()} for a in db.execute(q).scalars()]


@router.post("/alerts/{aid}/ack")
def ack_alert(aid: int, db: Session = Depends(get_db), p: Principal = Depends(current)):
    a = db.get(Alert, aid)
    if not a:
        raise HTTPException(404)
    try:
        alertsvc.acknowledge(db, a, p.username, p.roles)
    except PermissionError as e:
        raise HTTPException(403, str(e))
    return {"id": a.id, "acked_by": a.acked_by}


# ---- devices
class DeviceIn(BaseModel):
    model: str
    vendor: str = ""
    serial: str
    device_class: str = "spirometer"
    location: str = ""
    adapter: str = ""
    integration_mode: str = "A"
    firmware: str = ""
    supported_firmware: list[str] = []
    clock_offset_s: float = 0.0
    licensed_options: list[str] = []


@router.post("/devices", status_code=201)
def add_device(body: DeviceIn, db: Session = Depends(get_db), p: Principal = Depends(require("admin", "biomedical"))):
    if db.execute(select(Device).where(Device.serial == body.serial)).scalar_one_or_none():
        raise HTTPException(409, "serial already registered")
    d = Device(**body.model_dump())
    db.add(d)
    db.flush()
    audit.log(db, p.username, "device.create", "device", d.id)
    return {"id": d.id, "enabled": d.enabled}


class Onboard(BaseModel):
    sample_files_validated: bool
    verified_by: str
    notes: str = ""


@router.post("/devices/{did}/enable")
def enable_device(did: int, body: Onboard, db: Session = Depends(get_db), p: Principal = Depends(require("admin", "biomedical"))):
    """DI-001: a device is switched on only after its onboarding checks are recorded."""
    d = db.get(Device, did)
    if not d:
        raise HTTPException(404)
    if not body.sample_files_validated:
        raise HTTPException(422, "sample exports must be validated first")
    d.onboarding = body.model_dump()
    d.enabled = True
    audit.log(db, p.username, "device.enable", "device", did, detail=body.model_dump())
    return {"id": d.id, "enabled": True}


@router.get("/device-catalog")
def device_catalog(p: Principal = Depends(current)):
    """Devices known to PulmoHub, the routes that could carry their data and whether each route is verified."""
    from .. import catalog
    return catalog.summary()


class FromCatalog(BaseModel):
    key: str
    serial: str
    adapter: Optional[str] = None
    location: str = ""
    firmware: str = ""


@router.post("/devices/from-catalog", status_code=201)
def device_from_catalog(body: FromCatalog, db: Session = Depends(get_db),
                        p: Principal = Depends(require("admin", "biomedical"))):
    """Register a device using a catalog entry. It stays disabled until onboarding is recorded (DI-001)."""
    from .. import catalog
    c = catalog.get(body.key)
    if not c:
        raise HTTPException(404, "unknown catalog key")
    route = next((r for r in c["routes"] if r["adapter"] == (body.adapter or c["routes"][0]["adapter"])), None)
    if not route:
        raise HTTPException(422, "adapter is not a listed route for this device")
    if db.execute(select(Device).where(Device.serial == body.serial)).scalar_one_or_none():
        raise HTTPException(409, "serial already registered")
    d = Device(model=c["model"], vendor=c["vendor"], serial=body.serial, device_class=c["class"],
               adapter=route["adapter"], location=body.location, firmware=body.firmware,
               onboarding={"catalog_key": body.key, "route_verified": route["verified"], "needs": route["needs"]})
    db.add(d)
    db.flush()
    audit.log(db, p.username, "device.create", "device", d.id, detail={"catalog": body.key})
    return {"id": d.id, "enabled": d.enabled, "route_verified": route["verified"], "needs": route["needs"]}


@router.get("/devices")
def list_devices(db: Session = Depends(get_db), p: Principal = Depends(current)):
    from ..services import devices as dsvc
    return [dsvc.health(db, d) for d in db.execute(select(Device).order_by(Device.id)).scalars()]


@router.get("/devices/{did}")
def device_detail(did: int, db: Session = Depends(get_db), p: Principal = Depends(require("admin", "biomedical"))):
    from ..services import devices as dsvc
    d = db.get(Device, did)
    if not d:
        raise HTTPException(404)
    return dsvc.detail(db, d)


class ConfigIn(BaseModel):
    settings: dict
    firmware: Optional[str] = None
    supported_firmware: Optional[list[str]] = None
    location: Optional[str] = None
    clock_offset_s: Optional[float] = None


@router.patch("/devices/{did}/config")
def device_config(did: int, body: ConfigIn, db: Session = Depends(get_db),
                  p: Principal = Depends(require("admin", "biomedical"))):
    """Change connection settings and expected behaviour. Every change is audited with old and new values."""
    from ..services import devices as dsvc
    d = db.get(Device, did)
    if not d:
        raise HTTPException(404)
    before = dsvc.config_of(d)
    try:
        after = dsvc.set_config(d, body.settings)
    except ValueError as e:
        raise HTTPException(422, str(e))
    for k in ("firmware", "supported_firmware", "location", "clock_offset_s"):
        v = getattr(body, k)
        if v is not None:
            before[k], after[k] = getattr(d, k), v
            setattr(d, k, v)
    audit.log(db, p.username, "device.config", "device", did, detail={"before": before, "after": after})
    return dsvc.detail(db, d)


@router.post("/devices/{did}/disable")
def disable_device(did: int, db: Session = Depends(get_db), p: Principal = Depends(require("admin", "biomedical"))):
    d = db.get(Device, did)
    if not d:
        raise HTTPException(404)
    d.enabled = False
    audit.log(db, p.username, "device.disable", "device", did)
    return {"id": did, "enabled": False}


@router.post("/devices/{did}/test-connection")
def device_test(did: int, db: Session = Depends(get_db), p: Principal = Depends(require("admin", "biomedical"))):
    """TCP reachability check of the address saved for this device. Audited; admin only."""
    from ..services import devices as dsvc
    d = db.get(Device, did)
    if not d:
        raise HTTPException(404)
    cfg = dsvc.config_of(d)
    if not cfg["host"] or not cfg["port"]:
        raise HTTPException(422, "save a host and port for this device first")
    r = dsvc.tcp_check(cfg["host"], cfg["port"])
    audit.log(db, p.username, "device.test_connection", "device", did, detail={"host": cfg["host"], "port": cfg["port"], **r})
    return {**r, "host": cfg["host"], "port": cfg["port"]}


@router.get("/system/status")
def system_status(request: Request, db: Session = Depends(get_db), p: Principal = Depends(require("admin", "biomedical"))):
    from ..services import devices as dsvc
    return dsvc.system_status(db, request.app.state.settings)


@router.get("/quarantine")
def quarantine(db: Session = Depends(get_db), p: Principal = Depends(require("admin", "biomedical"))):
    from ..models import EvidenceFile, QuarantineItem
    rows = db.execute(select(QuarantineItem, EvidenceFile).join(EvidenceFile, EvidenceFile.id == QuarantineItem.evidence_id)
                      .where(QuarantineItem.resolved.is_(False)).order_by(QuarantineItem.id.desc()).limit(200)).all()
    return [{"id": q.id, "reason": q.reason, "file": e.original_name, "device_id": e.device_id,
             "evidence_id": e.id, "at": q.created.isoformat()} for q, e in rows]


class Note(BaseModel):
    note: str = ""


@router.post("/quarantine/{qid}/resolve")
def quarantine_resolve(qid: int, body: Note, db: Session = Depends(get_db),
                       p: Principal = Depends(require("admin", "biomedical"))):
    """Mark as handled after you fixed the cause and re-sent the file. The original file is kept either way."""
    from ..models import QuarantineItem
    q = db.get(QuarantineItem, qid)
    if not q:
        raise HTTPException(404)
    q.resolved = True
    audit.log(db, p.username, "quarantine.resolve", "quarantine", qid, detail={"note": body.note})
    return {"id": qid, "resolved": True}


class CalIn(BaseModel):
    result: str = "pass"
    notes: str = ""


@router.post("/devices/{did}/calibrations", status_code=201)
def calibrate(did: int, body: CalIn, db: Session = Depends(get_db),
              p: Principal = Depends(require("admin", "biomedical", "technologist", "respiratory_therapist"))):
    d = db.get(Device, did)
    if not d:
        raise HTTPException(404)
    c = DeviceCalibration(device_id=did, result=body.result, notes=body.notes, performed_by=p.username)
    db.add(c)
    if body.result == "pass":
        d.calibration_date = date.today()
    audit.log(db, p.username, "device.calibration", "device", did, detail=body.model_dump())
    return {"device_id": did, "result": body.result}


# ---- PFT reference sets (FR-028)
@router.post("/studies/{sid}/apply-reference")
def apply_ref(sid: int, name: str, version: str, request: Request, db: Session = Depends(get_db),
              p: Principal = Depends(require("pulmonologist", "technologist"))):
    import os
    path = os.path.join(request.app.state.settings.reference_set_dir, f"{name}-{version}.csv")
    if not os.path.exists(path):
        raise HTTPException(404, "reference set not installed; no clinical reference data ships with PulmoHub")
    st = db.get(Study, sid)
    if not st:
        raise HTTPException(404)
    out = pft.apply_reference(db, st, pft.load_csv(path, name, version), p.username)
    return {"derived": len(out)}


# ---- terminology (DF-009)
class MapIn(BaseModel):
    adapter: str = "*"
    local_code: str
    code: str
    display: str
    local_unit: str = ""
    ucum_unit: str = ""
    factor: float = 1.0
    code_system: str = "http://loinc.org"


@router.post("/terminology", status_code=201)
def add_map(body: MapIn, db: Session = Depends(get_db), p: Principal = Depends(require("admin", "biomedical"))):
    m = terminology.add_mapping(db, user=p.username, **body.model_dump())
    audit.log(db, p.username, "terminology.add", "mapping", m.id, detail={"version": m.version})
    return {"id": m.id, "version": m.version}


@router.get("/terminology")
def list_map(unverified: bool = False, db: Session = Depends(get_db), p: Principal = Depends(current)):
    q = select(TerminologyMapping)
    if unverified:
        q = q.where(TerminologyMapping.verified.is_(False))
    return [{"id": m.id, "adapter": m.adapter, "local_code": m.local_code, "code": m.code, "unit": m.ucum_unit,
             "factor": m.factor, "version": m.version, "verified": m.verified} for m in db.execute(q).scalars()]


@router.post("/terminology/{mid}/verify")
def verify_map(mid: int, db: Session = Depends(get_db), p: Principal = Depends(require("admin", "pulmonologist"))):
    m = db.get(TerminologyMapping, mid)
    if not m:
        raise HTTPException(404)
    m.verified = True
    audit.log(db, p.username, "terminology.verify", "mapping", mid)
    return {"id": mid, "verified": True}


# ---- indicators (FR-044 / API-009)
@router.get("/indicators")
def indicators(db: Session = Depends(get_db), p: Principal = Depends(require("admin", "pulmonologist", "safety_officer", "registry"))):
    n = lambda q: db.execute(q).scalar() or 0
    return {
        "studies_total": n(select(func.count(Study.id))),
        "studies_unreported": n(select(func.count(Study.id)).where(Study.status.in_(["acquired", "reviewed"]),
                                                                    Study.evidence_only.is_(False))),
        "reconciliation_open": n(select(func.count(ReconciliationItem.id)).where(ReconciliationItem.resolved.is_(False))),
        "alerts_open": n(select(func.count(Alert.id)).where(Alert.acked_at.is_(None))),
        "reports_signed": n(select(func.count(Report.id)).where(Report.status == "signed")),
        "devices_enabled": n(select(func.count(Device.id)).where(Device.enabled.is_(True))),
    }
