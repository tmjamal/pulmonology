from pulmohub.models.canonical import CanonicalStudy

def deidentify(study: CanonicalStudy) -> dict:
    d = study.model_dump(mode="json")
    d["patient"] = {"mrn": None, "family": None, "given": None,
                    "birth_date": d["patient"].get("birth_date"),
                    "sex": d["patient"].get("sex")}
    d["device"]["serial"] = "REDACTED"
    d["evidence_path"] = None
    d["raw_payload"] = None
    return d
