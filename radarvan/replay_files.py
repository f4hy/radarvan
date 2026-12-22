"""Manual paths for now."""

import hashlib
import json
import re
import httpx2
import structlog
from collections import defaultdict
from datetime import UTC, date, datetime
from typing import NamedTuple
from .api_types import MatchInfo
from .cncstats_model.zhreplay import EnhancedReplayV2
from .parse_replay import parse_replay_data
from . import s3_store, utils
from .log_time import log_time
from .db_utils import ReplayManager
from .player_ids import resolve_player_name
from .repositories.maps import normalize_map_name

logger = structlog.get_logger(__name__)


class ParsedReplayResult(NamedTuple):
    replay: EnhancedReplayV2
    json_path: str


modus = "Modus_09BAC013F91C"
bill = "131_5211058E5C33"

s3_root = "s3://generals-stats/radarvan/dev/"


def presigned_url(
    s3_path: str, expires_in: int = 3600, save_as: str | None = None
) -> str:
    """preSign a s3_path. expires_in is the URL validity in seconds (S3 caps at 7 days).

    ``save_as`` names the file the browser should write. It has to be signed
    into the URL rather than set by the caller: the presigned URL points at S3,
    so a cross-origin `<a download>` attribute is ignored and the download
    would land under the S3 key - a content hash. Pass a name from
    `download_filename`.
    """
    return s3_store.get_store().presigned_get_url(s3_path, expires_in, save_as)


def test_connection() -> None:
    # Read-only on purpose: local dev runs with a read-only key. A bad or revoked
    # key still fails startup here, since exists() re-raises 403.
    uri = f"{s3_root}test.txt"
    logger.info("s3 reachable", uri=uri, exists=s3_store.get_store().exists(uri))


def save_replay_if_missing(
    replay_path: str, save_path: str, replay_manager: ReplayManager
) -> None:
    if replay_manager.get_replay_file(replay_path):
        return
    store = s3_store.get_store()
    with log_time("saving replay", logger, path=replay_path):
        response = httpx2.get(replay_path, follow_redirects=True, timeout=60.0)
        raw_data = response.raise_for_status().content
        store.write_bytes(save_path, raw_data)
    file_hash = compute_hash(raw_data)
    # `replay_files.file_hash` is uniquely constrained, but the same bytes do
    # legitimately show up under more than one original_url: a replay uploaded
    # via /api/upload_replay is later found on gentool, or gentool serves a
    # byte-identical copy from a second player's directory. Registering the
    # second URL with the same hash raises IntegrityError, which poisons the
    # session and kills the rest of the scrape run - so leave the hash NULL on
    # the duplicate (NULLs don't collide) and let the first row keep it.
    duplicate = replay_manager.get_replay_by_hash(file_hash)
    if duplicate is not None:
        logger.info(
            "replay bytes already registered under another url",
            url=replay_path,
            existing_url=duplicate.original_url,
            file_hash=file_hash,
        )
        replay_manager.register_replay(replay_path, save_path, None)
        return
    replay_manager.register_replay(replay_path, save_path, file_hash)


def with_filename(replay: EnhancedReplayV2, path: str) -> EnhancedReplayV2:
    """Return a copy of replay with header.replay_name set to path."""
    return replay.model_copy(
        update={"header": replay.header.model_copy(update={"replay_name": path})}
    )


def parse_json(json_path: str) -> EnhancedReplayV2:
    store = s3_store.get_store()
    with log_time("reading json", logger, path=json_path):
        json_data = store.read_bytes(json_path)
    with log_time("validating json", logger, path=json_path):
        return EnhancedReplayV2.model_validate_json(json_data)


# @cached(cache=LRUCache(maxsize=12))
@utils.log_duration
def parse_replay(path: str, replay_manager: ReplayManager) -> EnhancedReplayV2:
    replay_file = replay_manager.get_replay_file(path)
    if replay_file is not None:
        replay_path = replay_file.s3_uri
    else:
        replay_path = path.replace("https://www.gentool.net/data/zh/", s3_root).replace(
            "https://generals-public.s3.us-east-2.amazonaws.com/reps/", s3_root
        )
        save_replay_if_missing(path, replay_path, replay_manager)

    json_path = replay_path.replace(".rep", ".json")
    logger.debug("paths", json_path=json_path, replay_path=replay_path)

    store = s3_store.get_store()
    existing = replay_manager.get_parsed_file(json_path)
    if existing and existing.is_v2 is True:
        with log_time("reading json", logger, path=json_path):
            json_data = store.read_bytes(json_path)
        with log_time("validating json", logger, path=json_path):
            parsed_replay = EnhancedReplayV2.model_validate_json(json_data)
    else:
        logger.info("json does not exist", json_path=json_path)
        raw_replay = store.read_bytes(replay_path)
        parsed_replay = parse_replay_data(raw_replay, replay_manager)
        store.write_text(json_path, parsed_replay.model_dump_json(by_alias=True))
        replay_manager.save_parsed_json(
            parsed_replay=parsed_replay,
            original_replay_file_url=path,
            json_s3_uri=json_path,
        )

    logger.debug("finished parsing replay", path=path)
    return with_filename(parsed_replay, path)


def reparse(
    match_id: int, replay_manager: ReplayManager, force: bool = False
) -> ParsedReplayResult | None:
    logger.info("reparsing", match_id=match_id)
    existing = replay_manager.get_replay_json_by_match_id(match_id)
    logger.info("existing", existing=existing)

    if existing is None:
        return None

    json_path = existing.json_s3_uri
    original_path = existing.replay_file_url
    replay_path = existing.replay_file.s3_uri

    store = s3_store.get_store()
    existing_replay: EnhancedReplayV2 | None = None
    if existing.is_v2:
        existing_data = store.read_bytes(json_path)
        existing_replay = EnhancedReplayV2.model_validate_json(existing_data)
        if not utils.is_long_enough(existing_replay):
            logger.warning("Too short, skipping")
            return None

    raw_replay = store.read_bytes(replay_path)
    parsed_replay = with_filename(
        parse_replay_data(raw_replay, replay_manager), original_path
    )

    if existing_replay == parsed_replay and not force:
        logger.warning("No change in replay, not resaving")
        return None

    # Pass the replay we just parsed so reparse_paths doesn't re-download and
    # re-parse it (a second S3 read + cncstats call per reparse).
    return reparse_paths(
        json_path, original_path, replay_path, replay_manager, parsed_replay
    )


def reparse_paths(
    json_path: str,
    original_path: str,
    replay_path: str,
    replay_manager: ReplayManager,
    parsed_replay: EnhancedReplayV2 | None = None,
) -> ParsedReplayResult | None:
    """Re-parse a replay from S3 and persist the JSON + DB row.

    ``parsed_replay`` lets a caller that already ran the parser (e.g. ``reparse``,
    which parses to diff against the stored JSON) skip a second download and
    cncstats call; when None, the raw replay is fetched and parsed here.
    """
    logger.info("reparsing", original_path=original_path)

    store = s3_store.get_store()
    if parsed_replay is None:
        raw_replay = store.read_bytes(replay_path)
        parsed_replay = with_filename(
            parse_replay_data(raw_replay, replay_manager), original_path
        )

    replay_manager.save_parsed_json(
        json_s3_uri=json_path,
        original_replay_file_url=original_path,
        parsed_replay=parsed_replay,
    )
    store.write_text(json_path, parsed_replay.model_dump_json(by_alias=True))
    return ParsedReplayResult(replay=parsed_replay, json_path=json_path)


class BackfillWinMethods(NamedTuple):
    filled: int
    failed: int
    remaining: int


def backfill_win_methods(
    replay_manager: ReplayManager, since: date, limit: int
) -> BackfillWinMethods:
    """Store cncstats' `winMethod` for recordings parsed before the column existed.

    Reads only that key from the stored JSON; a recording that has none (parsed
    by a cncstats too old to emit it) is stored as "unknown" so it isn't re-read.
    Serial on purpose: each read is a multi-MB JSON on a one-core dyno.
    """
    store = s3_store.get_store()
    filled = failed = 0
    for uri in replay_manager.list_uris_missing_win_method(since, limit):
        try:
            win_method = json.loads(store.read_bytes(uri)).get("winMethod")
        except Exception:
            logger.exception("win_method backfill failed", json_s3_uri=uri)
            failed += 1
            continue
        replay_manager.set_win_method(uri, win_method or "unknown")
        filled += 1
    result = BackfillWinMethods(
        filled=filled,
        failed=failed,
        remaining=replay_manager.count_uris_missing_win_method(since),
    )
    logger.info("win_method backfill done", **result._asdict())
    return result


def compute_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def is_dev_build(zulu_build: str | None) -> bool:
    """A replay is a "dev" replay when its X-Zulu-Build header starts with "dev-"."""
    return bool(zulu_build and zulu_build.startswith("dev-"))


def upload_and_parse(
    data: bytes,
    file_hash: str,
    replay_manager: ReplayManager,
    mac_id: str | None = None,
    board_id: str | None = None,
    uploader_name: str | None = None,
    client_version: str | None = None,
    source_tag: str | None = None,
    zulu_build: str | None = None,
) -> ParsedReplayResult:
    """Parse raw replay bytes, then persist .rep + .json to S3 and register in DB.

    Parses before any persistence so a parser failure leaves no orphan rows or S3 objects.
    """
    original_url = f"upload:{file_hash}"
    parsed_replay = with_filename(parse_replay_data(data, replay_manager), original_url)

    s3_uri = f"{s3_root}uploads/{file_hash}.rep"
    json_path = f"{s3_root}uploads/{file_hash}.json"
    store = s3_store.get_store()
    store.write_bytes(s3_uri, data)
    store.write_text(json_path, parsed_replay.model_dump_json(by_alias=True))

    replay_manager.register_uploaded_replay(
        original_url=original_url,
        s3_uri=s3_uri,
        file_hash=file_hash,
        source_date=datetime.now(UTC).date(),
        mac_id=mac_id,
        board_id=board_id,
        uploader_name=uploader_name,
        client_version=client_version,
        source_tag=source_tag,
        zulu_build=zulu_build,
        is_dev=is_dev_build(zulu_build),
    )
    replay_manager.save_parsed_json(
        json_s3_uri=json_path,
        original_replay_file_url=original_url,
        parsed_replay=parsed_replay,
    )

    return ParsedReplayResult(replay=parsed_replay, json_path=json_path)


def map_basename(map_path: str) -> str:
    return map_path.rsplit("/", maxsplit=1)[-1] if map_path else "Unknown"


# Everything outside this set becomes an underscore: in-game names carry
# clan tags, brackets and non-ASCII, and the name is signed into an S3
# `Content-Disposition` header as well as written to a filesystem.
_UNSAFE_IN_FILENAME = re.compile(r"[^A-Za-z0-9_]+")


def _safe_part(text: str) -> str:
    return _UNSAFE_IN_FILENAME.sub("_", text).strip("_") or "unknown"


def download_filename(match: MatchInfo) -> str:
    """The name a match's .rep should be saved as.

    ``2025-08-27-2v2-Alice-Bob-vs-Carl-Dave-Tournament_Desert-84611718.rep``:
    date, format, the sides, the map, and the match id. The stored S3 key is a
    content hash, so without this every downloaded replay lands in the browser
    named after that hash.
    """
    roster = match.roster()
    by_team: dict[int, list[str]] = defaultdict(list)
    # A 1v1 that never went through parse_replay.reassign_1v1_teams has two
    # teamless competitors; each is its own side rather than one joint team.
    solo: list[str] = []
    for slot in roster.competitors:
        name = _safe_part(resolve_player_name(slot.name, slot.color))
        if slot.team > 0:
            by_team[slot.team].append(name)
        else:
            solo.append(name)
    side_names = [sorted(names) for _, names in sorted(by_team.items())]
    side_names.extend([n] for n in sorted(solo))
    sides = ["-".join(names) for names in side_names]
    matchup = "-vs-".join(sides) if sides else "unknown"
    # The composition is what the rest of the app labels the match with; the
    # side sizes are the same answer for a match parsed before it had one.
    game_format = _safe_part(
        match.composition.category
        if match.composition is not None
        else "v".join(str(len(names)) for names in side_names)
    )
    map_name = _safe_part(map_full_name(match.map))
    return f"{match.date.isoformat()}-{game_format}-{matchup}-{map_name}-{match.id}.rep"


# Case-insensitive: replay headers carry ".MAP" as well as ".map".
_MAP_SUFFIX = re.compile(r"\.map$", re.IGNORECASE)


# "[rank] ", "[go][rank] ", "[rank] [nmc 2x2] ": who published the map, not its name.
_MAP_TAGS = re.compile(r"^(\s*\[[^\]]*\])+\s*(?=\S)")


def map_full_name(name: str) -> str:
    """The map's own name, path and ``.map`` suffix off. Use it for links and lookups."""
    return _MAP_SUFFIX.sub("", map_basename(name))


def map_display_name(name: str) -> str:
    """The full name without its leading ``[tags]``. Not unique: only for showing."""
    return _MAP_TAGS.sub("", map_full_name(name))


def map_key(name: str) -> str:
    """Join key between a Match.map path and a MapData.map_name."""
    # Mirrored in src/lib/mapName.ts; tests/test_map_key_parity.py pins the pair.
    return normalize_map_name(map_full_name(name))
