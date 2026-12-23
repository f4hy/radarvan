"""Bring the database at DATABASE_URL to the alembic head."""
# The migrations can't build a schema from nothing, so an empty database gets
# `create_all` and a stamp; any other runs them normally.

from __future__ import annotations

import os
import subprocess
import sys

from sqlalchemy import create_engine, inspect


def main() -> int:
    from radarvan.db import sqlalchemy_url

    url = sqlalchemy_url(os.environ["DATABASE_URL"])
    engine = create_engine(url)
    tables = set(inspect(engine).get_table_names())

    if "alembic_version" in tables:
        print(f"==> {len(tables)} tables, alembic_version present: upgrade head")
        return subprocess.call(["alembic", "upgrade", "head"])

    if tables:
        print(
            "==> database has tables but no alembic_version; refusing to guess.\n"
            "    Either restore a snapshot (./scripts/db_restore.sh) or wipe it\n"
            "    (make db-reset).",
            file=sys.stderr,
        )
        return 1

    print("==> empty database: creating schema from the ORM models")
    from radarvan.db import Base

    Base.metadata.create_all(engine)
    print("==> stamping alembic head")
    return subprocess.call(["alembic", "stamp", "head"])


if __name__ == "__main__":
    raise SystemExit(main())
