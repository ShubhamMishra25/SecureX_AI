import logging

from app.db.session import get_session_factory
from app.services.registry import EntityRegistry

logger = logging.getLogger(__name__)

_registry: EntityRegistry | None = None


def get_registry() -> EntityRegistry:
    global _registry
    if _registry is None:
        _registry = EntityRegistry(get_session_factory())
        logger.info("using Postgres entity registry")
    return _registry
