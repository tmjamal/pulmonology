"""Tamper-evident audit log: each entry hashes the previous one (SEC-004)."""
from __future__ import annotations

import hashlib
import json
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import AuditEntry

GENESIS = "0" * 64


def _digest(prev: str, e: AuditEntry) -> str:
    body = json.dumps(
        [e.ts.isoformat(), e.user, e.action, e.resource, e.resource_id, e.patient_id, e.source, e.detail],
        sort_keys=True, default=str,
    )
    return hashlib.sha256((prev + body).encode()).hexdigest()


def log(db: Session, user: str, action: str, resource: str = "", resource_id: str | int = "",
        patient_id: Optional[int] = None, source: str = "", detail: Optional[dict] = None) -> AuditEntry:
    last = db.execute(select(AuditEntry).order_by(AuditEntry.id.desc()).limit(1)).scalar_one_or_none()
    prev = last.hash if last else GENESIS
    e = AuditEntry(user=user, action=action, resource=resource, resource_id=str(resource_id),
                   patient_id=patient_id, source=source, detail=detail or {}, prev_hash=prev)
    from .db import utcnow
    e.ts = utcnow()
    e.hash = _digest(prev, e)
    db.add(e)
    db.flush()
    return e


def verify_chain(db: Session) -> dict:
    """Return {'ok': bool, 'checked': n, 'broken_at': id|None}."""
    prev = GENESIS
    n = 0
    for e in db.execute(select(AuditEntry).order_by(AuditEntry.id)).scalars():
        if e.prev_hash != prev or _digest(prev, e) != e.hash:
            return {"ok": False, "checked": n, "broken_at": e.id}
        prev = e.hash
        n += 1
    return {"ok": True, "checked": n, "broken_at": None}
