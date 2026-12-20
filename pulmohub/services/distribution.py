"""Outbound distribution with an outbox, retries and dead-letter alerting (FR-033, API-001..003, NFR-009)."""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from datetime import timedelta
from typing import Callable, Optional

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..config import Settings
from ..db import utcnow
from ..models import Alert, Destination, OutboxMessage, Report, Study
from . import mllp, outputs, reports


def add_destination(db: Session, user: str, name: str, kind: str, address: str, *, modalities=None, events=None,
                    secret: str = "") -> Destination:
    if kind not in ("hl7_mllp", "fhir_rest", "webhook"):
        raise ValueError("kind must be hl7_mllp, fhir_rest or webhook")
    d = Destination(name=name, kind=kind, address=address, modalities=modalities or [], secret=secret)
    if events:
        d.events = events
    db.add(d)
    db.flush()
    audit.log(db, user, "destination.create", "destination", d.id, detail={"name": name, "kind": kind})
    return d


def enqueue_report(db: Session, rep: Report, event: str) -> list[OutboxMessage]:
    """Render the signed report once per destination; one outbox row each. Same source document every time."""
    st = db.get(Study, rep.study_id)
    doc = rep.snapshot or reports.build_document(db, rep)
    corrected = event == "report.amended"
    out: list[OutboxMessage] = []
    for d in db.execute(select(Destination).where(Destination.active.is_(True))).scalars():
        if event not in d.events or (d.modalities and st.modality not in d.modalities):
            continue
        mid = secrets.token_hex(8).upper()
        if d.kind == "hl7_mllp":
            payload, ctype = outputs.build_oru(doc, mid, corrected), "application/hl7-v2"
        elif d.kind == "fhir_rest":
            payload, ctype = json.dumps(outputs.build_fhir_bundle(doc, corrected)), "application/fhir+json"
        else:
            payload = json.dumps({"event": event, "report_id": rep.id, "study_id": st.id, "version": rep.version})
            ctype = "application/json"
        m = OutboxMessage(message_id=mid, destination_id=d.id, study_id=st.id, report_id=rep.id, event=event,
                          content_type=ctype, payload=payload)
        db.add(m)
        out.append(m)
    db.flush()
    return out


def emit_event(db: Session, event: str, study: Study, detail: Optional[dict] = None) -> list[OutboxMessage]:
    """Webhook-only events (study.received, alert.created ...) carrying no patient identifiers."""
    out = []
    for d in db.execute(select(Destination).where(Destination.active.is_(True), Destination.kind == "webhook")).scalars():
        if event in d.events:
            m = OutboxMessage(message_id=secrets.token_hex(8).upper(), destination_id=d.id, study_id=study.id,
                              event=event, content_type="application/json",
                              payload=json.dumps({"event": event, "study_id": study.id, **(detail or {})}))
            db.add(m)
            out.append(m)
    db.flush()
    return out


Transport = Callable[[Destination, OutboxMessage], None]


def _ack_ok(ack: str) -> bool:
    for line in ack.replace("\n", "\r").split("\r"):
        if line.startswith("MSA|"):
            return line.split("|")[1] in ("AA", "CA")
    return False


def default_transport(d: Destination, m: OutboxMessage) -> None:
    if d.kind == "hl7_mllp":
        host, _, port = d.address.rpartition(":")
        ack = mllp.send(host, int(port), m.payload)
        if not _ack_ok(ack):
            raise RuntimeError(f"negative ACK: {ack[:120]!r}")
        return
    headers = {"Content-Type": m.content_type, "X-PulmoHub-Event": m.event, "X-PulmoHub-Message": m.message_id}
    if d.secret:
        headers["X-PulmoHub-Signature"] = hmac.new(d.secret.encode(), m.payload.encode(), hashlib.sha256).hexdigest()
    r = httpx.post(d.address, content=m.payload.encode(), headers=headers, timeout=15)
    r.raise_for_status()


def process_outbox(db: Session, settings: Settings, transport: Transport = default_transport,
                   now=None) -> dict:
    """Attempt every due pending message. Exponential backoff; dead-letter after max attempts raises an alert."""
    now = now or utcnow()
    res = {"sent": 0, "retry": 0, "dead": 0}
    due = db.execute(select(OutboxMessage).where(OutboxMessage.status == "pending",
                                                 OutboxMessage.next_attempt_at <= now)
                     .order_by(OutboxMessage.id)).scalars().all()
    for m in due:
        d = db.get(Destination, m.destination_id)
        try:
            transport(d, m)
        except Exception as e:  # noqa: BLE001 - any transport failure is a retry
            m.attempts += 1
            m.last_error = f"{type(e).__name__}: {e}"[:500]
            if m.attempts >= settings.outbox_max_attempts:
                m.status = "dead"
                db.add(Alert(study_id=m.study_id, kind="delivery_failed", role="admin",
                             message=f"delivery to {d.name} failed after {m.attempts} attempts: {m.last_error}"))
                res["dead"] += 1
            else:
                m.next_attempt_at = now + timedelta(seconds=settings.outbox_backoff_s * (2 ** (m.attempts - 1)))
                res["retry"] += 1
        else:
            m.attempts += 1
            m.status, m.sent_at, m.last_error = "sent", now, None
            res["sent"] += 1
    db.flush()
    return res


def requeue(db: Session, m: OutboxMessage, user: str) -> OutboxMessage:
    m.status, m.attempts, m.next_attempt_at = "pending", 0, utcnow()
    audit.log(db, user, "outbox.requeue", "outbox", m.id)
    return m


def monitor(db: Session) -> dict:
    """Interface monitor (API-008): counts and the oldest pending item."""
    rows = db.execute(select(OutboxMessage)).scalars().all()
    c = {"pending": 0, "sent": 0, "dead": 0}
    for r in rows:
        c[r.status] += 1
    pend = [r.created for r in rows if r.status == "pending"]
    return {**c, "oldest_pending": min(pend).isoformat() if pend else None}
