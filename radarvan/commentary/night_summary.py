"""The once-a-night, LLM-written game-night recap."""
# Only the nightly job and the ops endpoint may call this. Dates are unbounded, so
# generating on a page view would bill for every old night someone opens.
# Always generates; callers check for an existing recap.

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import structlog

from ..api_types import GameNightRecap, MatchNarrative
from ..queries.game_night import NightGame
from ..repositories import GameNightSummaryRepo
from ..run_slot import RunSlot
from ..utils import GAME_NIGHT_TZ
from . import llm
from .night_prompts import NIGHT_GUIDELINES

logger = structlog.get_logger(__name__)

SYSTEM_PROMPT = NIGHT_GUIDELINES

# The nightly job and a manual ops run could otherwise both pay for the same night.
generation_lock = asyncio.Lock()
# An ops run claimed by its handler and released by its background task.
manual_run = RunSlot()


def busy() -> bool:
    return generation_lock.locked() or manual_run.held


# Below this the deterministic recap says it all, and it is often a stray upload.
MIN_MATCHES_FOR_SUMMARY = 2

# Caps the prompt for a marathon, or a backlog of uploads landing on one night.
MAX_GAMES_RENDERED = 20

# A gap this long counts as a break; loading the next map takes 1-6 minutes. Computed
# here because LLMs get gap arithmetic wrong.
MIN_BREAK_MINUTES = 20.0


def _local(when: datetime) -> str:
    """Stored UTC as US Eastern, which is what a game night is dated in."""
    return f"{when.astimezone(GAME_NIGHT_TZ):%-I:%M%p}".replace("AM", "am").replace(
        "PM", "pm"
    )


def _render_clock(recap: GameNightRecap) -> str | None:
    if recap.started_at is None or recap.ended_at is None:
        return None
    span = recap.ended_at - recap.started_at
    hours = span.total_seconds() / 3600
    return (
        f"first game {_local(recap.started_at)}, last game ended "
        f"{_local(recap.ended_at)} ({hours:.1f}h wall clock, "
        f"{recap.total_minutes:.0f} min of it actually in game)"
    )


def _render_standings(recap: GameNightRecap) -> list[str]:
    lines = []
    for line in recap.players:
        parts = [f"  {line.player}: {line.wins}-{line.losses}"]
        if line.best_streak > 1:
            parts.append(f"best streak {line.best_streak}")
        if line.best_apm is not None:
            parts.append(f"top APM {line.best_apm:.0f}")
        if line.generals:
            parts.append(f"dealt {', '.join(line.generals)}")
        lines.append(" - ".join(parts))
    return lines


def _ended_at(narrative: MatchNarrative) -> datetime | None:
    if narrative.started_at is None:
        return None
    return narrative.started_at + timedelta(minutes=narrative.duration_minutes)


def _render_span(narrative: MatchNarrative) -> str:
    """ "9:38pm-9:48pm - ": the whole window, so breaks aren't misread as games."""
    ended = _ended_at(narrative)
    if narrative.started_at is None or ended is None:
        return ""
    return f"{_local(narrative.started_at)}-{_local(ended)} - "


def _render_break(previous: MatchNarrative, current: MatchNarrative) -> str | None:
    """ "-- 38 min break --" between two games, when there really was one."""
    ended = _ended_at(previous)
    if ended is None or current.started_at is None:
        return None
    minutes = (current.started_at - ended).total_seconds() / 60
    if minutes < MIN_BREAK_MINUTES:
        return None
    return f"-- {minutes:.0f} min break --"


def tournament_tag(narrative: MatchNarrative) -> str:
    return f"[TOURNAMENT: {narrative.tournament}] " if narrative.tournament else ""


def render_timeline(narrative: MatchNarrative, indent: str) -> list[str]:
    """The narrative's stamped beats, one line each, minus the two the headline restates."""
    lines = []
    for beat in narrative.beats:
        # The headline already carries the lineup and the result.
        if beat.kind in {"setup", "result"}:
            continue
        stamp = f"{beat.at_minute:.1f}min - " if beat.at_minute is not None else ""
        lines.append(f"{indent}{stamp}{beat.text}")
    return lines


def _render_narrative(game: NightGame) -> list[str]:
    narrative = game.narrative
    span = _render_span(narrative)
    label = tournament_tag(narrative)
    if game.uncounted is not None:
        # Ahead of the tournament tag because it is the stronger caveat: this
        # game happened and its beats are real, but its result is in none of
        # the numbers above.
        label = f"[NOT IN THE STANDINGS - {game.uncounted}] {label}"
    return [
        f"  {span}{label}{narrative.headline}",
        *render_timeline(narrative, "    "),
    ]


def render_night(recap: GameNightRecap, games: list[NightGame]) -> str:
    """The night as labeled plain text."""
    sections: list[str] = []

    shape = [f"Games played: {recap.match_count}"]
    if recap.counted_matches != recap.match_count:
        shape.append(
            f"Of those, {recap.counted_matches} were decided competitive games. "
            "The rest were still played and are still below in GAME BY GAME, "
            "marked [NOT IN THE STANDINGS] with the reason - their results are "
            "in none of the numbers above."
        )
    if recap.formats:
        shape.append(
            "Formats: "
            + ", ".join(f"{count}x {fmt}" for fmt, count in recap.formats.items())
        )
    if recap.maps:
        shape.append(
            "Maps: "
            + ", ".join(f"{name} ({count})" for name, count in recap.maps.items())
        )
    clock = _render_clock(recap)
    if clock is not None:
        shape.append(f"Clock: {clock}")
    if recap.median_minutes is not None:
        shape.append(f"Median game length: {recap.median_minutes:.1f} min")
    sections.append("THE NIGHT\n" + "\n".join(shape))

    if recap.players:
        sections.append("STANDINGS\n" + "\n".join(_render_standings(recap)))

    if recap.highlights:
        sections.append(
            "HIGHLIGHTS\n"
            + "\n".join(f"  {item.title}: {item.detail}" for item in recap.highlights)
        )

    if games:
        # Unnumbered, because readers never see a "Game 6" label the model might quote.
        blocks: list[str] = []
        previous: MatchNarrative | None = None
        for game in games[:MAX_GAMES_RENDERED]:
            if previous is not None:
                gap = _render_break(previous, game.narrative)
                if gap is not None:
                    blocks.append(gap)
            blocks.append("\n".join(_render_narrative(game)))
            previous = game.narrative
        sections.append("GAME BY GAME\n" + "\n\n".join(blocks))

    return "\n\n".join(sections)


def build_user_message(recap: GameNightRecap, games: list[NightGame]) -> str:
    """The user turn, separate so it can be tested without a DB or network."""
    return (
        f"Write the game-night recap for {recap.date:%A %-d %B %Y}.\n\n"
        "<game_night>\n"
        f"{render_night(recap, games)}\n"
        "</game_night>"
    )


def build_prompt(recap: GameNightRecap, games: list[NightGame]) -> llm.Prompt:
    """The exact system and user content for this night, without calling the API."""
    return llm.Prompt(
        system=SYSTEM_PROMPT, user_message=build_user_message(recap, games)
    )


def generate_summary(recap: GameNightRecap, games: list[NightGame]) -> str:
    """Generate one night's recap. Always spends a real call."""
    prompt = build_prompt(recap, games)
    return llm.generate(
        prompt,
        kind="Game night recap",
        label=f"{recap.date} ({recap.match_count} games)",
    )


async def generate_and_store(
    recap: GameNightRecap,
    games: list[NightGame],
    summaries: GameNightSummaryRepo,
) -> None:
    """Generate this night's recap and persist it. **Spends a real LLM call.**"""
    # Doesn't check for an existing row. `match_count` is what the text was written
    # from, so a night that gains games later can be recognised.
    async with generation_lock:
        text = await asyncio.to_thread(generate_summary, recap, games)
        summaries.save_night_summary(
            recap.date, text, llm.active_provider(), recap.match_count
        )
