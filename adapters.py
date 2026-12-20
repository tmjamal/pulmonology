import hashlib
import os
import json
from typing import Dict, Any

EVIDENCE_DIR = "./evidence_store"
os.makedirs(EVIDENCE_DIR, exist_ok=True)


def save_raw_evidence(filename: str, content: bytes) -> Dict[str, str]:
    sha256 = hashlib.sha256(content).hexdigest()
    safe_name = f"{sha256[:16]}_{os.path.basename(filename)}"
    path = os.path.join(EVIDENCE_DIR, safe_name)
    if not os.path.exists(path):
        with open(path, "wb") as f:
            f.write(content)
    return {"sha256_hash": sha256, "raw_path": path}


def parse_hl7_oru(raw_text: str) -> Dict[str, Any]:
    loinc_map = {
        "19870-5": "fev1_l",
        "19868-9": "fvc_l",
        "19926-5": "fev1_fvc_ratio",
        "33452-4": "pef_l_s",
        "2708-6": "spo2_pct",
    }
    measurements = {}
    mrn = "UNKNOWN"
    for line in raw_text.splitlines():
        fields = line.split("|")
        if fields[0] == "PID" and len(fields) > 3:
            mrn = fields[3].split("^")[0]
        elif fields[0] == "OBX" and len(fields) > 5:
            code = fields[3].split("^")[0]
            if code in loinc_map:
                try:
                    measurements[loinc_map[code]] = float(fields[5])
                except ValueError:
                    pass
    return {"mrn": mrn, "measurements": measurements}


def parse_edf_header(raw_bytes: bytes) -> Dict[str, Any]:
    if len(raw_bytes) < 256:
        raise ValueError("Invalid EDF file: shorter than 256 bytes.")
    return {
        "version": raw_bytes[0:8].decode("ascii", errors="ignore").strip(),
        "patient_id": raw_bytes[8:88].decode("ascii", errors="ignore").strip(),
        "recording_id": raw_bytes[88:168].decode("ascii", errors="ignore").strip(),
        "start_date": raw_bytes[168:176].decode("ascii", errors="ignore").strip(),
        "start_time": raw_bytes[176:184].decode("ascii", errors="ignore").strip(),
        "num_records": raw_bytes[236:244].decode("ascii", errors="ignore").strip(),
        "num_signals": raw_bytes[252:256].decode("ascii", errors="ignore").strip(),
    }


def parse_device_payload(filename: str, raw_bytes: bytes) -> Dict[str, Any]:
    ext = os.path.splitext(filename.lower())[1]
    if ext == ".edf":
        return {"modality": "PSG", "edf_header": parse_edf_header(raw_bytes), "measurements": {}}
    if ext in (".hl7", ".oru"):
        parsed = parse_hl7_oru(raw_bytes.decode("utf-8", errors="replace"))
        return {"modality": "PFT", **parsed}
    if ext == ".json":
        return json.loads(raw_bytes.decode("utf-8"))
    return {"modality": "PFT", "evidence_only": True, "measurements": {}}
