"""SQLAlchemy database engine and session management for Edge, Primary Cloud, and Standby stores."""

from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class EdgeBase(DeclarativeBase):
    """Declarative base for local Edge Continuity tables."""


class CloudBase(DeclarativeBase):
    """Declarative base for Primary Cloud and Standby tables."""


def _configure_sqlite(engine: Engine) -> None:
    """Enable WAL mode and foreign keys for SQLite reliability on macOS/Linux."""
    if engine.url.drivername.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()


class DatabaseManager:
    """Manages isolated database engines for Edge local store, Cloud Primary, and Standby."""

    def __init__(self, edge_url: str, primary_url: str, standby_url: str) -> None:
        self.edge_engine = create_engine(
            edge_url,
            connect_args={"check_same_thread": False} if edge_url.startswith("sqlite") else {},
            future=True,
        )
        self.primary_engine = create_engine(
            primary_url,
            connect_args={"check_same_thread": False} if primary_url.startswith("sqlite") else {},
            future=True,
        )
        self.standby_engine = create_engine(
            standby_url,
            connect_args={"check_same_thread": False} if standby_url.startswith("sqlite") else {},
            future=True,
        )

        _configure_sqlite(self.edge_engine)
        _configure_sqlite(self.primary_engine)
        _configure_sqlite(self.standby_engine)

        self.EdgeSessionLocal = sessionmaker(
            bind=self.edge_engine, autocommit=False, autoflush=False, expire_on_commit=False
        )
        self.PrimarySessionLocal = sessionmaker(
            bind=self.primary_engine, autocommit=False, autoflush=False, expire_on_commit=False
        )
        self.StandbySessionLocal = sessionmaker(
            bind=self.standby_engine, autocommit=False, autoflush=False, expire_on_commit=False
        )

    def create_all(self) -> None:
        """Create schemas in Edge, Primary Cloud, and Standby databases."""
        EdgeBase.metadata.create_all(bind=self.edge_engine)
        CloudBase.metadata.create_all(bind=self.primary_engine)
        CloudBase.metadata.create_all(bind=self.standby_engine)

    @contextmanager
    def edge_session(self) -> Generator[Session, None, None]:
        session = self.EdgeSessionLocal()
        try:
            yield session
            session.commit()
        except (OSError, RuntimeError, ValueError, TypeError):
            session.rollback()
            raise
        finally:
            session.close()

    @contextmanager
    def primary_session(self) -> Generator[Session, None, None]:
        session = self.PrimarySessionLocal()
        try:
            yield session
            session.commit()
        except (OSError, RuntimeError, ValueError, TypeError):
            session.rollback()
            raise
        finally:
            session.close()

    @contextmanager
    def standby_session(self) -> Generator[Session, None, None]:
        session = self.StandbySessionLocal()
        try:
            yield session
            session.commit()
        except (OSError, RuntimeError, ValueError, TypeError):
            session.rollback()
            raise
        finally:
            session.close()

    def ping_edge(self) -> bool:
        try:
            with self.edge_engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return True
        except (OSError, RuntimeError, ValueError, TypeError):
            return False

    def ping_primary(self) -> bool:
        try:
            with self.primary_engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return True
        except (OSError, RuntimeError, ValueError, TypeError):
            return False

    def ping_standby(self) -> bool:
        try:
            with self.standby_engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return True
        except (OSError, RuntimeError, ValueError, TypeError):
            return False

    def dispose(self) -> None:
        self.edge_engine.dispose()
        self.primary_engine.dispose()
        self.standby_engine.dispose()
