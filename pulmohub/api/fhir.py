from fastapi import APIRouter, HTTPException
from pulmohub.storage import canonical_store
from pulmohub.models.canonical import CanonicalStudy

router = APIRouter(prefix="/fhir", tags=["fhir"])

def study_to_fhir(study: CanonicalStudy) -> dict:
    obs = []
    for o in study.observations:
        obs.append({
            "resourceType": "Observation",
            "id": f"{study.study_id}-{o.loinc}",
            "status": "final",
            "code": {"coding": [{"system": "http://loinc.org", "code": o.loinc, "display": o.display}]},
            "subject": {"reference": f"Patient/{study.patient.mrn or 'unknown'}"},
            "effectiveDateTime": o.effective_time.isoformat(),
            "valueQuantity": {"value": o.value, "unit": o.unit} if o.value is not None else None,
            "valueString": o.value_string if o.value is None else None,
        })
    return {
        "resourceType": "DiagnosticReport",
        "id": study.study_id,
        "status": "final",
        "category": [{"text": study.study_type}],
        "subject": {"reference": f"Patient/{study.patient.mrn or 'unknown'}"},
        "effectiveDateTime": study.acquired_at.isoformat(),
        "result": [{"reference": f"Observation/{o['id']}"} for o in obs],
        "_observations": obs,
    }

@router.get("/DiagnosticReport/{study_id}")
def get_report(study_id: str):
    study = canonical_store.get(study_id)
    if not study:
        raise HTTPException(404, "Study not found")
    return study_to_fhir(study)

@router.get("/Observation")
def list_observations():
    out = []
    for s in canonical_store.all_studies():
        out.extend(study_to_fhir(s).get("_observations", []))
    return {"resourceType": "Bundle", "type": "collection", "entry": [{"resource": r} for r in out]}
