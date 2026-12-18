"""Shared fixtures: an in-memory database seeded at Friday 18 Dec 2026, 18:30 IST."""

from collections.abc import Iterator
from datetime import datetime

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app import clock
from app.clock import IST
from app.seed import seed_demo

DEMO_NOW = datetime(2026, 12, 18, 18, 30, tzinfo=IST)


@pytest.fixture
def fixed_now() -> Iterator[datetime]:
    clock.set_fake_now(DEMO_NOW)
    yield DEMO_NOW
    clock.set_fake_now(None)


@pytest.fixture
def engine():
    eng = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(eng)
    return eng


@pytest.fixture
def session(engine, fixed_now) -> Iterator[Session]:
    with Session(engine) as s:
        seed_demo(s, fixed_now)
        yield s


@pytest.fixture
def client(engine, session):
    """HTTP client wired to the seeded in-memory database (the app's lifespan does not run)."""
    from fastapi.testclient import TestClient

    from app.db import get_session
    from app.main import app

    def override():
        with Session(engine) as s:
            yield s

    app.dependency_overrides[get_session] = override
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def no_external_ai(monkeypatch):
    """Tests never call Sarvam or WhatsApp, even when .env has real keys."""
    from app.config import settings

    monkeypatch.setattr(settings, "DEMO_MODE", True)
    monkeypatch.setattr(settings, "WHATSAPP_TOKEN", "")
    monkeypatch.setattr(settings, "SCAN_DEMO_DELAY_SECONDS", 0)
    monkeypatch.setattr(settings, "FAKE_NOW", "")  # tests set their own clock
    monkeypatch.setattr(settings, "SAMPLE_DATA", True)  # tests run on the sample shop and sample AI results
    monkeypatch.setattr(settings, "SIMULATED_PAYMENTS", False)
