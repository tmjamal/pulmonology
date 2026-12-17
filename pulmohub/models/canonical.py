from __future__ import annotations
from datetime import datetime
from typing import Any, Optional
from pydantic import BaseModel, Field
import uuid

def new_id(prefix: str = "") -> str:
    return f"{prefix}{uuid.uuid4().hex[:12]}"

class DeviceInfo(BaseModel):
    device_class: str
    manufacturer: str = "unknown"
    model: str = "unknown"
    serial: str = "unknown"
    firmware: Optional[str] = None

class PatientRef(BaseModel):
    mrn: Optional[str] = None
    family: Optional[str] = None
    given: Optional[str] = None
    birth_date: Optional[str] = None
    sex: Optional[str] = None

class ObservationItem(BaseModel):
    loinc: str
    display: str
    value: Optional[float] = None
    unit: Optional[str] = None
    value_string: Optional[str] = None
    effective_time: datetime = Field(default_factory=datetime.utcnow)
    interpretation: Optional[str] = None

class WaveformRef(BaseModel):
    format: str
    storage_uri: str
    sampling_rate_hz: Optional[float] = None
    channels: list[str] = []
    duration_seconds: Optional[float] = None

class CanonicalStudy(BaseModel):
    study_id: str = Field(default_factory=lambda: new_id("st-"))
    study_type: str
    patient: PatientRef = Field(default_factory=PatientRef)
    device: DeviceInfo
    order_id: Optional[str] = None
    acquired_at: datetime = Field(default_factory=datetime.utcnow)
    observations: list[ObservationItem] = []
    waveforms: list[WaveformRef] = []
    evidence_sha256: Optional[str] = None
    evidence_path: Optional[str] = None
    source_format: str = "unknown"
    raw_payload: Optional[dict[str, Any]] = None
    status: str = "acquired"
