"""The rating assumed for someone who hasn't played a game yet."""
# A constant below the real players. One real game replaces it.

from radarvan import player_rating

from corpus import TEAM_ONE, match, rated_corpus
from radarvan.api_types import Team


def _corpus_with_newcomer(newcomer: str, games: int, first_id: int):
    """Four established players, plus `games` wins by a newcomer on team one."""
    base = rated_corpus()
    extra = [
        match(
            first_id + i,
            day=5 + (i % 23),
            winner=Team.ONE,
            team_one=(TEAM_ONE[0], newcomer),
        )
        for i in range(games)
    ]
    return base + extra


def test_the_prior_is_the_stated_constant() -> None:
    """A flat constant, whatever the corpus."""
    result = player_rating.compute_player_ratings(rated_corpus())
    assert result.newcomer_prior.mu == player_rating.NEWCOMER_PRIOR_MU
    assert result.newcomer_prior.sigma == player_rating.NEWCOMER_PRIOR_SIGMA


def test_a_brand_new_player_is_seeded_below_every_regular() -> None:
    """`rating_for`'s fallback for a name with no games."""
    result = player_rating.compute_player_ratings(rated_corpus())
    real = [r for r in result.ratings if not player_rating.is_guest_name(r.name)]
    assert real, "fixture problem: nobody cleared MIN_GAMES"

    prior = result.newcomer_prior
    weakest = min(r.mu for r in real)
    assert prior.mu < weakest, (
        f"a newcomer is seeded at mu={prior.mu:.2f}, at or above the weakest "
        f"established player's {weakest:.2f}"
    )


def test_a_brand_new_player_is_seeded_with_high_uncertainty() -> None:
    result = player_rating.compute_player_ratings(rated_corpus())
    real = [r for r in result.ratings if not player_rating.is_guest_name(r.name)]
    prior = result.newcomer_prior

    assert prior.sigma > max(r.sigma for r in real), (
        "'we have not seen you play' has to be a wider claim than any rating "
        "we have actually measured"
    )


def test_a_real_winning_streak_can_outrate_established_players() -> None:
    """Deliberate: only openskill's own uncertainty tempers a short record."""
    games = _corpus_with_newcomer("WilyWolf", games=10, first_id=771000)
    result = player_rating.compute_player_ratings(games)

    newcomer = result.all_ratings["WilyWolf"]
    real_regulars = [
        r for r in result.ratings if not player_rating.is_guest_name(r.name)
    ]
    assert real_regulars, "fixture problem: nobody cleared MIN_GAMES"
    assert newcomer.mu > max(r.mu for r in real_regulars)


def test_the_prior_loosens_as_a_newcomer_plays() -> None:
    """Monotone in games played, so nobody is stuck at the prior forever."""
    few = player_rating.compute_player_ratings(
        _corpus_with_newcomer("WilyWolf", games=5, first_id=772000)
    ).all_ratings["WilyWolf"]
    many = player_rating.compute_player_ratings(
        _corpus_with_newcomer("WilyWolf", games=40, first_id=773000)
    ).all_ratings["WilyWolf"]

    assert many.mu > few.mu, "more wins should buy more rating, not less"
    assert many.sigma < few.sigma, "more games should buy more certainty"
