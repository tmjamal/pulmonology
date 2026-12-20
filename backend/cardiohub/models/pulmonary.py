from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any
from pydantic import BaseModel, Field


class ModalityCategory(str, Enum):
    PFT = "pft"
    SLEEP_PAP = "sleep_pap"
    VENTILATION_O2 = "ventilation_o2"
    IMAGING_BRONCH = "imaging_bronch"
    CPET = "cpet"
    LAB_ABG = "lab_abg"


class IntegrationMode(str, Enum):
    SQL_POLL = "sql_poll"
    HL7_V2 = "hl7_v2"
    FHIR_R4 = "fhir_r4"
    DICOM = "dicom"
    FILE_DROP = "file_drop"
    SERIAL_EDGE = "serial_edge"
    VENDOR_API = "vendor_api"


class DeviceStatus(str, Enum):
    ONLINE = "online"
    DEGRADED = "degraded"
    OFFLINE = "offline"
    CALIBRATION_DUE = "calibration_due"


class ConnectedDevice(BaseModel):
    device_id: str
    display_name: str
    vendor: str
    modality_category: ModalityCategory
    integration_mode: IntegrationMode
    endpoint_ref: str
    location_code: str
    capabilities: list[str] = Field(default_factory=list)
    status: DeviceStatus = DeviceStatus.ONLINE
    queue_depth: int = 0
    last_seen_at: datetime | None = None
    last_sync_at: datetime | None = None
    calibration_due_at: datetime | None = None


class PftObservationBundle(BaseModel):
    source_device_id: str
    source_vendor: str
    source_db: str
    external_study_id: str
    patient_mrn_or_id: str
    performed_at: datetime
    reference_equation: str = "GLI-2012"
    ats_ers_grade: str | None = None
    metrics: dict[str, float | None] = Field(default_factory=dict)
    artifacts: list[dict[str, Any]] = Field(default_factory=list)


class UnifiedPatientRecord(BaseModel):
    patient_id: str
    demographics: dict[str, Any] = Field(default_factory=dict)
    connected_devices: list[ConnectedDevice] = Field(default_factory=list)
    clinical_diagnostics: list[dict[str, Any]] = Field(default_factory=list)
    lab_tests: list[dict[str, Any]] = Field(default_factory=list)
    imaging_scans: list[dict[str, Any]] = Field(default_factory=list)
    device_telemetry_and_studies: list[dict[str, Any]] = Field(default_factory=list)
