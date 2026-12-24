"""`create_teams`: scoring every split, and the fudge table."""
# Uses `rated_corpus()`, since the default corpus has no ratings.

from itertools import combinations

import pytest

from radarvan import create_teams, player_rating

from corpus import rated_corpus

FOUR = frozenset({"Skip", "CoreDawg", "Syn", "Pancake"})


# --- the same-team fudge (pure) --------------------------------------------


def test_the_fudge_pulls_a_listed_pairing_toward_even() -> None:
    pair = next(iter(create_teams.SAME_TEAM_FUDGE))
    a, b = tuple(pair)
    adjusted = create_teams._apply_fudge(0.60, [a, b], ["Syn", "Pancake"])
    assert adjusted == pytest.approx(0.5 + 0.10 * create_teams.SAME_TEAM_FUDGE[pair])
    assert 0.5 < adjusted < 0.60, "the fudge should shrink the edge, not flip it"


def test_the_fudge_applies_to_whichever_side_holds_the_pair() -> None:
    pair = next(iter(create_teams.SAME_TEAM_FUDGE))
    a, b = tuple(pair)
    assert create_teams._apply_fudge(0.60, ["Syn", "Pancake"], [a, b]) == pytest.approx(
        create_teams._apply_fudge(0.60, [a, b], ["Syn", "Pancake"])
    )


def test_an_unlisted_pairing_is_untouched() -> None:
    assert (
        create_teams._apply_fudge(0.60, ["Skip", "Syn"], ["CoreDawg", "Pancake"])
        == 0.60
    )


def test_a_split_pair_is_untouched() -> None:
    """The table is about being *teammates*; opponents get no adjustment."""
    pair = next(iter(create_teams.SAME_TEAM_FUDGE))
    a, b = tuple(pair)
    assert create_teams._apply_fudge(0.60, [a, "Syn"], [b, "Pancake"]) == 0.60


def test_rate_roster_gives_an_unknown_name_the_newcomer_prior() -> None:
    """A name nobody has seen gets the prior, under its own name."""
    computed = player_rating.compute_player_ratings(rated_corpus())
    rated = create_teams.rate_roster(["Skip", "NotAPlayer"], computed)

    assert set(rated) == {"Skip", "NotAPlayer"}
    assert rated["NotAPlayer"].name == "NotAPlayer"
    assert rated["NotAPlayer"].mu == computed.newcomer_prior.mu


# --- the rating-backed entry points ----------------------------------------


@pytest.fixture(scope="module")
def rated_games():
    games = rated_corpus()
    assert player_rating.compute_player_ratings(games).ratings, (
        "fixture problem: the corpus is under MIN_GAMES, so every assertion "
        "below would be checking an empty ratings table"
    )
    return games


def test_balance_teams_only_reports_the_favoured_side(rated_games) -> None:
    scores = create_teams.balance_teams(rated_games, player_list=FOUR)
    assert scores, "no splits were scored at all"
    assert all(v >= 0.5 for v in scores.values()), (
        "only the favoured side of each matchup is stored, so every value is >= 0.5"
    )
    assert all(len(team) == 2 for team in scores)
    assert all(set(team) <= FOUR for team in scores)


def test_balance_teams_reports_calibrated_odds(rated_games) -> None:
    """These numbers are shown to people, and predict_win's are not fit for that."""
    scores = create_teams.balance_teams(rated_games, player_list=FOUR)
    rated = create_teams.rate_roster(
        FOUR, player_rating.compute_player_ratings(rated_games)
    )
    for team, score in scores.items():
        sides = [[rated[p] for p in team], [rated[p] for p in FOUR - set(team)]]
        assert score == pytest.approx(player_rating.displayed_win_probs(sides)[0])


def test_balance_teams_covers_every_distinct_split(rated_games) -> None:
    """Four players make three distinct 2v2 splits; each must be represented."""
    scores = create_teams.balance_teams(rated_games, player_list=FOUR)
    splits = {frozenset(team) for team in scores}
    all_splits = {frozenset(side) for side in combinations(FOUR, 2)}
    assert splits <= all_splits, (
        f"a stored team is not one side of a real split: {splits - all_splits}"
    )
    covered = {frozenset(FOUR) - s for s in splits} | splits
    assert covered == all_splits, "some split was not scored from either side"
    assert len(scores) == len(all_splits) // 2, (
        f"four players make 3 matchups; got {len(scores)} entries: {scores}"
    )


def test_balance_teams_returns_the_closest_matchup_first(rated_games) -> None:
    values = list(create_teams.balance_teams(rated_games, player_list=FOUR).values())
    assert values == sorted(values), "results should be sorted by win probability"


def test_balance_teams_resolves_aliases(rated_games) -> None:
    """`skp` is `Skip`, so the same rosters and probabilities come back."""

    def normalized(player_list):
        return {
            frozenset(team): round(score, 12)
            for team, score in create_teams.balance_teams(
                rated_games, player_list=player_list
            ).items()
        }

    assert normalized(frozenset({"skp", "CoreDawg", "Syn", "Pancake"})) == normalized(
        FOUR
    )


def test_every_split_is_scored_even_with_strangers_on_the_roster(rated_games) -> None:
    """Strangers take the newcomer prior, so every split is a real 2v2."""
    roster = frozenset({"Skip", "CoreDawg", "NotAPlayer", "AlsoNotAPlayer"})
    scores = create_teams.balance_teams(rated_games, player_list=roster)
    assert len(scores) == 3, f"three 2v2 matchups expected, got {scores}"
    assert all(len(team) == 2 for team in scores)


def test_a_newcomer_is_not_a_missing_player(rated_games) -> None:
    """A player under MIN_GAMES still counts, so no split is a near-certainty."""
    roster = frozenset({"Skip", "CoreDawg", "Syn", "Pancake", "Neo", "AFreshFace"})
    scores = create_teams.balance_teams(rated_games, player_list=roster)
    assert scores, "no splits were scored at all"
    assert max(scores.values()) < 0.999, (
        f"a split was scored as a certainty, which is what a short-handed team "
        f"looks like to predict_win: {scores}"
    )


def test_team_member_order_is_deterministic(rated_games) -> None:
    """Iterating a frozenset would make the order depend on PYTHONHASHSEED."""
    scores = create_teams.balance_teams(rated_games, player_list=FOUR)
    for team in scores:
        assert list(team) == sorted(team), f"{team} is not in a canonical order"


def test_each_matchup_is_reported_once(rated_games) -> None:
    """`combinations` yields an even split from both sides; report it once."""
    scores = create_teams.balance_teams(rated_games, player_list=FOUR)
    for team in scores:
        complement = tuple(sorted(FOUR - set(team)))
        assert complement not in scores, (
            f"{team} and its complement {complement} are the same matchup, "
            f"but both were reported"
        )


def test_two_aliases_for_one_player_are_one_person(rated_games) -> None:
    """`{"skp", "Skip", ...}` is a three-player roster, not a four-player one."""
    doubled = create_teams.balance_teams(
        rated_games, player_list=frozenset({"skp", "Skip", "Syn", "Pancake"})
    )
    single = create_teams.balance_teams(
        rated_games, player_list=frozenset({"Skip", "Syn", "Pancake"})
    )
    assert doubled == single
    for team in doubled:
        assert len(set(team)) == len(team), f"{team} lists the same player twice"
