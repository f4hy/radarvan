"""Pre-game matchup commentary from the profile, head-to-head and bracket data."""
# Always generates; routes/commentary.py does the caching. Its key has no time
# component, so a cached blurb goes stale as the tournament moves on;
# `force_refresh=true` redoes it.

from __future__ import annotations

import asyncio

import structlog

from ..api_types import BracketTournamentOutput, MatchInfo
from ..db_utils import ReplayManager
from ..repositories import BracketRepo
from .. import queries
from ..queries import bracket as query_bracket
from ..queries import players as query_players
from ..queries import tournaments as query_tournaments
from . import hype_data, llm
from .commentary_prompts import GUIDELINES
from typing import NamedTuple

logger = structlog.get_logger(__name__)

SYSTEM_PROMPT = GUIDELINES

# Re-exported so callers of this module (the route, its tests) don't need to
# know the provider plumbing moved to `llm`.
PROVIDER_ENV = llm.PROVIDER_ENV
MatchupPrompt = llm.Prompt
CommentaryGenerationError = llm.CommentaryGenerationError
active_provider = llm.active_provider
commentary_available = llm.commentary_available


def build_user_message(
    round_name: str,
    player1: str,
    player2: str,
    player1_data: hype_data.HypePlayerData,
    player2_data: hype_data.HypePlayerData,
    h2h_1v1: hype_data.HypeHeadToHead,
    h2h_all: hype_data.HypeHeadToHead,
    ratings_context: hype_data.HypeRatingsContext,
    tournament_context: hype_data.HypeTournamentContext | None = None,
) -> str:
    """The user turn: the ask plus every data payload, labeled."""
    # The tournament block leads, as the only one about the current competition.
    tournament_block = ""
    if tournament_context is not None:
        rendered = hype_data.render_tournament_context(tournament_context)
        if rendered:
            tournament_block = (
                f"<tournament_so_far>\n{rendered}\n</tournament_so_far>\n\n"
            )
    return (
        f"Generate the pre-game hype commentary for {round_name}: {player1} vs {player2}.\n\n"
        f"{tournament_block}"
        f'<player1_profile player="{player1}">\n'
        f"{hype_data.render_player_data(player1_data)}\n"
        "</player1_profile>\n\n"
        f'<player2_profile player="{player2}">\n'
        f"{hype_data.render_player_data(player2_data)}\n"
        "</player2_profile>\n\n"
        "<head_to_head_1v1>\n"
        f"{hype_data.render_head_to_head(h2h_1v1)}\n"
        "</head_to_head_1v1>\n\n"
        "<head_to_head_all_formats>\n"
        f"{hype_data.render_head_to_head(h2h_all)}\n"
        "</head_to_head_all_formats>\n\n"
        "<team_game_ratings>\n"
        f"{hype_data.render_ratings_context(ratings_context)}\n"
        "</team_game_ratings>"
    )


class TournamentInputs(NamedTuple):
    """The resolved (possibly redacted) bracket and the games linked to it."""

    bracket_output: BracketTournamentOutput | None
    tournament_games: list[MatchInfo]


def _tournament_inputs(
    replay_manager: ReplayManager,
) -> TournamentInputs:
    """The resolved bracket and every game linked to it."""
    # Never a preview: one cached row serves everyone.
    bracket_repo = BracketRepo(replay_manager.session)
    bracket_output = query_bracket.active_bracket(bracket_repo, allow_preview=False)
    if bracket_output is None:
        return TournamentInputs(bracket_output=None, tournament_games=[])

    active = bracket_repo.get_active()
    if active is None or active.tournament_id is None:
        # A bracket that has never been through sync_links has no registry
        # row, so no games are linked to it yet - the set results on the
        # bracket itself are still worth having.
        return TournamentInputs(bracket_output=bracket_output, tournament_games=[])
    parent = replay_manager.get_tournament_by_id(active.tournament_id)
    if parent is None:
        return TournamentInputs(bracket_output=bracket_output, tournament_games=[])
    return TournamentInputs(
        bracket_output=bracket_output,
        tournament_games=query_tournaments.linked_games(
            replay_manager, replay_manager, parent.id
        ),
    )


def build_prompt(
    replay_manager: ReplayManager, player1: str, player2: str, round_name: str
) -> MatchupPrompt:
    """The exact system and user content for this matchup, without calling the API."""
    # player1/player2 must already be alias-resolved.
    profile1 = query_players.player_profile_payload(replay_manager, player1)
    profile2 = query_players.player_profile_payload(replay_manager, player2)
    # Per-player form goes in each profile; the ordinals go only in one whole-population
    # block.
    ratings = query_players.player_ratings_payload(
        queries.competitive_games(replay_manager)
    )
    ratings_context = hype_data.build_hype_ratings_context(
        ratings.player_rating, player1, player2
    )
    # Safe here: build_prompt only runs in a sync context with no event loop.
    h2h_1v1 = asyncio.run(
        query_players.player_head_to_head_detail(
            queries.competitive_games(replay_manager, game_format="1v1"),
            player1,
            player2,
        )
    )
    h2h_all = asyncio.run(
        query_players.player_head_to_head_detail(
            queries.competitive_games(replay_manager),
            player1,
            player2,
        )
    )
    bracket_output, tournament_games = _tournament_inputs(replay_manager)
    user_message = build_user_message(
        round_name,
        player1,
        player2,
        hype_data.build_hype_player_data(
            profile1, ratings.player_form.get(player1, [])
        ),
        hype_data.build_hype_player_data(
            profile2, ratings.player_form.get(player2, [])
        ),
        hype_data.build_hype_head_to_head(h2h_1v1),
        hype_data.build_hype_head_to_head(h2h_all),
        ratings_context,
        hype_data.build_hype_tournament_context(
            bracket_output, tournament_games, player1, player2
        ),
    )
    return MatchupPrompt(system=SYSTEM_PROMPT, user_message=user_message)


def generate_commentary(prompt: llm.Prompt, player1: str, player2: str) -> str:
    """Generate pre-game commentary from ``build_prompt``'s output."""
    return llm.generate(
        prompt, kind="Matchup commentary", label=f"{player1} vs {player2}"
    )
