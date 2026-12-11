import os
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

load_dotenv()

url = URL.create(
    drivername="postgresql+psycopg",
    username=os.getenv("DB_USER"),
    password=os.getenv("DB_PASSWORD"),
    host=os.getenv("DB_HOST"),
    port=int(os.getenv("DB_PORT", "54321")),
    database=os.getenv("DB_NAME"),
)

engine = create_engine(
    url,
    connect_args={"connect_timeout": 5}
)

try:
    with engine.connect() as conn:
        result = conn.execute(
            text("SELECT current_database(), current_user")
        )

        print("CONNECTED SUCCESSFULLY!")
        print(result.fetchone())

except Exception as e:
    print("CONNECTION FAILED:")
    print(e)