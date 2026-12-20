"""Adapter contract. Adapters run at the edge/ingest boundary; the core only sees ParsedStudy (NFR-017)."""
from __future__ import annotations

from abc import ABC, abstractmethod
from array import array
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional

from pulmohub.models.canonical import CanonicalStudy


class DeviceAdapter(ABC):
    """Legacy ingest adapter contract used by the /ingest pipeline.

    Subclasses implement can_handle(payload) and to_canonical(payload) -> CanonicalStudy.
    """

    name: str = "base"

    @abstractmethod
    def can_handle(self, payload: dict) -> bool:
        ...

    @abstractmethod
    def to_canonical(self, payload: dict) -> CanonicalStudy:
        ...


@dataclass
class ParsedObs:
    local_code: str
    name: str = ""
    value: Optional[float] = None
    text: Optional[str] = None
    unit: str = ""
    code_system: str = ""   # set when the source already coded it (e.g. LN)
    code: str = ""
    effective_local: Optional[datetime] = None
    flags: str = ""
    reference: str = ""


@dataclass
class ParsedWave:
    label: str
    sampling_hz: float
    samples: array            # physical units, float32
    unit: str = ""
    start_offset_s: float = 0.0
    declared_samples: Optional[int] = None  # count the source claimed (integrity check, NFR-015)


@dataclass
class ParsedStudy:
    adapter: str
    modality: str = "OTHER"
    patient: dict = field(default_factory=dict)  # mrn, family, given, birth_date, sex, height_cm, weight_kg
    accession: Optional[str] = None
    study_uid: Optional[str] = None
    device_serial: Optional[str] = None
    device_model: Optional[str] = None
    firmware: Optional[str] = None
    acquired_local: Optional[datetime] = None
    tz_offset_min: int = 0
    observations: list[ParsedObs] = field(default_factory=list)
    waveforms: list[ParsedWave] = field(default_factory=list)
    attachments: list[tuple[str, str, bytes]] = field(default_factory=list)  # name, media type, bytes
    meta: dict = field(default_factory=dict)


class AdapterError(ValueError):
    """Raised for unparseable input; the file is quarantined, never dropped (FR-017)."""


class Adapter:
    name = "base"
    modalities: list[str] = []

    def sniff(self, data: bytes) -> bool:
        return False

    def parse(self, data: bytes, **ctx) -> list[ParsedStudy]:
        raise NotImplementedError


_REGISTRY: dict[str, Adapter] = {}


def register(adapter: Adapter) -> Adapter:
    _REGISTRY[adapter.name] = adapter
    return adapter


def get(name: str) -> Adapter:
    if name not in _REGISTRY:
        raise AdapterError(f"unknown adapter {name!r}; known: {sorted(_REGISTRY)}")
    return _REGISTRY[name]


def detect(data: bytes) -> Adapter | None:
    for a in _REGISTRY.values():
        try:
            if a.sniff(data):
                return a
        except Exception:
            continue
    return None


def names() -> list[str]:
    return sorted(_REGISTRY)


def parse_date(s: str) -> Optional[date]:
    s = (s or "").strip()
    for fmt in ("%Y%m%d", "%Y-%m-%d", "%d%m%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(s[:10] if "-" in s or "." in s else s[:8], fmt).date()
        except ValueError:
            continue
    return None
