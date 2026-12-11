from sqlalchemy import text

from config.database import create_database_engine
from config.settings import load_settings

# Load configuration from .env
settings = load_settings()

# Create PostgreSQL connection
engine = create_database_engine(settings)

try:
    with engine.connect() as conn:

        # Test database connection
        result = conn.execute(
            text("SELECT current_database(), current_user")
        )
        print("DATABASE:", result.fetchone())

        # Check ORBIS patients
        result = conn.execute(
            text("SELECT COUNT(*) FROM orbis.patient")
        )
        print("ORBIS PATIENT:", result.scalar())

        # Check ORBIS visits
        result = conn.execute(
            text("SELECT COUNT(*) FROM orbis.fall")
        )
        print("ORBIS FALL:", result.scalar())

    print("ORBIS CONNECTION SUCCESSFUL!")

except Exception as e:
    print("CONNECTION FAILED:")
    print(e)

finally:
    engine.dispose()