"""Device health for the admin console: status, flags, errors, connection test (DI-001, DI-017, NFR-012)."""
from __future__ import annotations

import shutil
import socket
import time
from datetime import date, timedelta
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import utcnow
from ..models import Alert, Device, DeviceCalibration, EvidenceFile, QuarantineItem, Study

DEFAULTS = {"host": "", "port": None, "protocol": "", "expected_silence_min": 1440,
            "calibration_interval_days": 365, "notes": ""}
CONFIG_KEYS = set(DEFAULTS) | {"expected_hz", "poll_interval_s"}
PROTOCOLS = ("", "hl7_mllp", "http", "dicom", "sql", "file_drop", "serial", "other")


def config_of(dev: Device) -> dict:
    return {**DEFAULTS, **(dev.config or {})}


def set_config(dev: Device, patch: dict) -> dict:
    bad = set(patch) - CONFIG_KEYS
    if bad:
        raise ValueError(f"unknown settings: {sorted(bad)}")
    cfg = config_of(dev)
    cfg.update(patch)
    if cfg["port"] is not None and not (1 <= int(cfg["port"]) <= 65535):
        raise ValueError("port must be 1 to 65535")
    if cfg["protocol"] not in PROTOCOLS:
        raise ValueError(f"protocol must be one of {PROTOCOLS}")
    if int(cfg["expected_silence_min"]) < 1:
        raise ValueError("expected_silence_min must be at least 1")
    dev.config = cfg
    return cfg


def last_seen(db: Session, dev: Device):
    return db.execute(select(func.max(EvidenceFile.received_at)).where(EvidenceFile.device_id == dev.id)).scalar()


def open_errors(db: Session, dev: Device) -> list[dict]:
    rows = db.execute(select(QuarantineItem, EvidenceFile).join(EvidenceFile, EvidenceFile.id == QuarantineItem.evidence_id)
                      .where(EvidenceFile.device_id == dev.id, QuarantineItem.resolved.is_(False))
                      .order_by(QuarantineItem.id.desc()).limit(20)).all()
    return [{"id": q.id, "reason": q.reason, "file": e.original_name, "at": q.created.isoformat()} for q, e in rows]


def health(db: Session, dev: Device, now=None) -> dict:
    now = now or utcnow()
    cfg = config_of(dev)
    seen = last_seen(db, dev)
    errors = open_errors(db, dev)
    flags: list[str] = []
    if dev.supported_firmware and dev.firmware and dev.firmware not in dev.supported_firmware:
        flags.append("firmware_not_supported")
    cal = dev.calibration_date
    if cal is None:
        flags.append("calibration_unknown")
    elif cal + timedelta(days=int(cfg["calibration_interval_days"])) < now.date():
        flags.append("calibration_overdue")
    if not cfg["host"] and cfg["protocol"] in ("hl7_mllp", "http", "dicom", "sql"):
        flags.append("no_network_address")
    if not dev.enabled:
        status = "disabled"
    elif errors:
        status = "errors"
    elif seen is None:
        status = "never_seen"
    elif now - seen > timedelta(minutes=int(cfg["expected_silence_min"])):
        status = "silent"
    else:
        status = "ok"
    n24 = db.execute(select(func.count(Study.id)).where(Study.device_id == dev.id,
                                                        Study.created >= now - timedelta(hours=24))).scalar() or 0
    return {"id": dev.id, "vendor": dev.vendor, "model": dev.model, "serial": dev.serial, "class": dev.device_class,
            "adapter": dev.adapter, "mode": dev.integration_mode, "location": dev.location, "enabled": dev.enabled,
            "firmware": dev.firmware, "calibration_date": cal.isoformat() if cal else None,
            "status": status, "flags": flags, "last_seen": seen.isoformat() if seen else None,
            "studies_24h": n24, "open_errors": len(errors), "config": cfg}


def detail(db: Session, dev: Device) -> dict:
    h = health(db, dev)
    h["errors"] = open_errors(db, dev)
    h["calibrations"] = [{"at": c.performed_at.isoformat(), "result": c.result, "by": c.performed_by, "notes": c.notes}
                         for c in db.execute(select(DeviceCalibration).where(DeviceCalibration.device_id == dev.id)
                                             .order_by(DeviceCalibration.id.desc()).limit(10)).scalars()]
    h["supported_firmware"] = dev.supported_firmware
    h["onboarding"] = dev.onboarding
    return h


def tcp_check(host: str, port: int, timeout: float = 3.0) -> dict:
    """Plain TCP connect. Proves the port is reachable, nothing about whether the device speaks correctly."""
    t0 = time.monotonic()
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return {"ok": True, "ms": round((time.monotonic() - t0) * 1000), "error": None}
    except OSError as e:
        return {"ok": False, "ms": None, "error": f"{type(e).__name__}: {e}"}


def system_status(db: Session, settings, now=None) -> dict:
    from .. import audit
    from ..models import OutboxMessage
    from . import distribution
    now = now or utcnow()
    mllp = tcp_check("127.0.0.1", settings.mllp_port, 1.0)
    try:
        disk = shutil.disk_usage(settings.evidence_dir if __import__("os").path.exists(settings.evidence_dir) else ".")
        free_pct = round(100 * disk.free / disk.total, 1)
    except OSError:
        free_pct = None
    ob = distribution.monitor(db)
    stuck = False
    if ob["oldest_pending"]:
        from datetime import datetime
        stuck = now - datetime.fromisoformat(ob["oldest_pending"]) > timedelta(minutes=15)
    chain = audit.verify_chain(db)
    return {
        "listeners": [{"name": "HL7 MLLP", "port": settings.mllp_port, "reachable_from_server": mllp["ok"],
                       "note": "Run `pulmohub mllp`. Unreachable means the listener process is not running."},
                      {"name": "Web/API", "port": "as started with `pulmohub serve`", "reachable_from_server": True, "note": ""}],
        "outbox": {**ob, "possibly_stuck": stuck,
                   "note": "If pending items are older than 15 minutes, `pulmohub outbox-worker` is probably not running."},
        "audit_chain_ok": chain["ok"],
        "disk_free_percent": free_pct,
        "open_alerts": db.execute(select(func.count(Alert.id)).where(Alert.acked_at.is_(None))).scalar() or 0,
        "quarantine_open": db.execute(select(func.count(QuarantineItem.id)).where(QuarantineItem.resolved.is_(False))).scalar() or 0,
        "checked_at": now.isoformat(),
    }
