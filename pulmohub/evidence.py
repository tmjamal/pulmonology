"""Write-once evidence store (layer 1 of the canonical model; DF-007).

Original device bytes are stored unchanged under their SHA-256. The hash is checked on every read.
"""
from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path

from sqlalchemy.orm import Session

from .models import EvidenceFile


class IntegrityError(RuntimeError):
    pass


def _path_for(root: str, sha: str) -> Path:
    return Path(root) / sha[:2] / sha[2:4] / sha


def store(db: Session, root: str, data: bytes, *, source: str = "", original_name: str = "",
          media_type: str = "application/octet-stream", device_id: int | None = None) -> EvidenceFile:
    sha = hashlib.sha256(data).hexdigest()
    path = _path_for(root, sha)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        tmp = path.with_suffix(".tmp")
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, stat.S_IRUSR | stat.S_IRGRP)  # read-only: write once
        os.replace(tmp, path)
    ev = EvidenceFile(sha256=sha, size=len(data), path=str(path), source=source,
                      original_name=original_name, media_type=media_type, device_id=device_id)
    db.add(ev)
    db.flush()
    return ev


def read(ev: EvidenceFile) -> bytes:
    data = Path(ev.path).read_bytes()
    if hashlib.sha256(data).hexdigest() != ev.sha256:
        raise IntegrityError(f"evidence {ev.id} failed SHA-256 verification")
    return data
