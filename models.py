from datetime import datetime, timezone
from sqlalchemy import (
    create_engine, Column, Integer, String, Float, Text, DateTime, ForeignKey, JSON
)
from sqlalchemy.orm import declarative_base, relationship, sessionmaker

DATABASE_URL = "sqlite:///./pulmohub.db"

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def utcnow():
    return datetime.now(timezone.utc)


class Patient(Base):
    __tablename__ = "patients"
    id = Column(Integer, primary_key=True, index=True)
    mrn = Column(String(64), unique=True, index=True, nullable=False)
    full_name = Column(String(128), nullable=False)
    sex = Column(String(16), nullable=False)
    birth_date = Column(String(10), nullable=False)
    height_cm = Column(Float, nullable=True)
    studies = relationship("Study", back_populates="patient")


class Study(Base):
    __tablename__ = "studies"
    id = Column(Integer, primary_key=True, index=True)
    accession_number = Column(String(64), unique=True, index=True, nullable=False)
    patient_id = Column(Integer, ForeignKey("patients.id"), nullable=False)
    modality = Column(String(32), nullable=False)
    device_name = Column(String(128), nullable=False)
    status = Column(String(32), default="acquired")
    qc_grade = Column(String(2), nullable=True)
    pattern = Column(String(64), nullable=True)
    measurements = Column(JSON, default=dict)
    waveform_data = Column(JSON, default=dict)
    device_interpretation = Column(Text, default="")
    physician_report = Column(Text, default="")
    signed_by = Column(String(128), nullable=True)
    signed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow)

    patient = relationship("Patient", back_populates="studies")
    evidence_files = relationship("OriginalEvidence", back_populates="study")


class OriginalEvidence(Base):
    __tablename__ = "original_evidence"
    id = Column(Integer, primary_key=True, index=True)
    study_id = Column(Integer, ForeignKey("studies.id"), nullable=False)
    filename = Column(String(256), nullable=False)
    content_type = Column(String(128), nullable=False)
    sha256_hash = Column(String(64), nullable=False)
    raw_path = Column(String(512), nullable=False)
    adapter_version = Column(String(32), default="1.0.0")
    ingested_at = Column(DateTime, default=utcnow)

    study = relationship("Study", back_populates="evidence_files")


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id = Column(Integer, primary_key=True, index=True)
    actor = Column(String(128), nullable=False)
    action = Column(String(64), nullable=False)
    resource = Column(String(128), nullable=False)
    details = Column(Text, default="")
    timestamp = Column(DateTime, default=utcnow)


Base.metadata.create_all(bind=engine)
