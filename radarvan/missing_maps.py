"""Find maps we have no image for, and fetch them from cncstats by CRC."""

from __future__ import annotations

import structlog
import asyncio
import hashlib
import os
import shutil
import subprocess
import tempfile
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from types import MappingProxyType

from PIL import Image
from sqlalchemy import func, select

from . import cncstats_client
from .api_types import BackfillMapZipsResponse, MapDataPayload
from .derived import CORPUS, derived
from .cncstats_model.zhreplay import EnhancedReplayV2
from .db import MapData, Match, ParsedReplayJson
from .db_utils import ReplayManager
from . import replay_files, s3_store
from typing import NamedTuple

logger = structlog.get_logger(__name__)


S3_MAPS_PREFIX = f"{replay_files.s3_root}maps/"
# The mapparse binary lives at the repo root. Override with MAPPARSE_BIN if elsewhere.
MAPPARSE_BIN = os.environ.get("MAPPARSE_BIN", "./mapparse")


@dataclass(frozen=True)
class MissingMap:
    """A map referenced by matches that has no MapData row."""

    map_name: str  # basename as it appears in Match.map (post split)
    sample_match_id: int  # one match_id known to be on this map
    map_crc_hex: str | None = None  # filled in once we read the JSON


@dataclass(frozen=True)
class FetchedMap:
    """Result of pulling a single map from cncstats."""

    base_name: str  # filename inside the zip, without extension
    tga_s3_uri: str
    webp_s3_uri: str
    map_s3_uri: str


def _basename(map_path: str) -> str:
    """Map path basename, lowercased."""
    # Not `map_key`: the MapData names it is compared with keep their whitespace.
    return replay_files.map_basename(map_path).lower()


def list_missing_maps(replay_manager: ReplayManager) -> list[MissingMap]:
    """Maps in `Match.map` with no `MapData` row, each with a sample match_id."""
    # Existing map_data names (case-insensitive set).
    existing = {
        name.lower()
        for name in replay_manager.session.scalars(select(MapData.map_name)).all()
    }

    # One sample match per distinct Match.map. Use MIN(match_id) so the result
    # is stable and we pick any one match.
    rows = replay_manager.session.execute(
        select(Match.map, func.min(Match.match_id))
        .where(Match.map != "")
        .group_by(Match.map)
    ).all()

    missing: list[MissingMap] = []
    seen_basenames: set[str] = set()
    for raw_path, match_id in rows:
        base = _basename(raw_path or "")
        if not base or base == "unknown":
            continue
        # Strip a trailing .map extension before comparing - MapData entries
        # are stored without extension in some cases.
        compare = base.removesuffix(".map")
        if compare in existing or base in existing:
            continue
        if compare in seen_basenames:
            continue
        seen_basenames.add(compare)
        missing.append(
            MissingMap(
                map_name=replay_files.map_basename(raw_path), sample_match_id=match_id
            )
        )
    missing.sort(key=lambda m: m.map_name.lower())
    return missing


def get_map_crc_from_match(match_id: int, replay_manager: ReplayManager) -> str | None:
    """Return the hex MapCRC for the given match, by reading its parsed JSON from S3."""
    json_uri = replay_manager.session.scalar(
        select(ParsedReplayJson.json_s3_uri)
        .where(ParsedReplayJson.match_id == match_id)
        .limit(1)
    )
    if not json_uri:
        logger.warning("no parsed JSON for match", match_id=match_id)
        return None
    store = s3_store.get_store()
    try:
        data = store.read_text(json_uri)
    except Exception as e:
        logger.warning("could not read", json_uri=json_uri, error=repr(e))
        return None
    replay = EnhancedReplayV2.model_validate_json(data)
    return replay.header.metadata.map_crc


@derived(on=CORPUS, maxsize=1)
def _sample_match_by_map_key(replay_manager: ReplayManager) -> dict[str, int]:
    """{normalized map -> a match_id played on it}, whose replay has the CRC."""
    rows = replay_manager.session.execute(
        select(Match.map, func.min(Match.match_id))
        .where(Match.map != "")
        .group_by(Match.map)
    ).all()
    out: dict[str, int] = {}
    for raw_path, match_id in rows:
        key = replay_files.map_key(raw_path or "")
        if key:
            out[key] = min(out.get(key, match_id), match_id)
    return out


def crc_for_map(map_name: str, replay_manager: ReplayManager) -> str | None:
    """Best-effort CRC (hex) for a map: stored, from a replay, or from our `.map`."""
    # Writes what it finds back to MapData. Never raises.
    stored = replay_manager.get_map_crc(map_name)
    if stored:
        return stored
    try:
        match_id = _sample_match_by_map_key(replay_manager).get(
            replay_files.map_key(map_name)
        )
        crc = (
            get_map_crc_from_match(match_id, replay_manager)
            if match_id is not None
            else None
        )
        crc = crc or crc_from_hosted_map(map_name)
        if crc:
            replay_manager.set_map_crc(map_name, crc)  # no-op if no MapData row
        return crc
    except Exception as e:
        logger.warning("crc_for_map lookup failed", map_name=map_name, error=repr(e))
        return None


def backfill_map_crcs(
    replay_manager: ReplayManager, limit: int | None = None
) -> list[tuple[str, str | None]]:
    """Populate MapData.crc where it is NULL; returns (map_name, crc) per row."""
    stmt = select(MapData).where(MapData.crc.is_(None))
    out: list[tuple[str, str | None]] = []
    for row in replay_manager.session.scalars(stmt).all():
        out.append((row.map_name, crc_for_map(row.map_name, replay_manager)))
        if limit is not None and len(out) >= limit:
            break
    return out


def list_missing_maps_with_crc(
    replay_manager: ReplayManager, limit: int | None = None
) -> list[MissingMap]:
    """Missing maps with the CRC from a sample replay; skips those without one."""
    out: list[MissingMap] = []
    for m in list_missing_maps(replay_manager):
        crc = get_map_crc_from_match(m.sample_match_id, replay_manager)
        if not crc:
            continue
        out.append(
            MissingMap(
                map_name=m.map_name,
                sample_match_id=m.sample_match_id,
                map_crc_hex=crc,
            )
        )
        if limit is not None and len(out) >= limit:
            break
    return out


def hex_crc_to_decimal(hex_crc: str) -> int:
    """cncstats CRC is hex in the replay JSON; the API expects a decimal int."""
    return int(hex_crc, 16)


def compute_map_crc(map_bytes: bytes) -> int:
    """SAGE-engine CRC over the raw .map bytes; matches the replay's MapCRC."""
    # Rotate the 32-bit accumulator left one bit, then add each byte.
    crc = 0
    for byte in map_bytes:
        hibit = 1 if crc & 0x80000000 else 0
        crc = ((crc << 1) + byte + hibit) & 0xFFFFFFFF
    return crc


def compute_map_crc_hex(map_bytes: bytes) -> str:
    """Uppercase hex CRC (no `0x`) matching the replay header format, e.g. 5BB89B36."""
    return format(compute_map_crc(map_bytes), "08X")


def cncstats_push_enabled() -> bool:
    """True if a cncstats API key is configured so /add_map calls can be made."""
    return cncstats_client.cncstats_client().map_push_enabled


def sidecar_name(path: str) -> str | None:
    """The canonical sidecar filename for a zip entry, or None if it isn't one."""
    name = path.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return name if name in cncstats_client.ADD_MAP_FILE_SIDECARS else None


class _MapAsset(NamedTuple):
    """One /add_map POST: the X-Map-File kind and its bytes."""

    kind: str
    data: bytes


def _map_assets(
    map_bytes: bytes, tga: bytes | None, sidecars: Mapping[str, bytes]
) -> list[_MapAsset]:
    """Every file to register with cncstats for one map, the .map first."""
    assets = [_MapAsset(cncstats_client.ADD_MAP_FILE_MAP, map_bytes)]
    if tga is not None:
        assets.append(_MapAsset(cncstats_client.ADD_MAP_FILE_PREVIEW, tga))
    assets.extend(
        _MapAsset(cncstats_client.ADD_MAP_FILE_SIDECARS[name], data)
        for name, data in sidecars.items()
        if data  # cncstats rejects an empty body
    )
    return assets


def push_map_to_cncstats(
    map_bytes: bytes,
    *,
    tga: bytes | None = None,
    map_name: str | None = None,
    sidecars: Mapping[str, bytes] = MappingProxyType({}),
) -> str:
    """Register a map's files with cncstats. Returns the hex CRC."""
    crc_hex = compute_map_crc_hex(map_bytes)
    crc_dec = hex_crc_to_decimal(crc_hex)
    client = cncstats_client.cncstats_client()
    for asset in _map_assets(map_bytes, tga, sidecars):
        client.add_map(crc_dec, asset.kind, asset.data, map_name=map_name)
    return crc_hex


async def _post_map_assets_async(
    crc_dec: int,
    map_bytes: bytes,
    tga: bytes | None,
    map_name: str | None,
    sidecars: Mapping[str, bytes],
) -> None:
    """POST a map's files to cncstats concurrently."""
    client = cncstats_client.cncstats_client()
    await asyncio.gather(
        *(
            client.add_map_async(crc_dec, asset.kind, asset.data, map_name=map_name)
            for asset in _map_assets(map_bytes, tga, sidecars)
        )
    )


async def push_map_to_cncstats_async(
    map_bytes: bytes,
    *,
    tga: bytes | None = None,
    map_name: str | None = None,
    sidecars: Mapping[str, bytes] = MappingProxyType({}),
) -> str:
    """Async `push_map_to_cncstats`; posts the files concurrently."""
    crc_hex = compute_map_crc_hex(map_bytes)
    await _post_map_assets_async(
        hex_crc_to_decimal(crc_hex), map_bytes, tga, map_name, sidecars
    )
    return crc_hex


class MapSyncResult(NamedTuple):
    """Outcome of making sure cncstats has one of our S3-hosted maps."""

    crc_hex: str
    pushed: bool


async def sync_stored_map_to_cncstats(
    base_name: str, crc_hint: str | None = None
) -> MapSyncResult:
    """Ensure cncstats has an S3-hosted map; returns (crc_hex, pushed)."""
    # The caller records the result, as the DB session isn't safe for concurrent use.
    client = cncstats_client.cncstats_client()
    # Fast path: known CRC already on cncstats -> nothing to read or push.
    if crc_hint and await client.map_exists_async(hex_crc_to_decimal(crc_hint)):
        return MapSyncResult(crc_hex=crc_hint, pushed=False)

    store = s3_store.get_store()
    map_uri = s3_uri_for(base_name, "map")
    map_bytes: bytes = await asyncio.to_thread(store.read_bytes, map_uri)
    crc_hex = crc_hint or compute_map_crc_hex(map_bytes)
    if not crc_hint and await client.map_exists_async(hex_crc_to_decimal(crc_hex)):
        return MapSyncResult(crc_hex=crc_hex, pushed=False)

    tga: bytes | None = None
    tga_uri = s3_uri_for(base_name, "tga")
    if await asyncio.to_thread(store.exists, tga_uri):
        tga = await asyncio.to_thread(store.read_bytes, tga_uri)
    sidecars: dict[str, bytes] = {}
    bundle_uri = s3_uri_for(base_name, "zip")
    if await asyncio.to_thread(store.exists, bundle_uri):
        bundle = await asyncio.to_thread(store.read_bytes, bundle_uri)
        sidecars = read_sidecars(bundle)
    await _post_map_assets_async(
        hex_crc_to_decimal(crc_hex), map_bytes, tga, base_name, sidecars
    )
    return MapSyncResult(crc_hex=crc_hex, pushed=True)


def fetch_map_zip(hex_crc: str) -> bytes:
    """Download the cncstats map zip for the given hex CRC. Raises on HTTP error."""
    decimal = hex_crc_to_decimal(hex_crc)
    logger.info("fetching cncstats map zip", crc=decimal)
    return cncstats_client.cncstats_client().get_map_zip(decimal)


@dataclass(frozen=True)
class ExtractedMap:
    base_name: str  # filename without extension
    tga: bytes
    map_file: bytes
    # Keyed by canonical filename, e.g. "map.str".
    sidecars: dict[str, bytes] = field(default_factory=dict)


def read_sidecars(zip_bytes: bytes) -> dict[str, bytes]:
    """The sidecar files in a single-map zip, by canonical filename."""
    with zipfile.ZipFile(BytesIO(zip_bytes)) as zf:
        return {
            name: zf.read(info)
            for info in zf.infolist()
            if (name := sidecar_name(info.filename)) is not None
        }


def extract_map_zip(zip_bytes: bytes) -> ExtractedMap:
    """Pull the .tga, .map and sidecars out of a single-map zip."""
    tga: bytes | None = None
    map_file: bytes | None = None
    base_name: str | None = None
    with zipfile.ZipFile(BytesIO(zip_bytes)) as zf:
        for info in zf.infolist():
            name = info.filename
            lower = name.lower()
            if lower.endswith(".tga"):
                tga = zf.read(info)
                base_name = name[: -len(".tga")]
            elif lower.endswith(".map"):
                map_file = zf.read(info)
                if base_name is None:
                    base_name = name[: -len(".map")]
    if tga is None or map_file is None or base_name is None:
        raise ValueError(
            f"Zip missing .tga or .map files; entries={[i.filename for i in zipfile.ZipFile(BytesIO(zip_bytes)).infolist()]}"
        )
    return ExtractedMap(
        base_name=base_name,
        tga=tga,
        map_file=map_file,
        sidecars=read_sidecars(zip_bytes),
    )


def build_map_zip(
    base_name: str, tga: bytes | None, map_file: bytes, sidecars: Mapping[str, bytes]
) -> bytes:
    """A zip holding one folder that can be extracted straight into the game's Maps."""
    # The game only finds a map whose folder and .map share a name.
    out = BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{base_name}/{base_name}.map", map_file)
        if tga is not None:
            zf.writestr(f"{base_name}/{base_name}.tga", tga)
        for name, data in sidecars.items():
            zf.writestr(f"{base_name}/{name}", data)
    return out.getvalue()


def tga_to_webp(tga_bytes: bytes, quality: int = 80) -> bytes:
    """Convert a TGA image to WebP. Mirrors the legacy `cwebp -q 80` output."""
    img = Image.open(BytesIO(tga_bytes))
    out = BytesIO()
    img.save(out, format="WEBP", quality=quality, method=6)
    return out.getvalue()


def s3_uri_for(base_name: str, ext: str) -> str:
    return f"{S3_MAPS_PREFIX}{base_name}.{ext}"


def upload_map_assets(
    base_name: str,
    tga: bytes,
    webp: bytes,
    map_file: bytes,
    sidecars: Mapping[str, bytes],
) -> FetchedMap:
    """Upload a map's files, and the zip players download, to S3."""
    # The zip is written even without sidecars, so an overwrite never leaves a stale one.
    store = s3_store.get_store()
    tga_uri = s3_uri_for(base_name, "tga")
    webp_uri = s3_uri_for(base_name, "webp")
    map_uri = s3_uri_for(base_name, "map")
    store.write_bytes(tga_uri, tga)
    store.write_bytes(webp_uri, webp)
    store.write_bytes(map_uri, map_file)
    store.write_bytes(
        s3_uri_for(base_name, "zip"),
        build_map_zip(base_name, tga, map_file, sidecars),
    )
    logger.info("uploaded map assets", base_name=base_name, prefix=S3_MAPS_PREFIX)
    return FetchedMap(
        base_name=base_name,
        tga_s3_uri=tga_uri,
        webp_s3_uri=webp_uri,
        map_s3_uri=map_uri,
    )


def backfill_map_zips(limit: int) -> BackfillMapZipsResponse:
    """Build the download zip for up to `limit` hosted maps that lack one."""
    store = s3_store.get_store()
    hosted = set(store.list_uris(S3_MAPS_PREFIX))
    pending = sorted(
        stem
        for uri in hosted
        if uri.endswith(".map")
        and f"{(stem := uri.removesuffix('.map'))}.zip" not in hosted
    )
    updated = 0
    with_sidecars = 0
    errors: list[str] = []
    for stem in pending[:limit]:
        base_name = stem.removeprefix(S3_MAPS_PREFIX)
        try:
            map_bytes = store.read_bytes(f"{stem}.map")
            tga = store.read_bytes(f"{stem}.tga") if f"{stem}.tga" in hosted else None
            # An error here must fail the map: a zip saved without its sidecars
            # would never be revisited.
            cncstats_zip = cncstats_client.cncstats_client().find_map_zip(
                compute_map_crc(map_bytes)
            )
            sidecars = read_sidecars(cncstats_zip) if cncstats_zip else {}
            # An upload since the listing has already written a more complete zip.
            if not store.exists(f"{stem}.zip"):
                store.write_bytes(
                    f"{stem}.zip", build_map_zip(base_name, tga, map_bytes, sidecars)
                )
                with_sidecars += bool(sidecars)
            updated += 1
        except Exception as e:
            logger.warning("map zip backfill failed", map_name=base_name, error=repr(e))
            errors.append(f"{base_name}: {e}")
    return BackfillMapZipsResponse(
        updated=updated,
        remaining=len(pending) - updated,
        with_sidecars=with_sidecars,
        errors=errors,
    )


def fetch_and_upload(
    missing: MissingMap,
    replay_manager: ReplayManager | None = None,
    parse_and_save: bool = False,
) -> FetchedMap | None:
    """The full cncstats fetch for one missing map. None on failure."""
    if not missing.map_crc_hex:
        logger.warning("no CRC, skipping", map_name=missing.map_name)
        return None
    try:
        zip_bytes = fetch_map_zip(missing.map_crc_hex)
        extracted = extract_map_zip(zip_bytes)
        webp = tga_to_webp(extracted.tga)
        fetched = upload_map_assets(
            extracted.base_name,
            extracted.tga,
            webp,
            extracted.map_file,
            extracted.sidecars,
        )
        if parse_and_save and replay_manager is not None and mapparse_available():
            payload = parse_map_file(extracted.map_file)
            replay_manager.save_map_data(
                extracted.base_name,
                payload,
                crc=missing.map_crc_hex,
                mapparse_bin_hash=mapparse_bin_hash(),
            )
        return fetched
    except Exception as e:
        logger.warning(
            "failed to fetch map",
            map_name=missing.map_name,
            crc=missing.map_crc_hex,
            error=repr(e),
        )
        return None


def _resolve_mapparse_path() -> str | None:
    if Path(MAPPARSE_BIN).is_file() and os.access(MAPPARSE_BIN, os.X_OK):
        return MAPPARSE_BIN
    return shutil.which(MAPPARSE_BIN)


def mapparse_available() -> bool:
    """Return True if the mapparse binary is reachable on this host."""
    return _resolve_mapparse_path() is not None


def mapparse_bin_hash() -> str | None:
    """SHA-256 of the current mapparse binary, or None if unavailable."""
    # Not cached, so a rebuilt binary is noticed without a restart.
    path = _resolve_mapparse_path()
    if path is None:
        return None
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def parse_map_file(map_bytes: bytes) -> MapDataPayload:
    """Run `mapparse -json` on map_bytes; via a temp file, as it can't read stdin."""
    if not mapparse_available():
        raise FileNotFoundError(
            f"mapparse binary not found at {MAPPARSE_BIN!r}; "
            f"set MAPPARSE_BIN to its location"
        )
    with tempfile.NamedTemporaryFile(suffix=".map", delete=False) as tf:
        tf.write(map_bytes)
        tmp_path = tf.name
    try:
        result = subprocess.run(  # noqa: S603 - MAPPARSE_BIN and tmp_path are operator-controlled
            [MAPPARSE_BIN, "-json", tmp_path],
            capture_output=True,
            check=True,
            timeout=60,
        )
    except subprocess.CalledProcessError as e:
        raise RuntimeError(
            f"mapparse failed (exit {e.returncode}): {e.stderr.decode(errors='replace')}"
        ) from e
    finally:
        Path(tmp_path).unlink(missing_ok=True)
    raw = result.stdout.decode(errors="replace")
    logger.debug("mapparse output", raw=raw)
    try:
        return MapDataPayload.model_validate_json(result.stdout)
    except Exception:
        logger.warning("mapparse output failed MapDataPayload validation", raw=raw)
        raise


class FetchedMapForMatch(NamedTuple):
    """What `fetch_and_upload_for_match` produced."""

    # `payload` None means parsing was skipped; a failed fetch raises.

    fetched: FetchedMap
    payload: MapDataPayload | None


def fetch_and_upload_for_match(
    match_id: int,
    replay_manager: ReplayManager,
    parse_and_save: bool = True,
) -> FetchedMapForMatch:
    """Fetch, upload and optionally parse the map of one match. Raises on failure."""
    crc = get_map_crc_from_match(match_id, replay_manager)
    if not crc:
        raise ValueError(f"No MapCRC found for match {match_id}")
    zip_bytes = fetch_map_zip(crc)
    extracted = extract_map_zip(zip_bytes)
    webp = tga_to_webp(extracted.tga)
    fetched = upload_map_assets(
        extracted.base_name,
        extracted.tga,
        webp,
        extracted.map_file,
        extracted.sidecars,
    )
    payload: MapDataPayload | None = None
    if parse_and_save:
        if not mapparse_available():
            logger.warning(
                "mapparse not available, skipping geometry parse",
                base_name=extracted.base_name,
            )
        else:
            payload = parse_map_file(extracted.map_file)
            replay_manager.save_map_data(
                extracted.base_name,
                payload,
                crc=crc,
                mapparse_bin_hash=mapparse_bin_hash(),
            )
            logger.info(
                "saved MapData",
                base_name=extracted.base_name,
                player_starts=len(payload.player_starts),
                supply=len(payload.supply),
                tech=len(payload.tech),
            )
    return FetchedMapForMatch(fetched=fetched, payload=payload)


def reparse_stored_map(map_name: str, replay_manager: ReplayManager) -> MapDataPayload:
    """Re-run mapparse on a map we already host, without calling cncstats."""
    uri = find_s3_asset(map_name, "map")
    if uri is None:
        raise FileNotFoundError(f"no hosted .map file for {map_name!r}")
    map_bytes = s3_store.get_store().read_bytes(uri)
    payload = parse_map_file(map_bytes)
    replay_manager.save_map_data(
        map_name, payload, mapparse_bin_hash=mapparse_bin_hash()
    )
    return payload


def s3_webp_exists(base_name: str) -> bool:
    """Return True if a webp for this map name already lives in S3."""
    store = s3_store.get_store()
    return bool(store.exists(s3_uri_for(base_name, "webp")))


def find_s3_asset(map_name: str, ext: str) -> str | None:
    """Look up an S3 map asset by name, ignoring case, whitespace and `.map`."""
    # A guess: resolve via `ReplayManager.resolve_map_name` first where possible.
    store = s3_store.get_store()
    no_ws = "".join(map_name.split())
    candidates = [
        map_name,
        map_name.removesuffix(".map"),
        map_name.lower(),
        map_name.lower().removesuffix(".map"),
        no_ws,
        no_ws.removesuffix(".map"),
        no_ws.lower(),
        no_ws.lower().removesuffix(".map"),
    ]
    seen: set[str] = set()
    for c in candidates:
        if c in seen:
            continue
        seen.add(c)
        uri = s3_uri_for(c, ext)
        try:
            if store.exists(uri):
                return uri
        except Exception as e:
            logger.debug("store.exists failed", uri=uri, error=repr(e))
            continue
    return None


def find_s3_webp(map_name: str) -> str | None:
    """Look up the S3 webp path for a map name (case-/whitespace-insensitive, w/ or w/o .map)."""
    return find_s3_asset(map_name, "webp")


def crc_from_hosted_map(map_name: str) -> str | None:
    """CRC from the `.map` we host, or None. Never raises."""
    uri = find_s3_asset(map_name, "map")
    if uri is None:
        return None
    try:
        return compute_map_crc_hex(s3_store.get_store().read_bytes(uri))
    except Exception as e:
        logger.warning("could not read hosted map", uri=uri, error=repr(e))
        return None
