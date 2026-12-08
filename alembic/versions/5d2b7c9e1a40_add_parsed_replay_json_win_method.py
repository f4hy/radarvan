"""add parsed_replay_json.win_method

cncstats' `winMethod` per recording, so a match can prefer the recording whose
winner was decided by eliminations. Nullable and additive, so it is safe to
apply while the old dynos still serve; old rows are filled by
`POST /api/backfill/decided_winners`.

Revision ID: 5d2b7c9e1a40
Revises: c3e8a1f04b27
Create Date: 2026-12-07 00:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "5d2b7c9e1a40"
down_revision: Union[str, Sequence[str], None] = "c3e8a1f04b27"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "parsed_replay_json",
        sa.Column("win_method", sa.String(length=32), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("parsed_replay_json", "win_method")
