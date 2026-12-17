"""Database engine, session factory and the declarative Base for all models."""
from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings

# pool_pre_ping tests a pooled connection before using it, so a Postgres
# restart doesn't cause one failed request per stale connection.
engine = create_engine(get_settings().database_url, pool_pre_ping=True)

# expire_on_commit=False: objects stay readable after commit, so endpoints can
# return them without triggering a surprise extra query.
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    """Every model inherits this; Alembic reads Base.metadata to see the tables."""


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, always closed afterwards."""
    with SessionLocal() as session:
        yield session
