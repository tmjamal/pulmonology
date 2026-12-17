import os, json
from pulmohub.config import settings
from pulmohub.models.canonical import CanonicalStudy

def enqueue_hl7(study: CanonicalStudy):
    os.makedirs(settings.outbox_dir, exist_ok=True)
    path = os.path.join(settings.outbox_dir, f"{study.study_id}.json")
    with open(path, "w") as f:
        json.dump(study.model_dump(mode="json"), f, indent=2)
    return path
