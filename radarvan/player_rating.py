"""OpenSkill (Plackett-Luce) ratings from match history, with changes and upsets."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import NamedTuple
from openskill.models import PlackettLuce, PlackettLuceRating
from collections import Counter, defaultdict
from . import player_ids
from . import game_composition
from .derived import CORPUS, derived
from radarvan.api_types import (
    MatchInfo,
)
from datetime import date, datetime
import structlog

logger = structlog.get_logger(__name__)


NON_COMPETITIVE: set[str] = {"EasyArmy", "MediumArmy"}

MIN_GAMES = 45

# Static and low - what we assume about someone we've barely seen play. See
# CLAUDE.md's rating section for why this and GUEST_INITIAL_MU are both flat
# constants rather than computed.
NEWCOMER_PRIOR_MU = 3.0
NEWCOMER_PRIOR_SIGMA = 16.0  # wide: "never seen you play" is a broad claim

# When a game has any CPU player, scale down how far each player's rating moves
# (both mu and sigma). 1.0 = full movement, 0.0 = no movement. CPU games still
# count, just with diminished weight.
CPU_GAME_RATING_SCALE = 0.1


# Strong visitors with too few games to prove it. A deliberately high *starting* mu that
# real games then move. Delete an entry to hand the player back to the model.
GUEST_INITIAL_MU: dict[str, float] = {
    "Excal": 51.0,
    "Marakar": 50.0,
    "Domi": 45.0,
}

# Players who joined partway, seeded at their estimated skill when they entered.
PLAYER_INITIAL_MU: dict[str, float] = {
    "Modus": 35.0,
    "Gorn": 30.0,
    "OneThree111": 24.0,
    "Syn": 10.0,
    "STM": 10.0,
    "EnragedFerret": -1.5,
}


def is_guest_name(name: str) -> bool:
    return name in GUEST_INITIAL_MU


# A guest's starting sigma: tight, because ordinal is mu - 3*sigma.
GUEST_SIGMA = 2.5


@dataclass(slots=True)
class NamedRating:
    """Wrapper around PlackettLuceRating where name is guaranteed to be str."""

    name: str
    mu: float
    sigma: float
    at_date: date | None = None
    at: datetime | None = None

    def ordinal(self) -> float:
        return self.mu - 3 * self.sigma

    def to_rating(self, model: PlackettLuce) -> PlackettLuceRating:
        return model.rating(name=self.name, mu=self.mu, sigma=self.sigma)


def _seeded(name: str, table: dict[str, float], sigma: float) -> NamedRating:
    return NamedRating(name=name, mu=table[name], sigma=sigma)


def initialize_player(name: str, model: PlackettLuce) -> NamedRating:
    r = model.rating(name=name)
    known_players = player_ids.HUMAN_NAMES
    if name in NON_COMPETITIVE:
        return NamedRating(name=name, mu=0.5, sigma=r.sigma / 2.0)
    if player_ids.is_cpu_name(name):
        return NamedRating(name=name, mu=r.mu / 2.0, sigma=r.sigma / 2.0)
    if is_guest_name(name):
        return _seeded(name, GUEST_INITIAL_MU, GUEST_SIGMA)
    if name in PLAYER_INITIAL_MU:
        return _seeded(name, PLAYER_INITIAL_MU, r.sigma)
    if name in known_players:
        return NamedRating(name=name, mu=r.mu, sigma=r.sigma)
    return NamedRating(name=name, mu=r.mu, sigma=r.sigma * 8)


@lru_cache(maxsize=1)
def get_model() -> PlackettLuce:
    # A nullary constant, not a derivation: nothing versions or invalidates it,
    # so lru_cache(1) rather than the registry's dependency token + lock.
    return PlackettLuce(beta=(25.0 / 4.0))


@dataclass(slots=True)
class RatingDailyChange:
    date: date
    delta: float


@dataclass(slots=True)
class RatingMatchChange:
    match_id: int
    delta: float
    at_date: date


# Performance noise for *displayed* probabilities only; get_model()'s beta drives
# rate(), and moving that would move every rating. Fitted by maximum likelihood over the
# corpus. The fit is flat and stable, so it is a constant.
DISPLAY_BETA = 7.8


def displayed_win_probs(
    teams: list[list[PlackettLuceRating]], beta: float = DISPLAY_BETA
) -> list[float]:
    """Calibrated P(win) per team, for probabilities we show people."""
    # `predict_win` is overconfident, more so with bigger teams: its numerator grows
    # with team size and its noise term doesn't. This scales the noise by beta^2 *
    # (n_A^2 + n_B^2), which calibrates every format. The favourite never changes. Two
    # teams only. See ml/model_design.md.
    if len(teams) != 2:
        raise ValueError(f"expected exactly 2 teams, got {len(teams)}")

    def summed(team: list[PlackettLuceRating]) -> tuple[float, float, int]:
        return (
            sum(r.mu for r in team),
            sum(r.sigma**2 for r in team),
            len(team),
        )

    (mu_a, var_a, n_a), (mu_b, var_b, n_b) = (summed(t) for t in teams)
    spread = math.sqrt(beta**2 * (n_a**2 + n_b**2) + var_a + var_b)
    p_a = 0.5 * (1.0 + math.erf((mu_a - mu_b) / (spread * math.sqrt(2.0))))
    return [p_a, 1.0 - p_a]


@dataclass(slots=True)
class GameUpset:
    """A game the favored team lost; the probability is `displayed_win_probs`."""

    match_id: int
    at_date: date
    favored_team: int
    favored_win_prob: float
    favored_players: list[str]
    winning_team: int
    winner_win_prob: float
    winner_players: list[str]

    @property
    def surprise(self) -> float:
        """How lopsided the upset was: favorite's edge over the actual winner."""
        return self.favored_win_prob - self.winner_win_prob


def _leaderboard(
    ratings: dict[str, NamedRating], game_counts: dict[str, int]
) -> list[NamedRating]:
    """Players over MIN_GAMES, best first, plus guests however few their games."""
    return sorted(
        (
            r
            for r in ratings.values()
            if is_guest_name(r.name)
            or include_rating(game_counts, r.name, min_game_count=MIN_GAMES)
        ),
        key=lambda r: r.ordinal(),
        reverse=True,
    )


@dataclass(slots=True)
class RatingsAndCounts:
    # Every seeded player, plus the rating to assume for anyone else. Ask through
    # `rating_for`: a missing player skews predict_win.
    all_ratings: dict[str, NamedRating]
    newcomer_prior: NamedRating
    game_counts: dict[str, int]
    over_time: dict[str, list[NamedRating]]
    daily_changes: dict[str, list[RatingDailyChange]]
    match_changes: dict[str, list[RatingMatchChange]]
    ordinal_high: dict[str, float]
    ordinal_low: dict[str, float]
    upsets: list[GameUpset]

    @property
    def ratings(self) -> list[NamedRating]:
        """The leaderboard: best first, only players over MIN_GAMES."""
        # For display. To reason about a player, use `rating_for`.
        return _leaderboard(self.all_ratings, self.game_counts)

    def rating_for(self, name: str) -> NamedRating:
        """This player's rating; never None, so never a hole in a team."""
        return self.all_ratings.get(name) or replace(self.newcomer_prior, name=name)


class TeamBuildResult(NamedTuple):
    teams: dict[int, list[str]]
    counts: dict[str, int]


class RatingUpdateResult(NamedTuple):
    updated: dict[str, NamedRating]
    history: dict[str, NamedRating]
    upset: GameUpset | None


class ProcessGamesResult(NamedTuple):
    players: dict[str, NamedRating]
    rating_over_time: dict[str, list[NamedRating]]
    match_changes: dict[str, list[RatingMatchChange]]
    upsets: list[GameUpset]


def _collect_all_players(games: list[MatchInfo]) -> set[str]:
    """Everyone who needs a starting rating: the competitors, not spectators."""
    return {name for game in games for name in game.roster().competitor_names()}


def build_teams(game: MatchInfo) -> TeamBuildResult | None:
    """Return (teams, counts_increment) or None if game should be skipped."""
    teams: dict[int, list[str]] = defaultdict(list)
    counts: dict[str, int] = defaultdict(int)
    actual_players = game.roster().participants
    logger.debug("processing game", game_id=game.id, players=game.players)
    for player in actual_players:
        name = player_ids.resolve_player_name(player.name, player.color)
        teams[player.team].append(name)
        counts[name] += 1
    if len(teams) != 2:
        return None
    return TeamBuildResult(teams=teams, counts=counts)


def _compute_surprise_uncertainty(
    score_values: list[float], prediction: list[float]
) -> float:
    surprize = 1.0 - sum(b * p for b, p in zip(score_values, prediction, strict=True))
    logger.debug(
        "surprise", scores=score_values, prediction=prediction, surprise=surprize
    )
    return (surprize - 0.5) * 0.1 if surprize > 0.85 else 0.0


def _update_ratings_for_game(
    game: MatchInfo,
    teams: dict[int, list[str]],
    players: dict[str, NamedRating],
    model: PlackettLuce,
) -> RatingUpdateResult:
    """Return (updated_player_ratings, new_history_entries)."""
    team_ids = list(teams.keys())
    scores = {t: 1.0 if game.winning_team == t else 0 for t in team_ids}
    score_values = list(scores.values())
    pteams = [[players[p].to_rating(model) for p in team] for team in teams.values()]
    prediction = model.predict_win(teams=pteams)
    surprize_uncertainty_add = _compute_surprise_uncertainty(score_values, prediction)
    logger.debug("rating game", teams=teams, uncertainty_add=surprize_uncertainty_add)
    new_ratings = model.rate(teams=pteams, scores=score_values)
    has_cpu = game.roster().has_cpu
    # CPU games are noise as "upsets" (the rating model down-weights them); skip them.
    upset = (
        None
        if has_cpu
        # Not `prediction`: that is predict_win's uncalibrated number, which is
        # right for _compute_surprise_uncertainty (a threshold on the rating
        # path) and wrong to print. See displayed_win_probs.
        else _detect_upset(
            game, teams, dict(zip(team_ids, displayed_win_probs(pteams), strict=True))
        )
    )
    scale = CPU_GAME_RATING_SCALE if has_cpu else 1.0
    updated: dict[str, NamedRating] = {}
    history: dict[str, NamedRating] = {}
    for t in new_ratings:
        for p in t:
            if p.name is None:
                continue
            prev = players[p.name]
            target_sigma = p.sigma + surprize_uncertainty_add
            new_rate = NamedRating(
                name=p.name,
                mu=prev.mu + scale * (p.mu - prev.mu),
                sigma=prev.sigma + scale * (target_sigma - prev.sigma),
                at_date=game.date,
                at=game.timestamp,
            )
            updated[p.name] = new_rate
            history[p.name] = new_rate
    return RatingUpdateResult(updated=updated, history=history, upset=upset)


def _detect_upset(
    game: MatchInfo,
    teams: dict[int, list[str]],
    win_prob_by_team: dict[int, float],
) -> GameUpset | None:
    """Return a GameUpset if the model's favored team lost, else None."""
    favored_team = max(win_prob_by_team, key=lambda t: win_prob_by_team[t])
    if favored_team == game.winning_team:
        return None
    return GameUpset(
        match_id=game.id,
        at_date=game.date,
        favored_team=favored_team,
        favored_win_prob=win_prob_by_team[favored_team],
        favored_players=list(teams[favored_team]),
        winning_team=game.winning_team,
        winner_win_prob=win_prob_by_team.get(game.winning_team, 0.0),
        winner_players=list(teams.get(game.winning_team, [])),
    )


class _RatableGame(NamedTuple):
    """A game that passed the rating gate, with its aliases already resolved."""

    game: MatchInfo
    teams: dict[int, list[str]]


class _PreparedCorpus(NamedTuple):
    """The games to rate, and how many each player has."""

    games: list[_RatableGame]
    counts: dict[str, int]


def _ratable_games(games: list[MatchInfo]) -> _PreparedCorpus:
    """Gate + team-build every game once, in chronological order."""
    prepared: list[_RatableGame] = []
    counts: Counter[str] = Counter()
    for game in sorted(games, key=lambda x: x.timestamp):
        if not is_ratable_team_game(game):
            continue
        result = build_teams(game)
        if result is None:
            continue
        prepared.append(_RatableGame(game=game, teams=result.teams))
        counts.update(result.counts)
    return _PreparedCorpus(games=prepared, counts=dict(counts))


def _process_games(
    games: list[_RatableGame],
    initial_players: dict[str, NamedRating],
    model: PlackettLuce,
) -> ProcessGamesResult:
    players = dict(initial_players)
    rating_over_time: dict[str, list[NamedRating]] = {name: [] for name in players}
    match_changes: dict[str, list[RatingMatchChange]] = {name: [] for name in players}
    upsets: list[GameUpset] = []
    for game, teams in games:
        pre_ordinals = {
            name: players[name].ordinal() for team in teams.values() for name in team
        }
        updated, history, upset = _update_ratings_for_game(game, teams, players, model)
        players.update(updated)
        if upset is not None:
            upsets.append(upset)
        for name, entry in history.items():
            rating_over_time[name].append(entry)
            match_changes[name].append(
                RatingMatchChange(
                    match_id=game.id,
                    delta=entry.ordinal() - pre_ordinals[name],
                    at_date=game.date,
                )
            )
    return ProcessGamesResult(
        players=players,
        rating_over_time=rating_over_time,
        match_changes=match_changes,
        upsets=upsets,
    )


NEWCOMER_PRIOR = NamedRating(name="", mu=NEWCOMER_PRIOR_MU, sigma=NEWCOMER_PRIOR_SIGMA)


def _log_sorted_ratings(
    sorted_ratings: list[NamedRating], game_counts: dict[str, int]
) -> None:
    for rating in sorted_ratings:
        logger.debug(
            "rating",
            name=rating.name,
            games=game_counts.get(rating.name),
            ordinal=round(rating.ordinal(), 1),
            mu=round(rating.mu, 1),
            sigma=round(rating.sigma, 1),
        )


def include_rating(game_counts: dict[str, int], name: str, min_game_count: int) -> bool:
    if player_ids.is_cpu_name(name):
        return True
    return game_counts.get(name, 0) > min_game_count


def filter_for_rating(game: MatchInfo) -> bool:
    if game.winning_team < 1:
        return False
    # Disconnects/desyncs/quit-early/too-short games aren't real results.
    if game.incomplete:
        return False
    if game.composition is None:
        return False
    if game.composition.is_comp_stomp:
        return False
    if game.composition.is_ffa:
        return False
    if not game.composition.is_balanced:
        return False
    # Who *played*, never who watched: spectators can be accounts named after the
    # matchup, which are in no roster.
    names = game.roster().competitor_names()
    if names & NON_COMPETITIVE:
        return False
    return names <= player_ids.PLAYER_NAMES


def is_tournament_1v1(game: MatchInfo) -> bool:
    """A 1v1 linked to a tournament: the only kind that moves ratings."""
    comp = game.composition
    if comp is None or not comp.is_1v1:
        return False
    if game.tournament is None:
        return False
    return game_composition.competitive_game_filter(comp) and filter_for_rating(game)


def is_ratable_team_game(game: MatchInfo) -> bool:
    """Whether a game moves ratings and counts for synergy; the one definition."""
    # Casual 1v1s are out because one pair plays over half of them. Cheapest tests
    # first.
    if game.is_dev:
        return False
    comp = game.composition
    if comp is None:
        return False
    if comp.is_1v1:
        return is_tournament_1v1(game)
    if not game_composition.competitive_game_filter(comp):
        return False
    return filter_for_rating(game)


@derived(on=CORPUS, maxsize=6)
def compute_player_ratings(games: list[MatchInfo]) -> RatingsAndCounts:
    """Ratings over the supplied games, in one chronological pass."""
    # Keyed on the ids and the corpus epoch: a reparse changes a winner but not the id.
    model = get_model()
    filtered_games = [g for g in games if filter_for_rating(g)]
    # Guests are seeded even before their first game, so `rating_for` can answer.
    all_players = _collect_all_players(filtered_games) | GUEST_INITIAL_MU.keys()
    player_ratings = {name: initialize_player(name, model) for name in all_players}

    prepared, ratable_counts = _ratable_games(filtered_games)
    game_counts = dict.fromkeys(all_players, 0) | ratable_counts
    logger.debug("initial players", players=player_ratings)

    player_ratings, rating_over_time, match_changes, upsets = _process_games(
        prepared, player_ratings, model
    )
    logger.debug("done computing ratings")
    _log_sorted_ratings(_leaderboard(player_ratings, game_counts), game_counts)

    # Guests skip the "enough games for a sparkline" cut too.
    over_time_filtered = {
        n: v for n, v in rating_over_time.items() if len(v) > 30 or is_guest_name(n)
    }

    ordinal_high = {
        name: max(r.ordinal() for r in entries)
        for name, entries in rating_over_time.items()
        if entries
    }
    ordinal_low = {
        name: min(r.ordinal() for r in entries)
        for name, entries in rating_over_time.items()
        if entries
    }

    daily_changes: dict[str, list[RatingDailyChange]] = {}
    for name, changes in match_changes.items():
        by_date: dict[date, float] = defaultdict(float)
        for mc in changes:
            by_date[mc.at_date] += mc.delta
        daily_changes[name] = [
            RatingDailyChange(date=d, delta=delta)
            for d, delta in sorted(by_date.items())
        ]

    sorted_upsets = sorted(upsets, key=lambda u: u.surprise, reverse=True)

    return RatingsAndCounts(
        all_ratings=player_ratings,
        newcomer_prior=NEWCOMER_PRIOR,
        game_counts=game_counts,
        over_time=over_time_filtered,
        daily_changes=daily_changes,
        match_changes=match_changes,
        ordinal_high=ordinal_high,
        ordinal_low=ordinal_low,
        upsets=sorted_upsets,
    )
