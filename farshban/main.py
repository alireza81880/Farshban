"""نقطهٔ ورود FastAPI: اتصال دمو، روترها و استاتیک."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session

from farshban import __version__
from farshban.config import get_settings
from farshban.connectors.demo import DemoConnector
from farshban.db import get_engine, init_db
from farshban.formulas import ensure_default_formulas
from farshban.routers import audit, catalog, demo, lab, orders, settings, sync

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """ساخت پایگاه‌داده و در حالت دمو، import اولیهٔ seed."""
    init_db()
    settings_obj = get_settings()
    with Session(get_engine()) as session:
        ensure_default_formulas(session)
        if settings_obj.demo_mode:
            DemoConnector().import_all(session)
    yield


app = FastAPI(
    title=get_settings().app_name,
    version=__version__,
    docs_url=None,
    redoc_url=None,
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.include_router(orders.router)
app.include_router(catalog.router)
app.include_router(lab.router)
app.include_router(sync.router)
app.include_router(audit.router)
app.include_router(settings.router)
app.include_router(demo.router)
