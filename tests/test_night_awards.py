from datetime import date, datetime

from radarvan import night_awards
from radarvan.api_types import (
    General,
    KillEventOutput,
    MapEventOutput,
    MatchInfo,
    Player,
    Team,
)
from radarvan.game_composition import MatchRoster
from radarvan.player_role import PlayerRole
from radarvan.repositories.details import AwardData

NIGHT = date(2026, 2, 1)
# Ann and Bo's bases on the left, Cy and Di's on the right, all 1000 apart.
HOMES = {
    "Ann": (0.0, 0.0),
    "Bo": (0.0, 1000.0),
    "Cy": (3000.0, 0.0),
    "Di": (3000.0, 1000.0),
}


def _match(*, ai: str | None = None) -> MatchInfo:
    players = [
        Player(
            name=n,
            general=General.USA,
            team=Team.ONE if n in ("Ann", "Bo") else Team.TWO,
            color="red",
            won=n in ("Ann", "Bo"),
            role=PlayerRole.CPU if n == ai else PlayerRole.HUMAN,
        )
        for n in HOMES
    ]
    return MatchInfo(
        id=1,
        timestamp=datetime(2026, 2, 2, 3, 0),
        date=NIGHT,
        map="some_map",
        winning_team=Team.ONE,
        players=players,
        duration_minutes=15.0,
        filename="game.rep",
        composition=MatchRoster.from_players(players).composition(),
    )


def _builds() -> list[MapEventOutput]:
    return [
        MapEventOutput(
            at_minute=i * 0.5, x=x + dx, y=y, player_name=n, kind="build", name="B"
        )
        for n, (x, y) in HOMES.items()
        for i, dx in enumerate((0.0, 100.0, -100.0))
    ]


def _kill(
    killer: str, victim: str, at: tuple[float, float], value: int
) -> KillEventOutput:
    return KillEventOutput(
        at_minute=5.0,
        killer_player=killer,
        victim_player=victim,
        x=at[0],
        y=at[1],
        killer="u",
        victim="v",
        damage_type="d",
        value=value,
    )


def test_kills_are_split_by_whose_base_they_died_in() -> None:
    kills = [
        _kill("Ann", "Cy", HOMES["Cy"], 500),  # enemy base
        _kill("Ann", "Cy", HOMES["Ann"], 300),  # own base
        _kill("Ann", "Di", HOMES["Bo"], 200),  # ally's base
        _kill("Ann", "Di", (1500.0, 500.0), 900),  # open field: no award
        _kill("Ann", "Bo", HOMES["Bo"], 999),  # teamkill: never counts
    ]
    values = night_awards.zone_values(_match(), AwardData(kills, _builds()))
    assert values["Ann"] == {
        "bombardment": 500,
        "hold_the_line": 300,
        "search_and_destroy": 200,
    }


def test_a_structure_built_before_the_kill_is_needed_for_a_base() -> None:
    late = [b.model_copy(update={"at_minute": 9.0}) for b in _builds()]
    values = night_awards.zone_values(
        _match(), AwardData([_kill("Ann", "Cy", HOMES["Cy"], 500)], late)
    )
    assert values["Ann"]["bombardment"] == 0


def test_forward_structures_do_not_extend_a_home_base() -> None:
    bunker = MapEventOutput(
        at_minute=2.0, x=3000.0, y=500.0, player_name="Ann", kind="build", name="B"
    )
    kill = _kill("Ann", "Cy", (3000.0, 500.0), 500)
    values = night_awards.zone_values(_match(), AwardData([kill], [*_builds(), bunker]))
    assert values["Ann"]["hold_the_line"] == 0


def test_ai_kills_count_for_no_one_but_its_base_still_counts() -> None:
    kills = [
        _kill("Di", "Ann", HOMES["Ann"], 500),
        _kill("Ann", "Di", HOMES["Di"], 700),
    ]
    values = night_awards.zone_values(_match(ai="Di"), AwardData(kills, _builds()))
    assert set(values) == {"Ann", "Bo", "Cy"}
    assert values["Ann"]["bombardment"] == 700


def _game(match_id: int, ann: int, bo: int) -> night_awards.ScoredGame:
    zero = dict.fromkeys(night_awards.KINDS, 0)
    return night_awards.ScoredGame(
        match_id,
        {
            "Ann": {**zero, "bombardment": ann},
            "Bo": {**zero, "bombardment": bo},
        },
    )


def test_winner_has_the_best_average_and_best_game() -> None:
    games = [_game(1, 3000, 2000), _game(2, 1000, 2000), _game(3, 5000, 2000)]
    result = night_awards.judge(NIGHT, 3, games)
    bombardment = next(a for a in result.awards if a.kind == "bombardment")
    assert [(r.name, r.value_per_game) for r in bombardment.leaders] == [
        ("Ann", 3000),
        ("Bo", 2000),
    ]
    assert bombardment.leaders[0].best_match_id == 3


def test_too_few_games_or_too_little_value_wins_nothing() -> None:
    games = [_game(1, 9000, 500), _game(2, 9000, 500), _game(3, 9000, 500)]
    # Ann sits out a fourth game; with 8 counted she'd need 4.
    result = night_awards.judge(NIGHT, 8, games)
    assert all(not a.leaders for a in result.awards)
    result = night_awards.judge(NIGHT, 3, games)
    bombardment = next(a for a in result.awards if a.kind == "bombardment")
    assert [r.name for r in bombardment.leaders] == ["Ann"]
