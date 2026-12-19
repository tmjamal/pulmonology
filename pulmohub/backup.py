"""Backup, verify and restore (SQLite deployments). PostgreSQL sites use pg_dump plus `backup-files`.

A backup is one zip: a consistent database copy, every evidence and waveform file, and a manifest with SHA-256 of each.
Restore never overwrites the live system: it unpacks into a folder you choose.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
import zipfile
from pathlib import Path

from . import __version__
from .config import Settings
from .db import utcnow


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _sqlite_path(url: str) -> Path:
    if not url.startswith("sqlite:///") or ":memory:" in url:
        raise NotImplementedError("automatic backup supports file-based SQLite only; for PostgreSQL use pg_dump and copy the "
                                  "evidence and waveform folders (see docs/DEPLOYMENT.md)")
    return Path(url[len("sqlite:///"):])


def create(settings: Settings, out_file: str) -> dict:
    dbfile = _sqlite_path(settings.db_url)
    if not dbfile.exists():
        raise FileNotFoundError(f"database file not found: {dbfile}")
    manifest = {"created_utc": utcnow().isoformat(), "version": __version__, "files": {}}
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(out_file, "w", zipfile.ZIP_DEFLATED) as z:
        snap = Path(tmp) / "pulmohub.db"
        src = sqlite3.connect(str(dbfile))
        dst = sqlite3.connect(str(snap))
        with dst:
            src.backup(dst)                      # consistent copy even while the server is running
        src.close(); dst.close()
        z.write(snap, "db/pulmohub.db")
        manifest["files"]["db/pulmohub.db"] = _sha(snap)
        for label, root in (("evidence", settings.evidence_dir), ("waveforms", settings.waveform_dir)):
            rootp = Path(root)
            if not rootp.exists():
                continue
            for f in sorted(p for p in rootp.rglob("*") if p.is_file()):
                arc = f"{label}/{f.relative_to(rootp).as_posix()}"
                z.write(f, arc)
                manifest["files"][arc] = _sha(f)
        z.writestr("manifest.json", json.dumps(manifest, indent=1))
    return {"file": out_file, "files": len(manifest["files"]), "bytes": os.path.getsize(out_file)}


def verify(backup_file: str) -> dict:
    bad, missing = [], []
    with zipfile.ZipFile(backup_file) as z:
        if z.testzip() is not None:
            return {"ok": False, "checked": 0, "bad": [z.testzip()], "missing": []}
        manifest = json.loads(z.read("manifest.json"))
        names = set(z.namelist())
        for name, want in manifest["files"].items():
            if name not in names:
                missing.append(name)
                continue
            h = hashlib.sha256()
            with z.open(name) as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            if h.hexdigest() != want:
                bad.append(name)
    return {"ok": not bad and not missing, "checked": len(manifest["files"]), "bad": bad, "missing": missing,
            "created_utc": manifest["created_utc"]}


def restore(backup_file: str, target_dir: str) -> dict:
    v = verify(backup_file)
    if not v["ok"]:
        raise ValueError(f"backup failed verification: {v}")
    target = Path(target_dir)
    if target.exists() and any(target.iterdir()):
        raise FileExistsError(f"{target} is not empty; restore into a new empty folder")
    with zipfile.ZipFile(backup_file) as z:
        for name in z.namelist():
            if name == "manifest.json":
                continue
            dest = (target / name).resolve()
            if not str(dest).startswith(str(target.resolve())):
                raise ValueError(f"unsafe path in backup: {name}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            with z.open(name) as src, open(dest, "wb") as out:
                out.write(src.read())
    return {"restored_to": str(target), "files": v["checked"]}
