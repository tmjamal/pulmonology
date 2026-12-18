"""Edge gateway (NFR-010): runs next to the devices, watches drop folders, buffers locally,
forwards to PulmoHub with retry. Buffer is a directory spool so a power cut loses nothing.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from pathlib import Path

import httpx


class Spool:
    def __init__(self, root: str):
        self.pending, self.done, self.failed = (Path(root) / n for n in ("pending", "done", "failed"))
        for d in (self.pending, self.done, self.failed):
            d.mkdir(parents=True, exist_ok=True)

    def add(self, src: Path, meta: dict) -> Path:
        data = src.read_bytes()
        key = hashlib.sha256(data).hexdigest()[:16]
        dest = self.pending / f"{key}-{src.name}"
        if dest.exists() or any((d / dest.name).exists() for d in (self.done,)):
            return dest
        tmp = dest.with_suffix(dest.suffix + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, dest)
        dest.with_suffix(dest.suffix + ".json").write_text(json.dumps(meta))
        return dest

    def items(self):
        return sorted(p for p in self.pending.iterdir() if not p.name.endswith((".json", ".tmp")))

    def age_hours(self) -> float:
        it = self.items()
        return max(((time.time() - p.stat().st_mtime) / 3600 for p in it), default=0.0)


def forward(spool: Spool, base_url: str, token: str, client: httpx.Client | None = None) -> dict:
    """Send every pending file. A failure leaves the file in place for the next pass."""
    client = client or httpx.Client(timeout=30)
    sent = failed = 0
    for f in spool.items():
        meta_path = f.with_suffix(f.suffix + ".json")
        meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
        try:
            r = client.post(f"{base_url}/api/v1/ingest", headers={"Authorization": f"Bearer {token}"},
                            files={"file": (f.name.split("-", 1)[-1], f.read_bytes())}, data=meta)
            if r.status_code >= 500 or r.status_code in (401, 429):
                raise RuntimeError(f"HTTP {r.status_code}")
            # 4xx other than auth means the server rejected the file; keep it for a human, do not loop forever
            shutil.move(str(f), spool.done / f.name if r.status_code < 300 else spool.failed / f.name)
            if meta_path.exists():
                shutil.move(str(meta_path), (spool.done if r.status_code < 300 else spool.failed) / meta_path.name)
            sent += 1
        except Exception:  # noqa: BLE001
            failed += 1
    return {"sent": sent, "retry_later": failed, "buffered": len(spool.items()), "oldest_hours": round(spool.age_hours(), 2)}


def watch_once(spool: Spool, folder: str, meta: dict, seen: set) -> int:
    """File-drop watcher: pick up files that have stopped growing (device finished writing)."""
    n = 0
    for p in Path(folder).glob("*"):
        if not p.is_file() or p in seen:
            continue
        s1 = p.stat().st_size
        time.sleep(0.2)
        if p.stat().st_size != s1 or s1 == 0:
            continue
        spool.add(p, meta)
        seen.add(p)
        n += 1
    return n


def run(folder: str, spool_dir: str, base_url: str, token: str, adapter: str = "", device_serial: str = "",
        interval: float = 5.0) -> None:  # pragma: no cover - loop
    spool, seen = Spool(spool_dir), set()
    meta = {k: v for k, v in {"adapter": adapter, "device_serial": device_serial}.items() if v}
    while True:
        watch_once(spool, folder, meta, seen)
        print(json.dumps(forward(spool, base_url, token)), flush=True)
        time.sleep(interval)
