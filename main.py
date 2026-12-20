import io
import hashlib
from datetime import datetime, timezone

import pandas as pd
from fastapi import FastAPI, Depends, UploadFile, File, Form, HTTPException
from fastapi.responses import FileResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.orm import Session

from models import SessionLocal, Patient, Study, OriginalEvidence, AuditEvent
from qc_engine import evaluate_spirometry
from adapters import save_raw_evidence, parse_device_payload

app = FastAPI(title="PulmoHub - Pulmonology Integration Platform", version="1.0.0")
app.mount("/static", StaticFiles(directory="static"), name="static")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def log_audit(db: Session, actor: str, action: str, resource: str, details: str = ""):
    db.add(AuditEvent(actor=actor, action=action, resource=resource, details=details))
    db.commit()


class SignReportRequest(BaseModel):
    physician_name: str
    report_text: str


@app.on_event("startup")
def seed_demo_data():
    db = SessionLocal()
    if db.query(Patient).count() == 0:
        p = Patient(mrn="MRN-10042", full_name="Tariq Al-Mansoor", sex="male", birth_date="1981-05-14", height_cm=176.0)
        db.add(p)
        db.flush()
        meas = {
            "fev1_l": 2.65,
            "fvc_l": 4.25,
            "fev1_pred_l": 3.85,
            "fvc_pred_l": 4.78,
            "be_vol_ml": 75,
            "fet_s": 6.8,
            "repeatability_fev1_ml": 90,
        }
        qc = evaluate_spirometry(meas)
        meas.update(qc)
        s = Study(
            accession_number="PUL-2026-0001",
            patient_id=p.id,
            modality="SPIRO",
            device_name="ndd EasyOne Pro LAB (Adapter v1.0)",
            status="qc_reviewed",
            qc_grade=qc["qc_grade"],
            pattern=qc["pattern"],
            measurements=meas,
            waveform_data={
                "volume_l": [0.0, 0.25, 0.6, 1.1, 1.8, 2.5, 3.2, 3.8, 4.15, 4.25],
                "flow_l_s": [0.0, 6.2, 7.1, 5.4, 3.8, 2.5, 1.5, 0.7, 0.2, 0.0],
                "time_s": [0.0, 0.1, 0.2, 0.4, 0.8, 1.4, 2.2, 3.5, 5.2, 6.8],
            },
            device_interpretation="Reduced FEV1/FVC ratio consistent with airflow obstruction.",
        )
        db.add(s)
        db.commit()
    db.close()


@app.get("/")
def serve_ui():
    return FileResponse("static/index.html")


@app.get("/api/studies")
def list_studies(db: Session = Depends(get_db)):
    studies = db.query(Study).order_by(Study.created_at.desc()).all()
    return [
        {
            "id": s.id,
            "accession_number": s.accession_number,
            "mrn": s.patient.mrn,
            "patient_name": s.patient.full_name,
            "modality": s.modality,
            "device_name": s.device_name,
            "status": s.status,
            "qc_grade": s.qc_grade,
            "pattern": s.pattern,
            "measurements": s.measurements,
            "waveform_data": s.waveform_data,
            "device_interpretation": s.device_interpretation,
            "physician_report": s.physician_report,
            "signed_by": s.signed_by,
            "signed_at": s.signed_at.isoformat() if s.signed_at else None,
            "evidence_count": len(s.evidence_files),
        }
        for s in studies
    ]


@app.post("/api/ingest")
async def ingest_device_file(
    mrn: str = Form(...),
    full_name: str = Form(...),
    device_name: str = Form("Generic Edge Adapter"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    raw_bytes = await file.read()
    ev_meta = save_raw_evidence(file.filename, raw_bytes)
    parsed = parse_device_payload(file.filename, raw_bytes)

    patient = db.query(Patient).filter(Patient.mrn == mrn).first()
    if not patient:
        patient = Patient(mrn=mrn, full_name=full_name, sex="unknown", birth_date="1980-01-01")
        db.add(patient)
        db.flush()

    measurements = parsed.get("measurements", {})
    qc = evaluate_spirometry(measurements) if measurements.get("fev1_l") else {}
    if qc:
        measurements.update(qc)

    acc = f"PUL-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
    study = Study(
        accession_number=acc,
        patient_id=patient.id,
        modality=parsed.get("modality", "PFT"),
        device_name=device_name,
        status="acquired",
        qc_grade=qc.get("qc_grade"),
        pattern=qc.get("pattern"),
        measurements=measurements,
        waveform_data=parsed.get("waveform_data", {}),
        device_interpretation=parsed.get("device_interpretation", ""),
    )
    db.add(study)
    db.flush()

    db.add(OriginalEvidence(
        study_id=study.id,
        filename=file.filename,
        content_type=file.content_type or "application/octet-stream",
        sha256_hash=ev_meta["sha256_hash"],
        raw_path=ev_meta["raw_path"],
    ))
    db.commit()
    log_audit(db, "edge_gateway", "INGEST", f"Study/{study.id}", f"sha256={ev_meta['sha256_hash']}")
    return {"status": "ingested", "accession_number": acc, "sha256": ev_meta["sha256_hash"]}


@app.post("/api/studies/{study_id}/sign")
def sign_report(study_id: int, req: SignReportRequest, db: Session = Depends(get_db)):
    study = db.query(Study).filter(Study.id == study_id).first()
    if not study:
        raise HTTPException(404, "Study not found")
    if study.status == "signed":
        raise HTTPException(409, "Signed reports are immutable. Submit an addendum instead.")
    study.physician_report = req.report_text
    study.signed_by = req.physician_name
    study.signed_at = datetime.now(timezone.utc)
    study.status = "signed"
    db.commit()
    log_audit(db, req.physician_name, "SIGN", f"Study/{study.id}")
    return {"status": "signed", "signed_at": study.signed_at.isoformat()}


@app.get("/fhir/R4/DiagnosticReport/{study_id}")
def get_fhir_diagnostic_report(study_id: int, db: Session = Depends(get_db)):
    s = db.query(Study).filter(Study.id == study_id).first()
    if not s:
        raise HTTPException(404, "Study not found")
    return JSONResponse({
        "resourceType": "DiagnosticReport",
        "id": str(s.id),
        "status": "final" if s.status == "signed" else "preliminary",
        "code": {
            "coding": [{"system": "http://loinc.org", "code": "19868-9", "display": f"Pulmonology {s.modality} Panel"}]
        },
        "subject": {"reference": f"Patient/{s.patient.mrn}", "display": s.patient.full_name},
        "issued": s.signed_at.isoformat() if s.signed_at else s.created_at.isoformat(),
        "conclusion": s.physician_report or s.device_interpretation,
        "extension": [
            {"url": "https://pulmohub.org/fhir/qc-grade", "valueString": s.qc_grade or "N/A"},
            {"url": "https://pulmohub.org/fhir/pattern", "valueString": s.pattern or "N/A"},
        ],
    })


@app.get("/api/research/export")
def export_deidentified_cohort(fmt: str = "csv", db: Session = Depends(get_db)):
    rows = []
    for s in db.query(Study).all():
        pseudo_id = hashlib.sha256(s.patient.mrn.encode()).hexdigest()[:12]
        m = s.measurements or {}
        rows.append({
            "subject_pseudo_id": pseudo_id,
            "modality": s.modality,
            "qc_grade": s.qc_grade,
            "pattern": s.pattern,
            "fev1_l": m.get("fev1_l"),
            "fvc_l": m.get("fvc_l"),
            "fev1_fvc_ratio": m.get("fev1_fvc_ratio"),
            "fev1_pct_pred": m.get("fev1_pct_pred"),
            "fvc_pct_pred": m.get("fvc_pct_pred"),
        })
    df = pd.DataFrame(rows)
    log_audit(db, "research_user", "EXPORT", f"Cohort/{fmt}", f"rows={len(df)}")

    if fmt == "parquet":
        buf = io.BytesIO()
        df.to_parquet(buf, index=False)
        buf.seek(0)
        return StreamingResponse(
            buf,
            media_type="application/octet-stream",
            headers={"Content-Disposition": "attachment; filename=pulmohub_deid_cohort.parquet"},
        )
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    return StreamingResponse(
        io.BytesIO(buf.getvalue().encode("utf-8")),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=pulmohub_deid_cohort.csv"},
    )
