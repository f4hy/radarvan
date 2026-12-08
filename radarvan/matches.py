"""Get match info from a replay."""

from __future__ import annotations

from .log_time import log_time
import structlog
import os
from collections import Counter
from datetime import date, datetime, timedelta, UTC

from . import db
from . import ml_inference
from . import replay_files
from . import utils
from .api_types import (
    DecidedWinnerChange,
    DecidedWinnersResult,
    MatchInfo,
    Player,
    Team,
    TournamentTag,
)
from .cncstats_model.header import GeneralsHeader
from .cncstats_model.zhreplay import EnhancedReplayV2, WinEstimation
from .db_utils import DatabaseManager, ReplayManager
from .game_composition import GameComposition, MatchRoster
from .player_role import PlayerRole
from .logging_config import configure_logging
from dataclasses import dataclass
from collections.abc import Callable
from typing import NamedTuple

logger = structlog.get_logger(__name__)


@dataclass
class WinnerAndNotes:
    wining_team: int
    notes: str = ""


def determine_winner(replay: EnhancedReplayV2, players: list[Player]) -> WinnerAndNotes:
    _winners = [p for p in (replay.summary or []) if p.win is True]
    if not _winners:
        return WinnerAndNotes(
            wining_team=Team.NONE,
        )
    player_map = {p.name: p for p in players}
    winner_player = player_map.get(_winners[0].name or "")
    if winner_player is None:
        logger.info(
            "winner not in player list",
            winner=_winners[0].name,
            players=list(player_map),
        )
        return WinnerAndNotes(wining_team=Team.NONE, notes="Winner not in player list")
    winning_team = winner_player.team
    if winning_team == Team.NONE or winning_team == Team.OBSERVER:
        logger.info("no winner found in replay")
        return WinnerAndNotes(wining_team=Team.NONE, notes="No team won?")
    return WinnerAndNotes(
        wining_team=winning_team,
    )


def win_estimation_str(win_estimation: WinEstimation) -> str:
    team_scores = [
        f"team{team} score={int(tf.score)}" for team, tf in win_estimation.teams.items()
    ]
    return "|".join(team_scores)


def _every_multi_member_team_has_a_survivor(head: GeneralsHeader) -> bool:
    """True unless some team of 2+ players had every member disconnect.

    A lone disconnect on an otherwise-live team (or a size-1 "team", as in a
    1v1 or FFA slot) doesn't invalidate the match - the remaining teammates
    (or the winner-determination logic for solo slots) can still carry the
    game to a real result. Only a team wiped out purely by disconnection
    should count as a match-ending disconnect.
    """
    header_players = head.metadata.players if head.metadata else []
    discons = head.player_discons or []
    team_total: Counter[str] = Counter()
    team_survivors: Counter[str] = Counter()
    for i, p in enumerate(header_players):
        if p.type not in ("H", "C"):
            continue
        team_total[p.team] += 1
        if i >= len(discons) or not discons[i]:
            team_survivors[p.team] += 1
    return all(
        team_survivors[team] > 0 for team, total in team_total.items() if total > 1
    )


def _first_desync_frame(replay: EnhancedReplayV2) -> int | None:
    """Frame of the first checksum round the clients disagreed on.

    Every client stamps its own simulation checksum into the command stream
    each `crcInterval` frames, so the first round whose values disagree is
    where the simulations parted. None when the replay carries no checksum
    orders - newer cncstats output can ship an empty body (see `apm.py`) - in
    which case there is no way to place the divergence in time.
    """
    rounds: dict[int, set[object]] = {}
    for chunk in replay.body:
        if chunk.order_name != "Checksum" or not chunk.arguments:
            continue
        rounds.setdefault(chunk.time_code, set()).add(chunk.arguments[0])
    disagreed = [frame for frame, values in rounds.items() if len(values) > 1]
    return min(disagreed) if disagreed else None


def _game_decided_frame(replay: EnhancedReplayV2) -> int | None:
    """Frame at which one side lost its last player, or None if none did.

    `stats.deathEvents` covers surrenders as well as eliminations - the engine
    emits one either way - so "every team but one has a death event for every
    member" is the same condition the game itself ends on.

    cncstats can report a competitor in `stats` that the header never
    described (a lobby AI written into the header's `S=` slot string as an
    empty token), and there is no way here to tell whose side such a slot was
    on. Both directions are handled conservatively: one still alive means the
    game may not have been decided at all, so we decline; one that died pushes
    the decision point out to its death, since it may have been the losing
    side's last player. In 603038953 an unlisted AI outlived its three human
    teammates by 39 seconds, which is exactly that second case.
    """
    stats = replay.stats
    if stats is None:
        return None
    members: dict[int, list[int]] = {}
    for player in replay.summary or []:
        if player.team > 0:
            members.setdefault(player.team, []).append(player.index)
    if len(members) < 2:
        return None
    death_frame = {death.player: death.frame for death in stats.death_events}

    listed = {player.index for player in replay.summary or []}
    unlisted = {
        build.player
        for build in stats.build_events
        if build.player > 0 and build.player not in listed
    }
    if unlisted - set(death_frame):
        return None

    wiped = {
        team: max(death_frame[index] for index in indices)
        for team, indices in members.items()
        if all(index in death_frame for index in indices)
    }
    if len(wiped) != len(members) - 1:
        return None
    return max([*wiped.values(), *(death_frame[index] for index in unlisted)])


def _desync_after_the_result(replay: EnhancedReplayV2) -> bool:
    """True if the mismatch only happened once a side had already lost.

    A mid-game desync invalidates a match: from the divergence on the clients
    were simulating different games, so nothing recorded after it can be
    trusted. A desync *after* the last member of a team died changes nothing -
    every client agreed on every checksum for the whole of the game that
    decided the result. 603038953 is the case this exists for: three players
    surrendered and their AI teammate was destroyed, and only two seconds
    later - with both diverging clients already out of the game - did the
    checksums split, 56 frames from the end of the replay.

    Conservative when it cannot tell: no checksums in the body means no way to
    date the divergence, so the match stays flagged.
    """
    desync_frame = _first_desync_frame(replay)
    if desync_frame is None:
        return False
    decided_frame = _game_decided_frame(replay)
    return decided_frame is not None and decided_frame < desync_frame


def is_incomplete(replay: EnhancedReplayV2) -> str | None:
    head = replay.header
    if head is not None:
        if head.desync:
            if _desync_after_the_result(replay):
                logger.info(
                    "mismatch came after the result was already settled, keeping match",
                    replay_id=replay.replay_id,
                )
            elif we := replay.win_estimation:
                return f"Replay header Mismatch Estimated win {win_estimation_str(we)}"
            else:
                return "Replay header Mismatch"
        if head.quit_early:
            return "Quit Early"
        if any(
            head.player_discons or []
        ) and not _every_multi_member_team_has_a_survivor(head):
            return "Disconnect"

    if not utils.is_long_enough(replay):
        return "Too Short"
    _winners = [p for p in (replay.summary or []) if p.win is True]
    if not _winners:
        header_players = (
            replay.header.metadata.players
            if replay.header and replay.header.metadata
            else None
        ) or []
        composition = MatchRoster.from_header_players(header_players).composition()
        if composition.is_ffa:
            return None
        return "No team won"
    return ""


def match_from_replay(
    replay: EnhancedReplayV2, filter_short: bool = True
) -> MatchInfo | None:
    duration_minutes = utils.duration_minutes(replay)
    if filter_short and not utils.is_long_enough(replay):
        logger.info(
            "too short to be a real game",
            replay_id=replay.replay_id,
            minutes=duration_minutes,
        )
        return None
    players = utils.players_from_replay(replay)
    winner_data = determine_winner(replay, players)
    incomplete = is_incomplete(replay=replay)

    header = replay.header
    timestamp = (header.time_stamp_begin if header else None) or 0
    map_path = (header.metadata.map_path if header and header.metadata else None) or ""
    replay_name = (header.replay_name if header else None) or ""
    return MatchInfo(
        id=replay.replay_id,
        timestamp=datetime.fromtimestamp(timestamp, tz=UTC),
        date=utils.game_night_date(timestamp),
        map=map_path,
        winning_team=winner_data.wining_team,
        players=players,
        duration_minutes=duration_minutes,
        filename=replay_name,
        incomplete=incomplete or "",
        notes=incomplete or "",
    )


@utils.log_duration
def replay_to_db_match(
    replay: EnhancedReplayV2, json_s3_uri: str, is_dev: bool = False
) -> db.Match:
    """replay to match."""
    match_id = replay.replay_id
    players = utils.players_from_replay(replay)
    winner_data = determine_winner(replay, players)
    incomplete = is_incomplete(replay=replay)

    db_players = [
        db.MatchPlayer(
            match_id=match_id,
            player_name=p.name,
            general_id=p.general,
            team_id=p.team,
            color=p.color,
            is_winner=p.won,
            starting_position=p.starting_position,
            role=p.role_or_guess(),
        )
        for p in players
    ]

    header = replay.header
    timestamp = (header.time_stamp_begin if header else None) or 0
    map_path = (header.metadata.map_path if header and header.metadata else None) or ""
    replay_name = (header.replay_name if header else None) or ""
    game_version = (
        ((header.version if header else None) or "")
        .lower()
        .replace("version", "")
        .strip()
    )
    return db.Match(
        match_id=match_id,
        json_s3_uri=json_s3_uri,
        timestamp=datetime.fromtimestamp(timestamp, tz=UTC),
        map=map_path,
        winning_team_id=winner_data.wining_team,
        players=db_players,
        duration_minutes=utils.duration_minutes(replay),
        filename=replay_name,
        incomplete=incomplete or "",
        notes=incomplete or "",
        game_version=game_version,
        is_dev=is_dev,
    )


def match_to_matchinfo(
    db_match: db.Match,
    override: db.WinnerOverride | None = None,
    link: db.TournamentGame | None = None,
) -> MatchInfo:
    """Convert. If an override is set it takes full precedence: winner, player won-flags,
    and incomplete/notes are all replaced regardless of what the replay headers say.
    An override with no winning_team_id (e.g. one that only sets `incomplete`) leaves
    the replay-derived winner alone - it must not be treated as "no team won".

    ``link`` is this match's ``tournament_games`` row, if it has one - passed
    in (rather than looked up per match) so the caller can load them all in
    one query."""
    override_winner = override.winning_team_id if override is not None else None
    has_winner_override = override_winner is not None
    winner = override_winner if has_winner_override else db_match.winning_team_id
    db_players = db_match.players
    players = [
        Player(
            name=p.player_name,
            general=p.general_id,
            team=p.team_id,
            color=p.color,
            won=p.team_id == winner if has_winner_override else p.is_winner,
            starting_position=p.starting_position,
            role=PlayerRole(p.role) if p.role is not None else None,
        )
        for p in db_players
    ]
    c = db_match.composition
    comp = GameComposition.model_validate(c, from_attributes=True) if c else None
    if db_match.replay_json is None:
        raise ValueError(f"Match {db_match.match_id} has no associated replay JSON")
    return MatchInfo(
        id=db_match.match_id,
        timestamp=db_match.timestamp,
        date=db_match.replay_json.game_date,
        map=db_match.map,
        winning_team=winner or Team.NONE,
        players=players,
        duration_minutes=db_match.duration_minutes,
        filename=db_match.filename,
        incomplete=(override.incomplete or "")
        if override is not None
        else (db_match.incomplete or ""),
        notes="" if override is not None else (db_match.notes or ""),
        game_version=db_match.game_version,
        composition=comp,
        is_dev=db_match.is_dev,
        tournament=TournamentTag(
            slug=link.tournament.slug,
            stage=link.stage,
            round_name=link.round_name,
            series_index=link.series_index,
        )
        if link is not None
        else None,
    )


class RegisteredReplay(NamedTuple):
    """What became of one parsed replay offered to `register_parsed_replay`."""

    # None when the replay was too short to be a match; no row was written.
    match_info: MatchInfo | None
    # True only when this call is the one that inserted the row (both players'
    # clients upload the same match, and the scrape can race an upload).
    created: bool


def register_parsed_replay(
    replay: EnhancedReplayV2,
    json_s3_uri: str,
    replay_manager: ReplayManager,
    is_dev: bool = False,
) -> RegisteredReplay:
    """Turn a parsed replay into a match row, or decline to.

    The single place a `Match` is created from a replay, so the duration floor
    cannot be applied by one ingest path and forgotten by the other. Upload and
    the gentool scrape both come through here; reparse paths deliberately do
    not, since they update a match that already exists and must not re-litigate
    whether it should.

    Declining writes nothing but the SKIPPED mark: the `.rep` and parsed
    `.json` rows already exist, so the artifact survives and only the match row
    is conditional. Registering first and validating afterwards left short
    games with a committed row that no listing would show (`register_match`
    commits on its own; the request-scoped rollback never sees it).
    """
    match_info = match_from_replay(replay)
    if match_info is None:
        replay_manager.mark_not_a_match(json_s3_uri)
        return RegisteredReplay(match_info=None, created=False)
    db_match = replay_to_db_match(replay, json_s3_uri, is_dev=is_dev)
    registered = replay_manager.register_match(db_match)
    # The first upload wins the insert, but its result may be cncstats' estimate
    # (a leaver's recording names the leaver's team, 403646949); a recording
    # whose winner came from eliminations replaces it.
    if not registered.created and replay_manager.decided_recording_supersedes(
        db_match.match_id, json_s3_uri
    ):
        existing = replay_manager.get_match(db_match.match_id)
        rebuilt = replay_to_db_match(replay, json_s3_uri, is_dev=is_dev)
        if existing is not None and decided_skip_reason(existing, rebuilt) is None:
            rebuild_match(rebuilt, replay_manager)
    replay_manager.compute_and_save_composition(db_match.match_id)
    return RegisteredReplay(match_info=match_info, created=registered.created)


class RegisterOutcome(NamedTuple):
    """What one `register_matches` pass did."""

    # Matches this pass actually inserted.
    registered: int
    # Replays read from S3, registered or declined. `max_to_update` bounds this
    # rather than just `registered`, so a queue of short replays can't turn a
    # capped ops call into an unbounded pile of S3 reads - which also means
    # `registered == 0` no longer implies the queue is drained, so callers need
    # this number to know whether to run again.
    examined: int


def register_matches(
    replay_manager: ReplayManager, max_to_update: int | None = None
) -> RegisterOutcome:
    replay_jsons = replay_manager.list_jsons_awaiting_registration()
    logger.info("replay_jsons without matches", count=len(replay_jsons))
    seen: set[int] = set()
    registered = 0
    examined = 0
    for j in replay_jsons:
        if max_to_update is not None and examined >= max_to_update:
            break
        if j.match_id in seen:
            continue
        parsed = replay_files.parse_replay(j.replay_file_url, replay_manager)
        is_dev = j.replay_file.is_dev
        examined += 1
        try:
            outcome = register_parsed_replay(
                parsed, j.json_s3_uri, replay_manager, is_dev=is_dev
            )
        except Exception as e:
            logger.warning("can not add match", error=repr(e))
            # A failed flush/commit leaves the session in an aborted
            # transaction; roll back so the remaining replays can proceed.
            replay_manager.session.rollback()
            continue
        if outcome.match_info is None:
            # Declined. Deliberately *not* added to `seen`: both players'
            # uploads and the gentool copy are separate rows for the same game,
            # and each needs its own SKIPPED mark.
            continue
        seen.add(j.match_id)
        if not outcome.created:
            # Another upload, or an earlier pass, already registered it.
            continue
        registered += 1
        # Best-effort win prediction for the newly registered match (notifies
        # predicted vs actual). Never lets a prediction error affect ingestion.
        try:
            ml_inference.predict_and_notify(outcome.match_info)
        except Exception as e:
            logger.info("post-register prediction skipped", error=repr(e))
    return RegisterOutcome(registered=registered, examined=examined)


def rebuild_match(rebuilt: db.Match, replay_manager: ReplayManager) -> None:
    """Replace an existing match row with `rebuilt` (fresh from `replay_to_db_match`)."""
    replay_manager.update_match(rebuilt)
    # The source recording changed but DETAILS_VERSION did not.
    replay_manager.delete_cached_details(rebuilt.match_id)


def decided_skip_reason(existing: db.Match, rebuilt: db.Match) -> str | None:
    """Why the decided recording's row should not replace `existing`, or None."""
    # Recordings of one game can list different rosters (a gentool copy missing
    # the AI slots); rebuilding from one would drop players from the match.
    if Counter(p.player_name for p in existing.players) != Counter(
        p.player_name for p in rebuilt.players
    ):
        return "different roster"
    before, after = existing.incomplete or "", rebuilt.incomplete or ""
    if after and not before:
        return f"would newly mark it {after!r}"
    if _winner_names(existing) == _winner_names(rebuilt) and before == after:
        return "no change"
    return None


def _winner_names(match: db.Match) -> list[str]:
    return sorted(p.player_name for p in match.players if p.is_winner)


def promote_decided_recordings(
    replay_manager: ReplayManager,
    since: date,
    until: date | None,
    max_to_update: int,
    dry_run: bool,
) -> DecidedWinnersResult:
    """Rebuild matches whose row came from an undecided result from the
    recording whose winner was decided by eliminations."""
    candidates = replay_manager.list_decided_recordings(since, until)
    changes, skipped, unchanged = [], [], 0
    for candidate in candidates[:max_to_update]:
        if not replay_manager.decided_recording_supersedes(*candidate):
            continue
        existing = replay_manager.get_match(candidate.match_id)
        if existing is None:  # unreachable: the check above locked it
            continue
        rebuilt = replay_to_db_match(
            replay_files.parse_json(candidate.json_s3_uri), candidate.json_s3_uri
        )
        reason = decided_skip_reason(existing, rebuilt)
        change = DecidedWinnerChange(
            match_id=candidate.match_id,
            game_date=utils.game_night_date(int(existing.timestamp.timestamp())),
            from_recording=existing.json_s3_uri,
            to_recording=candidate.json_s3_uri,
            winners_before=_winner_names(existing),
            winners_after=_winner_names(rebuilt),
            incomplete_before=existing.incomplete or "",
            incomplete_after=rebuilt.incomplete or "",
            skip_reason=reason,
        )
        if reason == "no change":
            unchanged += 1
        elif reason is not None:
            skipped.append(change)
        else:
            changes.append(change)
        if dry_run or reason is not None:
            replay_manager.session.rollback()  # release the row lock
        else:
            rebuild_match(rebuilt, replay_manager)
    return DecidedWinnersResult(
        updated=0 if dry_run else len(changes),
        dry_run=dry_run,
        remaining=max(len(candidates) - max_to_update, 0),
        recordings_missing_win_method=replay_manager.count_uris_missing_win_method(
            since
        ),
        unchanged=unchanged,
        changes=changes,
        skipped=skipped,
    )


def reparse_replay(match_id: int, replay_manager: ReplayManager) -> MatchInfo | None:
    reparsed = replay_files.reparse(match_id, replay_manager, force=True)
    if reparsed is None:
        logger.info("no reparse needed")
        return None
    parsed_replay, json_s3 = reparsed
    update_match = replay_to_db_match(parsed_replay, json_s3)
    replay_manager.update_match(update_match)
    # The raw replay changed but DETAILS_VERSION did not, so the version check
    # alone won't invalidate the persisted MatchDetails row - drop it explicitly.
    replay_manager.delete_cached_details(match_id)
    return match_from_replay(parsed_replay)


@dataclass(frozen=True)
class ReparseInputs:
    """Plain values from a ParsedReplayJson row.

    Extracted on the owning session's thread so reparse work can run in worker
    threads without carrying session-bound ORM objects across.
    """

    match_id: int
    json_path: str
    original_path: str
    replay_path: str

    @classmethod
    def from_row(cls, row: db.ParsedReplayJson) -> ReparseInputs:
        return cls(
            match_id=row.match_id,
            json_path=row.json_s3_uri,
            original_path=row.replay_file_url,
            replay_path=row.replay_file.s3_uri,
        )


def reparse_existing(
    inputs: ReparseInputs, replay_manager: ReplayManager
) -> MatchInfo | None:
    """Reparse from plain paths (no ORM objects, so it's safe in worker threads)."""
    reparsed = replay_files.reparse_paths(
        inputs.json_path, inputs.original_path, inputs.replay_path, replay_manager
    )
    if reparsed is None:
        logger.info("no reparse needed")
        return None
    parsed_replay, json_s3 = reparsed
    update_match = replay_to_db_match(parsed_replay, json_s3)
    replay_manager.update_match(update_match)
    # Invalidate the persisted MatchDetails row (see reparse_replay).
    replay_manager.delete_cached_details(inputs.match_id)
    return match_from_replay(parsed_replay, filter_short=False)


def matches_differ(existing: db.Match, new: db.Match) -> bool:
    """Return True if any key fields differ between existing and new match."""
    if existing.map != new.map:
        return True
    if existing.winning_team_id != new.winning_team_id:
        return True
    if round(existing.duration_minutes, 2) != round(new.duration_minutes, 2):
        return True
    if existing.incomplete != new.incomplete:
        return True
    if existing.game_version != new.game_version:
        return True
    # role sorts as -1 when unset: an un-backfilled row must compare unequal to
    # a freshly parsed one so reparse paths pick the classification up, and a
    # None here would raise on the tuple comparison against an int.
    existing_players = sorted(
        (
            p.player_name,
            p.general_id,
            p.team_id,
            p.color,
            p.is_winner,
            p.starting_position,
            -1 if p.role is None else p.role,
        )
        for p in existing.players
    )
    new_players = sorted(
        (
            p.player_name,
            p.general_id,
            p.team_id,
            p.color,
            p.is_winner,
            p.starting_position,
            -1 if p.role is None else p.role,
        )
        for p in new.players
    )
    return existing_players != new_players


def get_match_infos(replay_manager: ReplayManager) -> list[MatchInfo]:
    """Faster but doesn't register missing. use once we always save matches to db."""
    with log_time("listing"):
        listing = replay_manager.list_matches(utils.MIN_MATCH_MINUTES)
    overrides = replay_manager.get_overrides()
    # One query for every tournament link, same as overrides above - the
    # alternative is a lookup per match across the whole listing.
    links = replay_manager.links_by_match()

    with log_time("convert"):
        return [
            match_to_matchinfo(m, overrides.get(m.match_id), links.get(m.match_id))
            for m in listing
        ]


if __name__ == "__main__":
    configure_logging(dev=True)
    constring = os.getenv("DATABASE_URL")
    if constring is None:
        raise RuntimeError("DATABASE_URL environment variable is not set")
    db_manager = DatabaseManager(constring)
    with db_manager.SessionLocal() as session:
        replay_manager = ReplayManager(
            session,
            auto_commit=True,
            notify=False,
        )
        with log_time("listing jsons"):
            jsons = replay_manager.list_jsons()
        for j in jsons:
            reparse_replay(j.match_id, replay_manager)


def filter_by_format(
    games: list[MatchInfo], game_format: str | None
) -> list[MatchInfo]:
    """Filter a list of MatchInfo by composition category. Returns unchanged list if format is None."""
    if game_format is None:
        return games
    return [
        g
        for g in games
        if g.composition is not None and g.composition.category == game_format
    ]


def filter_matches(
    games: list[MatchInfo],
    player: str | None = None,
    map_name: str | None = None,
    game_format: str | None = None,
    exclude_dev: bool = False,
) -> list[MatchInfo]:
    """Narrow a match list by player, map and format - the Matches page's filters.

    Each argument is independent; None means "don't filter on that". The player
    test goes through the roster rather than a bare name scan over ``players``,
    so a spectator doesn't make a night show up under their name.

    Applied cheapest-first: the format test reads one already-computed field,
    the map test one string, and only what survives both pays for a roster.
    """
    filtered = filter_by_format(games, game_format)
    if exclude_dev:
        filtered = [g for g in filtered if not g.is_dev]
    if map_name is not None:
        filtered = [g for g in filtered if g.map == map_name]
    if player is not None:
        filtered = [
            g for g in filtered if player in g.roster().human_participant_names()
        ]
    return filtered


def filter_since[T](
    items: list[T],
    days_back: int | None,
    key: Callable[[T], date],
    today: date | None = None,
) -> list[T]:
    """Drop items older than ``days_back`` days ago (by ``key(item)``).

    Returns the list unchanged if ``days_back`` is None. Shared by every
    "restrict to the last N days" filter in this codebase (e.g. the
    player-ratings upsets endpoint) so the cutoff-and-filter idiom lives in
    one place.
    """
    if days_back is None:
        return items
    cutoff = (today or datetime.now(UTC).date()) - timedelta(days=days_back)
    return [i for i in items if key(i) >= cutoff]


def months_back_cutoff(months_back: int, today: date | None = None) -> date:
    """The cutoff date ``filter_by_months_back`` would apply, exposed on its
    own for callers that need the cutoff itself (e.g. to bucket items into
    recent/older in a single pass) rather than a pre-filtered list.
    """
    return (today or datetime.now(UTC).date()) - timedelta(days=months_back * 30)


def filter_by_months_back(
    games: list[MatchInfo], months_back: int | None, today: date | None = None
) -> list[MatchInfo]:
    """Drop games older than ``months_back`` months ago. Returns unchanged list if None.

    Months are approximated as 30 days each, consistent with this codebase's
    other relative-date filters.
    """
    if months_back is None:
        return games
    cutoff = months_back_cutoff(months_back, today)
    return [g for g in games if g.date >= cutoff]
