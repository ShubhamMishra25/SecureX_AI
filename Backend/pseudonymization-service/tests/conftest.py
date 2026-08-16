import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.deps import get_registry
from app.core.config import settings
from app.main import app
from app.models.registry import Base


@pytest.fixture
def registry():
    from app.services.registry import EntityRegistry

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    return EntityRegistry(session_factory)


@pytest.fixture
def client(registry, monkeypatch):
    monkeypatch.setattr(settings, "database_url", "sqlite:///:memory:")
    app.dependency_overrides[get_registry] = lambda: registry
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def needs_nlp():
    pytest.importorskip("spacy")
    from app.core.config import settings
    from app.services import detection

    if not detection._load_nlp():
        pytest.skip(f"spaCy model {settings.spacy_model} not installed")
    return True


@pytest.fixture
def needs_context():
    pytest.importorskip("sentence_transformers")
    from app.core.config import settings
    from app.services import contextual

    if not contextual.get_model():
        pytest.skip(f"embedding model {settings.context_embedding_model} not installed")
    return True
