from contextlib import asynccontextmanager
import logging
import threading

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api.routes import entities, health, resolve
from app.core.config import settings
from app.core.logging import configure_logging
from app.db.session import init_engine

logger = logging.getLogger(__name__)

_keepalive_stop = threading.Event()


def _db_keepalive(engine) -> None:
    while not _keepalive_stop.wait(20):
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception as exc:
            logger.warning("db keepalive ping failed: %s", exc)


@asynccontextmanager
async def lifespan(application: FastAPI):
    engine = init_engine()
    with engine.connect():
        pass
    _keepalive_stop.clear()
    thread = threading.Thread(target=_db_keepalive, args=(engine,), daemon=True)
    thread.start()
    from app.services import contextual, detection

    detection._load_nlp()
    if settings.context_embedding_model:
        contextual.get_model()
    yield
    _keepalive_stop.set()


def create_app() -> FastAPI:
    configure_logging(settings.log_level)
    application = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.include_router(health.router)
    application.include_router(resolve.router)
    application.include_router(entities.router)
    return application


app = create_app()


def run() -> None:
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
