from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from fastapi import Depends, Header, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..models import User
from ..security import CLINICAL_READ, make_token, read_token


@dataclass
class Principal:
    username: str
    roles: list[str]
    break_glass: Optional[str] = None
    mfa: bool = False


def get_db(request: Request):
    db = request.app.state.database.session()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get_settings(request: Request):
    return request.app.state.settings


def current(request: Request, response: Response, db: Session = Depends(get_db), authorization: str = Header(default=""),
            x_break_glass_reason: str = Header(default="")) -> Principal:
    if not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "missing bearer token")
    tok = read_token(request.app.state.settings.secret, authorization[7:])
    if not tok:
        raise HTTPException(401, "invalid or expired token")
    u = db.execute(select(User).where(User.username == tok["sub"])).scalar_one_or_none()
    if not u or not u.active:
        raise HTTPException(401, "unknown or disabled user")
    # sliding session: an active user is never logged out mid-task; an idle one expires after token_ttl_s
    import time
    ttl = request.app.state.settings.token_ttl_s
    if tok["exp"] - time.time() < ttl / 2:
        response.headers["X-Refresh-Token"] = make_token(request.app.state.settings.secret, u.username, ttl, tok.get("mfa", False))
    p = Principal(u.username, list(u.roles), mfa=tok.get("mfa", False))
    if x_break_glass_reason.strip():
        p.break_glass = x_break_glass_reason.strip()
    return p


def require(*roles: str):
    def dep(p: Principal = Depends(current)) -> Principal:
        if roles and not set(p.roles) & set(roles):
            raise HTTPException(403, f"requires one of: {', '.join(roles)}")
        return p
    return dep


def clinical(db: Session, p: Principal, patient_id: Optional[int], resource: str, rid) -> None:
    """FR-041 / SEC-005: clinical read needs a clinical role, or an audited break-glass reason."""
    if set(p.roles) & CLINICAL_READ:
        return
    if p.break_glass:
        audit.log(db, p.username, "break_glass", resource, rid, patient_id, detail={"reason": p.break_glass})
        return
    raise HTTPException(403, "clinical role required; send X-Break-Glass-Reason to proceed (audited)")
