"""Double-elimination bracket for 9-16 entrants: topology and pure resolution."""
# Always 16 slots; missing entrants are round-1 byes.
# The losers bracket is built by *dependency depth*, not winners-round number: depth is
# how many rounds of real (non-bye) games must finish before a match can be played. Byes
# give matches in one round different depths, and depth is what decides when a loser is
# available to drop.
# Any pairing can cause an immediate rematch, so `_pair_safely` searches for an order
# without one instead of relying on hand-derived rotations.

import itertools
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Literal, NamedTuple

BracketType = Literal["W", "L", "GF"]
MatchStatus = Literal["pending", "ready", "completed", "not_applicable"]

MIN_PLAYERS = 9
MAX_PLAYERS = 16


@dataclass(frozen=True)
class Seed:
    seed: int


@dataclass(frozen=True)
class WinnerOf:
    match_id: str


@dataclass(frozen=True)
class LoserOf:
    match_id: str


Source = Seed | WinnerOf | LoserOf


@dataclass(frozen=True)
class MatchDef:
    match_id: str
    bracket: BracketType
    round_number: int
    round_name: str
    slot_a: Source
    slot_b: Source


@dataclass
class Topology:
    matches: list[MatchDef]
    bye_seeds: list[int]


def seed_order(n: int) -> list[int]:
    """Standard seeding order for a bracket of size n, so top seeds meet late."""
    if n == 1:
        return [1]
    prev = seed_order(n // 2)
    result: list[int] = []
    for s in prev:
        result.append(s)
        result.append(n + 1 - s)
    return result


_SEED_ORDER_16 = seed_order(16)


def _match_origin(src: Source) -> str | None:
    """The match ``src`` was produced by, or None for a raw seed."""
    return None if isinstance(src, Seed) else src.match_id


def _would_rematch(a: Source, b: Source, matches_by_id: dict[str, MatchDef]) -> bool:
    """Whether pairing these could replay the match one of them just came from."""
    # Either both come from one match, or one's match had the other's opposite outcome
    # as an input.

    def risk(near: Source, far: Source) -> bool:
        x = _match_origin(near)
        z_id = _match_origin(far)
        if x is None or z_id is None:
            return False
        if z_id == x:
            return True
        complement: Source = LoserOf(x) if isinstance(near, WinnerOf) else WinnerOf(x)
        z = matches_by_id.get(z_id)
        return z is not None and complement in (z.slot_a, z.slot_b)

    return risk(a, b) or risk(b, a)


def _pair_safely(
    pool_a: list[Source],
    pool_b: list[Source],
    matches_by_id: dict[str, MatchDef],
) -> list[Source]:
    """`pool_b` reordered so zipping it with `pool_a` causes no immediate rematch."""
    # Tries the given order, then rotations, then every permutation.
    n = len(pool_b)
    for shift in range(n):
        candidate = pool_b[shift:] + pool_b[:shift]
        if all(
            not _would_rematch(a, b, matches_by_id)
            for a, b in zip(pool_a, candidate, strict=True)
        ):
            return candidate
    for perm in itertools.permutations(pool_b):
        if all(
            not _would_rematch(a, b, matches_by_id)
            for a, b in zip(pool_a, perm, strict=True)
        ):
            return list(perm)
    # No safe order exists; pair as given so the bracket still completes.
    return pool_b


class RoundBuild(NamedTuple):
    """`sources` carry into the next step; `matches` are the ones just built."""

    sources: list[Source]
    matches: list[MatchDef]


def _reduce_to(
    pool: list[Source],
    target: int,
    round_counter: list[int],
    matches_by_id: dict[str, MatchDef],
) -> RoundBuild:
    """Self-pair `pool` down to `target`, mirroring its ends inward."""
    # `matches_by_id` must hold every match so far for the rematch check; new ones are
    # added to it.
    all_matches: list[MatchDef] = []
    while len(pool) > target:
        length = len(pool)
        new_len = max(target, -(-length // 2))  # ceil(length / 2)
        k = length - new_len
        round_counter[0] += 1
        rnum = round_counter[0]
        pool_a = pool[:k]
        mirror = [pool[length - 1 - i] for i in range(k)]
        pool_b = _pair_safely(pool_a, mirror, matches_by_id)
        matches = [
            MatchDef(f"LB{rnum}-{i + 1}", "L", rnum, f"Losers Round {rnum}", a, b)
            for i, (a, b) in enumerate(zip(pool_a, pool_b, strict=True))
        ]
        matches_by_id.update({m.match_id: m for m in matches})
        leftover = pool[k : length - k]
        pool = [WinnerOf(m.match_id) for m in matches] + leftover
        all_matches += matches
    return RoundBuild(sources=pool, matches=all_matches)


def _merge_droppers(
    survivors: list[Source],
    incoming: list[Source],
    round_counter: list[int],
    matches_by_id: dict[str, MatchDef],
    final_round_name: str | None = None,
) -> RoundBuild:
    """Level the losers' survivors with the new droppers, then pair them 1:1."""
    matches: list[MatchDef] = []
    if len(survivors) > len(incoming):
        survivors, ms = _reduce_to(
            survivors, len(incoming), round_counter, matches_by_id
        )
        matches += ms
    elif len(incoming) > len(survivors):
        incoming, ms = _reduce_to(
            incoming, len(survivors), round_counter, matches_by_id
        )
        matches += ms
    round_counter[0] += 1
    rnum = round_counter[0]
    name = final_round_name or f"Losers Round {rnum}"
    ordered_incoming = _pair_safely(survivors, incoming, matches_by_id)
    merge_matches = [
        MatchDef(f"LB{rnum}-{i + 1}", "L", rnum, name, a, b)
        for i, (a, b) in enumerate(zip(survivors, ordered_incoming, strict=True))
    ]
    matches_by_id.update({m.match_id: m for m in merge_matches})
    matches += merge_matches
    return RoundBuild(
        sources=[WinnerOf(m.match_id) for m in merge_matches], matches=matches
    )


def _match_depths(wb_matches: list[MatchDef]) -> dict[str, int]:
    """Rounds of real (non-bye) games that must finish before each match can start."""
    by_id = {m.match_id: m for m in wb_matches}
    depths: dict[str, int] = {}

    def depth_of_source(src: Source) -> int:
        return 0 if isinstance(src, Seed) else depth_of_match(src.match_id)

    def depth_of_match(match_id: str) -> int:
        if match_id not in depths:
            m = by_id[match_id]
            depths[match_id] = 1 + max(
                depth_of_source(m.slot_a), depth_of_source(m.slot_b)
            )
        return depths[match_id]

    for m in wb_matches:
        depth_of_match(m.match_id)
    return depths


def _pair_round(
    sources: list[Source], round_number: int, round_name: str, id_prefix: str
) -> RoundBuild:
    """Pair consecutive `sources` into one bye-free winners-bracket round."""
    matches = [
        MatchDef(f"{id_prefix}-{i}", "W", round_number, round_name, a, b)
        for i, (a, b) in enumerate(
            zip(sources[0::2], sources[1::2], strict=True), start=1
        )
    ]
    return RoundBuild(sources=[WinnerOf(m.match_id) for m in matches], matches=matches)


@lru_cache(maxsize=1)
def known_round_names() -> frozenset[str]:
    """Every `round_name` a bracket can produce."""
    # Bounds the round names commentary accepts, since each new cache key is billable.
    return frozenset(
        m.round_name
        for n in range(MIN_PLAYERS, MAX_PLAYERS + 1)
        for m in build_topology(n).matches
    )


@lru_cache(maxsize=8)
def build_topology(num_players: int) -> Topology:
    """The full topology for `num_players` (9-16) in 16 slots."""
    if not (MIN_PLAYERS <= num_players <= MAX_PLAYERS):
        raise ValueError(
            f"num_players must be between {MIN_PLAYERS} and {MAX_PLAYERS}, "
            f"got {num_players}"
        )

    matches: list[MatchDef] = []
    bye_seeds: list[int] = []

    # Byes go to seeds whose seed_order(16) partner exceeds num_players, always the
    # lower of the pair.
    pairs = list(zip(_SEED_ORDER_16[0::2], _SEED_ORDER_16[1::2], strict=True))
    round1_sources: list[Source] = []
    wb1_count = 0
    for x, y in pairs:
        if y > num_players:
            bye_seeds.append(x)
            round1_sources.append(Seed(x))
        else:
            wb1_count += 1
            match_id = f"WB1-{wb1_count}"
            matches.append(
                MatchDef(match_id, "W", 1, "Winners Round 1", Seed(x), Seed(y))
            )
            round1_sources.append(WinnerOf(match_id))

    # Winners bracket round 2 (always a clean 8 -> 4, no more byes ever),
    # semifinals (4 -> 2), and final (2 -> 1) - three rounds of the same
    # bye-free pairing, just with a different round number/name/id prefix.
    round2_sources, wb2_matches = _pair_round(
        round1_sources, 2, "Winners Round 2", "WB2"
    )
    matches += wb2_matches
    round3_sources, wb3_matches = _pair_round(
        round2_sources, 3, "Winners Semifinal", "WB3"
    )
    matches += wb3_matches
    _, wb4_matches = _pair_round(round3_sources, 4, "Winners Final", "WB4")
    matches += wb4_matches
    wb_final_id = wb4_matches[0].match_id

    # The first depth group self-pairs; each later one merges with the losers bracket's
    # survivors.
    depths = _match_depths(matches)
    droppers_by_depth: dict[int, list[Source]] = {}
    for m in matches:
        droppers_by_depth.setdefault(depths[m.match_id], []).append(LoserOf(m.match_id))

    matches_by_id = {m.match_id: m for m in matches}
    round_counter = [0]
    survivors: list[Source] = []
    max_depth = max(droppers_by_depth)
    for d in sorted(droppers_by_depth):
        incoming = droppers_by_depth[d]
        if not incoming:
            continue
        if not survivors:
            target = -(-len(incoming) // 2)  # ceil(len / 2)
            survivors, ms = _reduce_to(incoming, target, round_counter, matches_by_id)
            matches += ms
            continue
        final_round_name = "Losers Final" if d == max_depth else None
        survivors, ms = _merge_droppers(
            survivors, incoming, round_counter, matches_by_id, final_round_name
        )
        matches += ms
    # The final merge always reduces to exactly one survivor: the losers-
    # bracket champion.
    lb_champion_source = survivors[0]

    # Grand final; GF-2 (bracket reset) only applies if the losers-bracket
    # entrant (slot_b) wins GF-1.
    matches.append(
        MatchDef(
            "GF-1", "GF", 1, "Grand Final", WinnerOf(wb_final_id), lb_champion_source
        )
    )
    matches.append(
        MatchDef(
            "GF-2",
            "GF",
            2,
            "Grand Final Reset",
            WinnerOf(wb_final_id),
            lb_champion_source,
        )
    )

    return Topology(matches=matches, bye_seeds=bye_seeds)


def is_valid_match_id(match_id: str, num_players: int) -> bool:
    return any(m.match_id == match_id for m in build_topology(num_players).matches)


@dataclass
class MatchState:
    """Mutable, persisted per-match state (everything else is derived)."""

    best_of: int | None = None
    score_a: int | None = None
    score_b: int | None = None


@dataclass
class ResolvedMatch:
    match_id: str
    bracket: BracketType
    round_number: int
    round_name: str
    player_a: str | None
    player_b: str | None
    winner: str | None
    loser: str | None
    status: MatchStatus
    source_a: Source = field(repr=False)
    source_b: Source = field(repr=False)


@dataclass
class BracketResult:
    matches: list[ResolvedMatch]
    bye_advances: list[tuple[int, str]]
    champion: str | None
    runner_up: str | None
    needs_reset: bool


def win_threshold(best_of: int) -> int:
    """Wins needed to take a best-of-N match."""
    return best_of // 2 + 1


def validate_score(best_of: int, score_a: int, score_b: int) -> None:
    """Raise ValueError if this score is not a valid best-of-N result."""
    if best_of not in (3, 5, 7, 9):
        raise ValueError(f"invalid best_of {best_of}")
    if score_a < 0 or score_b < 0:
        raise ValueError("scores must be non-negative")
    threshold = win_threshold(best_of)
    hi, lo = max(score_a, score_b), min(score_a, score_b)
    if hi != threshold:
        raise ValueError(
            f"winning score must be exactly {threshold} for best of {best_of}"
        )
    if lo >= threshold:
        raise ValueError("scores cannot both reach the winning threshold")


def rerouted_scored_matches(
    before: BracketResult,
    after: BracketResult,
    states: dict[str, MatchState],
    edited_match_id: str,
) -> list[str]:
    """Scored matches whose players would change between `before` and `after`."""
    # Reject such an edit: the stored score would be credited to the new players.
    before_by_id = {m.match_id: m for m in before.matches}
    conflicts: list[str] = []
    for m_after in after.matches:
        if m_after.match_id == edited_match_id:
            continue
        state = states.get(m_after.match_id)
        if state is None or state.score_a is None or state.score_b is None:
            continue
        m_before = before_by_id[m_after.match_id]
        if (m_before.player_a, m_before.player_b) != (
            m_after.player_a,
            m_after.player_b,
        ):
            conflicts.append(m_after.match_id)
    return conflicts


def resolve_bracket(
    seed_to_name: dict[int, str],
    match_states: dict[str, MatchState],
) -> BracketResult:
    """Every match's players, winner and status, from the persisted scores alone."""
    topology = build_topology(len(seed_to_name))
    winners: dict[str, str] = {}
    losers: dict[str, str] = {}
    resolved: dict[str, ResolvedMatch] = {}

    def resolve_source(src: Source) -> str | None:
        if isinstance(src, Seed):
            return seed_to_name.get(src.seed)
        if isinstance(src, WinnerOf):
            return winners.get(src.match_id)
        return losers.get(src.match_id)

    for m in topology.matches:
        player_a = resolve_source(m.slot_a)
        player_b = resolve_source(m.slot_b)

        if m.match_id == "GF-2":
            gf1 = resolved["GF-1"]
            applicable = gf1.status == "completed" and gf1.winner == player_b
            if not applicable:
                resolved[m.match_id] = ResolvedMatch(
                    match_id=m.match_id,
                    bracket=m.bracket,
                    round_number=m.round_number,
                    round_name=m.round_name,
                    player_a=player_a,
                    player_b=player_b,
                    winner=None,
                    loser=None,
                    status="not_applicable",
                    source_a=m.slot_a,
                    source_b=m.slot_b,
                )
                continue

        state = match_states.get(m.match_id)
        winner: str | None = None
        loser: str | None = None
        status: MatchStatus
        if player_a is None or player_b is None:
            status = "pending"
        elif (
            state is None
            or state.best_of is None
            or state.score_a is None
            or state.score_b is None
            or state.score_a == state.score_b
        ):
            status = "ready"
        else:
            if state.score_a > state.score_b:
                winner, loser = player_a, player_b
            else:
                winner, loser = player_b, player_a
            status = "completed"

        resolved[m.match_id] = ResolvedMatch(
            match_id=m.match_id,
            bracket=m.bracket,
            round_number=m.round_number,
            round_name=m.round_name,
            player_a=player_a,
            player_b=player_b,
            winner=winner,
            loser=loser,
            status=status,
            source_a=m.slot_a,
            source_b=m.slot_b,
        )
        if winner is not None:
            winners[m.match_id] = winner
        if loser is not None:
            losers[m.match_id] = loser

    gf1 = resolved["GF-1"]
    gf2 = resolved["GF-2"]
    needs_reset = gf2.status != "not_applicable"
    if needs_reset:
        champion, runner_up = gf2.winner, gf2.loser
    else:
        champion, runner_up = gf1.winner, gf1.loser

    bye_advances = [
        (s, seed_to_name[s]) for s in topology.bye_seeds if s in seed_to_name
    ]

    return BracketResult(
        matches=list(resolved.values()),
        bye_advances=bye_advances,
        champion=champion,
        runner_up=runner_up,
        needs_reset=needs_reset,
    )
