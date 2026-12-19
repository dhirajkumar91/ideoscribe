import os

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

load_dotenv()

DATABASE_URL = URL.create(
    drivername="postgresql+psycopg",
    username=os.getenv("DB_USER"),
    password=os.getenv("DB_PASSWORD"),
    host=os.getenv("DB_HOST"),
    port=int(os.getenv("DB_PORT")),
    database=os.getenv("DB_NAME")
)

# Budgeted against PostgreSQL max_connections=100:
# assuming up to 2 API workers (25 each = 50) + execution worker (10) + checkpointer/admin headroom (<40).
engine = create_engine(
    DATABASE_URL,
    echo=False,
    pool_pre_ping=True,
    pool_size=max(5, int(os.getenv("DB_POOL_SIZE", "10"))),
    max_overflow=max(0, int(os.getenv("DB_MAX_OVERFLOW", "15"))),
    pool_timeout=max(1.0, float(os.getenv("DB_POOL_TIMEOUT", "15.0"))),
    pool_recycle=max(60, int(os.getenv("DB_POOL_RECYCLE", "1800"))),
)


def pool_status() -> dict[str, int]:
    """Return non-blocking SQLAlchemy connection pool diagnostics."""
    pool = engine.pool
    return {
        "pool_size": int(pool.size()) if hasattr(pool, "size") else 0,
        "checked_in": int(pool.checkedin()) if hasattr(pool, "checkedin") else 0,
        "checked_out": int(pool.checkedout()) if hasattr(pool, "checkedout") else 0,
        "overflow": int(pool.overflow()) if hasattr(pool, "overflow") else 0,
    }

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False
)