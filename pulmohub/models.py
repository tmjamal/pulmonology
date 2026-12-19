"""SQLAlchemy data model. Clinical content is stored in canonical (FHIR-shaped) form."""
from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base, utcnow

# Study status lifecycle (FR-014)
STATUSES = ["ordered", "scheduled", "acquired", "reviewed", "reported", "signed", "distributed"]


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True)
    password_hash: Mapped[str] = mapped_column(String(300))
    roles: Mapped[list] = mapped_column(JSON, default=list)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    failed_attempts: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    must_change_password: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)


class Patient(Base):
    __tablename__ = "patients"
    id: Mapped[int] = mapped_column(primary_key=True)
    mrn: Mapped[Optional[str]] = mapped_column(String(64), unique=True, nullable=True)
    family: Mapped[str] = mapped_column(String(120), default="")
    given: Mapped[str] = mapped_column(String(120), default="")
    birth_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    sex: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)  # male|female|other|unknown
    height_cm: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    weight_kg: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    opt_out_research: Mapped[bool] = mapped_column(Boolean, default=False)
    opt_out_sharing: Mapped[bool] = mapped_column(Boolean, default=False)
    created: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"))
    accession: Mapped[str] = mapped_column(String(64), unique=True)
    modality: Mapped[str] = mapped_column(String(20))  # PFT|PSG|ABG|FENO|VENT|IMAGING|OTHER
    procedure_code: Mapped[str] = mapped_column(String(64), default="")
    urgency: Mapped[str] = mapped_column(String(20), default="routine")  # routine|urgent|stat
    status: Mapped[str] = mapped_column(String(20), default="ordered")
    scheduled_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    duration_min: Mapped[int] = mapped_column(Integer, default=30)
    room: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    device_id: Mapped[Optional[int]] = mapped_column(ForeignKey("devices.id"), nullable=True)
    staff: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    ordering_provider: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    unscheduled: Mapped[bool] = mapped_column(Boolean, default=False)
    created: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    patient: Mapped[Patient] = relationship()


class Device(Base):
    """Device registry (FR-050)."""
    __tablename__ = "devices"
    id: Mapped[int] = mapped_column(primary_key=True)
    model: Mapped[str] = mapped_column(String(120))
    vendor: Mapped[str] = mapped_column(String(120), default="")
    serial: Mapped[str] = mapped_column(String(120), unique=True)
    device_class: Mapped[str] = mapped_column(String(60), default="spirometer")
    location: Mapped[str] = mapped_column(String(120), default="")
    adapter: Mapped[str] = mapped_column(String(60), default="")
    integration_mode: Mapped[str] = mapped_column(String(1), default="A")  # A|B
    licensed_options: Mapped[list] = mapped_column(JSON, default=list)
    firmware: Mapped[str] = mapped_column(String(60), default="")
    supported_firmware: Mapped[list] = mapped_column(JSON, default=list)  # DI-017; empty = any
    calibration_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    clock_offset_s: Mapped[float] = mapped_column(Float, default=0.0)  # DF-012
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    onboarding: Mapped[dict] = mapped_column(JSON, default=dict)  # DI-001 record
    last_message_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    config: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)  # host, port, protocol, silence limit ...


class DeviceCalibration(Base):
    __tablename__ = "device_calibrations"
    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"))
    performed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    result: Mapped[str] = mapped_column(String(20), default="pass")
    notes: Mapped[str] = mapped_column(Text, default="")
    performed_by: Mapped[str] = mapped_column(String(80), default="")


class EvidenceFile(Base):
    """One row per received original file (DF-007). Bytes live in write-once storage."""
    __tablename__ = "evidence_files"
    id: Mapped[int] = mapped_column(primary_key=True)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size: Mapped[int] = mapped_column(Integer)
    path: Mapped[str] = mapped_column(String(400))
    source: Mapped[str] = mapped_column(String(60), default="")
    original_name: Mapped[str] = mapped_column(String(300), default="")
    media_type: Mapped[str] = mapped_column(String(80), default="application/octet-stream")
    device_id: Mapped[Optional[int]] = mapped_column(ForeignKey("devices.id"), nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Study(Base):
    __tablename__ = "studies"
    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[Optional[int]] = mapped_column(ForeignKey("patients.id"), nullable=True)
    order_id: Mapped[Optional[int]] = mapped_column(ForeignKey("orders.id"), nullable=True)
    device_id: Mapped[Optional[int]] = mapped_column(ForeignKey("devices.id"), nullable=True)
    modality: Mapped[str] = mapped_column(String(20), default="OTHER")
    status: Mapped[str] = mapped_column(String(20), default="acquired")
    evidence_only: Mapped[bool] = mapped_column(Boolean, default=False)  # DI-014
    acquired_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)  # UTC
    source_local_time: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    source_offset_min: Mapped[int] = mapped_column(Integer, default=0)
    content_hash: Mapped[str] = mapped_column(String(64), index=True, default="")
    accession: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    study_uid: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    qc_flags: Mapped[list] = mapped_column(JSON, default=list)  # FR-012 advisory only
    stage_counts: Mapped[dict] = mapped_column(JSON, default=dict)  # NFR-015
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    patient: Mapped[Optional[Patient]] = relationship()


class StudyStatusEvent(Base):
    __tablename__ = "study_status_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    study_id: Mapped[int] = mapped_column(ForeignKey("studies.id"))
    status: Mapped[str] = mapped_column(String(20))
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    by: Mapped[str] = mapped_column(String(80), default="system")


class StudySource(Base):
    """Links every evidence copy that produced a study (duplicates keep all sources, FR-013)."""
    __tablename__ = "study_sources"
    id: Mapped[int] = mapped_column(primary_key=True)
    study_id: Mapped[int] = mapped_column(ForeignKey("studies.id"))
    evidence_id: Mapped[int] = mapped_column(ForeignKey("evidence_files.id"))
    __table_args__ = (UniqueConstraint("study_id", "evidence_id"),)


class Observation(Base):
    """Canonical observation (FHIR Observation shape). Originals are never overwritten (FR-022)."""
    __tablename__ = "observations"
    id: Mapped[int] = mapped_column(primary_key=True)
    study_id: Mapped[int] = mapped_column(ForeignKey("studies.id"), index=True)
    patient_id: Mapped[Optional[int]] = mapped_column(ForeignKey("patients.id"), nullable=True, index=True)
    code_system: Mapped[str] = mapped_column(String(80), default="http://loinc.org")
    code: Mapped[str] = mapped_column(String(80), index=True)
    display: Mapped[str] = mapped_column(String(200), default="")
    local_code: Mapped[str] = mapped_column(String(80), default="")
    value_num: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    value_str: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    unit: Mapped[str] = mapped_column(String(40), default="")  # UCUM (DF-013)
    original_value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    original_unit: Mapped[str] = mapped_column(String(40), default="")
    effective_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    source: Mapped[str] = mapped_column(String(20), default="device")  # device|derived|physician
    supersedes_id: Mapped[Optional[int]] = mapped_column(ForeignKey("observations.id"), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    mapping_version: Mapped[str] = mapped_column(String(40), default="")  # DF-009
    mapped: Mapped[bool] = mapped_column(Boolean, default=True)
    derivation: Mapped[dict] = mapped_column(JSON, default=dict)  # DF-014
    created_by: Mapped[str] = mapped_column(String(80), default="system")
    created: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class WaveformChannel(Base):
    __tablename__ = "waveform_channels"
    id: Mapped[int] = mapped_column(primary_key=True)
    study_id: Mapped[int] = mapped_column(ForeignKey("studies.id"), index=True)
    label: Mapped[str] = mapped_column(String(80))
    sampling_hz: Mapped[float] = mapped_column(Float)
    gain: Mapped[float] = mapped_column(Float, default=1.0)
    offset: Mapped[float] = mapped_column(Float, default=0.0)
    unit: Mapped[str] = mapped_column(String(40), default="")
    n_samples: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    path: Mapped[str] = mapped_column(String(400))
    start_offset_s: Mapped[float] = mapped_column(Float, default=0.0)


class QuarantineItem(Base):
    __tablename__ = "quarantine"
    id: Mapped[int] = mapped_column(primary_key=True)
    evidence_id: Mapped[int] = mapped_column(ForeignKey("evidence_files.id"))
    reason: Mapped[str] = mapped_column(Text)
    created: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    resolved: Mapped[bool] = mapped_column(Boolean, default=False)


class ReconciliationItem(Base):
    __tablename__ = "reconciliation"
    id: Mapped[int] = mapped_column(primary_key=True)
    study_id: Mapped[int] = mapped_column(ForeignKey("studies.id"))
    reason: Mapped[str] = mapped_column(Text)
    candidates: Mapped[list] = mapped_column(JSON, default=list)
    due_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    resolved: Mapped[bool] = mapped_column(Boolean, default=False)
    resolved_by: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)


class Report(Base):
    __tablename__ = "reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    study_id: Mapped[int] = mapped_column(ForeignKey("studies.id"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|signed|amended(superseded)
    template: Mapped[str] = mapped_column(String(60), default="generic")
    findings: Mapped[dict] = mapped_column(JSON, default=dict)  # coded structured findings
    free_text: Mapped[str] = mapped_column(Text, default="")
    device_interpretation: Mapped[str] = mapped_column(Text, default="")  # FR-027 kept separate
    physician_interpretation: Mapped[str] = mapped_column(Text, default="")
    language: Mapped[str] = mapped_column(String(10), default="en")
    reference_set: Mapped[dict] = mapped_column(JSON, default=dict)  # FR-028
    diagnosis_codes: Mapped[list] = mapped_column(JSON, default=list)  # FR-034
    signed_by: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    signed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    amendment_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    supersedes_id: Mapped[Optional[int]] = mapped_column(ForeignKey("reports.id"), nullable=True)
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)  # frozen content at signing
    created: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AlertRule(Base):
    __tablename__ = "alert_rules"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    code: Mapped[str] = mapped_column(String(80))  # observation code
    op: Mapped[str] = mapped_column(String(3))  # < <= > >=
    threshold: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(40), default="")
    role: Mapped[str] = mapped_column(String(40), default="pulmonologist")
    escalate_to_role: Mapped[str] = mapped_column(String(40), default="admin")
    escalate_after_min: Mapped[int] = mapped_column(Integer, default=30)
    approved_by: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)  # safety officer
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[int] = mapped_column(primary_key=True)
    study_id: Mapped[Optional[int]] = mapped_column(ForeignKey("studies.id"), nullable=True)
    rule_id: Mapped[Optional[int]] = mapped_column(ForeignKey("alert_rules.id"), nullable=True)
    kind: Mapped[str] = mapped_column(String(30), default="critical_result")
    message: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(40), default="pulmonologist")
    level: Mapped[int] = mapped_column(Integer, default=0)
    created: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    escalated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    acked_by: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    acked_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class Destination(Base):
    """Routing rule: where signed results go (FR-040). Kept in the configuration store (NFR-019)."""
    __tablename__ = "destinations"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    kind: Mapped[str] = mapped_column(String(20))  # hl7_mllp|fhir_rest|webhook|hl7_http
    address: Mapped[str] = mapped_column(String(300))  # host:port or URL
    modalities: Mapped[list] = mapped_column(JSON, default=list)  # empty = all
    events: Mapped[list] = mapped_column(JSON, default=lambda: ["report.signed", "report.amended"])
    secret: Mapped[str] = mapped_column(String(120), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    version: Mapped[int] = mapped_column(Integer, default=1)


class OutboxMessage(Base):
    """Single outbox for every outbound message (NFR-018); at-least-once with stable id (NFR-006)."""
    __tablename__ = "outbox"
    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[str] = mapped_column(String(64), unique=True)
    destination_id: Mapped[int] = mapped_column(ForeignKey("destinations.id"))
    study_id: Mapped[Optional[int]] = mapped_column(ForeignKey("studies.id"), nullable=True)
    report_id: Mapped[Optional[int]] = mapped_column(ForeignKey("reports.id"), nullable=True)
    event: Mapped[str] = mapped_column(String(40), default="report.signed")
    content_type: Mapped[str] = mapped_column(String(60), default="application/hl7-v2")
    payload: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending|sent|dead
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class AuditEntry(Base):
    """Hash-chained, tamper-evident audit log (SEC-004)."""
    __tablename__ = "audit"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    user: Mapped[str] = mapped_column(String(80))
    action: Mapped[str] = mapped_column(String(60))
    resource: Mapped[str] = mapped_column(String(60), default="")
    resource_id: Mapped[str] = mapped_column(String(60), default="")
    patient_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    source: Mapped[str] = mapped_column(String(80), default="")
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    prev_hash: Mapped[str] = mapped_column(String(64), default="")
    hash: Mapped[str] = mapped_column(String(64), default="")


class ShareLink(Base):
    __tablename__ = "share_links"
    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    otp_hash: Mapped[str] = mapped_column(String(64))
    study_id: Mapped[int] = mapped_column(ForeignKey("studies.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[str] = mapped_column(String(80), default="")
    created: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ResearchExport(Base):
    __tablename__ = "research_exports"
    id: Mapped[int] = mapped_column(primary_key=True)
    user: Mapped[str] = mapped_column(String(80))
    approval_ref: Mapped[str] = mapped_column(String(120))
    purpose: Mapped[str] = mapped_column(Text, default="")
    profile: Mapped[str] = mapped_column(String(40), default="safe_harbor")
    filters: Mapped[dict] = mapped_column(JSON, default=dict)
    n_patients: Mapped[int] = mapped_column(Integer, default=0)
    created: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TerminologyMapping(Base):
    """Versioned terminology and unit mappings (DF-009, FR-053)."""
    __tablename__ = "terminology_mappings"
    id: Mapped[int] = mapped_column(primary_key=True)
    adapter: Mapped[str] = mapped_column(String(60), default="*")
    local_code: Mapped[str] = mapped_column(String(80))
    code_system: Mapped[str] = mapped_column(String(80), default="http://loinc.org")
    code: Mapped[str] = mapped_column(String(80))
    display: Mapped[str] = mapped_column(String(200), default="")
    local_unit: Mapped[str] = mapped_column(String(40), default="")
    ucum_unit: Mapped[str] = mapped_column(String(40), default="")
    factor: Mapped[float] = mapped_column(Float, default=1.0)
    version: Mapped[int] = mapped_column(Integer, default=1)
    effective_from: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[str] = mapped_column(String(80), default="system")


class SourceState(Base):
    """Incremental watermark per SQL source (DI-019)."""
    __tablename__ = "source_state"
    name: Mapped[str] = mapped_column(String(80), primary_key=True)
    watermark: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    updated: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
