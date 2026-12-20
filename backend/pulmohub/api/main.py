from __future__ import annotations

from datetime import datetime, timezone
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from backend.pulmohub.models.domain import (
    ConnectedDevice,
    DeviceStatus,
    IntegrationMode,
    ModalityCategory,
    UnifiedPatientRecord,
)


def seed_devices() -> dict[str, ConnectedDevice]:
    now = datetime.now(timezone.utc)
    items = [
        ConnectedDevice(
            device_id="DEV-MGC-ASCENT",
            display_name="MGC AscentConnect",
            vendor="MGC Diagnostics",
            modality_category=ModalityCategory.PFT,
            integration_mode=IntegrationMode.SQL_POLL,
            endpoint_ref="sql://mgc-server/Ascent",
            location_code="PFT-LAB-01",
            capabilities=["FVC", "FEV1", "FEV1_FVC", "DLCO", "TLC", "RV", "loop_pdf", "hl7_oru"],
            status=DeviceStatus.ONLINE,
            queue_depth=0,
            last_seen_at=now,
            last_sync_at=now,
        ),
        ConnectedDevice(
            device_id="DEV-VYAIRE-SENTRY",
            display_name="Vyaire SentrySuite",
            vendor="Vyaire Medical",
            modality_category=ModalityCategory.PFT,
            integration_mode=IntegrationMode.SQL_POLL,
            endpoint_ref="sql://vyaire-server/SentrySuite",
            location_code="PFT-LAB-02",
            capabilities=["FVC", "FEV1", "DLCO", "TLC", "RV", "FeNO", "loop_pdf"],
            status=DeviceStatus.ONLINE,
            queue_depth=0,
            last_seen_at=now,
            last_sync_at=now,
        ),
        ConnectedDevice(
            device_id="DEV-MGC-BODYBOX",
            display_name="MGC Diagnostics BodyBox",
            vendor="MGC Diagnostics",
            modality_category=ModalityCategory.PFT,
            integration_mode=IntegrationMode.SQL_POLL,
            endpoint_ref="sql://mgc-server/Ascent#BodyBox",
            location_code="PFT-LAB-01",
            capabilities=["TLC", "RV", "FRC", "sRaw", "plethysmography", "loop_pdf"],
            status=DeviceStatus.ONLINE,
            queue_depth=0,
            last_seen_at=now,
            last_sync_at=now,
        ),
        ConnectedDevice(
            device_id="DEV-MEDISOFT-HYPAIR-1",
            display_name="Medisoft HypAir #1",
            vendor="Medisoft / MGC",
            modality_category=ModalityCategory.PFT,
            integration_mode=IntegrationMode.SQL_POLL,
            endpoint_ref="sql://medisoft-server/ExpAir#1",
            location_code="PFT-LAB-03",
            capabilities=["FVC", "FEV1", "DLCO", "TLC", "RV", "loop_pdf"],
            status=DeviceStatus.ONLINE,
            queue_depth=0,
            last_seen_at=now,
            last_sync_at=now,
        ),
        ConnectedDevice(
            device_id="DEV-MEDISOFT-HYPAIR-2",
            display_name="Medisoft HypAir #2",
            vendor="Medisoft / MGC",
            modality_category=ModalityCategory.PFT,
            integration_mode=IntegrationMode.SQL_POLL,
            endpoint_ref="sql://medisoft-server/ExpAir#2",
            location_code="PFT-LAB-03",
            capabilities=["FVC", "FEV1", "DLCO", "TLC", "RV", "loop_pdf"],
            status=DeviceStatus.ONLINE,
            queue_depth=0,
            last_seen_at=now,
            last_sync_at=now,
        ),
        ConnectedDevice(
            device_id="DEV-MEDISOFT-HYPAIR-3",
            display_name="Medisoft HypAir #3",
            vendor="Medisoft / MGC",
            modality_category=ModalityCategory.PFT,
            integration_mode=IntegrationMode.SQL_POLL,
            endpoint_ref="sql://medisoft-server/ExpAir#3",
            location_code="PFT-LAB-03",
            capabilities=["FVC", "FEV1", "DLCO", "TLC", "RV", "loop_pdf"],
            status=DeviceStatus.ONLINE,
            queue_depth=0,
            last_seen_at=now,
            last_sync_at=now,
        ),
        ConnectedDevice(
            device_id="DEV-PSG-LAB",
            display_name="Polysomnography (PSG) Lab Suite",
            vendor="Sleep Diagnostics",
            modality_category=ModalityCategory.SLEEP_PAP,
            integration_mode=IntegrationMode.HL7_V2,
            endpoint_ref="mllp://sleep-gateway:2575",
            location_code="SLEEP-01",
            capabilities=["AHI", "ODI", "EtCO2", "SpO2", "hypnogram", "pap_titration"],
            status=DeviceStatus.ONLINE,
            queue_depth=0,
            last_seen_at=now,
            last_sync_at=now,
        ),
        ConnectedDevice(
            device_id="DEV-HRCT-SCANNER",
            display_name="Chest CT / HRCT Scanner",
            vendor="Radiology PACS",
            modality_category=ModalityCategory.IMAGING_BRONCH,
            integration_mode=IntegrationMode.DICOM,
            endpoint_ref="dicom://pacs-thorax:104",
            location_code="RAD-CT-02",
            capabilities=["HRCT", "LDCT_nodule", "MPR", "DICOM_SR"],
            status=DeviceStatus.ONLINE,
            queue_depth=0,
            last_seen_at=now,
            last_sync_at=now,
        ),
        ConnectedDevice(
            device_id="DEV-BRONCH-EBUS",
            display_name="Bronchoscopy & EBUS Tower",
            vendor="Interventional Pulmonology",
            modality_category=ModalityCategory.IMAGING_BRONCH,
            integration_mode=IntegrationMode.FILE_DROP,
            endpoint_ref="file://bronch-tower/exports",
            location_code="BRONCH-01",
            capabilities=["EBUS_TBNA", "BAL", "airway_map", "stills"],
            status=DeviceStatus.ONLINE,
            queue_depth=0,
            last_seen_at=now,
            last_sync_at=now,
        ),
        ConnectedDevice(
            device_id="DEV-LAB-ABG",
            display_name="ABG & Pulmonary Lab Feed",
            vendor="Clinical Laboratory",
            modality_category=ModalityCategory.LAB_ABG,
            integration_mode=IntegrationMode.FHIR_R4,
            endpoint_ref="fhir://lis-gateway/r4",
            location_code="LAB-ABG-01",
            capabilities=["pH", "PaO2", "PaCO2", "HCO3", "FeNO", "microbiology"],
            status=DeviceStatus.ONLINE,
            queue_depth=0,
            last_seen_at=now,
            last_sync_at=now,
        ),
    ]
    return {d.device_id: d for d in items}


_DEVICES = seed_devices()

_PATIENTS: dict[str, UnifiedPatientRecord] = {
    "PT-2001": UnifiedPatientRecord(
        patient_id="PT-2001",
        demographics={
            "full_name": "Tariq Al-Thani",
            "mrn": "MRN-509210",
            "age": 61,
            "sex": "M",
            "pathway": "COPD & Pulmonary Nodule Surveillance",
            "home_therapy": "Long-term O2 (2 L/min nocturnal) + LAMA/LABA",
        },
        connected_devices=list(_DEVICES.values()),
        clinical_diagnostics=[
            {
                "id": "PFT-101",
                "type": "Spirometry + Plethysmography + DLCO (MGC AscentConnect)",
                "performed_at": "2026-12-16T09:15:00Z",
                "ats_ers_grade": "A",
                "reference_equation": "GLI-2012",
                "summary": "Moderate-to-severe fixed airflow limitation with mild air trapping and reduced DLCO.",
                "metrics": {"FEV1_L": 1.64, "FVC_L": 3.12, "FEV1_FVC": 0.53, "TLC_pct": 112.0, "DLCO_pct": 66.0},
                "loop_pdf_ref": "loop_pdf://study-pft-101.pdf",
            },
            {
                "id": "PSG-102",
                "type": "Overnight Polysomnography (PSG)",
                "performed_at": "2026-12-10T22:00:00Z",
                "summary": "Overlap syndrome: moderate OSA (AHI 16.2/hr) with nocturnal desaturation.",
                "metrics": {"AHI": 16.2, "ODI": 14.5, "SpO2_min": 84.0},
            },
        ],
        lab_tests=[
            {
                "id": "LAB-ABG-301",
                "panel": "Arterial Blood Gas (ABG)",
                "collected_at": "2026-12-16T09:30:00Z",
                "status": "compensated respiratory acidosis",
                "values": {"pH": 7.38, "PaO2_mmHg": 68.0, "PaCO2_mmHg": 47.0, "HCO3_mEq_L": 27.4},
            },
            {
                "id": "LAB-RESP-302",
                "panel": "Sputum Culture, AAT & Biomarkers",
                "collected_at": "2026-12-16T10:00:00Z",
                "status": "completed",
                "values": {"Alpha1_Antitrypsin_mg_dL": 128.0, "Blood_Eosinophils_cells_uL": 190.0, "Sputum_Culture": "Normal flora"},
            },
        ],
        imaging_scans=[
            {
                "id": "SCAN-HRCT-401",
                "modality": "HRCT Chest",
                "performed_at": "2026-12-14T11:20:00Z",
                "dicom_study_uid": "1.2.826.0.1.3680043.8.498.7741",
                "findings": "Centrilobular emphysema; stable 6 mm right upper lobe solid nodule unchanged at 12 months.",
            }
        ],
        device_telemetry_and_studies=[
            {
                "device_id": "DEV-MGC-ASCENT",
                "display_name": "MGC AscentConnect",
                "last_ingest_at": "2026-12-16T09:18:00Z",
                "payload": "Discrete PFT values + Flow-Volume Loop PDF",
            },
            {
                "device_id": "DEV-HRCT-SCANNER",
                "display_name": "Chest CT / HRCT Scanner",
                "last_ingest_at": "2026-12-14T11:25:00Z",
                "payload": "DICOM HRCT Series",
            },
        ],
    )
}

app = FastAPI(title="PulmoCare Pulmonology Clinical Platform", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "pulmocare"}


@app.get("/api/pulmonary/devices", response_model=list[ConnectedDevice])
def list_devices(
    modality_category: ModalityCategory | None = None,
    status: DeviceStatus | None = None,
    location_code: str | None = Query(default=None),
) -> list[ConnectedDevice]:
    devices = list(_DEVICES.values())
    if modality_category is not None:
        devices = [d for d in devices if d.modality_category == modality_category]
    if status is not None:
        devices = [d for d in devices if d.status == status]
    if location_code:
        devices = [d for d in devices if d.location_code.lower() == location_code.lower()]
    return devices


@app.post("/api/pulmonary/devices/{device_id}/poll", response_model=ConnectedDevice)
def poll_device(device_id: str) -> ConnectedDevice:
    dev = _DEVICES.get(device_id)
    if not dev:
        raise HTTPException(status_code=404, detail=f"Unknown device: {device_id}")
    now = datetime.now(timezone.utc)
    updated = dev.model_copy(update={"last_seen_at": now, "last_sync_at": now, "queue_depth": 0, "status": DeviceStatus.ONLINE})
    _DEVICES[device_id] = updated
    return updated


@app.get("/api/pulmonary/patients/{patient_id}/complete", response_model=UnifiedPatientRecord)
def get_complete_patient(patient_id: str) -> UnifiedPatientRecord:
    record = _PATIENTS.get(patient_id)
    if not record:
        raise HTTPException(status_code=404, detail=f"Patient not found: {patient_id}")
    return record
