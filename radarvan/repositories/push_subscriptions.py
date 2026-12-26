"""Browsers that turned notifications on."""

from collections.abc import Collection
from typing import NamedTuple

from sqlalchemy import delete, select

from ..db import PushSubscription

from .base import BaseRepo


class PushTarget(NamedTuple):
    """One browser: where to POST, and the keys to encrypt for it."""

    endpoint: str
    p256dh: str
    auth: str


class PushSubscriptionRepo(BaseRepo):
    def targets(self) -> list[PushTarget]:
        rows = self.session.scalars(
            select(PushSubscription).order_by(PushSubscription.id)
        ).all()
        return [PushTarget(row.endpoint, row.p256dh, row.auth) for row in rows]

    def save(self, target: PushTarget) -> None:
        """Add a browser, or refresh its keys if it is already there."""
        row = self.session.scalar(
            select(PushSubscription).where(PushSubscription.endpoint == target.endpoint)
        )
        if row is None:
            self.session.add(PushSubscription(**target._asdict()))
        else:
            row.p256dh = target.p256dh
            row.auth = target.auth
        self._commit_if_auto()

    def remove(self, endpoints: Collection[str]) -> None:
        self.session.execute(
            delete(PushSubscription).where(PushSubscription.endpoint.in_(endpoints))
        )
        self._commit_if_auto()
