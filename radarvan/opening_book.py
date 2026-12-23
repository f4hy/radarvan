"""Clusters early build orders into named openings, per general."""
# The key is a short prefix on purpose: at 6 buildings almost every sequence is unique,
# at 4 distinct openings merge. Only for the nightly recompute.

from __future__ import annotations

import asyncio
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import NamedTuple

import structlog
from pydantic import ValidationError

from . import player_ids
from .api_types import (
    BuildOrder,
    General,
    GeneralOpeningBook,
    MatchInfo,
    Opening,
    OpeningBook,
    Statistic,
)
from .build_order import _MAX_ROWS as _BUILD_ORDER_MAX_ROWS
from .db_utils import DatabaseManager

logger = structlog.get_logger(__name__)

# Non-economy buildings kept per opening key. See module docstring for why 5.
OPENING_DEPTH = 5

# opening_key() sees at most _MAX_ROWS rows, so lowering that could silently truncate
# openings. Fail loudly instead.
if OPENING_DEPTH > _BUILD_ORDER_MAX_ROWS:
    raise AssertionError(
        "OPENING_DEPTH can't exceed build_order._MAX_ROWS - opening_key has "
        "nothing more to expand past that many collapsed rows"
    )

# An opening below this many games gets folded into "other" rather than shown
# as its own named row - a one-off build isn't a strategy anyone is playing.
MIN_GAMES_FOR_OPENING = 15

# computed_statistics rows for this feature are tagged with this prefix so the
# reader can pick them out from everything else recompute writes to that
# table (mirrors general_stats.GENERAL_VALUE_STAT_PREFIX).
OPENING_STAT_PREFIX = "__opening_book_"


@dataclass
class _Tally:
    games: int = 0
    wins: int = 0
    # Resolved player name -> games played under this (general, opening key),
    # so the busiest opening can name whoever plays it the most.
    player_games: Counter[str] = field(default_factory=Counter)


class _Row(NamedTuple):
    key: tuple[str, ...]
    tally: _Tally


def opening_key(order: BuildOrder) -> tuple[str, ...]:
    """The first OPENING_DEPTH buildings, one entry per build."""
    # Expands collapsed runs: building the same thing twice first is a different
    # opening.
    expanded: list[str] = []
    for b in order.buildings:
        if b.is_economy:
            continue
        expanded.extend([b.name] * b.count)
        if len(expanded) >= OPENING_DEPTH:
            break
    return tuple(expanded[:OPENING_DEPTH])


def _general_and_won_by_match(
    games: list[MatchInfo],
) -> dict[int, dict[str, tuple[General, bool]]]:
    """Per match, resolved player name -> (general, won)."""
    by_match: dict[int, dict[str, tuple[General, bool]]] = {}
    for g in games:
        entry = {
            player_ids.resolve_player_name(p.name, p.color): (General(p.general), p.won)
            for p in g.roster().humans
            if p.has_known_general
        }
        if entry:
            by_match[g.id] = entry
    return by_match


async def load_opening_tallies(
    games: list[MatchInfo],
    db_manager: DatabaseManager,
    max_concurrent: int = 2,
    chunk_size: int = 10,
) -> dict[tuple[General, tuple[str, ...]], _Tally]:
    """Games and wins per (general, opening key), across `games`."""
    # Lets each match's details go before loading the next, to save memory.
    from .match_details import load_match_details_threadsafe

    by_match = _general_and_won_by_match(games)
    tallies: dict[tuple[General, tuple[str, ...]], _Tally] = defaultdict(_Tally)
    semaphore = asyncio.Semaphore(max_concurrent)

    async def _bounded(match_id: int) -> None:
        players = by_match[match_id]
        async with semaphore:
            details = await asyncio.to_thread(
                load_match_details_threadsafe, match_id, db_manager
            )
        if details is None:
            return
        for name, order in details.build_orders.items():
            # build_orders is keyed by the raw in-replay name, not the
            # alias-resolved one - resolve here to join against by_match.
            resolved_name = player_ids.resolve_player_name(name)
            info = players.get(resolved_name)
            if info is None:
                continue
            general, won = info
            key = opening_key(order)
            if not key:
                continue
            tally = tallies[(general, key)]
            tally.games += 1
            if won:
                tally.wins += 1
            tally.player_games[resolved_name] += 1

    match_ids = list(by_match.keys())
    for i in range(0, len(match_ids), chunk_size):
        chunk = match_ids[i : i + chunk_size]
        await asyncio.gather(*[_bounded(mid) for mid in chunk])
    return tallies


def _opening_from_row(row: _Row) -> Opening:
    top = row.tally.player_games.most_common(1)
    top_player, top_player_games = top[0] if top else (None, 0)
    return Opening(
        buildings=list(row.key),
        game_count=row.tally.games,
        win_count=row.tally.wins,
        win_rate=row.tally.wins / row.tally.games,
        top_player=top_player,
        top_player_games=top_player_games,
    )


def build_opening_book(
    tallies: dict[tuple[General, tuple[str, ...]], _Tally], computed_at: date
) -> OpeningBook:
    """Tallies as named openings, with the rare ones rolled into "other"."""
    by_general: defaultdict[General, list[_Row]] = defaultdict(list)
    for (general, key), tally in tallies.items():
        by_general[general].append(_Row(key, tally))

    generals: list[GeneralOpeningBook] = []
    for general, rows in by_general.items():
        rows.sort(key=lambda r: -r.tally.games)
        named = [r for r in rows if r.tally.games >= MIN_GAMES_FOR_OPENING]
        other = [r for r in rows if r.tally.games < MIN_GAMES_FOR_OPENING]
        generals.append(
            GeneralOpeningBook(
                general=general,
                total_games=sum(r.tally.games for r in rows),
                openings=[_opening_from_row(r) for r in named],
                other_game_count=sum(r.tally.games for r in other),
                other_win_count=sum(r.tally.wins for r in other),
            )
        )
    generals.sort(key=lambda gb: -gb.total_games)
    return OpeningBook(
        computed_at=computed_at, min_games=MIN_GAMES_FOR_OPENING, generals=generals
    )


def opening_book_stat_rows(book: OpeningBook) -> list[Statistic]:
    """Encode as computed_statistics rows, one per general (JSON in `value`)."""
    return [
        Statistic(
            stat_name=f"{OPENING_STAT_PREFIX}{gb.general.name}",
            date_computed=book.computed_at,
            value=gb.model_dump_json(by_alias=True),
            player=str(int(gb.general)),
        )
        for gb in book.generals
    ]


def opening_book_from_computed(stats: list[Statistic]) -> OpeningBook:
    """Decode `__opening_book_*` rows back into an OpeningBook."""
    generals: list[GeneralOpeningBook] = []
    computed_at: date | None = None
    for s in stats:
        if not s.stat_name.startswith(OPENING_STAT_PREFIX) or not isinstance(
            s.value, str
        ):
            continue
        try:
            generals.append(GeneralOpeningBook.model_validate_json(s.value))
        except ValidationError:
            # Written under an older schema; skip it rather than break the whole page.
            logger.warning("failed to decode opening book row", stat_name=s.stat_name)
            continue
        computed_at = s.date_computed
    generals.sort(key=lambda gb: -gb.total_games)
    return OpeningBook(
        computed_at=computed_at or datetime.now(UTC).date(),
        min_games=MIN_GAMES_FOR_OPENING,
        generals=generals,
    )
