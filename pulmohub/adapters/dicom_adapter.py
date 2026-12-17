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
