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
