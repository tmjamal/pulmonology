from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse

from .. import __version__
from ..config import Settings
from ..db import Database
from .. import terminology
from . import clinical, core, integration


def create_app(settings: Optional[Settings] = None, database: Optional[Database] = None) -> FastAPI:
    settings = settings or Settings()
    database = database or Database(settings.db_url)
    database.create_all()
    with database.session() as db:
        terminology.seed_defaults(db)
        db.commit()
    app = FastAPI(title="PulmoHub", version=__version__,
                  description="Pulmonology data integration and reporting. Not a certified medical device.")
    app.state.settings, app.state.database = settings, database
    for r in (core.router, clinical.router, integration.router):
        app.include_router(r, prefix="/api/v1")

    @app.get("/api/v1/health")
    def health():
        return {"status": "ok", "version": __version__}

    web = Path(__file__).resolve().parent.parent / "web" / "index.html"

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(web, headers={"Cache-Control": "no-store"}) if web.exists() else JSONResponse({"name": "PulmoHub", "docs": "/docs"})

    return app
