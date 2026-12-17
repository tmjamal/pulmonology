from pulmohub.models.canonical import CanonicalStudy
from datetime import datetime

def build_oru(study: CanonicalStudy) -> str:
    ts = datetime.utcnow().strftime("%Y%m%d%H%M%S")
    msh = f"MSH|^~\\&|PULMOHUB|HOSPITAL|HIS|HOSPITAL|{ts}||ORU^R01|{study.study_id}|P|2.5.1"
    pid = f"PID|1||{study.patient.mrn or ''}||{study.patient.family or ''}^{study.patient.given or ''}||{study.patient.birth_date or ''}|{study.patient.sex or ''}"
    obr = f"OBR|1||{study.study_id}|{study.study_type}|||{ts}"
    obx_lines = []
    for i, o in enumerate(study.observations, 1):
        val = o.value if o.value is not None else (o.value_string or "")
        obx_lines.append(f"OBX|{i}|NM|{o.loinc}^{o.display}||{val}|{o.unit or ''}|||||F")
    return "\r".join([msh, pid, obr, *obx_lines])
