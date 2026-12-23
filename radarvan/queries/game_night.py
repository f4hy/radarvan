"""Which games make up one night, shared by the recap page and the nightly job."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta

from .. import game_night, match_details, match_narrative, player_rating, utils
from ..api_types import (
    GameNightHighlight,
    GameNightRecap,
    MatchDetails,
    MatchInfo,
    MatchNarrative,
    Team,
)
from ..db_utils import DatabaseManager
from ..repositories import MatchBlurbRepo
from typing import NamedTuple


class NightGames(NamedTuple):
    """One night's games and their details, as the recap and the prompt see them."""

    # Records are only right over `counted`; the clock is only right over `played`.

    recap: GameNightRecap
    played: list[MatchInfo]
    counted: list[MatchInfo]
    details_by_id: dict[int, MatchDetails]


class NightGame(NamedTuple):
    """One game as the prompt sees it: its story, and why it doesn't count, if so."""

    narrative: MatchNarrative
    # None when the game is in the standings; otherwise why it isn't, in words
    # the model can use ("free-for-all", "comp-stomp", ...).
    uncounted: str | None


def on_night(games: list[MatchInfo], night: date) -> list[MatchInfo]:
    """This night's games in play order; `MatchInfo.date` is the game-night key."""
    return sorted(
        (game for game in games if game.date == night),
        key=lambda game: game.timestamp,
    )


def counted_on_night(competitive: list[MatchInfo], night: date) -> list[MatchInfo]:
    """The night's games that count: competitive and decided, in play order."""
    return [
        match
        for match in on_night(competitive, night)
        if match.winning_team > Team.NONE
    ]


async def details_for(
    matches: list[MatchInfo], db_manager: DatabaseManager
) -> dict[int, MatchDetails]:
    """Cached details for each match by id, without chart series; skips unparsed."""
    loaded = await match_details.load_many_match_details(
        [match.id for match in matches], db_manager, without_series=True
    )
    return {details.match_id: details for details in loaded}


async def build_night_recap(
    night: date,
    all_games: list[MatchInfo],
    competitive: list[MatchInfo],
    db_manager: DatabaseManager,
) -> NightGames:
    """The deterministic recap for one night, plus what it was built from."""
    tonight = on_night(all_games, night)
    counted = counted_on_night(competitive, night)
    # Every game, not just the counted ones: a free-for-all is still part of the story.
    details_by_id = await details_for(tonight, db_manager)
    # Ratings are @derived over the corpus and usually warm, but a cold call is
    # a full pass over every competitive game - keep it off the event loop.
    ratings = await asyncio.to_thread(player_rating.compute_player_ratings, competitive)
    recap = await asyncio.to_thread(
        game_night.build_recap,
        night,
        tonight,
        counted,
        details_by_id,
        ratings.upsets,
    )
    return NightGames(
        recap=recap, played=tonight, counted=counted, details_by_id=details_by_id
    )


def with_blurbs(
    highlights: list[GameNightHighlight], blurbs: MatchBlurbRepo
) -> list[GameNightHighlight]:
    """The match-of-the-night card, carrying its stored blurb when it has one."""
    card_ids = {
        h.match_id
        for h in highlights
        if h.kind == game_night.MATCH_OF_THE_NIGHT and h.match_id is not None
    }
    stored = blurbs.get_blurbs(card_ids)

    def attach(highlight: GameNightHighlight) -> GameNightHighlight:
        is_card = highlight.kind == game_night.MATCH_OF_THE_NIGHT
        blurb = (
            stored.get(highlight.match_id) if is_card and highlight.match_id else None
        )
        return (
            highlight
            if blurb is None
            else highlight.model_copy(update={"blurb": blurb})
        )

    return [attach(h) for h in highlights]


def uncounted_reason(match: MatchInfo) -> str:
    """Why this game is outside the standings, in words; only for uncounted games."""
    # Ask about free-for-all first: one also fails the team tests, and would read as
    # lopsided.
    composition = match.composition
    if composition is None:
        return "not parsed"
    if composition.is_ffa:
        return "free-for-all"
    if composition.is_comp_stomp:
        return "comp-stomp"
    if composition.num_computers > 1:
        return "more than one AI"
    if match.winning_team <= Team.NONE:
        return match.incomplete or "no result recorded"
    if not composition.is_balanced:
        return "uneven teams"
    if not composition.is_team_game:
        return "not a team game"
    return "not counted"


def night_narratives(night_games: NightGames) -> list[NightGame]:
    """A narrative per game, in play order, with the uncounted ones labelled."""
    # Leaving a game out would read as a break in the evening.
    counted_ids = {match.id for match in night_games.counted}
    return [
        NightGame(
            narrative=match_narrative.build_narrative(
                match, night_games.details_by_id.get(match.id)
            ),
            uncounted=None if match.id in counted_ids else uncounted_reason(match),
        )
        for match in night_games.played
    ]


def latest_closed_night(all_games: list[MatchInfo]) -> date | None:
    """The most recent finished game night; the one in progress doesn't count."""
    tonight = utils.game_night_date_of(datetime.now(UTC))
    played = [game.date for game in all_games if game.date < tonight]
    return max(played) if played else None


def closed_nights_within(all_games: list[MatchInfo], days: int) -> list[date]:
    """The finished game nights of the last `days`, newest first."""
    tonight = utils.game_night_date_of(datetime.now(UTC))
    earliest = tonight - timedelta(days=days)
    nights = {game.date for game in all_games if earliest <= game.date < tonight}
    return sorted(nights, reverse=True)
