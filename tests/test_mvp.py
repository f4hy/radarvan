from datetime import UTC, date, datetime, timedelta

import pytest

from radarvan import game_night, mvp
from radarvan.api_types import General, MatchInfo, Player, Team
from radarvan.game_composition import MatchRoster
from radarvan.player_role import PlayerRole
from radarvan.repositories.details import KillTotals

TEAMS = {"A": 1, "B": 1, "C": 2, "D": 2}
EVEN = dict.fromkeys(TEAMS, (1000, 1000))


def _game(
    match_id: int,
    night: date,
    *,
    winner: int = 1,
    stats: dict[str, tuple[int, int]] | None = EVEN,
) -> mvp.TeamGame:
    return mvp.TeamGame(
        match_id=match_id,
        night=night,
        timestamp=datetime.combine(night, datetime.min.time())
        + timedelta(minutes=match_id % 1000),
        format="2v2",
        map="some_map",
        version="1.0",
        minutes=15.0,
        slots=tuple(
            mvp.Slot(name=n, team=t, general=0, won=t == winner, is_ai=False)
            for n, t in TEAMS.items()
        ),
        stats=None
        if stats is None
        else {
            n: mvp.SlotStats(destroyed=d, income=i, lost=0)
            for n, (d, i) in stats.items()
        },
    )


def _history(nights: int = 4, per_night: int = 3) -> list[mvp.TeamGame]:
    return [
        _game(day * 100 + g, date(2026, 1, day + 1), winner=1 + g % 2)
        for day in range(nights)
        for g in range(per_night)
    ]


TONIGHT = date(2026, 2, 1)
STANDOUT = {"A": (3000, 1000), "B": (1000, 1000), "C": (1000, 1000), "D": (1000, 1000)}


def _tonight(
    stats: dict[str, tuple[int, int]] | None = STANDOUT, n: int = 4
) -> list[mvp.TeamGame]:
    return [_game(9000 + g, TONIGHT, stats=stats) for g in range(n)]


def test_standout_on_a_winning_team_is_mvp() -> None:
    result = mvp.score_nights(_history() + _tonight())[TONIGHT]
    assert result.mvp == "A"
    assert result.no_mvp_reason is None
    top = result.candidates[0]
    assert top.name == "A" and top.score >= mvp.DEFAULTS.min_score
    assert top.drop_one_agreement == 1.0


def test_a_losing_record_can_be_mvp() -> None:
    games = _history() + [
        _game(9000 + g, TONIGHT, winner=2, stats=STANDOUT) for g in range(4)
    ]
    result = mvp.score_nights(games)[TONIGHT]
    assert result.mvp == "A"
    top = result.candidates[0]
    assert (top.wins, top.losses) == (0, 4)


def test_too_little_history_is_ineligible() -> None:
    few_games = mvp.score_nights(_history(nights=3, per_night=2) + _tonight())[TONIGHT]
    assert few_games.no_mvp_reason == "no_eligible_player"
    assert "earlier games" in (few_games.candidates[0].ineligible_reason or "")
    few_nights = mvp.score_nights(_history(nights=2, per_night=6) + _tonight())[TONIGHT]
    assert "earlier nights" in (few_nights.candidates[0].ineligible_reason or "")


def test_identical_scores_are_a_tie_not_alphabetical() -> None:
    result = mvp.score_nights(_history() + _tonight(stats=EVEN))[TONIGHT]
    assert result.mvp is None
    assert result.no_mvp_reason == "tie"


def test_modest_standout_is_below_threshold() -> None:
    modest = {**STANDOUT, "A": (1100, 1000)}
    result = mvp.score_nights(_history() + _tonight(stats=modest))[TONIGHT]
    assert result.no_mvp_reason == "below_threshold"
    assert result.candidates[0].name == "A"


def test_one_game_carrying_the_lead_is_unstable() -> None:
    # Dropping the one huge game hands the lead to B, so A tops only 2 of 3 reruns.
    tonight = [_game(9000, TONIGHT, stats={**STANDOUT, "A": (30000, 3000)})] + [
        _game(
            9001 + g, TONIGHT, stats={**STANDOUT, "A": (1000, 1000), "B": (1300, 1000)}
        )
        for g in range(2)
    ]
    result = mvp.score_nights(_history() + tonight)[TONIGHT]
    assert result.candidates[0].name == "A"
    assert result.no_mvp_reason == "unstable"


def test_unscored_game_withholds_mvp_but_keeps_the_record() -> None:
    tonight = [*_tonight()[:3], _game(9003, TONIGHT, winner=2, stats=None)]
    result = mvp.score_nights(_history() + tonight)[TONIGHT]
    assert result.no_mvp_reason == "insufficient_data"
    assert (result.counted_games, result.scored_games) == (4, 3)
    a = next(c for c in result.candidates if c.name == "A")
    assert (a.wins, a.losses, a.scored_games) == (3, 1, 3)


def test_shares_sum_to_the_team_pool() -> None:
    result = mvp.score_nights(_history() + _tonight())[TONIGHT]
    for match_id in {g.match_id for c in result.candidates for g in c.per_game}:
        rows = [
            (c.name, g)
            for c in result.candidates
            for g in c.per_game
            if g.match_id == match_id and TEAMS[c.name] == 1
        ]
        assert sum(g.actual_share or 0 for _, g in rows) == pytest.approx(200 / 3)
        assert sum(g.expected_share or 0 for _, g in rows) == pytest.approx(200 / 3)


def test_a_later_night_cannot_change_earlier_results() -> None:
    games = _history(nights=6) + _tonight()
    changed = [
        g
        if g.night != TONIGHT
        else g._replace(stats={**g.stats, "C": mvp.SlotStats(99999, 99999, 0)})  # type: ignore[dict-item]
        for g in games
    ]
    before, after = mvp.score_nights(games), mvp.score_nights(changed)
    earlier = [night for night in before if night < TONIGHT]
    assert earlier
    assert [before[n] for n in earlier] == [after[n] for n in earlier]


def _player(
    name: str, team: Team, *, won: bool, role: PlayerRole = PlayerRole.HUMAN
) -> Player:
    return Player(
        name=name, general=General.USA, team=team, color="red", won=won, role=role
    )


def _match(players: list[Player]) -> MatchInfo:
    return MatchInfo(
        id=1,
        timestamp=datetime(2026, 2, 2, 3, 0),
        date=date(2026, 2, 1),
        map="some_map",
        winning_team=Team.ONE,
        players=players,
        duration_minutes=15.0,
        filename="game.rep",
        composition=MatchRoster.from_players(players).composition(),
    )


def _ai_filled_4v4() -> list[Player]:
    return [
        _player("Skip", Team.ONE, won=True),
        _player("Tytan", Team.ONE, won=True),
        _player("Gorn", Team.ONE, won=True),
        _player("Tactical AI", Team.ONE, won=True, role=PlayerRole.CPU),
        _player("Neo", Team.TWO, won=False),
        _player("Syn", Team.TWO, won=False),
        _player("Pancake", Team.TWO, won=False),
        _player("WildCard", Team.TWO, won=False),
    ]


def test_ai_filled_game_counts_but_ai_is_never_a_candidate() -> None:
    match = _match(_ai_filled_4v4())
    assert game_night.decided_team_game(match)
    money = {p.name: 1000 for p in match.players}
    game = mvp.team_game(match, KillTotals(value_by_pair={}, money_collected=money))
    assert [s.name for s in game.slots if s.is_ai] == ["AI"]
    assert game.stats is not None and "AI" not in game.stats and len(game.stats) == 7


def test_1v1_is_not_counted() -> None:
    assert not game_night.decided_team_game(
        _match(
            [_player("Skip", Team.ONE, won=True), _player("Neo", Team.TWO, won=False)]
        )
    )


def test_only_enemy_kills_count_as_destruction() -> None:
    match = _match(_ai_filled_4v4())
    totals = KillTotals(
        value_by_pair={
            ("Skip", "Neo"): 500,
            ("Skip", "Tytan"): 9000,
            ("Skip", "Tactical AI"): 7000,
            ("Neo", "Tactical AI"): 300,
        },
        money_collected={p.name: 1000 for p in match.players},
    )
    stats = mvp.team_game(match, totals).stats
    assert stats is not None
    assert stats["Skip"].destroyed == 500
    assert stats["Neo"].destroyed == 300
    assert stats["Neo"].lost == 500
    assert stats["Tytan"].lost == 0


def test_missing_human_income_makes_the_game_unscored() -> None:
    match = _match(_ai_filled_4v4())
    money = {p.name: 1000 for p in match.players if p.name != "Syn"}
    assert mvp.team_game(match, KillTotals({}, money)).stats is None
    assert mvp.team_game(match, None).stats is None


def test_expectation_features_do_not_see_the_result_or_stats() -> None:
    game = _game(1, TONIGHT)
    changed = game._replace(
        slots=tuple(s._replace(won=not s.won) for s in game.slots),
        stats={n: mvp.SlotStats(10**9, 10**9, 10**9) for n in TEAMS},
    )
    assert [mvp._features(game, s) for s in game.slots] == [
        mvp._features(changed, s) for s in changed.slots
    ]


def test_settings_move_the_gates_without_refitting() -> None:
    games = _history() + _tonight(stats={**STANDOUT, "A": (1100, 1000)})
    fitted = mvp.fit_nights(
        games, mvp.DEFAULTS.player_penalty, mvp.DEFAULTS.context_penalty
    )
    tonight = next(f for f in fitted if f.night == TONIGHT)
    assert mvp.judge(tonight, mvp.DEFAULTS).no_mvp_reason == "below_threshold"
    looser = mvp.DEFAULTS.model_copy(update={"min_score": 0.1})
    result = mvp.judge(tonight, looser)
    assert result.mvp == "A"
    assert result.settings == looser


def test_damage_weight_changes_the_share() -> None:
    # A out-destroys B but B out-earns A: the weight decides who led.
    stats = {**STANDOUT, "A": (3000, 500), "B": (500, 3000)}
    games = _history() + _tonight(stats=stats)
    damage = mvp.score_nights(
        games,
        mvp.DEFAULTS.model_copy(
            update={"damage_weight": 1.0, "income_weight": 0.0, "loss_weight": 0.0}
        ),
    )
    income = mvp.score_nights(
        games,
        mvp.DEFAULTS.model_copy(
            update={"damage_weight": 0.0, "income_weight": 1.0, "loss_weight": 0.0}
        ),
    )
    assert damage[TONIGHT].candidates[0].name == "A"
    assert income[TONIGHT].candidates[0].name == "B"


def test_model_penalties_change_the_expectation() -> None:
    # A has always out-destroyed B, so a looser player penalty expects more of A.
    history = [
        g._replace(stats={**(g.stats or {}), "A": mvp.SlotStats(3000, 1000, 0)})
        for g in _history()
    ]
    games = history + _tonight()
    loose = mvp.DEFAULTS.model_copy(update={"player_penalty": 0.25})
    tight = mvp.DEFAULTS.model_copy(update={"player_penalty": 250.0})
    a = {
        rule.player_penalty: next(
            c
            for c in mvp.score_nights(games, rule)[TONIGHT].candidates
            if c.name == "A"
        ).expected_share
        for rule in (loose, tight)
    }
    assert a[0.25] > a[250.0] + 1


def test_losing_less_than_teammates_earns_credit() -> None:
    history = [
        g._replace(stats={n: v._replace(lost=1000) for n, v in (g.stats or {}).items()})
        for g in _history()
    ]
    tonight = [
        g._replace(
            stats={
                n: v._replace(lost=100 if n == "A" else 1000)
                for n, v in (g.stats or {}).items()
            }
        )
        for g in _tonight(stats=EVEN)
    ]
    rule = mvp.DEFAULTS.model_copy(
        update={"damage_weight": 0.0, "income_weight": 0.0, "loss_weight": 1.0}
    )
    result = mvp.score_nights(history + tonight, rule)[TONIGHT]
    assert result.mvp == "A"
    a = result.candidates[0]
    assert a.actual_share is not None and a.expected_share is not None
    assert a.actual_share > a.expected_share


def test_weights_are_relative() -> None:
    games = _history() + _tonight()
    half = mvp.DEFAULTS.model_copy(
        update={
            "damage_weight": mvp.DEFAULTS.damage_weight / 2,
            "income_weight": mvp.DEFAULTS.income_weight / 2,
            "loss_weight": mvp.DEFAULTS.loss_weight / 2,
        }
    )
    a, b = mvp.score_nights(games)[TONIGHT], mvp.score_nights(games, half)[TONIGHT]
    assert [c.score for c in a.candidates] == pytest.approx(
        [c.score for c in b.candidates]
    )


# TONIGHT is 2026-02-01; Eastern is UTC-5 in February.
REVEALED = datetime(2026, 2, 2, 5, 30, tzinfo=UTC)  # 00:30 the next day


def test_public_view_shows_only_the_winner() -> None:
    tonight = [
        *_tonight()[:3],
        _game(9003, TONIGHT, stats={**STANDOUT, "A": (9000, 1000)}),
    ]
    view = mvp.public_view(mvp.score_nights(_history() + tonight)[TONIGHT], REVEALED)
    assert view is not None and view.mvp == "A"
    assert (view.wins, view.losses) == (4, 0)
    assert view.best_match_id == 9003


def test_public_view_without_an_mvp_carries_only_the_reason() -> None:
    result = mvp.score_nights(_history() + _tonight(stats=EVEN))[TONIGHT]
    view = mvp.public_view(result, REVEALED)
    assert view is not None and view.mvp is None and view.no_mvp_reason == "tie"
    assert (view.wins, view.best_match_id) == (None, None)


def test_nothing_is_public_until_midnight_after_the_night() -> None:
    result = mvp.score_nights(_history() + _tonight())[TONIGHT]
    late_that_night = datetime(2026, 2, 2, 4, 30, tzinfo=UTC)  # 23:30 Eastern
    assert mvp.public_view(result, late_that_night) is None
    assert mvp.public_view(result, REVEALED) is not None


def test_missing_stats_hide_the_banner() -> None:
    tonight = [*_tonight()[:3], _game(9003, TONIGHT, stats=None)]
    result = mvp.score_nights(_history() + tonight)[TONIGHT]
    assert result.no_mvp_reason == "insufficient_data"
    assert mvp.public_view(result, REVEALED) is None
