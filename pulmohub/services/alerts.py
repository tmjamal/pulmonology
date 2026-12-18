"""Critical-result alerts with acknowledgement and escalation (FR-026).

A rule is only live once a safety officer has approved it. Thresholds are data, never code."""
from __future__ import annotations

import operator
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..db import utcnow
from ..models import Alert, AlertRule, Observation, Study

_OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}


def create_rule(db: Session, *, name: str, code: str, op: str, threshold: float, unit: str = "",
                role: str = "pulmonologist", escalate_to_role: str = "admin",
                escalate_after_min: int = 30) -> AlertRule:
    if op not in _OPS:
        raise ValueError(f"op must be one of {sorted(_OPS)}")
    r = AlertRule(name=name, code=code, op=op, threshold=threshold, unit=unit, role=role,
                  escalate_to_role=escalate_to_role, escalate_after_min=escalate_after_min)
    db.add(r)
    db.flush()
    return r


def approve_rule(db: Session, rule: AlertRule, user: str) -> AlertRule:
    rule.approved_by, rule.approved_at = user, utcnow()
    audit.log(db, user, "alert_rule.approve", "alert_rule", rule.id, detail={"threshold": rule.threshold})
    return rule


def evaluate_study(db: Session, study: Study) -> list[Alert]:
    rules = db.execute(select(AlertRule).where(
        AlertRule.active.is_(True), AlertRule.approved_at.is_not(None))).scalars().all()
    if not rules:
        return []
    obs = db.execute(select(Observation).where(
        Observation.study_id == study.id, Observation.active.is_(True),
        Observation.value_num.is_not(None))).scalars().all()
    created: list[Alert] = []
    for rule in rules:
        for o in obs:
            if o.code != rule.code and o.local_code != rule.code:
                continue
            if rule.unit and o.unit and rule.unit != o.unit:
                continue
            if _OPS[rule.op](o.value_num, rule.threshold):
                dup = db.execute(select(Alert).where(
                    Alert.study_id == study.id, Alert.rule_id == rule.id, Alert.acked_at.is_(None))).first()
                if dup:
                    continue
                a = Alert(study_id=study.id, rule_id=rule.id, role=rule.role,
                          message=f"{rule.name}: {o.display or o.code} = {o.value_num:g} {o.unit} "
                                  f"({rule.op} {rule.threshold:g})")
                db.add(a)
                db.flush()
                audit.log(db, "system", "alert.create", "alert", a.id, study.patient_id,
                          detail={"rule": rule.id})
                created.append(a)
    return created


def acknowledge(db: Session, alert: Alert, user: str, roles: list[str]) -> Alert:
    if alert.role not in roles and "admin" not in roles and "pulmonologist" not in roles:
        raise PermissionError(f"alert is addressed to role {alert.role!r}")
    if alert.acked_at:
        return alert
    alert.acked_by, alert.acked_at = user, utcnow()
    st = db.get(Study, alert.study_id) if alert.study_id else None
    audit.log(db, user, "alert.ack", "alert", alert.id, st.patient_id if st else None)
    return alert


def escalate_due(db: Session, now: datetime | None = None) -> list[Alert]:
    """Unacknowledged alerts past their interval move to the escalation role."""
    now = now or utcnow()
    out: list[Alert] = []
    for a in db.execute(select(Alert).where(Alert.acked_at.is_(None), Alert.rule_id.is_not(None))).scalars():
        rule = db.get(AlertRule, a.rule_id)
        since = a.escalated_at or a.created
        if rule and now - since >= timedelta(minutes=rule.escalate_after_min):
            a.level += 1
            a.role = rule.escalate_to_role
            a.escalated_at = now
            audit.log(db, "system", "alert.escalate", "alert", a.id, detail={"level": a.level, "role": a.role})
            out.append(a)
    return out
