"""Corpus selection: which games a request is about."""
# Use the `Annotated` aliases in handlers and the plain functions elsewhere. A
# dependency always runs, so a handler that can return early should call the plain
# function.

from typing import Annotated

from fastapi import Depends, Query

from .. import matches
from ..api_types import MatchInfo
from ..cache import competitive_matches, sorted_deduped_matches
from ..db_utils import ReplayManager
from ..dependencies import get_replay_manager

# One wording for the generated client. 1v1 is accepted.
FORMAT_DESCRIPTION = "Filter by game format: 1v1, 2v2, 3v3, 4v4"
MONTHS_BACK_DESCRIPTION = "Only use matches from the last N months"


def _narrow(
    games: list[MatchInfo], game_format: str | None, months_back: int | None
) -> list[MatchInfo]:
    return matches.filter_by_months_back(
        matches.filter_by_format(games, game_format), months_back
    )


def competitive_games(
    replay_manager: ReplayManager,
    *,
    game_format: str | None = None,
    months_back: int | None = None,
) -> list[MatchInfo]:
    """The rated corpus: complete, balanced, known players, no comp-stomps."""
    return _narrow(
        list(competitive_matches(replay_manager).values()), game_format, months_back
    )


def all_games(
    replay_manager: ReplayManager,
    *,
    game_format: str | None = None,
    months_back: int | None = None,
) -> list[MatchInfo]:
    """Every deduplicated match except dev builds, for counts and listings."""
    # `sorted_deduped_matches` keeps dev matches, for the raw match browser.
    return _narrow(
        [m for m in sorted_deduped_matches(replay_manager).values() if not m.is_dev],
        game_format,
        months_back,
    )


def _competitive_dep(
    game_format: str | None = Query(None, description=FORMAT_DESCRIPTION),
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> list[MatchInfo]:
    return competitive_games(replay_manager, game_format=game_format)


def _competitive_windowed_dep(
    game_format: str | None = Query(None, description=FORMAT_DESCRIPTION),
    months_back: int | None = Query(None, ge=1, description=MONTHS_BACK_DESCRIPTION),
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> list[MatchInfo]:
    return competitive_games(
        replay_manager, game_format=game_format, months_back=months_back
    )


def _all_competitive_dep(
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> list[MatchInfo]:
    return competitive_games(replay_manager)


def _all_games_dep(
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> list[MatchInfo]:
    return all_games(replay_manager)


def _all_games_windowed_dep(
    months_back: int | None = Query(None, ge=1, description=MONTHS_BACK_DESCRIPTION),
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> list[MatchInfo]:
    # No game_format here on purpose: player_stats.get_player_stats filters by
    # category internally (see its route's docstring), finer-grained than
    # filter_by_format.
    return all_games(replay_manager, months_back=months_back)


# The corpus a handler declares it needs. The `game_format` query parameter comes
# with the dependency, so a route that takes `CompetitiveGames` advertises it in
# the OpenAPI spec without restating it.
CompetitiveGames = Annotated[list[MatchInfo], Depends(_competitive_dep)]
WindowedCompetitiveGames = Annotated[
    list[MatchInfo], Depends(_competitive_windowed_dep)
]
UnfilteredCompetitiveGames = Annotated[list[MatchInfo], Depends(_all_competitive_dep)]
AllGames = Annotated[list[MatchInfo], Depends(_all_games_dep)]
WindowedAllGames = Annotated[list[MatchInfo], Depends(_all_games_windowed_dep)]
