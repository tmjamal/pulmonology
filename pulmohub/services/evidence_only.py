"""Evidence-only capture for devices with no machine-readable export (DI-014)."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from .. import audit
from ..config import Settings
from ..db import utcnow
from ..models import Study, StudySource, StudyStatusEvent
from . import matching
from ..models import ReconciliationItem


def capture(db: Session, settings: Settings, ev, ctx: dict, user: str, source: str):
    """Create a study tagged evidence-only. No structured values are derived from the file."""
    from .ingest import IngestResult
    demo = ctx.get("patient") or {}
    m = matching.match(db, settings, demo) if demo else matching.MatchResult("none", reason="no demographics supplied")
    study = Study(
        patient_id=m.patient.id if m.patient else None, modality=ctx.get("modality", "OTHER"),
        evidence_only=True, status="acquired", acquired_at=utcnow(), accession=ctx.get("accession"),
        meta={"evidence_only": True, "original_name": ev.original_name, "demographics": {k: str(v) for k, v in demo.items()}},
    )
    db.add(study)
    db.flush()
    db.add(StudySource(study_id=study.id, evidence_id=ev.id))
    db.add(StudyStatusEvent(study_id=study.id, status="acquired", by=user))
    if m.patient is None:
        db.add(ReconciliationItem(study_id=study.id, reason=m.reason or "patient could not be matched",
                                  candidates=m.candidates))
    audit.log(db, user, "ingest.evidence_only", "study", study.id, study.patient_id, source=source)
    return IngestResult(ev.id, "ingested", [study.id], ["evidence-only: no structured values derived"])
