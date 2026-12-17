from fastapi import FastAPI
from pulmohub.api import ingest, fhir, admin

app = FastAPI(title="PulmoHub", version="0.1.0")
app.include_router(ingest.router)
app.include_router(fhir.router)
app.include_router(admin.router)

@app.get("/health")
def health():
    return {"status": "ok", "service": "PulmoHub"}
