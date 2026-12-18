"""Versioned terminology and unit mappings, held as data (DF-009, FR-053)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from importlib import resources

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import utcnow
from .models import TerminologyMapping


@dataclass
class Resolved:
    code_system: str
    code: str
    display: str
    unit: str
    value: float | None
    version: int
    mapped: bool


def seed_defaults(db: Session) -> int:
    """Insert starter mappings if the table is empty. All are marked unverified."""
    if db.execute(select(TerminologyMapping.id).limit(1)).first():
        return 0
    raw = json.loads(resources.files("pulmohub").joinpath("data/terminology_defaults.json").read_text())
    n = 0
    for m in raw["mappings"]:
        db.add(TerminologyMapping(
            adapter="*", local_code=m["local_code"], code=m["code"], display=m["display"],
            local_unit=m.get("local_unit", ""), ucum_unit=m["ucum"], factor=m.get("factor", 1.0),
            verified=False, version=1,
        ))
        n += 1
    db.flush()
    return n


def add_mapping(db: Session, *, adapter: str, local_code: str, code: str, display: str,
                local_unit: str, ucum_unit: str, factor: float = 1.0, user: str = "system",
                code_system: str = "http://loinc.org") -> TerminologyMapping:
    """New version of a mapping; older versions stay for history (effective-dated)."""
    prev = db.execute(
        select(TerminologyMapping).where(
            TerminologyMapping.adapter == adapter, TerminologyMapping.local_code == local_code,
            TerminologyMapping.local_unit == local_unit,
        ).order_by(TerminologyMapping.version.desc()).limit(1)
    ).scalar_one_or_none()
    m = TerminologyMapping(
        adapter=adapter, local_code=local_code, code=code, code_system=code_system, display=display,
        local_unit=local_unit, ucum_unit=ucum_unit, factor=factor,
        version=(prev.version + 1) if prev else 1, effective_from=utcnow(), created_by=user,
    )
    db.add(m)
    db.flush()
    return m


def resolve(db: Session, adapter: str, local_code: str, local_unit: str, value: float | None) -> Resolved:
    """Most recent mapping for (adapter, code, unit); falls back to the '*' mapping."""
    for ad in (adapter, "*"):
        m = db.execute(
            select(TerminologyMapping).where(
                TerminologyMapping.adapter == ad, TerminologyMapping.local_code == local_code,
                TerminologyMapping.local_unit == (local_unit or ""),
            ).order_by(TerminologyMapping.version.desc()).limit(1)
        ).scalar_one_or_none()
        if m:
            conv = None if value is None else value * m.factor
            return Resolved(m.code_system, m.code, m.display, m.ucum_unit, conv, m.version, True)
    # Unmapped: keep the local code and unit unchanged; flagged for an administrator (FR-018 reprocess later).
    return Resolved("urn:pulmohub:local", local_code, local_code, local_unit or "", value, 0, False)
