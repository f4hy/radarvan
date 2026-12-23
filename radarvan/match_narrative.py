"""Retell one match as ordered sentences, from facts in its details. No LLM."""
# Selection is the point: only the first player to a milestone, only ledger leaders.

from __future__ import annotations

from collections import defaultdict
from typing import NamedTuple

from .api_types import (
    General,
    KillEventOutput,
    MatchDetails,
    MatchInfo,
    MatchNarrative,
    NarrativeBeat,
)
from .game_composition import RosterSlot
from .player_ids import resolve_player_name
from . import win_curve
from .replay_files import map_display_name
from .replay_helpers import clean_object_name
from .timeline_events import BASE_SUPERWEAPON_LAUNCHES

# A superweapon launch is decisive enough to always be worth a line, but a
# 40-minute game with three nuke silos would otherwise be nothing else. The
# same cap applies to the heavy generals powers, counted separately.
MAX_SUPERWEAPON_BEATS = 6

# Only call out a single kill when it's actually a moment - anything cheaper
# than a tech structure is just a skirmish trade.
BIG_KILL_MIN_VALUE = 1500

# Only mention destroyed value on a turning point when it was substantial.
TURNING_POINT_MIN_VALUE = 1000

# The turning point names at most this many launches/powers from its window.
MAX_TURNING_POINT_LAUNCHES = 2


def _canonical_names(match: MatchInfo) -> dict[str, str]:
    """Raw in-game name -> canonical name, for this match's competitors."""
    # Colour disambiguates the shared "pc" alias.
    return {
        slot.name: resolve_player_name(slot.name, slot.color)
        for slot in match.roster().competitors
        if slot.name
    }


def _name(canonical: dict[str, str], raw: str) -> str:
    return canonical.get(raw, raw)


class Side(NamedTuple):
    """One side of the match and whether it won."""

    slots: list[RosterSlot]
    won: bool


def _sides(match: MatchInfo) -> list[Side]:
    """The match's sides in a stable order, each flagged with whether it won."""
    # In an FFA `participants` is empty, so each player is a side with their own `won`.
    grouped: dict[int, list[RosterSlot]] = defaultdict(list)
    for slot in match.roster().participants:
        grouped[slot.team].append(slot)
    if grouped:
        return [
            Side(slots=slots, won=team == match.winning_team)
            for team, slots in sorted(grouped.items())
        ]
    return [Side(slots=[slot], won=slot.won) for slot in match.roster().competitors]


def _display_map(match: MatchInfo) -> str:
    """The map as the rest of the app shows it - stored as a path, read as a name."""
    return map_display_name(match.map)


def _join(names: list[str]) -> str:
    """ "a", "a & b", "a, b & c"."""
    if not names:
        return "nobody"
    if len(names) == 1:
        return names[0]
    return f"{', '.join(names[:-1])} & {names[-1]}"


def _side(slots: list[RosterSlot], canonical: dict[str, str]) -> str:
    return _join([_name(canonical, s.name) for s in slots])


def _with_generals(slots: list[RosterSlot], canonical: dict[str, str]) -> str:
    return _join(
        [f"{_name(canonical, s.name)} ({General(s.general).name})" for s in slots]
    )


def _headline(match: MatchInfo, canonical: dict[str, str]) -> str:
    """One line naming the result, the map and the length."""
    sides = _sides(match)
    length = f"{match.duration_minutes:.0f} min"
    won = [side for side in sides if side.won]
    lost = [side for side in sides if not side.won]
    if not won or not lost:
        listed = " vs ".join(_side(side.slots, canonical) for side in sides)
        state = match.incomplete or "no result recorded"
        return f"{listed} on {_display_map(match)} - {length}, {state}"
    winners = _join([_side(side.slots, canonical) for side in won])
    losers = _join([_side(side.slots, canonical) for side in lost])
    return f"{winners} beat {losers} on {_display_map(match)} in {length}"


def _setup_beat(match: MatchInfo, canonical: dict[str, str]) -> NarrativeBeat:
    lineup = " vs ".join(
        _with_generals(side.slots, canonical) for side in _sides(match)
    )
    category = match.composition.category if match.composition else "game"
    return NarrativeBeat(
        kind="setup",
        text=f"{category} on {_display_map(match)}. {lineup}.",
    )


def _first_blood_beats(
    details: MatchDetails, canonical: dict[str, str]
) -> list[NarrativeBeat]:
    beats = []
    if details.first_blood is not None:
        event = details.first_blood
        beats.append(
            NarrativeBeat(
                kind="first_blood",
                at_minute=event.atMinute,
                player_name=_name(canonical, event.attacker),
                text=(
                    f"{_name(canonical, event.attacker)} drew first blood on "
                    f"{_name(canonical, event.victim)}."
                ),
            )
        )
    if details.building_first_blood is not None:
        event = details.building_first_blood
        beats.append(
            NarrativeBeat(
                kind="first_blood",
                at_minute=event.atMinute,
                player_name=_name(canonical, event.attacker),
                text=(
                    f"{_name(canonical, event.attacker)} took down the first "
                    f"building, {_name(canonical, event.victim)}'s."
                ),
            )
        )
    return beats


def _earliest(times: dict[str, float]) -> tuple[str, float] | None:
    """The (player, minute) that got there first, or None if nobody did."""
    if not times:
        return None
    raw = min(times, key=lambda key: times[key])
    return raw, times[raw]


def _milestone_beats(
    details: MatchDetails, canonical: dict[str, str]
) -> list[NarrativeBeat]:
    """The first player to reach each milestone."""
    beats = []
    rank_5 = _earliest(details.time_to_rank_5)
    if rank_5 is not None:
        raw, minute = rank_5
        beats.append(
            NarrativeBeat(
                kind="milestone",
                at_minute=minute,
                player_name=_name(canonical, raw),
                text=f"{_name(canonical, raw)} was first to generals rank 5.",
            )
        )
    search_destroy = _earliest(details.time_to_search_destroy)
    if search_destroy is not None:
        raw, minute = search_destroy
        beats.append(
            NarrativeBeat(
                kind="milestone",
                at_minute=minute,
                player_name=_name(canonical, raw),
                text=f"{_name(canonical, raw)} flipped to Search & Destroy.",
            )
        )
    return beats


def _collapse_beats(
    details: MatchDetails, canonical: dict[str, str]
) -> list[NarrativeBeat]:
    """Every player who went "hunted": no dozer left and no way to build one."""
    return [
        NarrativeBeat(
            kind="collapse",
            at_minute=minute,
            player_name=_name(canonical, raw),
            text=f"{_name(canonical, raw)} went hunted - no dozers, no way back.",
        )
        for raw, minute in sorted(details.time_to_hunted.items(), key=lambda kv: kv[1])
    ]


class _Launches(NamedTuple):
    """When a (player, weapon) pair first fired, and how often."""

    # `times`, because a NamedTuple field called `count` shadows tuple.count.

    first_minute: float
    times: int


def is_base_superweapon(event_name: str) -> bool:
    """A launch from one of the three base-built superweapons."""
    # The engine also tags generals powers like the Spectre Gunship `Superweapon*`.
    return any(kw in event_name for kw in BASE_SUPERWEAPON_LAUNCHES)


def _launch_clause(who: str, weapon: str, times: int = 1) -> str:
    """The category is named in the words, not left to ``kind`` - see ``_superweapon_beats``."""
    repeat = f" (x{times})" if times > 1 else ""
    if is_base_superweapon(weapon):
        return f"{who} launched the {weapon} superweapon{repeat}"
    return f"{who} called in the {weapon} generals power{repeat}"


def _grouped_activations(
    details: MatchDetails, *, base_superweapons: bool
) -> list[tuple[tuple[str, str], _Launches]]:
    """Activations grouped by (player, weapon), ordered by first use."""
    grouped: dict[tuple[str, str], _Launches] = {}
    for event in details.timeline_events:
        if event.event_type != "superweapon_activated":
            continue
        if is_base_superweapon(event.event_name) != base_superweapons:
            continue
        key = (event.player_name, event.event_name)
        seen = grouped.get(key)
        grouped[key] = _Launches(
            first_minute=(
                event.at_minute
                if seen is None
                else min(seen.first_minute, event.at_minute)
            ),
            times=1 if seen is None else seen.times + 1,
        )
    return sorted(grouped.items(), key=lambda item: item[1].first_minute)


def _superweapon_beats(
    details: MatchDetails, canonical: dict[str, str]
) -> list[NarrativeBeat]:
    """Launches from the base-built superweapons."""
    # The text says "superweapon" itself, since not every consumer reads `kind`.
    beats = []
    for (raw, weapon), launches in _grouped_activations(
        details, base_superweapons=True
    )[:MAX_SUPERWEAPON_BEATS]:
        beats.append(
            NarrativeBeat(
                kind="superweapon",
                at_minute=launches.first_minute,
                player_name=_name(canonical, raw),
                text=f"{_launch_clause(_name(canonical, raw), weapon, launches.times)}.",
            )
        )
    return beats


def _power_beats(
    details: MatchDetails, canonical: dict[str, str]
) -> list[NarrativeBeat]:
    """The heavy generals powers (EMP, anthrax, gunships); the rest are routine."""
    beats = []
    for (raw, power), launches in _grouped_activations(
        details, base_superweapons=False
    )[:MAX_SUPERWEAPON_BEATS]:
        beats.append(
            NarrativeBeat(
                kind="power",
                at_minute=launches.first_minute,
                player_name=_name(canonical, raw),
                text=f"{_launch_clause(_name(canonical, raw), power, launches.times)}.",
            )
        )
    return beats


def _biggest_kill_beat(
    details: MatchDetails, canonical: dict[str, str]
) -> NarrativeBeat | None:
    """The single most expensive thing destroyed all game, if it was worth it."""

    def value(event: KillEventOutput) -> int:
        return event.value

    kills = [
        event for event in details.kill_events if event.value >= BIG_KILL_MIN_VALUE
    ]
    if not kills:
        return None
    best = max(kills, key=value)
    killer = clean_object_name(best.killer) or best.killer
    victim = clean_object_name(best.victim) or best.victim
    return NarrativeBeat(
        kind="damage",
        at_minute=best.at_minute,
        player_name=_name(canonical, best.killer_player),
        text=(
            f"Priciest kill of the game: {_name(canonical, best.killer_player)}'s "
            f"{killer} killed {_name(canonical, best.victim_player)}'s {victim} "
            f"(${best.value:,})."
        ),
    )


def _launches_between(
    details: MatchDetails, canonical: dict[str, str], swing: win_curve.Swing
) -> list[str]:
    fired = dict.fromkeys(
        (event.player_name, event.event_name)
        for event in details.timeline_events
        if event.event_type == "superweapon_activated"
        and swing.contains(event.at_minute)
    )
    return [
        _launch_clause(_name(canonical, raw), weapon)
        for raw, weapon in list(fired)[:MAX_TURNING_POINT_LAUNCHES]
    ]


def _turning_point_beat(
    match: MatchInfo, details: MatchDetails, canonical: dict[str, str]
) -> NarrativeBeat | None:
    """The model's biggest move toward the winners, and what happened in it."""
    # No beat if nothing did. Worded as the model's read, never as fact.
    curve = win_curve.winner_curve(details.win_prob_over_time)
    swing = win_curve.biggest_swing(curve) if curve is not None else None
    if swing is None:
        return None
    sides = _sides(match)
    winning = [side for side in sides if side.won]
    if len(sides) != 2 or len(winning) != 1:
        return None
    winners = winning[0]
    winner_raw = {slot.name for slot in winners.slots}
    loser_raw = {slot.name for side in sides if not side.won for slot in side.slots}

    won_value = lost_value = 0
    for event in details.kill_events:
        if not swing.contains(event.at_minute):
            continue
        if event.killer_player in winner_raw:
            won_value += event.value
        elif event.killer_player in loser_raw:
            lost_value += event.value

    evidence = []
    if max(won_value, lost_value) >= TURNING_POINT_MIN_VALUE:
        evidence.append(f"they destroyed ${won_value:,} and lost ${lost_value:,}")
    evidence.extend(_launches_between(details, canonical, swing))
    evidence.extend(
        f"{_name(canonical, raw)} went hunted"
        for raw, minute in sorted(details.time_to_hunted.items(), key=lambda kv: kv[1])
        if swing.contains(minute)
    )

    if not evidence:
        return None

    label = "Turning point" if swing.flipped_lead else "Decisive stretch"
    text = (
        f"{label}: the model's odds for {_side(winners.slots, canonical)} went from "
        f"{swing.start_prob * 100:.0f}% to {swing.end_prob * 100:.0f}% between "
        f"{swing.start_minute:.1f} and {swing.end_minute:.1f} min - "
        f"{'; '.join(evidence)}."
    )
    return NarrativeBeat(kind="turning_point", at_minute=swing.start_minute, text=text)


def _leader(totals: dict[str, int | float]) -> tuple[str, float] | None:
    if not totals:
        return None
    raw = max(totals, key=lambda key: totals[key])
    if totals[raw] <= 0:
        return None
    return raw, float(totals[raw])


def _ledger_beats(
    details: MatchDetails, canonical: dict[str, str]
) -> list[NarrativeBeat]:
    """Closing, untimed beats: who earned most, who destroyed most, who clicked most."""
    beats = []
    earned = _leader({**details.player_money_collected})
    if earned is not None:
        raw, amount = earned
        beats.append(
            NarrativeBeat(
                kind="economy",
                player_name=_name(canonical, raw),
                text=f"{_name(canonical, raw)} banked the most, ${amount:,.0f}.",
            )
        )
    destroyed: dict[str, int | float] = defaultdict(int)
    for event in details.kill_events:
        destroyed[event.killer_player] += event.value
    top_damage = _leader(dict(destroyed))
    if top_damage is not None:
        raw, amount = top_damage
        beats.append(
            NarrativeBeat(
                kind="damage",
                player_name=_name(canonical, raw),
                text=(
                    f"{_name(canonical, raw)} did the most damage, "
                    f"${amount:,.0f} destroyed."
                ),
            )
        )
    apms = {entry.player_name: entry.apm for entry in details.apms}
    fastest = _leader(dict(apms))
    if fastest is not None:
        raw, rate = fastest
        beats.append(
            NarrativeBeat(
                kind="tempo",
                player_name=_name(canonical, raw),
                text=f"{_name(canonical, raw)} had the fastest hands at {rate:.0f} APM.",
            )
        )
    return beats


def _result_beat(match: MatchInfo, canonical: dict[str, str]) -> NarrativeBeat:
    won = [side for side in _sides(match) if side.won]
    if not won:
        return NarrativeBeat(
            kind="result",
            text=(
                f"No result recorded after {match.duration_minutes:.1f} minutes"
                + (f" ({match.incomplete})." if match.incomplete else ".")
            ),
        )
    winners = _join([_side(side.slots, canonical) for side in won])
    return NarrativeBeat(
        kind="result",
        text=f"{winners} took it at {match.duration_minutes:.1f} minutes.",
    )


def _tournament_label(match: MatchInfo) -> str | None:
    """ "spring-cup - Winners Semifinal", or None for a casual game."""
    tag = match.tournament
    if tag is None:
        return None
    return f"{tag.slug} - {tag.round_name}" if tag.round_name else tag.slug


def build_narrative(match: MatchInfo, details: MatchDetails | None) -> MatchNarrative:
    """The match as an ordered story: setup, timeline, then the ledger."""
    # `details` is None for an unparsed replay; the headline still works.
    canonical = _canonical_names(match)
    headline = _headline(match, canonical)
    tournament = _tournament_label(match)
    if details is None:
        return MatchNarrative(
            match_id=match.id,
            headline=headline,
            beats=[],
            started_at=match.timestamp,
            duration_minutes=match.duration_minutes,
            tournament=tournament,
        )

    timed = [
        *_first_blood_beats(details, canonical),
        *_milestone_beats(details, canonical),
        *_superweapon_beats(details, canonical),
        *_power_beats(details, canonical),
        *_collapse_beats(details, canonical),
    ]
    big_kill = _biggest_kill_beat(details, canonical)
    if big_kill is not None:
        timed.append(big_kill)
    turning_point = _turning_point_beat(match, details, canonical)
    if turning_point is not None:
        timed.append(turning_point)
    # `at_minute` is set on every beat in `timed` by construction; the `or 0.0`
    # is for the type checker rather than a real case.
    timed.sort(key=lambda beat: beat.at_minute or 0.0)

    beats = [
        _setup_beat(match, canonical),
        *timed,
        *_ledger_beats(details, canonical),
        _result_beat(match, canonical),
    ]
    return MatchNarrative(
        match_id=match.id,
        headline=headline,
        beats=beats,
        started_at=match.timestamp,
        duration_minutes=match.duration_minutes,
        tournament=tournament,
    )
