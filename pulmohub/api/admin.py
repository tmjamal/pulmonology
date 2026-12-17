from fastapi import APIRouter
from pulmohub.storage import canonical_store
from pulmohub.research.deidentify import deidentify

router = APIRouter(prefix="/api/admin", tags=["admin"])

@router.get("/studies")
def list_studies():
    return [{"study_id": s.study_id, "type": s.study_type, "status": s.status}
            for s in canonical_store.all_studies()]

@router.get("/research/export/{study_id}")
def research_export(study_id: str):
    s = canonical_store.get(study_id)
    if not s:
        return {"error": "not found"}
    return deidentify(s)
