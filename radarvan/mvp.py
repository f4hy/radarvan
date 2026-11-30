"""MVP of the night (admin-only experiment): the rule and its gates are in docs/mvp_v1_plan.md."""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import UTC, date, datetime
from itertools import groupby
from typing import NamedTuple

import numpy as np

from .api_types import (
    GameNightMvp,
    MatchInfo,
    MvpCandidate,
    MvpGame,
    MvpSettings,
    NightMvp,
)
from .player_ids import resolve_player_name
from .repositories.details import KillTotals
from .utils import GAME_NIGHT_TZ

FORMATS = frozenset({"2v2", "3v3", "4v4"})

DEFAULTS = MvpSettings()

_INTERCEPT_PENALTY = 0.001
# An AI slot enters the expectation model as one shared token, never by its slot name.
_AI = "AI"
_TIE_EPSILON = 1e-9


class Slot(NamedTuple):
    name: str
    team: int
    general: int
    won: bool
    is_ai: bool


class SlotStats(NamedTuple):
    destroyed: int
    income: int
    # Build cost of this player's units and buildings destroyed by the enemy.
    lost: int


class TeamGame(NamedTuple):
    match_id: int
    night: date
    timestamp: datetime
    format: str
    map: str
    version: str
    minutes: float
    slots: tuple[Slot, ...]
    # Keyed by human name; None when any human's stats are missing (the game is unscored).
    stats: dict[str, SlotStats] | None

    @property
    def humans(self) -> tuple[Slot, ...]:
        return tuple(s for s in self.slots if not s.is_ai)


def counts(match: MatchInfo) -> bool:
    """A decided 2v2/3v3/4v4 from the competitive set (which already caps AI at one)."""
    comp = match.composition
    return comp is not None and comp.category in FORMATS and match.winning_team > 0


def team_game(match: MatchInfo, totals: KillTotals | None) -> TeamGame:
    roster = match.roster()
    slots = tuple(
        Slot(
            name=_AI if s in roster.cpus else resolve_player_name(s.name, s.color),
            team=s.team,
            general=s.general,
            won=s.won,
            is_ai=s in roster.cpus,
        )
        for s in roster.participants
    )
    return TeamGame(
        match_id=match.id,
        night=match.date,
        timestamp=match.timestamp,
        format=match.composition.category if match.composition else "",
        map=match.map,
        version=match.game_version or "",
        minutes=match.duration_minutes,
        slots=slots,
        stats=_stats(match, totals),
    )


def _stats(match: MatchInfo, totals: KillTotals | None) -> dict[str, SlotStats] | None:
    if totals is None:
        return None
    team_of = {s.name: s.team for s in match.roster().participants}
    destroyed: defaultdict[str, int] = defaultdict(int)
    lost: defaultdict[str, int] = defaultdict(int)
    for (killer, victim), value in totals.value_by_pair.items():
        if (
            killer in team_of
            and victim in team_of
            and team_of[killer] != team_of[victim]
        ):
            destroyed[killer] += value
            lost[victim] += value
    humans = match.roster().human_participants
    if any(h.name not in totals.money_collected for h in humans):
        return None
    return {
        resolve_player_name(h.name, h.color): SlotStats(
            destroyed=destroyed[h.name],
            income=totals.money_collected[h.name],
            lost=lost[h.name],
        )
        for h in humans
    }


def _features(game: TeamGame, slot: Slot) -> dict[str, float]:
    mates = [s.name for s in game.slots if s.team == slot.team and s is not slot]
    foes = [s.name for s in game.slots if s.team != slot.team]
    x = {
        "intercept": 1.0,
        "duration": math.log(max(game.minutes, 1.0) / 15),
        f"player:{slot.name}": 1.0,
        f"general:{slot.general}": 1.0,
        f"format:{game.format}": 1.0,
        f"map:{game.map}": 1.0,
        f"version:{game.version}": 1.0,
    }
    for prefix, names in (("teammate", mates), ("opponent", foes)):
        for name in names:
            key = f"{prefix}:{name}"
            x[key] = x.get(key, 0.0) + 1 / len(names)
    return x


def _penalty(key: str, player: float, context: float) -> float:
    if key == "intercept":
        return _INTERCEPT_PENALTY
    return player if key.startswith("player:") else context


class _Design(NamedTuple):
    columns: dict[str, int]
    penalty: np.ndarray

    def row(self, game: TeamGame, slot: Slot) -> np.ndarray:
        v = np.zeros(len(self.columns))
        for key, value in _features(game, slot).items():
            v[self.columns[key]] = value
        return v


def _design(games: list[TeamGame], player: float, context: float) -> _Design:
    # A whole-corpus vocabulary is still leak-free: a feature no earlier game used
    # has no data in XᵀX, so the penalty alone solves its coefficient to exactly 0.
    keys = sorted({k for g in games for s in g.humans for k in _features(g, s)})
    return _Design(
        columns={k: i for i, k in enumerate(keys)},
        penalty=np.array([_penalty(k, player, context) for k in keys]),
    )


def _target(game: TeamGame, slot: Slot, stats: SlotStats) -> list[float]:
    minutes = max(game.minutes, 1.0)
    return [math.log1p(v / minutes) for v in stats]


class _GameScore(NamedTuple):
    actual: float
    expected: float

    @property
    def excess(self) -> float:
        return self.actual - self.expected


def _shares(values: np.ndarray) -> np.ndarray:
    total = values.sum()
    return values / total if total > 0 else np.full(len(values), 1 / len(values))


def _kept_shares(lost: np.ndarray) -> np.ndarray:
    """Credit for losing less: each player's share of the team's losses, inverted to sum to 1."""
    if len(lost) == 1:
        return np.ones(1)
    return (1 - _shares(lost)) / (len(lost) - 1)


def _contribution(values: np.ndarray, weights: np.ndarray) -> np.ndarray:
    # Columns follow SlotStats: destroyed, income, lost.
    parts = [_shares(values[:, 0]), _shares(values[:, 1]), _kept_shares(values[:, 2])]
    contribution: np.ndarray = np.column_stack(parts) @ weights
    return contribution


def _weights(rule: MvpSettings) -> np.ndarray:
    w = np.array([rule.damage_weight, rule.income_weight, rule.loss_weight])
    return w / w.sum() if w.sum() > 0 else np.full(3, 1 / 3)


def _score_game(
    game: TeamGame,
    stats: dict[str, SlotStats],
    rates: dict[str, Rates],
    weights: np.ndarray,
) -> dict[str, _GameScore]:
    out: dict[str, _GameScore] = {}
    for team in sorted({s.team for s in game.humans}):
        pool = [s.name for s in game.humans if s.team == team]
        actual_c = _contribution(
            np.array([stats[n] for n in pool], dtype=float), weights
        )
        expected_c = _contribution(np.array([rates[n] for n in pool]), weights)
        # Percentage points on a 3v3-equivalent scale, so formats compare.
        scale = len(pool) / 3 * 100
        for n, a, e in zip(pool, actual_c, expected_c, strict=True):
            out[n] = _GameScore(actual=float(a) * scale, expected=float(e) * scale)
    return out


def _night_score(excesses: list[float], shrink: float) -> float:
    return sum(excesses) / (len(excesses) + shrink) if excesses else 0.0


class _Line(NamedTuple):
    name: str
    games: list[TeamGame]
    scored: dict[int, _GameScore]
    prior_games: int
    prior_nights: int
    shrink: float

    @property
    def wins(self) -> int:
        return sum(
            next(s.won for s in g.humans if s.name == self.name) for g in self.games
        )

    def score(self, omit: int | None = None) -> float:
        return _night_score(
            [s.excess for mid, s in self.scored.items() if mid != omit], self.shrink
        )


def _ineligible_reason(line: _Line, counted: int, rule: MvpSettings) -> str | None:
    needed = max(rule.min_games, math.ceil(counted * rule.min_night_fraction))
    if len(line.games) < needed:
        return f"played {len(line.games)} of {counted} games (needs {needed})"
    if line.prior_games < rule.min_prior_games:
        return f"{line.prior_games} earlier games (needs {rule.min_prior_games})"
    if line.prior_nights < rule.min_prior_nights:
        return f"{line.prior_nights} earlier nights (needs {rule.min_prior_nights})"
    return None


def _leader(lines: list[_Line], omit: int | None = None) -> str | None:
    """The single highest scorer, or None on an exact tie or an empty field."""
    ranked = sorted(lines, key=lambda line: -line.score(omit))
    if not ranked:
        return None
    if len(ranked) > 1 and ranked[0].score(omit) - ranked[1].score(omit) < _TIE_EPSILON:
        return None
    return ranked[0].name


def judge(fitted: FittedNight, rule: MvpSettings) -> NightMvp:
    """Apply the rule's gates and scoring weights to one fitted night (cheap)."""
    night, games = fitted.night, fitted.games
    scored_ids = [g.match_id for g in games if g.stats is not None]
    weights = _weights(rule)
    scores = {
        g.match_id: _score_game(g, g.stats, fitted.predicted[g.match_id], weights)
        for g in games
        if g.stats is not None
    }
    by_player: defaultdict[str, list[TeamGame]] = defaultdict(list)
    for g in games:
        for s in g.humans:
            by_player[s.name].append(g)
    lines = [
        _Line(
            name=name,
            games=played,
            scored={
                g.match_id: scores[g.match_id][name]
                for g in played
                if g.match_id in scores
            },
            prior_games=fitted.prior_games.get(name, 0),
            prior_nights=fitted.prior_nights.get(name, 0),
            shrink=rule.shrink_games,
        )
        for name, played in by_player.items()
    ]
    reasons = {line.name: _ineligible_reason(line, len(games), rule) for line in lines}
    eligible = [line for line in lines if reasons[line.name] is None]
    drops = [_leader(eligible, omit=mid) for mid in scored_ids]
    agreement = {
        line.name: drops.count(line.name) / len(drops) if drops else 0.0
        for line in eligible
    }

    leader = _leader(eligible)
    mvp, reason = None, None
    if len(scored_ids) < len(games):
        reason = "insufficient_data"
    elif not eligible:
        reason = "no_eligible_player"
    elif leader is None:
        reason = "tie"
    elif (
        next(line for line in eligible if line.name == leader).score() < rule.min_score
    ):
        reason = "below_threshold"
    elif agreement[leader] < rule.min_drop_one_agreement:
        reason = "unstable"
    else:
        mvp = leader

    def candidate(line: _Line) -> MvpCandidate:
        scored = list(line.scored.values())
        return MvpCandidate(
            name=line.name,
            games=len(line.games),
            wins=line.wins,
            losses=len(line.games) - line.wins,
            scored_games=len(scored),
            prior_games=line.prior_games,
            prior_nights=line.prior_nights,
            actual_share=sum(s.actual for s in scored) / len(scored)
            if scored
            else None,
            expected_share=sum(s.expected for s in scored) / len(scored)
            if scored
            else None,
            score=line.score(),
            eligible=reasons[line.name] is None,
            ineligible_reason=reasons[line.name],
            drop_one_agreement=agreement.get(line.name),
            per_game=[
                MvpGame(
                    match_id=g.match_id,
                    won=next(s.won for s in g.humans if s.name == line.name),
                    actual_share=line.scored[g.match_id].actual
                    if g.match_id in line.scored
                    else None,
                    expected_share=line.scored[g.match_id].expected
                    if g.match_id in line.scored
                    else None,
                )
                for g in line.games
            ],
        )

    return NightMvp(
        night=night,
        counted_games=len(games),
        scored_games=len(scored_ids),
        mvp=mvp,
        no_mvp_reason=reason,
        candidates=sorted((candidate(line) for line in lines), key=lambda c: -c.score),
        settings=rule,
    )


class Rates(NamedTuple):
    destroyed: float
    income: float
    lost: float


class FittedNight(NamedTuple):
    """A night's games with the expectation model's predictions, fitted on earlier nights."""

    night: date
    games: list[TeamGame]
    # match id -> human name -> predicted per-minute rates; scored games only.
    predicted: dict[int, dict[str, Rates]]
    prior_games: dict[str, int]
    prior_nights: dict[str, int]


def fit_nights(
    games: list[TeamGame], player_penalty: float, context_penalty: float
) -> list[FittedNight]:
    """Every night in order, each predicted by a model fitted on earlier nights only."""
    ordered = sorted(games, key=lambda g: (g.night, g.timestamp))
    design = _design(ordered, player_penalty, context_penalty)
    size = len(design.columns)
    xtx, xty = np.zeros((size, size)), np.zeros((size, len(SlotStats._fields)))
    prior_games: defaultdict[str, int] = defaultdict(int)
    prior_nights: defaultdict[str, int] = defaultdict(int)
    out: list[FittedNight] = []
    for night, group in groupby(ordered, key=lambda g: g.night):
        tonight = list(group)
        coef = np.linalg.solve(xtx + np.diag(design.penalty), xty)
        predicted: dict[int, dict[str, Rates]] = {}
        xs: list[np.ndarray] = []
        ys: list[list[float]] = []
        for g in tonight:
            stats = g.stats
            if stats is None:
                continue
            x = np.array([design.row(g, s) for s in g.humans])
            rates = np.maximum(np.expm1(x @ coef), 1.0)
            predicted[g.match_id] = {
                s.name: Rates(*(float(v) for v in r))
                for s, r in zip(g.humans, rates, strict=True)
            }
            xs.append(x)
            ys.extend(_target(g, s, stats[s.name]) for s in g.humans)
        out.append(
            FittedNight(
                night, tonight, predicted, dict(prior_games), dict(prior_nights)
            )
        )
        if xs:
            x = np.vstack(xs)
            xtx += x.T @ x
            xty += x.T @ np.array(ys)
        attended = {s.name for g in tonight for s in g.humans}
        for g in tonight:
            for s in g.humans:
                prior_games[s.name] += 1
        for name in attended:
            prior_nights[name] += 1
    return out


def score_nights(
    games: list[TeamGame], rule: MvpSettings = DEFAULTS
) -> dict[date, NightMvp]:
    fitted = fit_nights(games, rule.player_penalty, rule.context_penalty)
    return {f.night: judge(f, rule) for f in fitted}


def revealed(night: date, now: datetime) -> bool:
    """A night's MVP goes public at local midnight after it, not while it's being played."""
    return now.astimezone(GAME_NIGHT_TZ).date() > night


def public_view(result: NightMvp, now: datetime | None = None) -> GameNightMvp | None:
    """The Game Night page's view: the MVP's own line only; None hides the banner."""
    if not revealed(result.night, now or datetime.now(UTC)):
        return None
    if result.no_mvp_reason == "insufficient_data":
        return None
    winner = next((c for c in result.candidates if c.name == result.mvp), None)
    if winner is None:
        return GameNightMvp(night=result.night, no_mvp_reason=result.no_mvp_reason)
    best = max(
        (g for g in winner.per_game if g.actual_share is not None),
        key=lambda g: (g.actual_share or 0) - (g.expected_share or 0),
    )
    return GameNightMvp(
        night=result.night,
        mvp=winner.name,
        wins=winner.wins,
        losses=winner.losses,
        best_match_id=best.match_id,
    )
