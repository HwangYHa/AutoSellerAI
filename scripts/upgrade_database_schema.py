"""Bring the runtime database to the latest Alembic revision safely.

Historical AutoSellerAI installations created Seller OS tables with SQLAlchemy
create_all instead of Alembic. When such a database has no alembic_version row,
we infer the already-present baseline and stamp it before applying newer,
non-destructive migrations.
"""
from __future__ import annotations

import os

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect


DATABASE_URL = os.environ["DATABASE_URL"]


def _existing_revision(table_names: set[str]) -> str | None:
    if "alembic_version" in table_names:
        return None
    if "os_products" not in table_names:
        return "base"
    if "os_offer_verifications" in table_names:
        return "20260814_0002"
    return "20260814_0001"


def upgrade() -> None:
    engine = create_engine(DATABASE_URL, pool_pre_ping=True, future=True)
    try:
        table_names = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()

    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", DATABASE_URL.replace("%", "%%"))

    baseline = _existing_revision(table_names)
    if baseline and baseline != "base":
        print(f"[schema-upgrade] stamping existing schema at {baseline}")
        command.stamp(config, baseline)
    elif baseline == "base":
        print("[schema-upgrade] empty OS schema; applying migrations from base")

    command.upgrade(config, "head")
    print("[schema-upgrade] database is at Alembic head")


if __name__ == "__main__":
    upgrade()
