from __future__ import annotations

from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Query

from cardiohub.edge_gateway.pulmonary_catalog import default_pulmonary_devices
from cardiohub.models.pulmonary import (
    ConnectedDevice,
    DeviceStatus,
    ModalityCategory,
    UnifiedPatientRecord,
)

router = APIRouter(prefix="/api/pulmonary", tags=["pulmonary"])

_DEVICES_DB: dict[str, ConnectedDevice] = {
    d.device_id: d for d in default_pulmonary_devices()
}

_SAMPLE_PATIENTS: dict[str, UnifiedPatientRecord] = {
    "PT-PULM-1001": UnifiedPatientRecord(
        patient_id="PT-PULM-1001",
        demographics={
            "full_name": "Nadia Al-Mansoor",
            "mrn": "MRN-884120",
            "age": 54,
            "sex": "F",
            "pathway": "Severe Asthma / Biologics & PFT Surveillance",
            "home_therapy": "Inhaled ICS/LABA + FeNO monitoring",
        },
        connected_devices=list(_DEVICES_DB.values()),
        clinical_diagnostics=[
            {
                "id": "DIAG-PFT-501",
                "type": "Spirometry & Diffusion (MGC AscentConnect)",
                "performed_at": "2026-12-15T10:30:00Z",
                "ats_ers_grade": "A",
                "reference_equation": "GLI-2012",
                "summary": "Moderate airflow obstruction with significant post-bronchodilator reversibility.",
                "metrics": {"FEV1_L": 1.82, "FVC_L": 2.95, "FEV1_FVC": 0.62, "DLCO_pct": 84.0},
                "loop_pdf_ref": "loop_pdf://pft-501.pdf",
            },
            {
                "id": "DIAG-PSG-204",
                "type": "Overnight Polysomnography (PSG)",
                "performed_at": "2026-12-02T22:15:00Z",
                "summary": "Mild obstructive sleep apnea (AHI 8.4/hr); no nocturnal hypoxemia.",
                "metrics": {"AHI": 8.4, "ODI": 6.1, "SpO2_min": 89.0},
            },
        ],
        lab_tests=[
            {
                "id": "LAB-ABG-901",
                "panel": "Arterial Blood Gas (ABG)",
                "collected_at": "2026-12-15T10:45:00Z",
                "status": "normal",
                "values": {"pH": 7.41, "PaO2_mmHg": 88.0, "PaCO2_mmHg": 39.0, "HCO3_mEq_L": 24.3},
            },
            {
                "id": "LAB-BIO-902",
                "panel": "Type-2 Airway Biomarkers & CBC",
                "collected_at": "2026-12-15T11:00:00Z",
                "status": "elevated",
                "values": {"FeNO_ppb": 46.0, "Blood_Eosinophils_cells_uL": 340.0, "Total_IgE_IU_mL": 215.0},
            },
        ],
        imaging_scans=[
            {
                "id": "IMG-CT-771",
                "modality": "HRCT Chest",
                "performed_at": "2026-11-28T09:15:00Z",
                "dicom_study_uid": "1.2.826.0.1.3680043.8.498.9001",
                "findings": "Mild bronchial wall thickening; no suspicious pulmonary nodules or interstitial fibrosis.",
            }
        ],
        device_telemetry_and_studies=[
            {
                "device_id": "DEV-PULM-MGC-ASCENT",
                "display_name": "MGC AscentConnect",
                "last_ingest_at": "2026-12-15T10:32:00Z",
                "payload_type": "Discrete PFT + Flow-Volume Loop PDF",
            },
            {
                "device_id": "DEV-PULM-LAB-ABG",
                "display_name": "ABG / Respiratory LIS Feed",
                "last_ingest_at": "2026-12-15T10:46:00Z",
                "payload_type": "FHIR R4 Observation Bundle",
            },
        ],
    )
}


@router.get("/devices", response_model=list[ConnectedDevice])
def list_connected_devices(
    modality_category: ModalityCategory | None = None,
    status: DeviceStatus | None = None,
    location_code: str | None = Query(default=None),
) -> list[ConnectedDevice]:
    items = list(_DEVICES_DB.values())
    if modality_category is not None:
        items = [d for d in items if d.modality_category == modality_category]
    if status is not None:
        items = [d for d in items if d.status == status]
    if location_code:
        items = [d for d in items if d.location_code.lower() == location_code.lower()]
    return items


@router.post("/devices/{device_id}/poll", response_model=ConnectedDevice)
def poll_device_now(device_id: str) -> ConnectedDevice:
    device = _DEVICES_DB.get(device_id)
    if not device:
        raise HTTPException(status_code=404, detail=f"Device not found: {device_id}")
    now = datetime.now(timezone.utc)
    updated = device.model_copy(
        update={
            "last_seen_at": now,
            "last_sync_at": now,
            "queue_depth": 0,
            "status": DeviceStatus.ONLINE,
        }
    )
    _DEVICES_DB[device_id] = updated
    return updated


@router.get("/patients/{patient_id}/complete", response_model=UnifiedPatientRecord)
def get_complete_patient_record(patient_id: str) -> UnifiedPatientRecord:
    record = _SAMPLE_PATIENTS.get(patient_id)
    if not record:
        raise HTTPException(status_code=404, detail=f"Patient not found: {patient_id}")
    return record
