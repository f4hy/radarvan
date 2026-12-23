"""Guests start at a high seed, and real games move them from there."""

import pytest

from radarvan.api_types import Team
from radarvan import create_teams, player_ids, player_rating, player_synergy

from corpus import TEAM_ONE, TEAM_TWO, match, rated_corpus


GUESTS = ("Excal", "Marakar", "Domi")


@pytest.fixture(scope="module")
def computed():
    games = rated_corpus()
    result = player_rating.compute_player_ratings(games)
    assert result.ratings, "fixture problem: nobody cleared MIN_GAMES"
    return result


# --- the aliases -----------------------------------------------------------


@pytest.mark.parametrize(
    ("spelling", "canonical"),
    [
        ("[OoE]ExCaL^", "Excal"),
        ("excal", "Excal"),
        ("[OoE]Marakar*", "Marakar"),
        ("marakar", "Marakar"),
        ("[OoE]Maraka*", "Marakar"),
        ("Domi", "Domi"),
        ("domi", "Domi"),
        ("-DoMiNaToR-", "Domi"),
    ],
)
def test_the_in_game_spellings_resolve(spelling: str, canonical: str) -> None:
    """Spellings from the corpus; an unresolved one would miss the seed."""
    assert player_ids.resolve_player_name(spelling) == canonical


@pytest.mark.parametrize("name", GUESTS)
def test_a_guest_is_a_selectable_player(name: str) -> None:
    """The Tonight page's roster is generated from `PLAYER_NAMES`."""
    assert name in player_ids.PLAYER_NAMES
    assert name in player_ids.HUMAN_NAMES


# --- the starting seed -------------------------------------------------------


@pytest.mark.parametrize("name", GUESTS)
def test_a_guest_who_has_not_played_sits_exactly_at_its_seed(
    computed, name: str
) -> None:
    """`rated_corpus` contains no guest games."""
    assert computed.rating_for(name).mu == player_rating.GUEST_INITIAL_MU[name]


def test_the_guests_outrank_everyone_in_the_stated_order(computed) -> None:
    best_real = next(r for r in computed.ratings if r.name not in GUESTS).ordinal()
    excal = computed.rating_for("Excal").ordinal()
    marakar = computed.rating_for("Marakar").ordinal()
    domi = computed.rating_for("Domi").ordinal()
    assert excal > marakar > domi > best_real


def test_a_guest_who_has_never_played_still_has_a_rating(computed) -> None:
    """`rating_for` must answer before a guest's first game."""
    assert "Excal" not in {p.name for g in rated_corpus() for p in g.players}
    assert computed.rating_for("Excal").sigma == player_rating.GUEST_SIGMA


def test_a_guest_is_stated_confidently(computed) -> None:
    """A wide sigma would shrink the edge `predict_win` gives them."""
    assert {computed.rating_for(n).sigma for n in GUESTS} == {player_rating.GUEST_SIGMA}
    assert player_rating.GUEST_SIGMA < player_rating.NEWCOMER_PRIOR_SIGMA


# --- real games move it -----------------------------------------------------


def _excal_losing_streak():
    """Four real losses for Excal against a clearly weaker opponent."""
    return [
        match(9500 + i, day=28 + i, winner=Team.TWO, team_one=("Excal", "Skip"))
        for i in range(4)
    ]


def test_a_guest_who_actually_lost_moves_off_the_seed() -> None:
    """The seed is only a start, so losses must count."""
    computed = player_rating.compute_player_ratings(
        rated_corpus() + _excal_losing_streak()
    )
    assert computed.rating_for("Excal").mu < player_rating.GUEST_INITIAL_MU["Excal"]


def test_a_guest_who_actually_won_stays_at_or_above_the_seed() -> None:
    """Winning every game must not pull the rating down."""
    wins = [
        match(9600 + i, day=28 + i, winner=Team.ONE, team_one=("Excal", "Skip"))
        for i in range(4)
    ]
    computed = player_rating.compute_player_ratings(rated_corpus() + wins)
    assert computed.rating_for("Excal").mu >= player_rating.GUEST_INITIAL_MU["Excal"]


def test_a_few_losses_do_not_drop_a_guest_below_a_converged_regular() -> None:
    """A few losses must not put a guest's ordinal below a regular's."""
    established = [
        match(9700 + i, day=5 + (i % 23), winner=Team.ONE if i % 3 else Team.TWO)
        for i in range(500)
    ]
    computed = player_rating.compute_player_ratings(
        rated_corpus() + established + _excal_losing_streak()
    )
    best_regular = next(r for r in computed.ratings if r.name not in GUESTS)
    assert computed.rating_for("Excal").ordinal() > best_regular.ordinal()


def test_a_guest_who_has_played_shows_up_in_rating_over_time() -> None:
    """Guests skip the cut for players with few tracked games."""
    computed = player_rating.compute_player_ratings(
        rated_corpus() + _excal_losing_streak()
    )
    assert "Excal" in computed.over_time
    assert len(computed.over_time["Excal"]) == 4


# --- the blast radius --------------------------------------------------------


def test_a_guest_does_reach_the_published_leaderboard(computed) -> None:
    """Guests skip the MIN_GAMES cut on the admin-only leaderboard."""
    assert {r.name for r in computed.ratings} & set(GUESTS) == set(GUESTS)


def test_a_guest_does_not_reach_synergy() -> None:
    """A guest's seeded rating is a guess, so games with a guest never score a pair."""
    games = rated_corpus() + [
        match(9800 + i, day=28 + i, winner=Team.ONE, team_one=("Excal", "Skip"))
        for i in range(4)
    ]
    pairs = player_synergy.compute_player_synergy(games)
    assert not any("Excal" in (p.player_a, p.player_b) for p in pairs)


def test_the_seed_moves_nobody_else(monkeypatch) -> None:
    """Seeding a guest must not change anyone who never played them."""
    games = rated_corpus()
    seeded = player_rating.compute_player_ratings(games)

    monkeypatch.setattr(player_rating, "GUEST_INITIAL_MU", {})
    try:
        # Clear the derivation before and after: its key doesn't know about the patch.
        player_rating.compute_player_ratings.cache_clear()
        plain = player_rating.compute_player_ratings(games)
    finally:
        player_rating.compute_player_ratings.cache_clear()

    for name in plain.all_ratings:
        assert seeded.rating_for(name).mu == pytest.approx(plain.rating_for(name).mu)
    assert seeded.newcomer_prior.mu == pytest.approx(plain.newcomer_prior.mu)


def test_a_guest_does_not_anchor_the_newcomer_prior(computed) -> None:
    """The prior sits below the weakest regular, and a guest must not shift it."""
    assert computed.newcomer_prior.mu < computed.ratings[-1].mu


# --- what it is for --------------------------------------------------------


def test_the_balancer_hands_a_guest_the_weaker_partner() -> None:
    """With Excal, the closest game doesn't add the best player."""
    # Not a named partner: the two weak regulars tie.
    games = rated_corpus()
    computed = player_rating.compute_player_ratings(games)
    by_ordinal = sorted(
        TEAM_ONE + TEAM_TWO,
        key=lambda n: computed.rating_for(n).ordinal(),
        reverse=True,
    )
    strongest, *_ = by_ordinal
    roster = {"Excal", strongest, *by_ordinal[-2:]}

    scores = create_teams.balance_teams(games, player_list=frozenset(roster))
    closest, _ = min(scores.items(), key=lambda kv: abs(kv[1] - 0.5))
    # Only the favoured side is stored, so the guest's side may be either one.
    guest_side = set(closest) if "Excal" in closest else roster - set(closest)
    assert strongest not in guest_side


def test_a_guest_is_worth_more_than_the_whole_gap_between_regulars() -> None:
    """Or the balancer would only shuffle the regulars."""
    games = rated_corpus()
    computed = player_rating.compute_player_ratings(games)
    ordinals = [computed.rating_for(n).ordinal() for n in TEAM_ONE + TEAM_TWO]
    spread = max(ordinals) - min(ordinals)
    assert computed.rating_for("Excal").ordinal() - max(ordinals) > spread
