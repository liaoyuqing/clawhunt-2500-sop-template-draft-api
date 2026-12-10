from __future__ import annotations

from fastapi import FastAPI

from app.config import get_settings
from app.db import Database
from app.errors import install_error_handlers
from app.models import Base
from app.routers import sop_templates
from app.seed import seed_reference_data

DESCRIPTION = (
    "SOP template drafts and step editing for the member-space platform. "
    "Draft-only mutation, role gate, depends_on cycle detection and seq resequencing."
)


def create_app(db: Database | None = None, seed: bool | None = None) -> FastAPI:
    settings = get_settings()
    database = db or Database(settings.database_url)
    if seed is None:
        seed = settings.auto_create_schema and database.dialect == "sqlite"
    if seed:
        Base.metadata.create_all(database.engine)
        with database.session() as session:
            seed_reference_data(session)

    app = FastAPI(
        title="Member Space Platform · SOP Template Draft API",
        version="1.0.0",
        description=DESCRIPTION,
    )
    app.state.db = database
    app.state.settings = settings

    install_error_handlers(app)
    app.include_router(sop_templates.router)

    @app.get("/healthz", tags=["ops"], summary="Liveness probe")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()

