"""Device catalog: which routes exist for which devices, and how verified they are."""
from __future__ import annotations

import json
from importlib import resources

from . import adapters as _adapters  # noqa: F401  (registers adapters)
from .adapters import base


def load() -> list[dict]:
    raw = json.loads(resources.files("pulmohub").joinpath("data/device_catalog.json").read_text(encoding="utf-8"))
    out = []
    for d in raw["devices"]:
        d = dict(d)
        d["routes"] = [dict(r) for r in d["routes"]]
        out.append(d)
    return out


def get(key: str) -> dict | None:
    return next((d for d in load() if d["key"] == key), None)


def route_available(adapter: str) -> bool:
    """True when this build can actually run the route (sqlsource is a puller, not a registered file adapter)."""
    return adapter == "sqlsource" or adapter in base.names()


def summary() -> list[dict]:
    rows = []
    for d in load():
        for r in d["routes"]:
            r["implemented"] = route_available(r["adapter"])
        d["ready_to_try"] = any(r["implemented"] for r in d["routes"])
        d["ready_for_clinical_use"] = any(r["implemented"] and r["verified"] for r in d["routes"])
        rows.append(d)
    return rows
