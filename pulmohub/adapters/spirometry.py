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
