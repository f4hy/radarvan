"""Post-game recap of one completed bracket set, from its games alone."""
# Always generates; routes/commentary.py does the caching. Relinking a set's games needs
# `force_refresh`.

from __future__ import annotations

import structlog

from ..api_types import BracketMatchOutput, MatchInfo
from ..cache import details_from_id
from ..db_utils import ReplayManager
from . import llm, summary_data
from .summary_prompts import RECAP_GUIDELINES

logger = structlog.get_logger(__name__)

SYSTEM_PROMPT = RECAP_GUIDELINES


def build_user_message(summary: summary_data.SummarySet) -> str:
    """The user turn, separate so it can be tested without a DB or network."""
    note = summary_data.missing_games_note(summary)
    note_block = f"{note}\n\n" if note else ""
    return (
        f"Write the post-game recap for {summary.round_name}: "
        f"{summary.player_a} vs {summary.player_b}.\n\n"
        f"{note_block}"
        "<set_result>\n"
        f"{summary_data.render_summary_set(summary)}\n"
        "</set_result>"
    )


def build_set(
    replay_manager: ReplayManager,
    bracket_match: BracketMatchOutput,
    games: list[MatchInfo],
) -> summary_data.SummarySet:
    """Load every game's details and reduce the set to recap-ready shape."""
    # `games` must be the set's linked games in the order played.
    built = []
    for match in games:
        game = summary_data.build_summary_game(
            match, details_from_id(match.id, replay_manager)
        )
        if game is None:
            logger.info(
                "skipping game with no clean 1v1 result",
                match_id=match.id,
                stage=bracket_match.match_id,
            )
            continue
        built.append(game)
    return summary_data.build_summary_set(bracket_match, built)


def build_prompt(
    replay_manager: ReplayManager,
    bracket_match: BracketMatchOutput,
    games: list[MatchInfo],
) -> llm.Prompt:
    """The exact system and user content for this set, without calling the API."""
    summary = build_set(replay_manager, bracket_match, games)
    return llm.Prompt(system=SYSTEM_PROMPT, user_message=build_user_message(summary))


def generate_summary(prompt: llm.Prompt, bracket_match: BracketMatchOutput) -> str:
    """Generate the post-game recap from ``build_prompt``'s output."""
    return llm.generate(
        prompt,
        kind="Post-game summary",
        label=(
            f"{bracket_match.player_a} vs {bracket_match.player_b} "
            f"({bracket_match.round_name})"
        ),
    )
