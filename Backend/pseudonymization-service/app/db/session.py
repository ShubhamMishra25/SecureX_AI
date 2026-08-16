import logging

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import settings

logger = logging.getLogger(__name__)

_engine = None
_session_factory = None


def init_engine():
    global _engine, _session_factory
    _engine = create_engine(settings.database_url, pool_pre_ping=True)
    _session_factory = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)
    logger.info("database engine ready for %s", settings.database_url.split("@")[-1])
    return _engine


def get_session_factory():
    if _session_factory is None:
        init_engine()
    return _session_factory
