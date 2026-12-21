"""Player stats, ratings, skills, balance, partitioning endpoints."""

import threading
from collections import defaultdict
from datetime import date, timedelta
from enum import Enum
from typing import Literal

from cachetools import TTLCache
from pydantic import BaseModel

from fastapi import APIRouter, Depends, HTTPException, Query

from .. import (
    create_teams,
    matches,
    player_ids,
    player_rating,
    player_skill,
    player_stats,
    player_synergy,
)
from ..api_types import (
    DiscordPlayer,
    HeadToHead,
    HeadToHeadDetail,
    PlayerGameCount,
    PlayerName,
    PlayerRatingData,
    PlayerRatingDailyChange,
    PlayerSkill,
    PlayerStats,
    PlayerSynergy,
    RatingUpset,
)
from .. import queries
from ..cache import competitive_matches
from ..queries import players as query_players
from ..queries import (
    AllGames,
    CompetitiveGames,
    UnfilteredCompetitiveGames,
    WindowedAllGames,
    WindowedCompetitiveGames,
)
from ..db_utils import ReplayManager
from ..dependencies import cache_short, get_replay_manager, get_user_repo
from ..notify import notify
from ..rate_limit import InMemoryRateLimitStore
from ..repositories import UserRepo

router = APIRouter(tags=["players"])


_TEAM_FORMATS = {"2v2", "3v3", "4v4"}


# Sorted so the OpenAPI spec (and the generated client) is stable across runs.
PlayerEnum = Enum(  # type: ignore[misc]
    "PlayerEnum", {v.upper(): v for v in sorted(player_ids.PLAYER_NAMES)}, type=str
)


class SelectedPlayers(BaseModel):
    players: list[PlayerEnum] = []


@router.get("/api/v1/players/by_discord_id/{discord_id}")
def get_player_by_discord_id(
    discord_id: str, repo: UserRepo = Depends(get_user_repo)
) -> DiscordPlayer:
    """Canonical player name claimed by a Discord account; 404 if none."""
    user = repo.get_by_discord_id(discord_id)
    if user is None or user.player_name is None:
        raise HTTPException(status_code=404, detail="No player for that Discord ID")
    return DiscordPlayer(discord_id=user.discord_id, player_name=user.player_name)


@router.get("/api/playerstats", dependencies=[Depends(cache_short)])
def get_player_stats(
    games: WindowedAllGames,
    game_format: str | None = Query(
        None,
        description=f"{queries.FORMAT_DESCRIPTION}, or {player_stats.TEAM_GAMES!r} for every format but 1v1",
    ),
) -> PlayerStats:
    """Get player stats.

    `game_format` stays a parameter here rather than coming from the corpus
    dependency: `player_stats.get_player_stats` filters per game *category*
    internally, which is finer-grained than `filter_by_format`. `months_back`
    (on `WindowedAllGames`) is optional and defaults to all-time.
    """
    return player_stats.get_player_stats(games, game_format=game_format)


@router.get("/api/player_colors/", dependencies=[Depends(cache_short)])
def get_player_colors(games: AllGames) -> dict[str, str]:
    """Each player's most common actual in-game color, keyed by player name -
    used as their primary identity color in the UI (see PlayerChip)."""
    return player_stats.most_common_colors(games)


@router.get("/api/player_game_counts/team/", dependencies=[Depends(cache_short)])
def get_player_team_game_counts(games: AllGames) -> list[PlayerGameCount]:
    """Get player names with their total team game count, sorted by count descending."""
    stats = player_stats.get_player_stats(games)
    counts = [
        PlayerGameCount(
            name=stat.player_name,
            count=sum(stat.game_counts.get(fmt, 0) for fmt in _TEAM_FORMATS),
        )
        for stat in stats.player_stats
    ]
    return sorted(counts, key=lambda x: x.count, reverse=True)


@router.get("/api/player_game_counts/", dependencies=[Depends(cache_short)])
def get_player_game_counts(games: AllGames) -> list[PlayerGameCount]:
    """Get all player names with their total game count, sorted by count descending.

    Counts games *played*: spectating is not playing, and the sibling
    ``/api/player_team_game_counts/`` already counts competitors (via
    ``player_stats.get_player_stats``), so reading every slot here made the two
    endpoints answer the same question differently.
    """
    counts: dict[str, int] = {}
    for game in games:
        for player in game.roster().competitors:
            name = player_ids.resolve_player_name(player.name, player.color)
            counts[name] = counts.get(name, 0) + 1
    return [
        PlayerGameCount(name=name, count=count)
        for name, count in sorted(counts.items(), key=lambda x: x[1], reverse=True)
    ]


@router.get("/api/player_ratings/", dependencies=[Depends(cache_short)])
def get_player_ratings(game_list: WindowedCompetitiveGames) -> PlayerRatingData:
    """Ratings, rating history and recent form for every rated player."""
    return query_players.player_ratings_payload(game_list)


@router.get("/api/player_ratings/upsets/", dependencies=[Depends(cache_short)])
def get_rating_upsets(
    game_list: CompetitiveGames,
    limit: int = Query(20, ge=1, le=200, description="Number of top upsets to return"),
    within_days: int | None = Query(
        None, ge=1, description="Only include upsets from the last N days"
    ),
    min_surprise: float = Query(
        0.0,
        ge=0.0,
        le=1.0,
        description="Only include upsets with at least this surprise (0-1)",
    ),
) -> list[RatingUpset]:
    """Upsets: games where the model's favored team lost.

    Sorted by surprise (the favorite's win-probability edge over the actual
    winner) descending. Optionally restricted to the last ``within_days`` days
    and to a ``min_surprise`` threshold; the top ``limit`` are returned.
    """
    ratings_and_counts = player_rating.compute_player_ratings(game_list)
    upsets = matches.filter_since(
        ratings_and_counts.upsets, within_days, key=lambda u: u.at_date
    )
    if min_surprise > 0.0:
        upsets = [u for u in upsets if u.surprise >= min_surprise]
    return [
        RatingUpset(
            match_id=u.match_id,
            atdate=u.at_date,
            favored_team=u.favored_team,
            favored_players=u.favored_players,
            favored_win_prob=u.favored_win_prob,
            winning_team=u.winning_team,
            winner_players=u.winner_players,
            winner_win_prob=u.winner_win_prob,
            surprise=u.surprise,
        )
        for u in upsets[:limit]
    ]


@router.get("/api/player_ratings/synergy/", dependencies=[Depends(cache_short)])
def get_player_synergy(
    game_list: UnfilteredCompetitiveGames,
    min_games_together: int = Query(
        player_synergy.DEFAULT_MIN_GAMES_TOGETHER,
        ge=1,
        description="Only return pairs that have played at least this many games together",
    ),
    game_format: Literal["2v2", "3v3", "4v4"] | None = Query(None),
) -> list[PlayerSynergy]:
    """Pair wins above pregame expectations, sorted by z. See ``SYNERGY_METHODOLOGY.md``."""
    pairs = player_synergy.compute_player_synergy(
        game_list, min_games_together=min_games_together, game_format=game_format
    )
    return [PlayerSynergy.model_validate(p) for p in pairs]


@router.get("/api/player_skills/", dependencies=[Depends(cache_short)])
def get_player_skills(game_list: CompetitiveGames) -> list[PlayerSkill]:
    """Alternative skill estimate via Whole-History Rating (Coulom 2008).

    Each player's skill is a function of time (one rating per date played) with a
    Gaussian random-walk prior on changes; team Bradley-Terry likelihood for outcomes.
    Returns each player's rating at their most recent game, mean-centered across players.
    """
    skills = player_skill.compute_player_skills(game_list)
    return [
        PlayerSkill(name=s.name, skill=s.skill, game_count=s.game_count) for s in skills
    ]


@router.get("/api/player_ratings/daily_changes/", dependencies=[Depends(cache_short)])
def get_player_rating_daily_changes(
    for_date: date,
    game_list: UnfilteredCompetitiveGames,
) -> list[PlayerRatingDailyChange]:
    """Return each player's ordinal rating change for the given date."""
    ratings_and_counts = player_rating.compute_player_ratings(game_list)
    result = []
    for name, changes in ratings_and_counts.daily_changes.items():
        for change in changes:
            if change.date == for_date:
                result.append(PlayerRatingDailyChange(name=name, delta=change.delta))
                break
    return result


@router.get("/api/player_ratings/head_to_head/", dependencies=[Depends(cache_short)])
def get_head_to_head(
    all_games: UnfilteredCompetitiveGames,
    game_format: str | None = Query(None, description=queries.FORMAT_DESCRIPTION),
) -> dict[str, dict[str, HeadToHead]]:
    """Win/loss record for every rated player against every other rated player."""
    game_list = matches.filter_by_format(all_games, game_format)

    # Rated players come from the *unfiltered* corpus on purpose: it is the same
    # argument every other ratings endpoint passes, so this shares their cached
    # derivation instead of forcing a second one per format.
    rated_players = {
        r.name for r in player_rating.compute_player_ratings(all_games).ratings
    }

    h2h: dict[str, dict[str, list[int]]] = defaultdict(
        lambda: defaultdict(lambda: [0, 0])
    )

    for game in game_list:
        teams: dict[int, list[tuple[str, bool]]] = defaultdict(list)
        for p in game.roster().participants:
            name = player_ids.resolve_player_name(p.name, p.color)
            if name not in rated_players:
                continue
            teams[p.team].append((name, p.won))

        team_list = list(teams.values())
        if len(team_list) != 2:
            continue

        for name1, won1 in team_list[0]:
            for name2, _ in team_list[1]:
                if won1:
                    h2h[name1][name2][0] += 1
                    h2h[name2][name1][1] += 1
                else:
                    h2h[name1][name2][1] += 1
                    h2h[name2][name1][0] += 1

    return {
        name: {
            opp: HeadToHead(wins=wl[0], losses=wl[1]) for opp, wl in opponents.items()
        }
        for name, opponents in h2h.items()
        if name in rated_players
    }


@router.get("/api/player_head_to_head/", dependencies=[Depends(cache_short)])
async def get_player_head_to_head(
    player1: PlayerName,
    player2: PlayerName,
    game_list: CompetitiveGames,
) -> HeadToHeadDetail:
    """Detailed head-to-head record between two players (opposite-team games only).

    Considers competitive games where both players took part on *different* teams;
    the winner of each game is the side whose team won. Aggregates the overall
    record, each player's record by the general they piloted, and the record by
    map, plus the full game list (most recent first), and the value destroyed
    between them over their most recent shared games.
    """
    return await query_players.player_head_to_head_detail(game_list, player1, player2)


# A deliberately frozen answer, which is why it is a wall clock and not a
# derivation. `create_teams.balance_teams` is @derived(on=CORPUS): it follows the
# ratings, so on its own this endpoint would re-rank the splits every time a game
# landed. Some of the group want exactly that; the rest want the teams they were
# given at the start of the evening to still be the teams an hour later. This is
# where that call gets made, in the route that makes the promise - the derivation
# underneath stays honest about tracking the corpus.
#
# Six hours covers a game night. Allow-listed in tests/test_derived_registry.py
# for the same reason routes/draft.py is: a version token cannot express "hold
# this steady until the evening is over".
_BALANCE_HOLD = timedelta(hours=6)
_balance_cache: TTLCache[frozenset[str], dict[tuple[str, ...], float]] = TTLCache(
    maxsize=64, ttl=_BALANCE_HOLD.total_seconds()
)
_balance_cache_lock = threading.Lock()


def _held_scores(
    roster: frozenset[str], replay_manager: ReplayManager
) -> dict[tuple[str, ...], float]:
    """The favoured side of every split of `roster`, frozen for the evening."""
    # One lookup, not `in` + `[]`: an entry can expire between the two, which
    # would raise KeyError on a cache that just reported a hit.
    with _balance_cache_lock:
        held = _balance_cache.get(roster)
    if held is not None:
        return held
    games = competitive_matches(replay_manager)
    scores = create_teams.balance_teams(list(games.values()), player_list=roster)
    with _balance_cache_lock:
        _balance_cache[roster] = scores
    return scores


@router.get("/api/balance_teams/")
def balance_teams(
    players: list[str] = Query(default=[]),
    replay_manager: ReplayManager = Depends(get_replay_manager),
) -> dict[str, float]:
    """Win probability for every way of splitting `players` into two teams.

    Held for six hours per roster: the same players get the same numbers back
    even if games have landed in between.
    """
    if len(players) < 4:
        return {}
    # Keyed on the *resolved* roster, so "skp" and "Skip" are one entry rather
    # than two. The raw spellings stay out of the cache and are re-applied per
    # request below, so the caller still sees the names they sent.
    resolved_to_raw = {player_ids.resolve_player_name(n): n for n in players}
    team_scores = _held_scores(frozenset(resolved_to_raw), replay_manager)
    return {
        ",".join(resolved_to_raw.get(p, p) for p in team): score
        for team, score in team_scores.items()
    }


class TeamSplit(BaseModel):
    team1: list[PlayerEnum]
    team2: list[PlayerEnum]


# One post per split per evening, however many people press the button.
_announced = InMemoryRateLimitStore()


def _split_notice(favored: list[str], other: list[str], win_prob: float) -> str:
    teams = f"{', '.join(favored)} vs {', '.join(other)}"
    advantage = (
        "none, dead even"
        if abs(win_prob - 0.5) < 0.0005
        else f"{', '.join(favored)} ({win_prob:.1%})"
    )
    return f"⚖️ Teams for tonight: {teams}\nAdvantage: {advantage}"


@router.post("/api/balance_teams/announce", status_code=204)
def announce_teams(
    split: TeamSplit, replay_manager: ReplayManager = Depends(get_replay_manager)
) -> None:
    """Post one split, with the odds `/api/balance_teams/` gave it, to the webhook."""
    team1 = sorted({p.value for p in split.team1})
    team2 = sorted({p.value for p in split.team2})
    if not team1 or len(team1) != len(team2) or set(team1) & set(team2):
        raise HTTPException(
            status_code=422, detail="Two even teams with no shared players are needed"
        )
    scores = _held_scores(frozenset(team1 + team2), replay_manager)
    favored, other = (team1, team2) if tuple(team1) in scores else (team2, team1)
    key = f"{favored} vs {other}"
    if _announced.check(key, 1, _BALANCE_HOLD.total_seconds()).allowed:
        notify(_split_notice(favored, other, scores[tuple(favored)]))


@router.get("/api/partition_teams/{team_size}")
def partition_teams(
    games: UnfilteredCompetitiveGames,
    team_size: int = 2,
    players: SelectedPlayers = Query(
        default_factory=lambda: SelectedPlayers(players=[])
    ),
) -> list[list[str]]:
    return create_teams.create_balanced_teams(
        games, player_list={str(p.value) for p in players.players}, team_size=team_size
    )
