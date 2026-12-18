"""Patient matching (FR-002). Matching only ever LINKS a study to a patient. It never merges
patient records, and any doubt goes to a person via the reconciliation queue."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Optional

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..config import Settings
from ..models import Patient


def norm(s: str | None) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", s.lower())


def ratio(a: str | None, b: str | None) -> float:
    a, b = norm(a), norm(b)
    if not a and not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


@dataclass
class MatchResult:
    status: str                      # linked | uncertain | none
    patient: Optional[Patient] = None
    candidates: list[dict] = field(default_factory=list)
    reason: str = ""


def score(demo: dict, p: Patient) -> float:
    fam = ratio(demo.get("family"), p.family)
    giv = ratio(demo.get("given"), p.given)
    dob = 1.0 if demo.get("birth_date") and demo["birth_date"] == p.birth_date else 0.0
    return round(0.5 * fam + 0.2 * giv + 0.3 * dob, 4)


def match(db: Session, settings: Settings, demo: dict) -> MatchResult:
    mrn = demo.get("mrn")
    if mrn:
        p = db.execute(select(Patient).where(Patient.mrn == mrn)).scalar_one_or_none()
        if p:
            same_dob = (not demo.get("birth_date")) or (not p.birth_date) or demo["birth_date"] == p.birth_date
            fam = ratio(demo.get("family"), p.family) if demo.get("family") else 1.0
            if same_dob and fam >= 0.85:
                return MatchResult("linked", p, [{"id": p.id, "score": 1.0}])
            return MatchResult("uncertain", None, [{"id": p.id, "score": score(demo, p)}],
                               "MRN matches but name or date of birth differ")
    cands: list[dict] = []
    q = select(Patient)
    fam = norm(demo.get("family"))
    conds = []
    if demo.get("birth_date"):
        conds.append(Patient.birth_date == demo["birth_date"])
    if fam:
        conds.append(Patient.family.ilike(f"{(demo.get('family') or '')[:2]}%"))
    if not conds:
        return MatchResult("none", reason="no usable demographics")
    for p in db.execute(q.where(or_(*conds)).limit(200)).scalars():
        s = score(demo, p)
        if s >= settings.review_threshold:
            cands.append({"id": p.id, "score": s})
    cands.sort(key=lambda c: -c["score"])
    if cands:
        return MatchResult("uncertain", None, cands[:5],
                           "no MRN match; similar demographics found, confirm manually")
    return MatchResult("none", reason="patient not found")
