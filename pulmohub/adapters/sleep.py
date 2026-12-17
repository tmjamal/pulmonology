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
