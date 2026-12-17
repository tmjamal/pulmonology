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
