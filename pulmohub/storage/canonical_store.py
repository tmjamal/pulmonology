from pulmohub.models.canonical import CanonicalStudy

STORE: dict[str, CanonicalStudy] = {}

def save(study: CanonicalStudy) -> CanonicalStudy:
    STORE[study.study_id] = study
    return study

def get(study_id: str) -> CanonicalStudy | None:
    return STORE.get(study_id)

def all_studies() -> list[CanonicalStudy]:
    return list(STORE.values())
