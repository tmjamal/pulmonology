"""Reference equations for PFT predicted values, z-scores and lower limits of normal (FR-028).

PulmoHub ships the LMS maths but NO clinical reference data. Load the site's licensed set (for
example GLI tables) from CSV: columns param,sex,age_min,age_max,height_min,height_max,M,L,S.
Every derived value records its inputs and the set name/version (DF-014).
"""
from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import utcnow
from ..models import Observation, Patient, Study

Z_LLN = -1.645


@dataclass
class ReferenceSet:
    name: str
    version: str
    rows: list[dict] = field(default_factory=list)

    def lookup(self, param: str, sex: str, age: float, height_cm: float) -> Optional[tuple[float, float, float]]:
        for r in self.rows:
            if (r["param"] == param and r["sex"] == sex and r["age_min"] <= age < r["age_max"]
                    and r["height_min"] <= height_cm < r["height_max"]):
                return r["M"], r["L"], r["S"]
        return None

    def params(self) -> set[str]:
        return {r["param"] for r in self.rows}


def load_csv(path: str | Path, name: str, version: str) -> ReferenceSet:
    rows = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            rows.append({"param": r["param"], "sex": r["sex"],
                         **{k: float(r[k]) for k in ("age_min", "age_max", "height_min", "height_max", "M", "L", "S")}})
    return ReferenceSet(name, version, rows)


def z_score(value: float, M: float, L: float, S: float) -> float:
    if L == 0:
        return math.log(value / M) / S
    return ((value / M) ** L - 1.0) / (L * S)


def value_at_z(z: float, M: float, L: float, S: float) -> float:
    if L == 0:
        return M * math.exp(S * z)
    return M * (1.0 + L * S * z) ** (1.0 / L)


def age_years(birth: date, at: datetime) -> float:
    return (at.date() - birth).days / 365.25


def apply_reference(db: Session, study: Study, ref: ReferenceSet, user: str = "system") -> list[Observation]:
    """Create derived observations (predicted, % predicted, z-score, LLN) for each measured parameter."""
    p: Optional[Patient] = db.get(Patient, study.patient_id) if study.patient_id else None
    if not p or not p.birth_date or not p.height_cm or p.sex not in ("male", "female") or not study.acquired_at:
        return []
    age = age_years(p.birth_date, study.acquired_at)
    out: list[Observation] = []
    meas = db.execute(select(Observation).where(
        Observation.study_id == study.id, Observation.source.in_(["device", "physician"]),
        Observation.active.is_(True))).scalars().all()
    # remove earlier derived values from the same set so recalculation stays idempotent
    for old in db.execute(select(Observation).where(
            Observation.study_id == study.id, Observation.source == "derived")).scalars():
        if old.derivation.get("reference_set") == ref.name:
            old.active = False
    for o in meas:
        if o.value_num is None:
            continue
        param = (o.local_code or "").upper()
        lms = ref.lookup(param, p.sex, age, p.height_cm)
        if not lms:
            continue
        M, L, S = lms
        z = z_score(o.value_num, M, L, S)
        base = {"reference_set": ref.name, "reference_version": ref.version, "algorithm": "lms-v1",
                "inputs": {"observation_id": o.id, "value": o.value_num, "unit": o.unit,
                           "age_years": round(age, 3), "height_cm": p.height_cm, "sex": p.sex,
                           "M": M, "L": L, "S": S}}
        for suffix, display, value, unit in (
            ("pred", f"{param} predicted", M, o.unit),
            ("pctpred", f"{param} % predicted", 100.0 * o.value_num / M, "%"),
            ("z", f"{param} z-score", z, "1"),
            ("lln", f"{param} lower limit of normal", value_at_z(Z_LLN, M, L, S), o.unit),
        ):
            out.append(Observation(
                study_id=study.id, patient_id=study.patient_id, code_system="urn:pulmohub:derived",
                code=f"{param}.{suffix}", display=display, local_code=f"{param}.{suffix}",
                value_num=round(value, 5), unit=unit, effective_at=o.effective_at, source="derived",
                derivation=base, created_by=user))
    db.add_all(out)
    db.flush()
    return out
