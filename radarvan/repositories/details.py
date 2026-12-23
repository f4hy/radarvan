"""Durable cache of derived MatchDetails, valid only at the caller's version."""

import json
from collections import defaultdict
from datetime import UTC, datetime
from typing import NamedTuple

import structlog
from pydantic import TypeAdapter
from sqlalchemy import (
    ColumnElement,
    Integer,
    Text,
    cast,
    column,
    delete as sa_delete,
    func,
    select,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB, insert as pg_insert

from ..api_types import (
    KillEventOutput,
    MapEventOutput,
    MatchDetails,
    MatchPowers,
    PlayerSummary,
)
from ..db import Match, MatchDetailsCache

from .base import BaseRepo

logger = structlog.get_logger(__name__)

# Reads fetch JSON *text* and parse it with pydantic: about twice as fast as
# psycopg2 decoding to dicts and validating those, and it allocates less.
_KILL_EVENTS = TypeAdapter(list[KillEventOutput])
_PLAYER_SUMMARY = TypeAdapter(list[PlayerSummary])
_MAP_EVENTS = TypeAdapter(list[MapEventOutput])
_MONEY = TypeAdapter(dict[str, int])


def _stored_key(field: str) -> str:
    """The key a MatchDetails field is stored under (rows are dumped by_alias)."""
    return MatchDetails.model_fields[field].alias or field


# The per-minute chart series and the playback event list, as stored key ->
# empty value: ~75% of a row's bytes, read only by the match page and reports.
_SERIES_BLANKED: dict[str, dict[str, object] | list[object]] = {
    _stored_key("stats_data"): {},
    _stored_key("income_by_source"): {},
    _stored_key("map_events"): [],
}
_SERIES_BLANK_MEMBERS = [
    f"{json.dumps(k)}:{json.dumps(v)}" for k, v in _SERIES_BLANKED.items()
]


class KillData(NamedTuple):
    kill_events: list[KillEventOutput]
    player_summary: list[PlayerSummary]


class _KillRow(NamedTuple):
    match_id: int
    kill_events: list[KillEventOutput]
    # The caller's extra column, as JSON text.
    other: str | None


class AwardData(NamedTuple):
    kill_events: list[KillEventOutput]
    # Structure builds only (map events of kind "build").
    builds: list[MapEventOutput]


class KillTotals(NamedTuple):
    """One match's kill value by (raw killer, raw victim), and income by raw name."""

    value_by_pair: dict[tuple[str, str], int]
    money_collected: dict[str, int]


def _stale_details(version: str) -> ColumnElement[bool]:
    """For a Match outer-joined to MatchDetailsCache: no row, or an old one."""
    return MatchDetailsCache.match_id.is_(None) | (MatchDetailsCache.version != version)


class MatchDetailsRepo(BaseRepo):
    """Operations on MatchDetailsCache."""

    def get_cached_details(self, match_id: int, version: str) -> MatchDetails | None:
        """Cached MatchDetails, or None if missing or at another version."""
        text = self.session.scalar(
            select(cast(MatchDetailsCache.data, Text)).where(
                MatchDetailsCache.match_id == match_id,
                MatchDetailsCache.version == version,
            )
        )
        return None if text is None else MatchDetails.model_validate_json(text)

    def get_cached_details_many(
        self, match_ids: list[int], version: str, *, without_series: bool = False
    ) -> dict[int, MatchDetails]:
        """`get_cached_details` for many matches in one query; misses are omitted."""
        # `without_series` leaves stats_data, income_by_source and map_events empty.
        if not match_ids:
            return {}
        if without_series:
            return self._cached_details_without_series(match_ids, version)
        rows = self.session.execute(
            select(
                MatchDetailsCache.match_id, cast(MatchDetailsCache.data, Text)
            ).where(
                MatchDetailsCache.match_id.in_(match_ids),
                MatchDetailsCache.version == version,
            )
        ).all()
        return {
            match_id: MatchDetails.model_validate_json(text) for match_id, text in rows
        }

    def _cached_details_without_series(
        self, match_ids: list[int], version: str
    ) -> dict[int, MatchDetails]:
        # One row per top-level key, so Postgres never serializes the skipped
        # values; `data - keys` or `data || blanks` would still walk them all.
        member = (
            func.jsonb_each(MatchDetailsCache.data)
            .table_valued("key", "value")
            .lateral()
        )
        rows = self.session.execute(
            select(MatchDetailsCache.match_id, member.c.key, cast(member.c.value, Text))
            .join(member, true())
            .where(
                MatchDetailsCache.match_id.in_(match_ids),
                MatchDetailsCache.version == version,
                member.c.key.not_in(list(_SERIES_BLANKED)),
            )
        ).all()
        members: defaultdict[int, list[str]] = defaultdict(
            lambda: list(_SERIES_BLANK_MEMBERS)
        )
        for match_id, key, value in rows:
            members[match_id].append(f"{json.dumps(key)}:{value}")
        return {
            match_id: MatchDetails.model_validate_json("{" + ",".join(parts) + "}")
            for match_id, parts in members.items()
        }

    def _kill_events_with(
        self, match_ids: list[int], version: str, other: ColumnElement[str]
    ) -> list[_KillRow]:
        """Kill events plus one more JSON column for cached matches; misses are omitted, never recomputed."""
        if not match_ids:
            return []
        rows = self.session.execute(
            select(
                MatchDetailsCache.match_id,
                MatchDetailsCache.data[_stored_key("kill_events")].astext,
                other,
            ).where(
                MatchDetailsCache.match_id.in_(match_ids),
                MatchDetailsCache.version == version,
            )
        ).all()
        return [
            _KillRow(match_id, _KILL_EVENTS.validate_json(kills) if kills else [], text)
            for match_id, kills, text in rows
        ]

    def get_cached_kill_data_rows(
        self, match_ids: list[int], version: str
    ) -> dict[int, KillData]:
        # Two JSONB paths, not the whole multi-field blob: head_to_head reads hundreds of matches.
        summary = MatchDetailsCache.data[_stored_key("player_summary")].astext
        return {
            r.match_id: KillData(
                r.kill_events, _PLAYER_SUMMARY.validate_json(r.other) if r.other else []
            )
            for r in self._kill_events_with(match_ids, version, summary)
        }

    def get_cached_award_data(
        self, match_ids: list[int], version: str
    ) -> dict[int, AwardData]:
        builds = func.jsonb_path_query_array(
            MatchDetailsCache.data[_stored_key("map_events")],
            '$[*] ? (@.kind == "build")',
        )
        return {
            r.match_id: AwardData(
                r.kill_events, _MAP_EVENTS.validate_json(r.other) if r.other else []
            )
            for r in self._kill_events_with(match_ids, version, cast(builds, Text))
        }

    def count_cached_details(self, version: str) -> int:
        """How many matches have a derived-details row at `version`."""
        # A cache key for folds over this table, which fills without moving CORPUS.
        return (
            self.session.execute(
                select(func.count())
                .select_from(MatchDetailsCache)
                .where(MatchDetailsCache.version == version)
            ).scalar_one()
            or 0
        )

    def list_stale_details_match_ids(self, version: str, limit: int) -> list[int]:
        """Newest-first matches with no details row at `version`."""
        return list(
            self.session.scalars(
                select(Match.match_id)
                .outerjoin(
                    MatchDetailsCache, MatchDetailsCache.match_id == Match.match_id
                )
                .where(_stale_details(version))
                .order_by(Match.timestamp.desc())
                .limit(limit)
            )
        )

    def count_stale_details(self, version: str) -> int:
        return (
            self.session.execute(
                select(func.count())
                .select_from(Match)
                .outerjoin(
                    MatchDetailsCache, MatchDetailsCache.match_id == Match.match_id
                )
                .where(_stale_details(version))
            ).scalar_one()
            or 0
        )

    def get_cached_powers_rows(
        self, match_ids: list[int], version: str
    ) -> dict[int, MatchPowers]:
        """The `powers` projection for matches cached at `version`, in one query."""
        # Omits uncached matches: recomputing them would hit S3 for the whole corpus.
        if not match_ids:
            return {}
        stmt = select(
            MatchDetailsCache.match_id,
            MatchDetailsCache.data[_stored_key("powers")].astext,
        ).where(
            MatchDetailsCache.match_id.in_(match_ids),
            MatchDetailsCache.version == version,
        )
        return {
            match_id: MatchPowers.model_validate_json(powers)
            for match_id, powers in self.session.execute(stmt).all()
            if powers is not None
        }

    def get_cached_kill_totals(
        self, match_ids: list[int], version: str
    ) -> dict[int, KillTotals]:
        """Kill value per (killer, victim) pair, plus income, for cached matches."""
        # Summed in Postgres to move less data. Uncached matches are omitted.
        if not match_ids:
            return {}
        where = (
            MatchDetailsCache.match_id.in_(match_ids),
            MatchDetailsCache.version == version,
        )
        money = self.session.execute(
            select(
                MatchDetailsCache.match_id,
                MatchDetailsCache.data[_stored_key("player_money_collected")].astext,
            ).where(*where)
        ).all()
        event = (
            func.jsonb_array_elements(
                MatchDetailsCache.data[_stored_key("kill_events")]
            )
            .table_valued(column("value", JSONB))
            .lateral()
        )
        killer = event.c.value["killerPlayer"].astext
        victim = event.c.value["victimPlayer"].astext
        pairs = self.session.execute(
            select(
                MatchDetailsCache.match_id,
                killer,
                victim,
                func.sum(cast(event.c.value["value"].astext, Integer)),
            )
            .join(event, true())
            .where(*where)
            .group_by(MatchDetailsCache.match_id, killer, victim)
        ).all()
        by_pair: defaultdict[int, dict[tuple[str, str], int]] = defaultdict(dict)
        for match_id, k, v, total in pairs:
            by_pair[match_id][(k, v)] = int(total or 0)
        return {
            match_id: KillTotals(
                value_by_pair=by_pair[match_id],
                money_collected=_MONEY.validate_json(text) if text else {},
            )
            for match_id, text in money
        }

    def save_cached_details(
        self, match_id: int, details: MatchDetails, version: str
    ) -> None:
        """Upsert the derived MatchDetails for a match at the given version."""
        # Atomic, not merge(): both players' uploads warm the same match at once,
        # and merge's SELECT-then-INSERT races into a UniqueViolation.
        values = {
            "version": version,
            "data": details.model_dump(mode="json", by_alias=True),
            "computed_at": datetime.now(UTC),
        }
        stmt = pg_insert(MatchDetailsCache).values(match_id=match_id, **values)
        self.session.execute(
            stmt.on_conflict_do_update(
                index_elements=[MatchDetailsCache.match_id],
                set_={k: stmt.excluded[k] for k in values},
            )
        )
        self._commit_if_auto()

    def delete_cached_details(self, match_id: int) -> bool:
        """Drop a match's cached row; returns whether there was one."""
        # Call after a reparse, which doesn't change DETAILS_VERSION.
        result = self.session.execute(
            sa_delete(MatchDetailsCache).where(MatchDetailsCache.match_id == match_id)
        )
        self._commit_if_auto()
        return bool(result.rowcount)  # type: ignore[attr-defined]

    def delete_all_cached_details(self) -> int:
        """Drop every row and return how many. For debugging; else bump the version."""
        result = self.session.execute(sa_delete(MatchDetailsCache))
        self._commit_if_auto()
        return result.rowcount  # type: ignore[attr-defined, no-any-return]
