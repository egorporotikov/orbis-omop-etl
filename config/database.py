"""SQLAlchemy engine creation."""

from sqlalchemy import URL, create_engine
from sqlalchemy.engine import Engine

from config.settings import Settings


def create_database_engine(settings: Settings) -> Engine:
    """Create a PostgreSQL engine using psycopg and safely encoded credentials."""
    url = URL.create(
        drivername="postgresql+psycopg",
        username=settings.db_user,
        password=settings.db_password,
        host=settings.db_host,
        port=settings.db_port,
        database=settings.db_name,
    )
    return create_engine(url, pool_pre_ping=True)
