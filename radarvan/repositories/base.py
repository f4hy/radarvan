"""Common base class for per-entity repositories."""
# `auto_commit`: each write commits itself; when False, the caller must commit.
# `notify`: writes post to the Discord webhook. Off by default, so backfills are silent.

from sqlalchemy.orm import Session


class BaseRepo:
    def __init__(
        self,
        session: Session,
        notify: bool = False,
        auto_commit: bool = True,
    ):
        self.session = session
        self.notify = notify
        self.auto_commit = auto_commit

    def _commit_if_auto(self) -> None:
        if self.auto_commit:
            self.session.commit()
