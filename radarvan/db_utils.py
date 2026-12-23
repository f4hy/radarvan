"""Database manager and the ReplayManager facade."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
import structlog

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from .db import sqlalchemy_url
from .repositories import (
    AllFilesForId,
    FileListing,
    MapRepo,
    MatchDebugData,
    MatchDetailsRepo,
    MatchRepo,
    MatchupCommentaryRepo,
    ProfileRepo,
    ReplayRepo,
    ReplayToProcess,
    StatsRepo,
    TournamentRepo,
)

logger = structlog.get_logger(__name__)


__all__ = [
    "AllFilesForId",
    "DatabaseManager",
    "FileListing",
    "MatchDebugData",
    "ReplayManager",
    "ReplayToProcess",
]


class DatabaseManager:
    def __init__(self, connection_string: str):
        """A process-wide engine and sessionmaker."""
        # Prod connections get dropped server-side; ping so the pool discards dead ones.
        self.engine = create_engine(
            sqlalchemy_url(connection_string), echo=False, pool_pre_ping=True
        )
        self.SessionLocal = sessionmaker(bind=self.engine)

    @contextmanager
    def get_session(self) -> Generator[Session]:
        """Context manager for database sessions."""
        session = self.SessionLocal()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @contextmanager
    def get_replay_manager(self, notify: bool = False) -> Generator[ReplayManager]:
        with self.get_session() as session:
            yield ReplayManager(session, notify=notify)


class ReplayManager(
    MatchRepo,
    ReplayRepo,
    MapRepo,
    StatsRepo,
    TournamentRepo,
    MatchDetailsRepo,
    ProfileRepo,
    MatchupCommentaryRepo,
):
    """Every per-entity repository in one object, for legacy callers."""
