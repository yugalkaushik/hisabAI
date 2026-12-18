"""Database engine and sessions. SQLite, one file, one merchant."""

from collections.abc import Iterator

from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

from app import models  # noqa: F401  (registers tables on SQLModel.metadata)
from app.config import settings


def make_engine(url: str) -> Engine:
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, connect_args=connect_args)


engine = make_engine(settings.DATABASE_URL)


def init_db(target: Engine | None = None) -> None:
    SQLModel.metadata.create_all(target or engine)


def reset_db(target: Engine | None = None) -> None:
    """Drop and recreate every table."""
    eng = target or engine
    SQLModel.metadata.drop_all(eng)
    SQLModel.metadata.create_all(eng)


def get_session() -> Iterator[Session]:
    """FastAPI dependency."""
    with Session(engine) as session:
        yield session
