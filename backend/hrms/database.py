
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from hrms.config import get_settings

DATABASE_URL = get_settings().database_url

# SQLite needs this option for connections used across normal
# application threads. It does not make sessions thread-safe.
connect_args = (
    {"check_same_thread": False, "timeout": 30}
    if DATABASE_URL.startswith("sqlite")
    else {}
)


def configure_sqlite(target_engine) -> None:
    """Make SQLite transactions take the write lock up front (``BEGIN IMMEDIATE``).

    Without this, two concurrent read-then-write transactions both read the old value
    and one fails with "database is locked" (or overwrites the other). With it the second
    transaction waits, then sees the first one's result - so balance checks are safe.
    """

    @event.listens_for(target_engine, "connect")
    def _no_implicit_begin(dbapi_connection, _record):
        dbapi_connection.isolation_level = None  # we emit BEGIN ourselves

    @event.listens_for(target_engine, "begin")
    def _begin_immediate(conn):
        conn.exec_driver_sql("BEGIN IMMEDIATE")

engine = create_engine(
    DATABASE_URL,
    connect_args=connect_args,
    pool_pre_ping=True,
    # Hosted Postgres (Neon free) closes idle connections; recycle before that happens.
    **({} if DATABASE_URL.startswith("sqlite") else {"pool_recycle": 240}),
)

if DATABASE_URL.startswith("sqlite"):
    configure_sqlite(engine)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy database models."""
    pass


def init_db() -> None:
    """Create tables for the declared models (quick start; Alembic is the schema authority)."""
    from hrms import models  # noqa: F401

    Base.metadata.create_all(bind=engine)


def get_db():
    """Provide a database session and always close it."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
