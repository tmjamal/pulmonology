"""Reporting: drafts, structured templates, signing, amendment (FR-030, FR-031, FR-036)."""
from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..db import utcnow
from ..models import Observation, Patient, Report, Study, StudyStatusEvent
from . import alerts as _alerts  # noqa: F401  (kept for import symmetry)

TEMPLATES: dict[str, list[dict]] = {
    "PFT": [
        {"key": "pattern", "label": "Ventilatory pattern", "options": ["normal", "obstructive", "restrictive", "mixed", "non-specific"]},
        {"key": "severity", "label": "Severity", "options": ["mild", "moderate", "severe", "very severe", "n/a"]},
        {"key": "bronchodilator_response", "label": "Bronchodilator response", "options": ["significant", "none", "not tested"]},
        {"key": "diffusion", "label": "Diffusion capacity", "options": ["normal", "reduced", "increased", "not tested"]},
    ],
    "PSG": [
        {"key": "osa_severity", "label": "OSA severity", "options": ["none", "mild", "moderate", "severe"]},
        {"key": "central_events", "label": "Central events", "options": ["none", "present"]},
        {"key": "nocturnal_hypoxaemia", "label": "Nocturnal hypoxaemia", "options": ["no", "yes"]},
    ],
    "ABG": [{"key": "acid_base", "label": "Acid-base status", "options": ["normal", "acidosis", "alkalosis", "mixed"]}],
    "IMAGING": [{"key": "impression", "label": "Impression", "options": []}],
    "generic": [],
}


class ConflictError(RuntimeError):
    pass


def template_for(modality: str) -> list[dict]:
    return TEMPLATES.get(modality, TEMPLATES["generic"])


def active_observations(db: Session, study_id: int) -> list[Observation]:
    return db.execute(select(Observation).where(
        Observation.study_id == study_id, Observation.active.is_(True)).order_by(Observation.id)).scalars().all()


def create_draft(db: Session, study: Study, user: str, language: str = "en") -> Report:
    obs = active_observations(db, study.id)
    interp = next((o.value_str for o in obs if o.local_code.upper() in ("INTERP", "INTERPRETATION") and o.value_str), "")
    ref = next((o.derivation for o in obs if o.source == "derived"), {})
    rep = Report(study_id=study.id, template=study.modality if study.modality in TEMPLATES else "generic",
                 device_interpretation=interp or "", language=language,
                 reference_set={k: ref.get(k) for k in ("reference_set", "reference_version")} if ref else {})
    db.add(rep)
    db.flush()
    audit.log(db, user, "report.create", "report", rep.id, study.patient_id)
    return rep


def update_draft(db: Session, rep: Report, user: str, *, findings=None, free_text=None,
                 physician_interpretation=None, diagnosis_codes=None, language=None) -> Report:
    if rep.status != "draft":
        raise ConflictError("a signed report is never edited, only amended (FR-031)")
    if findings is not None:
        rep.findings = findings
    if free_text is not None:
        rep.free_text = free_text
    if physician_interpretation is not None:
        rep.physician_interpretation = physician_interpretation  # never touches device_interpretation (FR-027)
    if diagnosis_codes is not None:
        rep.diagnosis_codes = diagnosis_codes
    if language is not None:
        rep.language = language
    st = db.get(Study, rep.study_id)
    audit.log(db, user, "report.update", "report", rep.id, st.patient_id)
    return rep


def build_document(db: Session, rep: Report) -> dict:
    st = db.get(Study, rep.study_id)
    p = db.get(Patient, st.patient_id) if st.patient_id else None
    if p is None:
        raise ConflictError("study has no linked patient; reconcile it before reporting")
    obs = active_observations(db, st.id)
    return {
        "patient": {"id": p.id, "mrn": p.mrn, "family": p.family, "given": p.given, "sex": p.sex,
                    "birth_date": p.birth_date.isoformat() if p.birth_date else None},
        "study": {"id": st.id, "modality": st.modality, "accession": st.accession,
                  "acquired_at": st.acquired_at.isoformat() if st.acquired_at else None,
                  "evidence_only": st.evidence_only, "qc_flags": st.qc_flags},
        "report": {"id": rep.id, "version": rep.version, "status": rep.status, "template": rep.template,
                   "findings": rep.findings, "free_text": rep.free_text,
                   "device_interpretation": rep.device_interpretation,
                   "physician_interpretation": rep.physician_interpretation, "language": rep.language,
                   "reference_set": rep.reference_set, "diagnosis_codes": rep.diagnosis_codes,
                   "signed_by": rep.signed_by,
                   "signed_at": rep.signed_at.isoformat() if rep.signed_at else None,
                   "amendment_reason": rep.amendment_reason},
        "observations": [{
            "id": o.id, "code_system": o.code_system, "code": o.code, "display": o.display, "value_num": o.value_num,
            "value_str": o.value_str, "unit": o.unit, "source": o.source,
            "effective_at": o.effective_at.isoformat() if o.effective_at else None} for o in obs],
    }


def sign(db: Session, rep: Report, user: str, roles: list[str]) -> Report:
    if "pulmonologist" not in roles:
        raise PermissionError("only a pulmonologist may sign (SEC-006)")
    if rep.status != "draft":
        raise ConflictError("report is already signed")
    if not rep.physician_interpretation.strip():
        raise ConflictError("physician interpretation is required before signing")
    st = db.get(Study, rep.study_id)
    if st.evidence_only is False and st.patient_id is None:
        raise ConflictError("study has no linked patient")
    rep.status, rep.signed_by, rep.signed_at = "signed", user, utcnow()
    prior: Optional[Report] = db.get(Report, rep.supersedes_id) if rep.supersedes_id else None
    if prior:
        prior.status = "amended"
    rep.snapshot = build_document(db, rep)
    for s in ("reviewed", "reported", "signed"):
        st.status = s
        db.add(StudyStatusEvent(study_id=st.id, status=s, by=user))
    audit.log(db, user, "report.sign", "report", rep.id, st.patient_id, detail={"version": rep.version})
    return rep


def amend(db: Session, rep: Report, user: str, reason: str) -> Report:
    """Open a new draft version that supersedes a signed report (FR-031)."""
    if rep.status != "signed":
        raise ConflictError("only a signed report can be amended")
    if not reason.strip():
        raise ConflictError("an amendment reason is required")
    new = Report(study_id=rep.study_id, version=rep.version + 1, template=rep.template, findings=dict(rep.findings),
                 free_text=rep.free_text, device_interpretation=rep.device_interpretation,
                 physician_interpretation=rep.physician_interpretation, language=rep.language,
                 reference_set=dict(rep.reference_set), diagnosis_codes=list(rep.diagnosis_codes),
                 supersedes_id=rep.id, amendment_reason=reason)
    db.add(new)
    db.flush()
    st = db.get(Study, rep.study_id)
    audit.log(db, user, "report.amend", "report", new.id, st.patient_id, detail={"supersedes": rep.id, "reason": reason})
    return new


def edit_measurement(db: Session, obs: Observation, new_value: float, user: str, reason: str = "") -> Observation:
    """Physician edit (FR-022): the original stays, a new active observation supersedes it, change is logged."""
    if obs.value_num is None:
        raise ConflictError("only numeric measurements can be edited")
    obs.active = False
    new = Observation(
        study_id=obs.study_id, patient_id=obs.patient_id, code_system=obs.code_system, code=obs.code,
        display=obs.display, local_code=obs.local_code, value_num=new_value, unit=obs.unit,
        original_value=obs.original_value, original_unit=obs.original_unit, effective_at=obs.effective_at,
        source="physician", supersedes_id=obs.id, mapping_version=obs.mapping_version, created_by=user,
        derivation={"edited_from": obs.id, "old_value": obs.value_num, "reason": reason})
    db.add(new)
    db.flush()
    audit.log(db, user, "observation.edit", "observation", new.id, obs.patient_id,
              detail={"old": obs.value_num, "new": new_value, "reason": reason, "original_id": obs.id})
    return new
