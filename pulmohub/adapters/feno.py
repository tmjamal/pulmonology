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
