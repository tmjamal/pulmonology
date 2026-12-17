import hashlib, os, datetime
from pulmohub.config import settings

def store_evidence(raw_bytes: bytes, study_type: str) -> tuple[str, str]:
    os.makedirs(settings.evidence_dir, exist_ok=True)
    sha = hashlib.sha256(raw_bytes).hexdigest()
    ts = datetime.datetime.utcnow().strftime("%Y%m%dT%H%M%S")
    path = os.path.join(settings.evidence_dir, f"{ts}_{study_type}_{sha[:8]}.bin")
    with open(path, "wb") as f:
        f.write(raw_bytes)
    return path, sha
