# bootstrap.ps1 — run from C:\pulmonology
$root = "C:\pulmonology"
New-Item -ItemType Directory -Force -Path $root | Out-Null
Set-Location $root

$dirs = @(
  "pulmohub","pulmohub\models","pulmohub\adapters","pulmohub\storage",
  "pulmohub\api","pulmohub\distribution","pulmohub\research","tests","sample_data"
)
foreach ($d in $dirs) { New-Item -ItemType Directory -Force -Path (Join-Path $root $d) | Out-Null }

# --- helper ---
function Write-File($path, $content) {
  $full = Join-Path $root $path
  $dir = Split-Path $full -Parent
  New-Item -ItemType Directory -Force -Path $dir | Out-Null
  Set-Content -Path $full -Value $content -Encoding UTF8
}

# --- root files ---
Write-File "requirements.txt" @"
fastapi==0.115.0
uvicorn[standard]==0.30.6
pydantic==2.9.2
pydantic-settings==2.5.2
sqlalchemy==2.0.35
aiosqlite==0.20.0
python-multipart==0.0.12
httpx==0.27.2
pydicom==3.0.1
fhir.resources==7.1.0
hl7==0.4.5
python-dateutil==2.9.0.post0
"@

Write-File ".env.example" @"
PULMOHUB_DB_URL=sqlite+aiosqlite:///./pulmohub.db
PULMOHUB_EVIDENCE_DIR=./evidence
PULMOHUB_FHIR_BASE=http://localhost:8000/fhir
PULMOHUB_OUTBOX_DIR=./outbox
PULMOHUB_LOG_LEVEL=INFO
"@

Write-File ".gitignore" @"
.venv/
__pycache__/
*.pyc
*.db
evidence/
outbox/
data/
.env
.pytest_cache/
"@

Write-File "pulmohub\__init__.py" ""
Write-File "pulmohub\models\__init__.py" ""
Write-File "pulmohub\adapters\__init__.py" ""
Write-File "pulmohub\storage\__init__.py" ""
Write-File "pulmohub\api\__init__.py" ""
Write-File "pulmohub\distribution\__init__.py" ""
Write-File "pulmohub\research\__init__.py" ""

Write-File "pulmohub\config.py" @"
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    db_url: str = "sqlite+aiosqlite:///./pulmohub.db"
    evidence_dir: str = "./evidence"
    fhir_base: str = "http://localhost:8000/fhir"
    outbox_dir: str = "./outbox"
    log_level: str = "INFO"

    class Config:
        env_prefix = "PULMOHUB_"
        env_file = ".env"

settings = Settings()
"@

Write-File "pulmohub\models\canonical.py" @"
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
"@

Write-File "pulmohub\adapters\base.py" @"
from abc import ABC, abstractmethod
from pulmohub.models.canonical import CanonicalStudy

class DeviceAdapter(ABC):
    name: str = "base"

    @abstractmethod
    def can_handle(self, payload: dict) -> bool:
        ...

    @abstractmethod
    def to_canonical(self, payload: dict) -> CanonicalStudy:
        ...
"@

Write-File "pulmohub\adapters\spirometry.py" @"
from pulmohub.adapters.base import DeviceAdapter
from pulmohub.models.canonical import CanonicalStudy, DeviceInfo, PatientRef, ObservationItem

LOINC = {
    "FVC": ("19868-9", "Forced vital capacity"),
    "FEV1": ("20150-9", "FEV1"),
    "FEV1_FVC": ("19926-5", "FEV1/FVC ratio"),
    "PEF": ("19876-2", "Peak expiratory flow"),
    "FEF25_75": ("19937-2", "FEF25-75"),
    "DLCO": ("19911-7", "Diffusing capacity"),
}

class SpirometryAdapter(DeviceAdapter):
    name = "spirometry"

    def can_handle(self, payload: dict) -> bool:
        return payload.get("device_class") == "spirometer" or "spirometry" in payload.get("study_type", "")

    def to_canonical(self, payload: dict) -> CanonicalStudy:
        patient = PatientRef(**payload.get("patient", {}))
        device = DeviceInfo(
            device_class="spirometer",
            manufacturer=payload.get("manufacturer", "unknown"),
            model=payload.get("model", "unknown"),
            serial=payload.get("serial", "unknown"),
        )
        obs = []
        for key, value in payload.get("measurements", {}).items():
            if key.upper() in LOINC:
                loinc, display = LOINC[key.upper()]
                obs.append(ObservationItem(loinc=loinc, display=display, value=value, unit=payload.get("units", {}).get(key, "")))
        return CanonicalStudy(
            study_type="spirometry",
            patient=patient,
            device=device,
            observations=obs,
            source_format="spirometry_json",
            raw_payload=payload,
        )
"@

Write-File "pulmohub\adapters\bloodgas.py" @"
from pulmohub.adapters.base import DeviceAdapter
from pulmohub.models.canonical import CanonicalStudy, DeviceInfo, PatientRef, ObservationItem
from hl7 import parse

LOINC_BG = {
    "PH": ("2744-1", "pH"),
    "PCO2": ("2019-8", "pCO2"),
    "PO2": ("2703-7", "pO2"),
    "HCO3": ("1963-8", "Bicarbonate"),
    "BASE_EXCESS": ("1925-7", "Base excess"),
    "LACTATE": ("2524-7", "Lactate"),
}

class BloodGasAdapter(DeviceAdapter):
    name = "bloodgas"

    def can_handle(self, payload: dict) -> bool:
        raw = payload.get("raw_hl7", "")
        return payload.get("device_class") == "bloodgas" or "ORU^R01" in raw

    def to_canonical(self, payload: dict) -> CanonicalStudy:
        msg = parse(payload["raw_hl7"])
        patient = PatientRef(mrn=payload.get("patient", {}).get("mrn"))
        obs = []
        for seg in msg["OBX"]:
            code = seg.get("OBX.3", "")
            val = seg.get("OBX.5", "")
            unit = seg.get("OBX.6", "")
            key = code.split("^")[0].upper()
            if key in LOINC_BG:
                loinc, display = LOINC_BG[key]
                try:
                    obs.append(ObservationItem(loinc=loinc, display=display, value=float(val), unit=unit))
                except ValueError:
                    obs.append(ObservationItem(loinc=loinc, display=display, value_string=val, unit=unit))
        return CanonicalStudy(
            study_type="bloodgas",
            patient=patient,
            device=DeviceInfo(device_class="bloodgas", manufacturer=payload.get("manufacturer", "unknown")),
            observations=obs,
            source_format="hl7v2_oru",
            raw_payload=payload,
        )
"@

Write-File "pulmohub\adapters\feno.py" @"
from pulmohub.adapters.base import DeviceAdapter
from pulmohub.models.canonical import CanonicalStudy, DeviceInfo, PatientRef, ObservationItem

class FeNOAdapter(DeviceAdapter):
    name = "feno"

    def can_handle(self, payload: dict) -> bool:
        return payload.get("device_class") == "feno"

    def to_canonical(self, payload: dict) -> CanonicalStudy:
        obs = [
            ObservationItem(
                loinc="73735-3",
                display="Fractional exhaled nitric oxide",
                value=float(payload["feno_ppb"]),
                unit="ppb",
            )
        ]
        return CanonicalStudy(
            study_type="feno",
            patient=PatientRef(**payload.get("patient", {})),
            device=DeviceInfo(device_class="feno", manufacturer=payload.get("manufacturer", "unknown")),
            observations=obs,
            source_format="feno_json",
            raw_payload=payload,
        )
"@

Write-File "pulmohub\adapters\cpap.py" @"
import csv, io
from pulmohub.adapters.base import DeviceAdapter
from pulmohub.models.canonical import CanonicalStudy, DeviceInfo, PatientRef, ObservationItem

class CpapAdapter(DeviceAdapter):
    name = "cpap"

    def can_handle(self, payload: dict) -> bool:
        return payload.get("device_class") == "cpap"

    def to_canonical(self, payload: dict) -> CanonicalStudy:
        rows = list(csv.DictReader(io.StringIO(payload["csv"])))
        obs = []
        for row in rows:
            obs.append(ObservationItem(loinc="59408-5", display="SpO2", value=float(row.get("spo2", 0) or 0), unit="%"))
            obs.append(ObservationItem(loinc="8884-9", display="AHI", value=float(row.get("ahi", 0) or 0), unit="/h"))
            obs.append(ObservationItem(loinc="60838-7", display="Mask leak", value=float(row.get("leak", 0) or 0), unit="L/min"))
        return CanonicalStudy(
            study_type="cpap",
            patient=PatientRef(**payload.get("patient", {})),
            device=DeviceInfo(device_class="cpap", manufacturer=payload.get("manufacturer", "unknown")),
            observations=obs,
            source_format="cpap_csv",
            raw_payload=payload,
        )
"@

Write-File "pulmohub\adapters\sleep.py" @"
from pulmohub.adapters.base import DeviceAdapter
from pulmohub.models.canonical import CanonicalStudy, DeviceInfo, PatientRef, ObservationItem, WaveformRef

class SleepAdapter(DeviceAdapter):
    name = "sleep"

    def can_handle(self, payload: dict) -> bool:
        return payload.get("device_class") in ("psg", "hsat")

    def to_canonical(self, payload: dict) -> CanonicalStudy:
        obs = [
            ObservationItem(loinc="9869-8", display="Apnea-Hypopnea Index", value=payload.get("ahi"), unit="/h"),
            ObservationItem(loinc="59408-5", display="Minimum SpO2", value=payload.get("min_spo2"), unit="%"),
        ]
        waveforms = []
        if payload.get("edf_path"):
            waveforms.append(WaveformRef(format="edf", storage_uri=payload["edf_path"], channels=payload.get("channels", [])))
        return CanonicalStudy(
            study_type="psg" if payload.get("device_class") == "psg" else "hsat",
            patient=PatientRef(**payload.get("patient", {})),
            device=DeviceInfo(device_class=payload.get("device_class"), manufacturer=payload.get("manufacturer", "unknown")),
            observations=obs,
            waveforms=waveforms,
            source_format="sleep_json",
            raw_payload=payload,
        )
"@

Write-File "pulmohub\adapters\ventilator.py" @"
from pulmohub.adapters.base import DeviceAdapter
from pulmohub.models.canonical import CanonicalStudy, DeviceInfo, PatientRef, ObservationItem

class VentilatorAdapter(DeviceAdapter):
    name = "ventilator"

    def can_handle(self, payload: dict) -> bool:
        return payload.get("device_class") == "ventilator"

    def to_canonical(self, payload: dict) -> CanonicalStudy:
        p = payload.get("parameters", {})
        obs = [
            ObservationItem(loinc="19993-7", display="PEEP", value=p.get("peep"), unit="cmH2O"),
            ObservationItem(loinc="20077-4", display="Tidal volume", value=p.get("tidal_volume"), unit="mL"),
            ObservationItem(loinc="19889-5", display="Respiratory rate", value=p.get("rate"), unit="/min"),
            ObservationItem(loinc="20112-9", display="FiO2", value=p.get("fio2"), unit="%"),
        ]
        return CanonicalStudy(
            study_type="ventilator",
            patient=PatientRef(**payload.get("patient", {})),
            device=DeviceInfo(device_class="ventilator", manufacturer=payload.get("manufacturer", "unknown")),
            observations=obs,
            source_format="ventilator_json",
            raw_payload=payload,
        )
"@

Write-File "pulmohub\adapters\dicom_adapter.py" @"
from pulmohub.adapters.base import DeviceAdapter
from pulmohub.models.canonical import CanonicalStudy, DeviceInfo, PatientRef, WaveformRef

class DicomAdapter(DeviceAdapter):
    name = "dicom"

    def can_handle(self, payload: dict) -> bool:
        return payload.get("device_class") in ("imaging", "dicom")

    def to_canonical(self, payload: dict) -> CanonicalStudy:
        patient = PatientRef(mrn=payload.get("patient", {}).get("mrn"))
        waveforms = []
        if payload.get("waveform_uri"):
            waveforms.append(WaveformRef(format="dicom", storage_uri=payload["waveform_uri"]))
        return CanonicalStudy(
            study_type="imaging",
            patient=patient,
            device=DeviceInfo(device_class="imaging", manufacturer=payload.get("manufacturer", "unknown")),
            waveforms=waveforms,
            source_format="dicom",
            raw_payload=payload,
        )
"@

Write-File "pulmohub\adapters\registry.py" @"
from pulmohub.adapters.spirometry import SpirometryAdapter
from pulmohub.adapters.bloodgas import BloodGasAdapter
from pulmohub.adapters.feno import FeNOAdapter
from pulmohub.adapters.cpap import CpapAdapter
from pulmohub.adapters.sleep import SleepAdapter
from pulmohub.adapters.ventilator import VentilatorAdapter
from pulmohub.adapters.dicom_adapter import DicomAdapter

ADAPTERS = [
    SpirometryAdapter(),
    BloodGasAdapter(),
    FeNOAdapter(),
    CpapAdapter(),
    SleepAdapter(),
    VentilatorAdapter(),
    DicomAdapter(),
]

def find_adapter(payload: dict):
    for a in ADAPTERS:
        if a.can_handle(payload):
            return a
    return None
"@

Write-File "pulmohub\storage\evidence.py" @"
import hashlib, os, datetime
from pulmohub.config import settings

def store_evidence(raw_bytes: bytes, study_type: str) -> tuple[str, str]:
    os.makedirs(settings.evidence_dir, exist_ok=True)
    sha = hashlib.sha256(raw_bytes).hexdigest()
    ts = datetime.datetime.utcnow().strftime("%Y%m%dT%H%M%S")
    path = os.path.join(settings.evidence_dir, f"{ts}_{study_type}_{sha[:8]}.bin")
    with open(path, "wb") as f:
        f.write(raw_bytes)
    return path, sha
"@

Write-File "pulmohub\storage\canonical_store.py" @"
from pulmohub.models.canonical import CanonicalStudy

STORE: dict[str, CanonicalStudy] = {}

def save(study: CanonicalStudy) -> CanonicalStudy:
    STORE[study.study_id] = study
    return study

def get(study_id: str) -> CanonicalStudy | None:
    return STORE.get(study_id)

def all_studies() -> list[CanonicalStudy]:
    return list(STORE.values())
"@

Write-File "pulmohub\distribution\outbox.py" @"
import os, json
from pulmohub.config import settings
from pulmohub.models.canonical import CanonicalStudy

def enqueue_hl7(study: CanonicalStudy):
    os.makedirs(settings.outbox_dir, exist_ok=True)
    path = os.path.join(settings.outbox_dir, f"{study.study_id}.json")
    with open(path, "w") as f:
        json.dump(study.model_dump(mode="json"), f, indent=2)
    return path
"@

Write-File "pulmohub\distribution\hl7_sender.py" @"
from pulmohub.models.canonical import CanonicalStudy
from datetime import datetime

def build_oru(study: CanonicalStudy) -> str:
    ts = datetime.utcnow().strftime("%Y%m%d%H%M%S")
    msh = f"MSH|^~\\&|PULMOHUB|HOSPITAL|HIS|HOSPITAL|{ts}||ORU^R01|{study.study_id}|P|2.5.1"
    pid = f"PID|1||{study.patient.mrn or ''}||{study.patient.family or ''}^{study.patient.given or ''}||{study.patient.birth_date or ''}|{study.patient.sex or ''}"
    obr = f"OBR|1||{study.study_id}|{study.study_type}|||{ts}"
    obx_lines = []
    for i, o in enumerate(study.observations, 1):
        val = o.value if o.value is not None else (o.value_string or "")
        obx_lines.append(f"OBX|{i}|NM|{o.loinc}^{o.display}||{val}|{o.unit or ''}|||||F")
    return "\r".join([msh, pid, obr, *obx_lines])
"@

Write-File "pulmohub\research\deidentify.py" @"
from pulmohub.models.canonical import CanonicalStudy

def deidentify(study: CanonicalStudy) -> dict:
    d = study.model_dump(mode="json")
    d["patient"] = {"mrn": None, "family": None, "given": None,
                    "birth_date": d["patient"].get("birth_date"),
                    "sex": d["patient"].get("sex")}
    d["device"]["serial"] = "REDACTED"
    d["evidence_path"] = None
    d["raw_payload"] = None
    return d
"@

Write-File "pulmohub\api\ingest.py" @"
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from pulmohub.adapters.registry import find_adapter
from pulmohub.storage import canonical_store, evidence
from pulmohub.distribution.outbox import enqueue_hl7

router = APIRouter(prefix="/api/ingest", tags=["ingest"])

class IngestPayload(BaseModel):
    device_class: str | None = None
    raw_json: dict | None = None
    raw_hl7: str | None = None
    raw_base64: str | None = None

@router.post("/")
def ingest(payload: IngestPayload):
    data = payload.model_dump()
    raw = payload.raw_json or {}
    if payload.raw_hl7:
        raw["raw_hl7"] = payload.raw_hl7
    if payload.device_class:
        raw["device_class"] = payload.device_class
    adapter = find_adapter(raw)
    if not adapter:
        raise HTTPException(400, f"No adapter for payload (device_class={payload.device_class})")
    study = adapter.to_canonical(raw)
    if payload.raw_base64:
        import base64
        path, sha = evidence.store_evidence(base64.b64decode(payload.raw_base64), study.study_type)
        study.evidence_path = path
        study.evidence_sha256 = sha
    canonical_store.save(study)
    enqueue_hl7(study)
    return {"study_id": study.study_id, "adapter": adapter.name, "observations": len(study.observations)}
"@

Write-File "pulmohub\api\fhir.py" @"
from fastapi import APIRouter, HTTPException
from pulmohub.storage import canonical_store
from pulmohub.models.canonical import CanonicalStudy

router = APIRouter(prefix="/fhir", tags=["fhir"])

def study_to_fhir(study: CanonicalStudy) -> dict:
    obs = []
    for o in study.observations:
        obs.append({
            "resourceType": "Observation",
            "id": f"{study.study_id}-{o.loinc}",
            "status": "final",
            "code": {"coding": [{"system": "http://loinc.org", "code": o.loinc, "display": o.display}]},
            "subject": {"reference": f"Patient/{study.patient.mrn or 'unknown'}"},
            "effectiveDateTime": o.effective_time.isoformat(),
            "valueQuantity": {"value": o.value, "unit": o.unit} if o.value is not None else None,
            "valueString": o.value_string if o.value is None else None,
        })
    return {
        "resourceType": "DiagnosticReport",
        "id": study.study_id,
        "status": "final",
        "category": [{"text": study.study_type}],
        "subject": {"reference": f"Patient/{study.patient.mrn or 'unknown'}"},
        "effectiveDateTime": study.acquired_at.isoformat(),
        "result": [{"reference": f"Observation/{o['id']}"} for o in obs],
        "_observations": obs,
    }

@router.get("/DiagnosticReport/{study_id}")
def get_report(study_id: str):
    study = canonical_store.get(study_id)
    if not study:
        raise HTTPException(404, "Study not found")
    return study_to_fhir(study)

@router.get("/Observation")
def list_observations():
    out = []
    for s in canonical_store.all_studies():
        out.extend(study_to_fhir(s).get("_observations", []))
    return {"resourceType": "Bundle", "type": "collection", "entry": [{"resource": r} for r in out]}
"@

Write-File "pulmohub\api\admin.py" @"
from fastapi import APIRouter
from pulmohub.storage import canonical_store
from pulmohub.research.deidentify import deidentify

router = APIRouter(prefix="/api/admin", tags=["admin"])

@router.get("/studies")
def list_studies():
    return [{"study_id": s.study_id, "type": s.study_type, "status": s.status}
            for s in canonical_store.all_studies()]

@router.get("/research/export/{study_id}")
def research_export(study_id: str):
    s = canonical_store.get(study_id)
    if not s:
        return {"error": "not found"}
    return deidentify(s)
"@

Write-File "pulmohub\main.py" @"
from fastapi import FastAPI
from pulmohub.api import ingest, fhir, admin

app = FastAPI(title="PulmoHub", version="0.1.0")
app.include_router(ingest.router)
app.include_router(fhir.router)
app.include_router(admin.router)

@app.get("/health")
def health():
    return {"status": "ok", "service": "PulmoHub"}
"@

Write-File "tests\test_adapters.py" @"
from pulmohub.adapters.spirometry import SpirometryAdapter
from pulmohub.adapters.feno import FeNOAdapter
from pulmohub.adapters.cpap import CpapAdapter

def test_spirometry():
    a = SpirometryAdapter()
    p = {"device_class": "spirometer", "patient": {"mrn": "123"},
         "measurements": {"FVC": 3.2, "FEV1": 2.5, "FEV1_FVC": 0.78}}
    s = a.to_canonical(p)
    assert s.study_type == "spirometry"
    assert len(s.observations) == 3
    assert any(o.loinc == "20150-9" for o in s.observations)

def test_feno():
    a = FeNOAdapter()
    s = a.to_canonical({"device_class": "feno", "feno_ppb": 35, "patient": {"mrn": "456"}})
    assert s.observations[0].value == 35

def test_cpap():
    a = CpapAdapter()
    csv = "spo2,ahi,leak\n94,5.2,12\n93,6.1,15\n"
    s = a.to_canonical({"device_class": "cpap", "csv": csv, "patient": {"mrn": "789"}})
    assert len(s.observations) == 6
"@

Write-File "sample_data\spirometry_sample.json" @"
{
  "device_class": "spirometer",
  "manufacturer": "Vyaire",
  "model": "Vyntus",
  "serial": "SN-001",
  "patient": {"mrn": "MRN-1001", "family": "Doe", "given": "Jane", "birth_date": "1968-04-12", "sex": "F"},
  "measurements": {"FVC": 3.1, "FEV1": 2.2, "FEV1_FVC": 0.71, "PEF": 6.5},
  "units": {"FVC": "L", "FEV1": "L", "FEV1_FVC": "ratio", "PEF": "L/s"}
}
"@

Write-File "sample_data\cpap_sample.csv" @"
spo2,ahi,leak
94,5.2,12
93,6.1,15
"@

Write-File "sample_data\feno_sample.csv" @"
feno_ppb
32
"@

Write-File "sample_data\bloodgas_sample.hl7" @"
MSH|^~\&|ABG|HOSPITAL|PULMOHUB|HOSPITAL|20261217120000||ORU^R01|MSG001|P|2.5.1
PID|1||MRN-2001
OBR|1||ST-001|BLOODGAS
OBX|1|NM|PH^pH||7.41||| |F
OBX|2|NM|PCO2^pCO2||38|mmHg|||F
OBX|3|NM|PO2^pO2||92|mmHg|||F
"@

Write-File "README.md" @"
# PulmoHub Starter (v0.1)

Vendor-neutral pulmonology integration platform starter implementing the SRS:
- Edge-style device adapters (spirometry, blood gas, FeNO, CPAP, sleep, ventilator, DICOM)
- Canonical FHIR R4 model with LOINC coding
- Evidence storage with SHA-256
- FHIR DiagnosticReport/Observation read API
- HL7 v2 ORU outbox + builder
- De-identified research export

## Quick start (Windows PowerShell)

    cd C:\pulmonology
    python -m venv .venv
    .\.venv\Scripts\Activate.ps1
    pip install -r requirements.txt
    uvicorn pulmohub.main:app --reload --port 8000

Open http://localhost:8000/docs for Swagger UI.

## Try an ingest

    $body = Get-Content sample_data\spirometry_sample.json -Raw
    Invoke-RestMethod -Uri http://localhost:8000/api/ingest/ -Method Post -ContentType "application/json" -Body $body

## Test

    pytest -q

## Scope note
This is a starter implementing the SRS architecture (adapters -> canonical -> distribution)
and the priority formats from SRS 5.2. It omits persistent DB, real DICOMweb, PSG waveform viewer,
Modality Worklist broker, IHE DEC, SSO/LDAP, audit log, and regulatory certification.
"@

Write-Host "Bootstrap complete. Files written under $root"