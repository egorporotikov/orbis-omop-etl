"""Shared SQLAlchemy engine lifecycle so one runner uses exactly one engine."""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.engine import Engine

from config.database import create_database_engine
from config.settings import Settings, load_settings


@contextmanager
def database_engine(settings: Settings | None = None) -> Iterator[Engine]:
    """Yield one engine for a whole runner and always release its pooled connections.

    Pass settings when they are already loaded; otherwise the project settings are
    resolved here. Writing is never enabled by this helper.
    """
    resolved = settings if settings is not None else load_settings()
    engine = create_database_engine(resolved)
    try:
        yield engine
    finally:
        engine.dispose()
