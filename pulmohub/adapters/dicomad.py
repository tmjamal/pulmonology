"""DICOM adapter: metadata for images/SR, sample data for waveform objects (DI-008, DI-009, DI-010)
plus a basic PS3.15-style de-identification (RS-009)."""
from __future__ import annotations

import hashlib
import io
from array import array
from datetime import datetime

import pydicom
from pydicom.uid import generate_uid

from .base import Adapter, AdapterError, ParsedStudy, ParsedWave, parse_date, register

IMAGE_MODALITIES = {"CT", "MR", "NM", "PT", "US", "ES", "CR", "DX", "XA", "RF", "SR", "OT", "SC"}


def _tz_minutes(v: str) -> int:
    v = (v or "").strip()
    if len(v) == 5 and v[0] in "+-":
        return (1 if v[0] == "+" else -1) * (int(v[1:3]) * 60 + int(v[3:5]))
    return 0


def read_dataset(data: bytes):
    try:
        return pydicom.dcmread(io.BytesIO(data), force=False)
    except Exception as e:
        raise AdapterError(f"not a readable DICOM file: {e}") from e


class DICOMAdapter(Adapter):
    name = "dicom"
    modalities = ["IMAGING", "WAVEFORM"]

    def sniff(self, data: bytes) -> bool:
        return len(data) > 132 and data[128:132] == b"DICM"

    def parse(self, data: bytes, **ctx) -> list[ParsedStudy]:
        ds = read_dataset(data)
        name = str(getattr(ds, "PatientName", "") or "")
        family, _, given = name.partition("^")
        study = ParsedStudy(
            adapter=self.name,
            modality="WAVEFORM" if "WaveformSequence" in ds else "IMAGING",
            patient={
                "mrn": str(getattr(ds, "PatientID", "") or "") or None, "family": family, "given": given,
                "birth_date": parse_date(str(getattr(ds, "PatientBirthDate", "") or "")),
                "sex": {"M": "male", "F": "female", "O": "other"}.get(str(getattr(ds, "PatientSex", "")), "unknown"),
            },
            accession=str(getattr(ds, "AccessionNumber", "") or "") or None,
            study_uid=str(getattr(ds, "StudyInstanceUID", "") or "") or None,
            device_serial=str(getattr(ds, "DeviceSerialNumber", "") or "") or ctx.get("device_serial"),
            device_model=str(getattr(ds, "ManufacturerModelName", "") or "") or None,
            firmware=str(getattr(ds, "SoftwareVersions", "") or "") or None,
            tz_offset_min=_tz_minutes(str(getattr(ds, "TimezoneOffsetFromUTC", "") or "")),
            meta={"dicom_modality": str(getattr(ds, "Modality", "")),
                  "sop_class_uid": str(getattr(ds, "SOPClassUID", "")),
                  "sop_instance_uid": str(getattr(ds, "SOPInstanceUID", "")),
                  "series_uid": str(getattr(ds, "SeriesInstanceUID", ""))},
        )
        d, t = str(getattr(ds, "StudyDate", "") or ""), str(getattr(ds, "StudyTime", "") or "000000")
        if len(d) == 8:
            try:
                study.acquired_local = datetime.strptime(d + t[:6].ljust(6, "0"), "%Y%m%d%H%M%S")
            except ValueError:
                pass
        if "WaveformSequence" in ds:
            study.waveforms = _waveforms(ds)
        return [study]


def _waveforms(ds) -> list[ParsedWave]:
    out: list[ParsedWave] = []
    for item in ds.WaveformSequence:
        n_ch = int(item.NumberOfWaveformChannels)
        n_s = int(item.NumberOfWaveformSamples)
        hz = float(item.SamplingFrequency)
        bits = int(item.WaveformBitsAllocated)
        interp = str(item.WaveformSampleInterpretation)
        if bits != 16 or interp not in ("SS", "US"):
            raise AdapterError(f"unsupported waveform encoding {bits}-bit {interp}")
        raw = array("h" if interp == "SS" else "H")
        raw.frombytes(bytes(item.WaveformData))
        if len(raw) != n_ch * n_s:
            raise AdapterError(f"waveform has {len(raw)} samples, header says {n_ch * n_s}")
        for c in range(n_ch):
            cd = item.ChannelDefinitionSequence[c]
            sens = float(getattr(cd, "ChannelSensitivity", 1.0))
            corr = float(getattr(cd, "ChannelSensitivityCorrectionFactor", 1.0))
            base = float(getattr(cd, "ChannelBaseline", 0.0))
            label = ""
            if "ChannelSourceSequence" in cd and len(cd.ChannelSourceSequence):
                label = str(cd.ChannelSourceSequence[0].CodeMeaning)
            unit = ""
            if "ChannelSensitivityUnitsSequence" in cd and len(cd.ChannelSensitivityUnitsSequence):
                unit = str(cd.ChannelSensitivityUnitsSequence[0].CodeValue)
            samples = array("f", ((raw[i * n_ch + c] + base) * sens * corr for i in range(n_s)))
            out.append(ParsedWave(label=label or f"ch{c}", sampling_hz=hz, samples=samples,
                                  unit=unit, declared_samples=n_s))
    return out


_REMOVE = [
    "PatientAddress", "PatientTelephoneNumbers", "OtherPatientIDs", "OtherPatientNames",
    "PatientMotherBirthName", "MilitaryRank", "InstitutionName", "InstitutionAddress",
    "ReferringPhysicianName", "PerformingPhysicianName", "OperatorsName", "PhysiciansOfRecord",
    "InstitutionalDepartmentName", "StationName", "DeviceSerialNumber", "AccessionNumber",
    "PatientBirthName", "PatientInsurancePlanCodeSequence", "RequestingPhysician",
]


def deidentify(data: bytes, pseudonym: str, date_shift_days: int = 0) -> tuple[bytes, list[str]]:
    """Return (de-identified bytes, flags). Flags list manual-review risks such as burned-in pixels."""
    ds = read_dataset(data)
    flags: list[str] = []
    ds.PatientName = pseudonym
    ds.PatientID = pseudonym
    if getattr(ds, "PatientBirthDate", ""):
        ds.PatientBirthDate = str(ds.PatientBirthDate)[:4] + "0101"
    for kw in _REMOVE:
        if kw in ds:
            delattr(ds, kw)
    ds.remove_private_tags()
    from datetime import timedelta
    for kw in ("StudyDate", "SeriesDate", "AcquisitionDate", "ContentDate"):
        v = str(getattr(ds, kw, "") or "")
        if len(v) == 8:
            d = datetime.strptime(v, "%Y%m%d") + timedelta(days=date_shift_days)
            setattr(ds, kw, d.strftime("%Y%m%d"))
    for kw in ("StudyInstanceUID", "SeriesInstanceUID", "SOPInstanceUID"):
        if kw in ds:
            seed = hashlib.sha256((pseudonym + str(getattr(ds, kw))).encode()).hexdigest()
            setattr(ds, kw, generate_uid(entropy_srcs=[seed]))
    if hasattr(ds, "file_meta") and "MediaStorageSOPInstanceUID" in ds.file_meta and "SOPInstanceUID" in ds:
        ds.file_meta.MediaStorageSOPInstanceUID = ds.SOPInstanceUID
    if str(getattr(ds, "BurnedInAnnotation", "")).upper() == "YES" or "PixelData" in ds and \
            str(getattr(ds, "Modality", "")) in ("US", "ES", "SC", "OT"):
        flags.append("possible burned-in identifiers: review pixel data manually")
    buf = io.BytesIO()
    ds.save_as(buf)
    return buf.getvalue(), flags


register(DICOMAdapter())
