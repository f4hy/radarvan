"""SQLAlchemy ORM models and their shared `Base`."""

from __future__ import annotations

from datetime import UTC, datetime, date
import enum
from enum import IntEnum
import re
from sqlalchemy import (
    ARRAY,
    CheckConstraint,
    Date,
    Enum,
    ForeignKey,
    Index,
    Integer,
    JSON,
    SmallInteger,
    String,
    Text,
    Float,
    DateTime,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.sql import func


def sqlalchemy_url(url: str) -> str:
    # Heroku hands out `postgres://`, and SQLAlchemy 2.1 maps a bare
    # `postgresql://` to psycopg 3 - we ship psycopg2.
    return re.sub(r"^postgres(ql)?://", "postgresql+psycopg2://", url)


def _utcnow() -> datetime:
    """Aware UTC now, for column defaults; naive columns drop the tzinfo."""
    return datetime.now(UTC)


class General(IntEnum):
    USA = 0
    AIR = 1
    LASER = 2
    SUPER = 3
    CHINA = 4
    NUKE = 5
    TANK = 6
    INFANTRY = 7
    GLA = 8
    TOXIN = 9
    STEALTH = 10
    DEMO = 11
    UNRECOGNIZED = -1


class Base(DeclarativeBase):
    pass


class ProcessingStatus(enum.Enum):
    PENDING = "pending"
    SKIPPED = "skipped"
    PARSED = "parsed"
    FAILED = "failed"


class ReplayFile(Base):
    """Original replay files from HTTP URIs"""

    __tablename__ = "replay_files"

    original_url: Mapped[str] = mapped_column(String, primary_key=True)
    s3_uri: Mapped[str] = mapped_column(String, unique=True, index=True)
    status: Mapped[ProcessingStatus] = mapped_column(
        Enum(ProcessingStatus),
        default=ProcessingStatus.PENDING,
        index=True,
    )
    player_id: Mapped[str] = mapped_column(String, index=True)
    file_hash: Mapped[str | None] = mapped_column(
        String(64), nullable=True, unique=True, index=True
    )

    # Optional uploader-supplied identifiers (set by /api/upload_replay).
    mac_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    board_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    uploader_name: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    client_version: Mapped[str | None] = mapped_column(String, nullable=True)
    source_tag: Mapped[str | None] = mapped_column(String, nullable=True)

    # Value of the X-Zulu-Build header sent to /api/upload_replay (if any).
    zulu_build: Mapped[str | None] = mapped_column(String, nullable=True)
    # True when the uploader's zulu_build started with "dev-" (a dev client).
    is_dev: Mapped[bool] = mapped_column(
        default=False, server_default="false", index=True
    )

    discovered_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    source_date: Mapped[date] = mapped_column(index=True)

    parsed_replay_json: Mapped[ParsedReplayJson | None] = relationship(
        back_populates="replay_file"
    )

    def __repr__(self) -> str:
        return f"<ReplayFile(url={self.original_url}, status={self.status})>"


class ParsedReplayJson(Base):
    """Parsed replay data stored in S3"""

    __tablename__ = "parsed_replay_json"

    json_s3_uri: Mapped[str] = mapped_column(String, primary_key=True)
    match_id: Mapped[int] = mapped_column(index=True)
    replay_file_url: Mapped[str] = mapped_column(
        ForeignKey("replay_files.original_url", ondelete="CASCADE"),
        unique=True,
    )

    num_time_stamps: Mapped[int | None] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), onupdate=func.now()
    )
    game_timestamp: Mapped[datetime] = mapped_column(DateTime)
    game_date: Mapped[date | None] = mapped_column(index=True)
    game_version: Mapped[str | None] = mapped_column(String(10))
    has_enhanced_stats: Mapped[bool | None] = mapped_column()
    is_v2: Mapped[bool | None] = mapped_column()
    # cncstats' `winMethod`; NULL for rows parsed before it was stored.
    win_method: Mapped[str | None] = mapped_column(String(32))

    replay_file: Mapped[ReplayFile] = relationship(back_populates="parsed_replay_json")
    match: Mapped[Match | None] = relationship(
        back_populates="replay_json", lazy="joined"
    )

    def __repr__(self) -> str:
        return (
            f"<ParsedReplayJson(s3_uri={self.json_s3_uri}, match_id={self.match_id})>"
        )


class Match(Base):
    __tablename__ = "matches"

    match_id: Mapped[int] = mapped_column(primary_key=True)
    json_s3_uri: Mapped[str] = mapped_column(
        ForeignKey("parsed_replay_json.json_s3_uri", ondelete="CASCADE"), index=True
    )
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    map: Mapped[str] = mapped_column(String(100))
    winning_team_id: Mapped[int | None] = mapped_column(SmallInteger)
    duration_minutes: Mapped[float] = mapped_column(Float)
    filename: Mapped[str] = mapped_column(String(255))
    incomplete: Mapped[str | None] = mapped_column(String, default=None)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), onupdate=func.now()
    )
    game_version: Mapped[str | None] = mapped_column(String(10))
    # Mirrors ReplayFile.is_dev: True when sourced from a "dev-" zulu build.
    is_dev: Mapped[bool] = mapped_column(
        default=False, server_default="false", index=True
    )

    __table_args__ = (
        CheckConstraint("duration_minutes >= 0", name="check_duration_positive"),
        Index("idx_matches_timestamp", "timestamp"),
        Index("idx_matches_map", "map"),
        Index("idx_matches_winning_team", "winning_team_id"),
    )

    replay_json: Mapped[ParsedReplayJson | None] = relationship(back_populates="match")
    players: Mapped[list[MatchPlayer]] = relationship(
        back_populates="match",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    composition: Mapped[MatchCompostion | None] = relationship(back_populates="match")

    def __repr__(self) -> str:
        return (
            f"<Match(match_id=`{self.match_id}` game_version=`{self.game_version}` \n"
            f"`winner={self.winning_team_id}`\n"
            f" updated_at=`{self.updated_at}` created_at=`{self.created_at}` players=\n{self.players})>"
        )


# A row's identity within its match, for lining stored rows up with parsed players in
# any order.
PlayerKey = tuple[str, str, int, int]


class MatchPlayer(Base):
    __tablename__ = "match_players"

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(
        ForeignKey("matches.match_id", ondelete="CASCADE")
    )
    player_name: Mapped[str] = mapped_column(String(100))
    general_id: Mapped[int] = mapped_column(SmallInteger)
    team_id: Mapped[int] = mapped_column(SmallInteger)
    color: Mapped[str] = mapped_column(String(20))
    is_winner: Mapped[bool] = mapped_column()
    starting_position: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    # player_role.PlayerRole. Nullable for rows written before the column
    # existed; readers fall back to a name-based guess until the backfill
    # completes, after which this can be tightened to NOT NULL.
    role: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)

    __table_args__ = (
        Index("idx_match_players_match", "match_id"),
        Index("idx_match_players_player", "player_name"),
    )

    match: Mapped[Match] = relationship(back_populates="players")

    def __repr__(self) -> str:
        return f"<{self.player_name}[{General(self.general_id).name}] team={self.team_id} {'W🏆' if self.is_winner else 'L❌'}>\n"


class WinnerOverride(Base):
    __tablename__ = "winner_overrides"

    match_id: Mapped[int] = mapped_column(primary_key=True)
    winning_team_id: Mapped[int | None] = mapped_column(SmallInteger)
    incomplete: Mapped[str | None] = mapped_column(String, default=None)


class TournamentReport(Base):
    __tablename__ = "tournament_reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)

    stats: Mapped[list[TournamentStat]] = relationship(
        back_populates="tournament_report", cascade="all, delete-orphan"
    )


class TournamentStat(Base):
    __tablename__ = "tournament_stats"

    id: Mapped[int] = mapped_column(primary_key=True)
    stat_name: Mapped[str] = mapped_column(String)
    value_float: Mapped[float | None] = mapped_column(Float)
    value_str: Mapped[str | None] = mapped_column(String)
    player: Mapped[str | None] = mapped_column(String)
    match_id: Mapped[int | None] = mapped_column()
    date_computed: Mapped[date | None] = mapped_column()

    tournament_report_id: Mapped[int] = mapped_column(
        ForeignKey("tournament_reports.id")
    )
    tournament_report: Mapped[TournamentReport] = relationship(back_populates="stats")


class Tournament(Base):
    """A tournament's durable identity, which every tournament game hangs off."""

    # Separate from BracketTournament, whose reset deletes its row and everything under
    # it.

    __tablename__ = "tournaments"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    # "2v2_round_robin" | "1v1_double_elim" - see tournament_membership.py,
    # which switches detection strategy on this.
    format: Mapped[str] = mapped_column(String(32))
    start_date: Mapped[date | None] = mapped_column(nullable=True)
    end_date: Mapped[date | None] = mapped_column(nullable=True)
    # "upcoming" | "active" | "complete"
    status: Mapped[str] = mapped_column(String(16), default="active")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    games: Mapped[list[TournamentGame]] = relationship(
        back_populates="tournament", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Tournament {self.slug} ({self.format})>"


class TournamentGame(Base):
    """A played match that counted toward a tournament."""

    # `match_id` has no foreign key on purpose: a reparse deletes and re-inserts the
    # Match, which would cascade to curated links. Readers skip ids with no match.
    # `stage` and `round_name` are copied so they outlive a bracket reset. The detector
    # must never overwrite a "manual" `source`.

    __tablename__ = "tournament_games"

    id: Mapped[int] = mapped_column(primary_key=True)
    tournament_id: Mapped[int] = mapped_column(
        ForeignKey("tournaments.id", ondelete="CASCADE")
    )
    match_id: Mapped[int] = mapped_column(index=True)
    stage: Mapped[str | None] = mapped_column(String(16), nullable=True)
    round_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    series_index: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    source: Mapped[str] = mapped_column(String(8), default="auto")
    # A tombstone for a match that doesn't count (a warmup, a replayed game). Deleting
    # the row wouldn't do: the detector would recreate it.
    excluded: Mapped[bool] = mapped_column(
        default=False, server_default="false", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        Index(
            "uq_tournament_games_tournament_match",
            "tournament_id",
            "match_id",
            unique=True,
        ),
        CheckConstraint("source in ('auto', 'manual')", name="check_link_source"),
    )

    tournament: Mapped[Tournament] = relationship(back_populates="games")

    def __repr__(self) -> str:
        return f"<TournamentGame match={self.match_id} stage={self.stage}>"


class ComputedStatistic(Base):
    """A single statistic computed in bulk and persisted for fast serving."""

    __tablename__ = "computed_statistics"

    id: Mapped[int] = mapped_column(primary_key=True)
    stat_name: Mapped[str] = mapped_column(String)
    value_float: Mapped[float | None] = mapped_column(Float)
    value_str: Mapped[str | None] = mapped_column(String)
    player: Mapped[str | None] = mapped_column(String)
    match_id: Mapped[int | None] = mapped_column()
    date_computed: Mapped[date] = mapped_column(index=True)


# The "compostion" typo is in the production table name; fixing it needs a migration.
class MatchCompostion(Base):
    __tablename__ = "match_compostion"

    match_id: Mapped[int] = mapped_column(
        ForeignKey("matches.match_id", ondelete="CASCADE"), primary_key=True
    )
    category: Mapped[str | None] = mapped_column(String)
    is_comp_stomp: Mapped[bool | None] = mapped_column()
    is_ffa: Mapped[bool | None] = mapped_column()
    num_teams: Mapped[int | None] = mapped_column()
    team_sizes: Mapped[list[int] | None] = mapped_column(ARRAY(Integer))
    total_players: Mapped[int | None] = mapped_column()
    num_humans: Mapped[int | None] = mapped_column()
    num_computers: Mapped[int | None] = mapped_column()
    is_balanced: Mapped[bool | None] = mapped_column()
    is_1v1: Mapped[bool | None] = mapped_column()
    is_team_game: Mapped[bool | None] = mapped_column()

    match: Mapped[Match] = relationship(back_populates="composition")


class MatchDetailsCache(Base):
    """Durable, versioned cache of the MatchDetails wire shape."""

    # A read trusts only rows at the current DETAILS_VERSION. A reparse must delete the
    # row, since the version doesn't change.

    __tablename__ = "match_details_cache"

    match_id: Mapped[int] = mapped_column(primary_key=True)
    version: Mapped[str] = mapped_column(String(64), index=True)
    data: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    def __repr__(self) -> str:
        return f"<MatchDetailsCache(match_id={self.match_id}, version={self.version})>"


class PlayerProfileCache(Base):
    """Durable, versioned deep stats, one row per profiled player."""

    # Always recomputed as a whole batch, because percentiles are relative to it.

    __tablename__ = "player_profiles"

    player: Mapped[str] = mapped_column(String, primary_key=True)
    version: Mapped[str] = mapped_column(String(64), index=True)
    data: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    def __repr__(self) -> str:
        return f"<PlayerProfileCache(player={self.player}, version={self.version})>"


class MatchupCommentaryCache(Base):
    """AI pre-game commentary, keyed on (player1, player2, round_name)."""

    # Each row is a billed call, so there is no version: delete rows to regenerate.

    __tablename__ = "matchup_commentary_cache"

    player1: Mapped[str] = mapped_column(String, primary_key=True)
    player2: Mapped[str] = mapped_column(String, primary_key=True)
    round_name: Mapped[str] = mapped_column(String, primary_key=True)
    commentary: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(String, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    def __repr__(self) -> str:
        return (
            f"<MatchupCommentaryCache(player1={self.player1!r}, "
            f"player2={self.player2!r}, round_name={self.round_name!r})>"
        )


class BracketSummaryCache(Base):
    """AI recap of one bracket set, keyed on the durable (tournament_id, stage)."""

    # Each row is a billed call, so there is no version: delete rows, or force_refresh.

    __tablename__ = "bracket_summary_cache"

    tournament_id: Mapped[int] = mapped_column(
        ForeignKey("tournaments.id", ondelete="CASCADE"), primary_key=True
    )
    stage: Mapped[str] = mapped_column(String(16), primary_key=True)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(String, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    def __repr__(self) -> str:
        return (
            f"<BracketSummaryCache(tournament_id={self.tournament_id}, "
            f"stage={self.stage!r})>"
        )


class User(Base):
    """A community member logged in through Discord."""

    # `player_name` is the in-game name they claim: NULL until picked, and unique.

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    discord_id: Mapped[str] = mapped_column(String, unique=True)
    discord_username: Mapped[str] = mapped_column(String)
    discord_avatar: Mapped[str | None] = mapped_column(String, nullable=True)
    player_name: Mapped[str | None] = mapped_column(String, unique=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), onupdate=func.now()
    )

    def __repr__(self) -> str:
        return (
            f"<User(id={self.id}, discord_id={self.discord_id}, "
            f"player_name={self.player_name})>"
        )


class PushSubscription(Base):
    """A browser that gets announcements as push notifications; tied to no account."""

    __tablename__ = "push_subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    endpoint: Mapped[str] = mapped_column(String, unique=True)
    p256dh: Mapped[str] = mapped_column(String)
    auth: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class MapVote(Base):
    """A user's vote or veto for one map at one player count; never both."""

    # The limit on each is enforced in the repository.

    __tablename__ = "map_votes"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    player_count: Mapped[int] = mapped_column(SmallInteger, index=True)
    map_name: Mapped[str] = mapped_column(String)
    choice: Mapped[str] = mapped_column(String(8))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint("choice in ('vote', 'veto')", name="check_vote_choice"),
        Index(
            "uq_map_votes_user_count_map",
            "user_id",
            "player_count",
            "map_name",
            unique=True,
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<MapVote(user_id={self.user_id}, player_count={self.player_count}, "
            f"map_name={self.map_name!r}, choice={self.choice})>"
        )


class MapData(Base):
    """Parsed map geometry data keyed by map name."""

    __tablename__ = "map_data"

    map_name: Mapped[str] = mapped_column(String, primary_key=True)
    data: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    # Map CRC as uppercase hex ("5BB89B36"), matching the replay header's MapCRC.
    crc: Mapped[str | None] = mapped_column(String, nullable=True)
    # When set, cncstats has this map, so the next push skips it.
    cncstats_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # SHA-256 of the `mapparse` binary that produced `data`; NULL if unknown. A mismatch
    # with the current binary means the row needs `POST /api/reparse_maps`.
    mapparse_bin_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class BracketTournament(Base):
    """The one current 1v1 bracket: seeding and results only."""

    # The shape lives in bracket.py. A reset deletes this row and cascades.

    __tablename__ = "bracket_tournaments"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # When non-admins can see the players and matchups. NULL = already revealed.
    # Compared against the server clock, never the client's.
    reveal_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Nullable: the bracket works without one. Nothing cascades from here, because the
    # tournament must outlive a bracket reset.
    tournament_id: Mapped[int | None] = mapped_column(
        ForeignKey("tournaments.id"), nullable=True
    )

    players: Mapped[list[BracketPlayer]] = relationship(
        back_populates="tournament", cascade="all, delete-orphan"
    )
    match_states: Mapped[list[BracketMatchState]] = relationship(
        back_populates="tournament", cascade="all, delete-orphan"
    )


class BracketPlayer(Base):
    """One seeded entrant in the current bracket tournament."""

    __tablename__ = "bracket_players"

    id: Mapped[int] = mapped_column(primary_key=True)
    tournament_id: Mapped[int] = mapped_column(
        ForeignKey("bracket_tournaments.id", ondelete="CASCADE")
    )
    seed: Mapped[int] = mapped_column(SmallInteger)
    player_name: Mapped[str] = mapped_column(String(100))

    __table_args__ = (
        Index(
            "uq_bracket_players_tournament_seed",
            "tournament_id",
            "seed",
            unique=True,
        ),
    )

    tournament: Mapped[BracketTournament] = relationship(back_populates="players")


class BracketMatchState(Base):
    """What an admin entered for one bracket match (date, best-of, score)."""

    __tablename__ = "bracket_match_state"

    tournament_id: Mapped[int] = mapped_column(
        ForeignKey("bracket_tournaments.id", ondelete="CASCADE"), primary_key=True
    )
    match_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    # An admin-set instant the match is expected to be played, independent of
    # whether it's actually been played yet (see best_of/score_a/score_b
    # below) - same idiom as BracketTournament.reveal_at.
    scheduled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    best_of: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    score_a: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    score_b: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    # The Discord event mirroring `scheduled_at`, so a reschedule updates it.
    discord_event_id: Mapped[str | None] = mapped_column(String(32), nullable=True)

    tournament: Mapped[BracketTournament] = relationship(back_populates="match_states")


class BracketPrediction(Base):
    """A user's guess at who wins a match; cascades away with the bracket."""

    __tablename__ = "bracket_predictions"

    id: Mapped[int] = mapped_column(primary_key=True)
    tournament_id: Mapped[int] = mapped_column(
        ForeignKey("bracket_tournaments.id", ondelete="CASCADE")
    )
    match_id: Mapped[str] = mapped_column(String(16))
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    predicted_winner: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), onupdate=func.now()
    )

    __table_args__ = (
        Index(
            "uq_bracket_predictions_tournament_match_user",
            "tournament_id",
            "match_id",
            "user_id",
            unique=True,
        ),
    )


class GameNightSummaryCache(Base):
    """The nightly LLM recap, keyed on `utils.game_night_date` (5am ET rollover)."""

    # Only the nightly job writes it; reads never generate. `match_count` shows whether
    # the night has gained games since.

    __tablename__ = "game_night_summary_cache"

    night_date: Mapped[date] = mapped_column(Date, primary_key=True)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(String, nullable=False)
    match_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    def __repr__(self) -> str:
        return (
            f"<GameNightSummaryCache(night_date={self.night_date!r}, "
            f"match_count={self.match_count!r})>"
        )


class MatchBlurbCache(Base):
    """LLM caption for one match; written by the nightly job / ops endpoint, never on read."""

    __tablename__ = "match_blurb_cache"

    match_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    blurb: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(String, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    def __repr__(self) -> str:
        return f"<MatchBlurbCache(match_id={self.match_id!r})>"


class NetstatsStatus(enum.StrEnum):
    OK = "ok"
    NO_LOGS = "no_logs"  # cncstats had none (yet)
    PARSE_ERROR = "parse_error"


class MatchNetstatsRow(Base):
    """Client-log netstats for one match; written only by the netstats job."""

    __tablename__ = "match_netstats"

    match_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)  # NetstatsStatus
    parser_version: Mapped[int] = mapped_column(Integer, nullable=False)
    # A serialized `NetstatsSummary`; NULL unless status is "ok".
    summary: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    def __repr__(self) -> str:
        return f"<MatchNetstatsRow(match_id={self.match_id!r}, status={self.status!r})>"
