from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from pulmohub.adapters.registry import find_adapter
from pulmohub.storage import canonical_store, evidence
from pulmohub.distribution.outbox import enqueue_hl7

router = APIRouter(prefix="/api/ingest", tags=["ingest"])

class IngestPayload(BaseModel):
    device_class: str | None = None
    raw_json: dict | None = None
    raw_hl7: str | None = None
    raw_base64: str | None = None

@router.post("/")
def ingest(payload: IngestPayload):
    data = payload.model_dump()
    raw = payload.raw_json or {}
    if payload.raw_hl7:
        raw["raw_hl7"] = payload.raw_hl7
    if payload.device_class:
        raw["device_class"] = payload.device_class
    adapter = find_adapter(raw)
    if not adapter:
        raise HTTPException(400, f"No adapter for payload (device_class={payload.device_class})")
    study = adapter.to_canonical(raw)
    if payload.raw_base64:
        import base64
        path, sha = evidence.store_evidence(base64.b64decode(payload.raw_base64), study.study_type)
        study.evidence_path = path
        study.evidence_sha256 = sha
    canonical_store.save(study)
    enqueue_hl7(study)
    return {"study_id": study.study_id, "adapter": adapter.name, "observations": len(study.observations)}
