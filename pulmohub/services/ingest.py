"""Ingestion pipeline: evidence first, then parse, match, de-duplicate, normalise, check, alert.

Rules from the SRS that this module enforces:
  DF-007  the original bytes are stored before anything else is attempted
  FR-017  anything unparseable is quarantined, never dropped
  FR-013  duplicates keep one study with every source linked
  FR-011  mismatches go to the reconciliation queue with a reason
  FR-006  exams with no order become unscheduled orders, flagged for reconciliation
  DF-012  timestamps are stored in UTC with the source offset and device clock offset
  DF-013  values keep their original value and unit next to the UCUM-normalised one
  FR-012  signal quality flags are advisory and never alter data
  NFR-015 sample counts are compared at each stage and any mismatch raises an alert
  DI-017  data from unsupported firmware is quarantined instead of guessed
"""
from __future__ import annotations

import hashlib
import json
import uuid
from array import array
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import adapters, audit, evidence, terminology
from ..adapters.base import AdapterError, ParsedStudy
from ..config import Settings
from ..db import utcnow
from ..models import (Alert, Device, Observation, Order, Patient, QuarantineItem, ReconciliationItem,
                      Study, StudySource, StudyStatusEvent, WaveformChannel)
from . import alerts as alert_service
from . import matching


@dataclass
class IngestResult:
    evidence_id: int
    status: str                        # ingested | duplicate | quarantined
    study_ids: list[int] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)


def _to_utc(local: Optional[datetime], offset_min: int, clock_offset_s: float = 0.0) -> Optional[datetime]:
    if local is None:
        return None
    return local - timedelta(minutes=offset_min) - timedelta(seconds=clock_offset_s)


def _status(db: Session, study: Study, status: str, by: str = "system", at: Optional[datetime] = None):
    study.status = status
    db.add(StudyStatusEvent(study_id=study.id, status=status, by=by, at=at or utcnow()))


def _quarantine(db: Session, ev, reason: str, source: str) -> None:
    db.add(QuarantineItem(evidence_id=ev.id, reason=reason))
    db.add(Alert(kind="quarantine", role="admin", message=f"File {ev.original_name or ev.id} quarantined: {reason}"))
    audit.log(db, "system", "ingest.quarantine", "evidence", ev.id, source=source, detail={"reason": reason})


def _content_hash(p: ParsedStudy, acquired: Optional[datetime]) -> str:
    h = hashlib.sha256()
    h.update(json.dumps([
        p.patient.get("mrn"), p.modality, acquired.isoformat() if acquired else None,
        [(o.local_code, o.value, o.unit, o.text) for o in p.observations],
    ], default=str, sort_keys=True).encode())
    for w in p.waveforms:
        h.update(w.label.encode())
        h.update(array("f", w.samples).tobytes())
    return h.hexdigest()


def ingest_bytes(db: Session, settings: Settings, data: bytes, *, source: str, adapter_name: Optional[str] = None,
                 original_name: str = "", media_type: str = "application/octet-stream",
                 user: str = "system", ctx: Optional[dict] = None) -> IngestResult:
    ctx = dict(ctx or {})
    ev = evidence.store(db, settings.evidence_dir, data, source=source, original_name=original_name,
                        media_type=media_type)
    lower = original_name.lower()
    evidence_only = ctx.get("evidence_only") or media_type in ("application/pdf", "image/png", "image/jpeg") \
        or lower.endswith((".pdf", ".png", ".jpg", ".jpeg"))
    if evidence_only and not adapter_name:
        from . import evidence_only
        return evidence_only.capture(db, settings, ev, ctx, user, source)
    try:
        adapter = adapters.get(adapter_name) if adapter_name else adapters.detect(data)
        if adapter is None:
            raise AdapterError("no adapter recognises this file; set the adapter or capture as evidence-only")
        parsed = adapter.parse(data, **ctx)
    except Exception as e:  # FR-017: unparseable means quarantine, not loss
        _quarantine(db, ev, f"{type(e).__name__}: {e}", source)
        return IngestResult(ev.id, "quarantined", reasons=[str(e)])
    return ingest_parsed(db, settings, parsed, ev, source=source, user=user, ctx=ctx)


def ingest_parsed(db: Session, settings: Settings, parsed: list[ParsedStudy], ev, *, source: str,
                  user: str = "system", ctx: Optional[dict] = None) -> IngestResult:
    ctx = ctx or {}
    res = IngestResult(ev.id, "ingested")
    for p in parsed:
        try:
            outcome, sid, reason = _persist(db, settings, p, ev, user, source, ctx)
        except _Reject as r:
            if p.device_serial:
                dv = db.execute(select(Device).where(Device.serial == p.device_serial)).scalar_one_or_none()
                if dv:
                    ev.device_id = dv.id
            _quarantine(db, ev, str(r), source)
            res.status, res.reasons = "quarantined", res.reasons + [str(r)]
            continue
        if outcome == "duplicate":
            res.status = "duplicate" if not res.study_ids else res.status
        res.study_ids.append(sid)
        if reason:
            res.reasons.append(reason)
    return res


class _Reject(Exception):
    pass


def _device_for(db: Session, p: ParsedStudy) -> Optional[Device]:
    serial = p.device_serial
    if not serial:
        return None
    dev = db.execute(select(Device).where(Device.serial == serial)).scalar_one_or_none()
    if dev is None:
        raise _Reject(f"device {serial!r} is not in the registry (DI-001)")
    if not dev.enabled:
        raise _Reject(f"device {serial!r} is registered but not enabled (DI-001)")
    if dev.supported_firmware and p.firmware not in dev.supported_firmware:
        raise _Reject(f"firmware {p.firmware!r} of device {serial!r} is not in the supported list (DI-017)")
    return dev


def _persist(db: Session, settings: Settings, p: ParsedStudy, ev, user: str, source: str, ctx: dict):
    dev = _device_for(db, p)
    clock = dev.clock_offset_s if dev else 0.0
    acquired = _to_utc(p.acquired_local, p.tz_offset_min, clock)
    chash = _content_hash(p, acquired)

    # --- duplicate detection (FR-013) ---
    q = select(Study).where(Study.content_hash == chash)
    dup = db.execute(q).scalars().first()
    if dup is None and dev is not None and acquired is not None:
        dup = db.execute(select(Study).where(
            Study.device_id == dev.id, Study.acquired_at == acquired, Study.modality == p.modality)).scalars().first()
    if dup is not None:
        if not db.execute(select(StudySource).where(
                StudySource.study_id == dup.id, StudySource.evidence_id == ev.id)).first():
            db.add(StudySource(study_id=dup.id, evidence_id=ev.id))
        audit.log(db, user, "ingest.duplicate", "study", dup.id, dup.patient_id, source=source)
        return "duplicate", dup.id, f"duplicate of study {dup.id}"

    # --- patient + order matching (FR-011) ---
    m = matching.match(db, settings, p.patient)
    patient: Optional[Patient] = m.patient
    order: Optional[Order] = None
    if p.accession:
        order = db.execute(select(Order).where(Order.accession == p.accession)).scalar_one_or_none()
        if order and patient is None and m.status == "none":
            patient = db.get(Patient, order.patient_id)  # the order identifies the patient
            m = matching.MatchResult("linked", patient, [{"id": patient.id, "score": 1.0}])
    if order and patient and order.patient_id != patient.id:
        order, patient = None, None
        m = matching.MatchResult("uncertain", None, m.candidates, "accession belongs to a different patient")
    if order is None and patient is not None:
        order = db.execute(select(Order).where(
            Order.patient_id == patient.id, Order.modality == p.modality,
            Order.status.in_(["ordered", "scheduled"])).order_by(Order.scheduled_at)).scalars().first()

    study = Study(
        patient_id=patient.id if patient else None, order_id=order.id if order else None,
        device_id=dev.id if dev else None, modality=p.modality, acquired_at=acquired,
        source_local_time=p.acquired_local.isoformat() if p.acquired_local else None,
        source_offset_min=p.tz_offset_min, content_hash=chash,
        accession=p.accession or (order.accession if order else None), study_uid=p.study_uid,
        meta={**p.meta, "adapter": p.adapter, "clock_offset_s": clock, "device_model": p.device_model,
              "firmware": p.firmware, **({"expected_hz": ctx["expected_hz"]} if ctx.get("expected_hz") else {}), "demographics": {k: str(v) for k, v in p.patient.items() if v}},
    )
    db.add(study)
    db.flush()
    db.add(StudySource(study_id=study.id, evidence_id=ev.id))
    if dev:
        dev.last_message_at = utcnow()
        ev.device_id = dev.id

    reason = ""
    if patient is None:
        reason = m.reason or "patient could not be matched"
        db.add(ReconciliationItem(study_id=study.id, reason=reason, candidates=m.candidates))
    else:
        for fld in ("height_cm", "weight_kg"):
            if getattr(patient, fld) is None and p.patient.get(fld):
                setattr(patient, fld, p.patient[fld])
        if order is None:  # FR-006: walk-in or emergency exam
            order = Order(patient_id=patient.id, accession=f"UNSCH-{uuid.uuid4().hex[:10].upper()}",
                          modality=p.modality, status="acquired", unscheduled=True,
                          scheduled_at=acquired)
            db.add(order)
            db.flush()
            study.order_id, study.accession = order.id, study.accession or order.accession
            db.add(ReconciliationItem(
                study_id=study.id, reason="exam performed without an order; link it to an order",
                due_at=utcnow() + timedelta(minutes=settings.reconcile_unscheduled_after_min)))
        else:
            order.status = "acquired"
            _status(db, study, "ordered", at=order.created)
            if order.scheduled_at:
                _status(db, study, "scheduled", at=order.scheduled_at)
    _status(db, study, "acquired", by=user)

    _store_observations(db, settings, study, p, acquired, clock)
    _store_waveforms(db, settings, study, p)
    for name, media, blob in p.attachments:
        aev = evidence.store(db, settings.evidence_dir, blob, source=source, original_name=name, media_type=media)
        db.add(StudySource(study_id=study.id, evidence_id=aev.id))
    audit.log(db, user, "ingest.study", "study", study.id, study.patient_id, source=source,
              detail={"adapter": p.adapter, "modality": p.modality, "evidence": ev.id})
    db.flush()
    alert_service.evaluate_study(db, study)
    return "ingested", study.id, reason


def _store_observations(db: Session, settings: Settings, study: Study, p: ParsedStudy,
                        acquired: Optional[datetime], clock: float) -> None:
    unmapped: set[str] = set()
    for o in p.observations:
        r = terminology.resolve(db, p.adapter, o.local_code, o.unit, o.value)
        system, code, display, mapped = r.code_system, r.code, r.display or o.name, r.mapped
        if not mapped and o.code:  # source already coded it: keep its code, unit as given
            system, code, display, mapped = o.code_system or "http://loinc.org", o.code, o.name or o.code, True
        if not mapped:
            unmapped.add(o.local_code)
        db.add(Observation(
            study_id=study.id, patient_id=study.patient_id, code_system=system, code=code, display=display,
            local_code=o.local_code, value_num=r.value, value_str=o.text, unit=r.unit,
            original_value=o.value, original_unit=o.unit, mapping_version=str(r.version), mapped=mapped,
            effective_at=_to_utc(o.effective_local, p.tz_offset_min, clock) or acquired, source="device"))
    for code in sorted(unmapped):
        db.add(Alert(study_id=study.id, kind="unmapped_code", role="admin",
                     message=f"No terminology mapping for {code!r} from {p.adapter}; stored under its local code"))


def _store_waveforms(db: Session, settings: Settings, study: Study, p: ParsedStudy) -> None:
    root = Path(settings.waveform_dir) / str(study.id)
    expected = (study.meta.get("expected_hz") or {})
    flags: list[dict] = []
    counts: dict[str, dict] = {}
    for w in p.waveforms:
        samples = array("f", w.samples)
        n_parsed = len(samples)
        data = samples.tobytes()
        root.mkdir(parents=True, exist_ok=True)
        path = root / f"{len(counts)}-{hashlib.sha1(w.label.encode()).hexdigest()[:8]}.f32"
        path.write_bytes(data)
        n_stored = path.stat().st_size // 4
        counts[w.label] = {"declared": w.declared_samples, "parsed": n_parsed, "stored": n_stored}
        if (w.declared_samples is not None and w.declared_samples != n_parsed) or n_stored != n_parsed:
            flags.append({"channel": w.label, "issue": "sample count mismatch (NFR-015)", **counts[w.label]})
            db.add(Alert(study_id=study.id, kind="integrity", role="admin",
                         message=f"Sample count mismatch on {w.label}: {counts[w.label]}"))
        db.add(WaveformChannel(study_id=study.id, label=w.label, sampling_hz=w.sampling_hz, unit=w.unit,
                               n_samples=n_stored, sha256=hashlib.sha256(data).hexdigest(), path=str(path),
                               start_offset_s=w.start_offset_s))
        # advisory quality checks (FR-012)
        if n_parsed and all(v == samples[0] for v in samples):
            flags.append({"channel": w.label, "issue": "flat signal: sensor off or disconnected?"})
        if any(v != v for v in samples):
            flags.append({"channel": w.label, "issue": "NaN samples present"})
        if w.label in expected and abs(expected[w.label] - w.sampling_hz) > 1e-6:
            flags.append({"channel": w.label, "issue": f"sampling rate {w.sampling_hz} Hz, expected {expected[w.label]}"})
    study.stage_counts = counts
    study.qc_flags = flags
