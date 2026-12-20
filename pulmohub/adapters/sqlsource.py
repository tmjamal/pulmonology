"""Read-only vendor database extraction (DI-019, DI-020).

For PFT systems that keep results in a SQL database (for example MGC Ascent or Medisoft
ExpAir) and offer no export. The site configures a SELECT query and a column mapping; this
module runs it read-only, groups rows into studies, keeps the extracted rows as the evidence
copy, and hands the studies to the normal ingest pipeline.

The vendor table and column names are NOT shipped: obtain the vendor schema documentation
and permission first (open question Q10). See docs/sql-source-example.json for the config shape.
"""
from __future__ import annotations

import base64
import json
import re
from array import array
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import create_engine, event, text

from .base import AdapterError, ParsedObs, ParsedStudy, ParsedWave, parse_date

_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|attach|pragma|exec|execute|merge|truncate|grant)\b", re.I)


class SchemaMismatch(AdapterError):
    """Vendor schema version not in the supported list: data is quarantined, never guessed (DI-017)."""


@dataclass
class SqlSourceConfig:
    name: str
    url: str                       # use a read-only database account
    query: str                     # SELECT ... WHERE <watermark> > :since ORDER BY <watermark> LIMIT :limit
    columns: dict[str, str]        # logical field -> column name (see REQUIRED / OPTIONAL below)
    key_column: str                # groups rows into one study
    watermark_column: str
    modality: str = "PFT"
    schema_version_query: Optional[str] = None
    supported_schema_versions: list[str] = field(default_factory=list)
    batch_limit: int = 200         # load limit per run (DI-020)
    tz_offset_min: int = 0
    device_model: Optional[str] = None

    REQUIRED = ("mrn", "code", "value")
    OPTIONAL = ("family", "given", "dob", "sex", "height_cm", "weight_kg", "accession",
                "device_serial", "firmware", "exam_time", "name", "unit", "pdf")


@dataclass
class Extracted:
    study: ParsedStudy
    evidence: bytes
    watermark: Any


def _check(cfg: SqlSourceConfig) -> None:
    q = cfg.query.strip().rstrip(";")
    if not q.lower().startswith("select") or ";" in q or _FORBIDDEN.search(q):
        raise AdapterError("only a single read-only SELECT is allowed")
    for k in SqlSourceConfig.REQUIRED:
        if k not in cfg.columns:
            raise AdapterError(f"column mapping missing {k!r}")
    if ":since" not in q or ":limit" not in q:
        raise AdapterError("query must use :since and :limit (incremental, load-limited)")


def _engine(url: str):
    kw = {}
    if url.startswith("sqlite"):
        kw["connect_args"] = {"check_same_thread": False}
    eng = create_engine(url, **kw)
    if url.startswith("sqlite"):
        @event.listens_for(eng, "connect")
        def _ro(conn, _):
            conn.execute("PRAGMA query_only=ON")
    return eng


def _jsonable(v: Any):
    if isinstance(v, (bytes, bytearray, memoryview)):
        return {"_b64": base64.b64encode(bytes(v)).decode()}
    if isinstance(v, (datetime,)):
        return v.isoformat()
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return v


def extract(cfg: SqlSourceConfig, since: Any) -> list[Extracted]:
    _check(cfg)
    eng = _engine(cfg.url)
    with eng.connect() as conn:
        if cfg.schema_version_query:
            ver = str(conn.execute(text(cfg.schema_version_query)).scalar())
            if cfg.supported_schema_versions and ver not in cfg.supported_schema_versions:
                raise SchemaMismatch(f"schema version {ver!r} not supported by source {cfg.name!r}")
        rows = conn.execute(text(cfg.query), {"since": since, "limit": cfg.batch_limit}).mappings().all()
    eng.dispose()
    groups: dict[Any, list[dict]] = {}
    for r in rows:
        groups.setdefault(r[cfg.key_column], []).append(dict(r))
    out: list[Extracted] = []
    c = cfg.columns
    for key, grp in groups.items():
        head = grp[0]

        def g(field_name: str, row: dict = head):
            col = c.get(field_name)
            return row.get(col) if col else None

        study = ParsedStudy(
            adapter="sqlsource:" + cfg.name, modality=cfg.modality,
            patient={"mrn": str(g("mrn") or "") or None, "family": str(g("family") or ""),
                     "given": str(g("given") or ""),
                     "birth_date": parse_date(str(g("dob") or "")) if g("dob") else None,
                     "sex": {"M": "male", "F": "female", "1": "male", "2": "female"}.get(str(g("sex") or "")[:1].upper(), "unknown"),
                     "height_cm": _num(g("height_cm")), "weight_kg": _num(g("weight_kg"))},
            accession=str(g("accession")) if g("accession") else None,
            device_serial=str(g("device_serial")) if g("device_serial") else None,
            device_model=cfg.device_model, firmware=str(g("firmware")) if g("firmware") else None,
            tz_offset_min=cfg.tz_offset_min, meta={"source_key": str(key)},
        )
        when = g("exam_time")
        if isinstance(when, str):
            try:
                when = datetime.fromisoformat(when)
            except ValueError:
                when = None
        study.acquired_local = when if isinstance(when, datetime) else None
        for r in grp:
            val = r.get(c["value"])
            num = _num(val)
            study.observations.append(ParsedObs(
                local_code=str(r.get(c["code"])), name=str(r.get(c.get("name", ""), "") or ""),
                value=num, text=None if num is not None else (None if val is None else str(val)),
                unit=str(r.get(c.get("unit", ""), "") or "")))
            pdf = r.get(c.get("pdf", "")) if c.get("pdf") else None
            if pdf:
                study.attachments.append((f"{key}-flow-volume.pdf", "application/pdf", bytes(pdf)))
        evidence = json.dumps(
            {"source": cfg.name, "key": str(key), "query": cfg.query,
             "rows": [{k: _jsonable(v) for k, v in r.items()} for r in grp]},
            sort_keys=True, default=str).encode()
        wm = max(r[cfg.watermark_column] for r in grp)
        out.append(Extracted(study, evidence, wm))
    return out


def _num(v):
    try:
        return float(v) if v is not None and v != "" else None
    except (TypeError, ValueError):
        return None
