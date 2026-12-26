"""Messages for the players, sent to their Discord channel and as push notifications."""

import os
from concurrent.futures import Future
from typing import NamedTuple

from . import notify, push
from .db_utils import DatabaseManager

ANNOUNCE_WEB_HOOK = os.environ.get("ANNOUNCE_WEB_HOOK")


class Announcement(NamedTuple):
    """One message in both forms: Discord takes markdown and mentions, push neither."""

    discord: str
    push: push.PushMessage


def announce(db_manager: DatabaseManager, announcement: Announcement) -> Future[None]:
    """Queue both without delaying the caller; the future is done when both are sent."""
    notify.queue_post(ANNOUNCE_WEB_HOOK or notify.WEB_HOOK, announcement.discord)
    return notify.submit(push.broadcast, db_manager, announcement.push)
