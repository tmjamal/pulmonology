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
