"""De-identified research export (FR-050..FR-055). Safe-harbor style and local profiles."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import secrets
from datetime import timedelta
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..adapters import edf as edfmod
from ..config import Settings
from ..models import Observation, Patient, ResearchExport, Study, WaveformChannel

PROFILES = ("safe_harbor", "local")
_SCRUB = [re.compile(r"\b\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b"), re.compile(r"\b\d{6,}\b"),
          re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), re.compile(r"\+?\d[\d\s-]{7,}\d")]


class ExportRefused(RuntimeError):
    pass


def scrub_text(s: str, names: list[str]) -> str:
    for n in names:
        if n and len(n) > 1:
            s = re.sub(re.escape(n), "[NAME]", s, flags=re.I)
    for rx in _SCRUB:
        s = rx.sub("[REDACTED]", s)
    return s


def _pseudo(salt: str, pid: int) -> str:
    return "P" + hashlib.sha256(f"{salt}:{pid}".encode()).hexdigest()[:10].upper()


def _age_band(age: Optional[float], profile: str) -> str:
    if age is None:
        return ""
    if profile == "safe_harbor" and age >= 90:
        return "90+"          # ages over 89 are aggregated
    return str(int(age))


def build_export(db: Session, settings: Settings, user: str, roles: list[str], *, approval_ref: str,
                 purpose: str = "", profile: str = "safe_harbor", modality: Optional[str] = None,
                 codes: Optional[list[str]] = None, include_waveforms: bool = False,
                 shift_dates: bool = True) -> dict:
    from ..security import EXPORT_ROLES
    if not set(roles) & set(EXPORT_ROLES):
        raise PermissionError("role may not export research data")
    if not approval_ref.strip():
        raise ExportRefused("an approval reference is required")
    if profile not in PROFILES:
        raise ExportRefused("unknown de-identification profile")
    q = select(Study).where(Study.patient_id.is_not(None), Study.evidence_only.is_(False))
    if modality:
        q = q.where(Study.modality == modality)
    salt = secrets.token_hex(8)
    shifts: dict[int, int] = {}
    rows, patients, waves, optouts = [], set(), [], 0
    for st in db.execute(q).scalars():
        p = db.get(Patient, st.patient_id)
        if p.opt_out_research:
            optouts += 1
            continue
        patients.add(p.id)
        shift = shifts.setdefault(p.id, secrets.randbelow(365) + 1 if shift_dates else 0)
        names = [p.family, p.given, p.mrn or ""]
        age = None
        if p.birth_date and st.acquired_at:
            age = (st.acquired_at.date() - p.birth_date).days / 365.25
        when = st.acquired_at + timedelta(days=shift) if st.acquired_at else None
        for o in db.execute(select(Observation).where(Observation.study_id == st.id, Observation.active.is_(True))).scalars():
            if codes and o.code not in codes:
                continue
            rows.append({"subject": _pseudo(salt, p.id), "study": f"S{st.id}", "modality": st.modality,
                         "acquired": when.date().isoformat() if when else "", "age": _age_band(age, profile),
                         "sex": p.sex or "", "code": o.code, "display": o.display,
                         "value": "" if o.value_num is None else f"{o.value_num:g}", "unit": o.unit,
                         "text": scrub_text(o.value_str or "", names)})
        if include_waveforms:
            for ch in db.execute(select(WaveformChannel).where(WaveformChannel.study_id == st.id)).scalars():
                waves.append((st, ch, _pseudo(salt, p.id), when))
    if len(patients) < settings.min_cohort_size:
        warn = f"cohort has {len(patients)} patients, below the minimum of {settings.min_cohort_size}; re-identification risk"
        if profile == "safe_harbor":
            raise ExportRefused(warn)
    else:
        warn = ""
    out = io.StringIO()
    cols = ["subject", "study", "modality", "acquired", "age", "sex", "code", "display", "value", "unit", "text"]
    w = csv.DictWriter(out, fieldnames=cols)
    w.writeheader()
    w.writerows(rows)
    dictionary = {c: d for c, d in {
        "subject": "Pseudonym, stable within this export only", "study": "Study number inside this export",
        "acquired": f"Acquisition date, shifted per patient by a random 1-365 days" if shift_dates else "Acquisition date",
        "age": "Age in years at acquisition; 90+ aggregated under safe_harbor", "sex": "male/female/other/unknown",
        "code": "Observation code (system in display)", "unit": "UCUM unit", "text": "Free text with names, dates and long numbers redacted"}.items()}
    rec = ResearchExport(user=user, approval_ref=approval_ref, purpose=purpose, profile=profile,
                         filters={"modality": modality, "codes": codes}, n_patients=len(patients))
    db.add(rec)
    db.flush()
    audit.log(db, user, "research.export", "research_export", rec.id,
              detail={"approval": approval_ref, "profile": profile, "n_patients": len(patients), "opted_out_excluded": optouts})
    return {"csv": out.getvalue(), "dictionary": dictionary, "n_patients": len(patients), "n_rows": len(rows),
            "excluded_opt_out": optouts, "warning": warn, "export_id": rec.id, "waveforms": waves}


def fhir_ndjson(csv_text: str) -> str:
    """Pseudonymised Observations as NDJSON, built from the same rows as the CSV."""
    lines = []
    for r in csv.DictReader(io.StringIO(csv_text)):
        if not r["value"]:
            continue
        lines.append(json.dumps({"resourceType": "Observation", "status": "final",
                                 "subject": {"identifier": {"value": r["subject"]}},
                                 "code": {"coding": [{"code": r["code"], "display": r["display"]}]},
                                 "effectiveDateTime": r["acquired"],
                                 "valueQuantity": {"value": float(r["value"]), "unit": r["unit"]}}))
    return "\n".join(lines)
