"""One-time SQLite to PostgreSQL bootstrap for AutoSellerAI."""
from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy import MetaData, String, Text, cast, create_engine, event, func, inspect, select, text

TARGET_URL = os.environ["DATABASE_URL"]
SOURCE_CANDIDATES = (
    Path(os.getenv("SQLITE_VOLUME_DB", "/sqlite/autoseller.db")),
    Path(os.getenv("LEGACY_DB_PATH", "/legacy/autoseller.db")),
)
MARKER_TABLE = "autoseller_migration_meta"
MARKER_KEY = "sqlite_to_postgres_v1"


def _reflect_portable_metadata(source_engine) -> MetaData:
    """Reflect SQLite using database-agnostic SQLAlchemy column types.

    SQLite reflection returns dialect-specific types such as SQLite DATETIME.
    Re-emitting those objects against PostgreSQL can generate invalid DDL such
    as created_at DATETIME. SQLAlchemy recommends TypeEngine.as_generic() in a
    column_reflect listener when reflected metadata is emitted on another
    database dialect.
    """
    metadata = MetaData()

    @event.listens_for(metadata, "column_reflect")
    def _genericize_type(_inspector, table_name, column_info):
        reflected_type = column_info.get("type")
        if reflected_type is None:
            return
        try:
            column_info["type"] = reflected_type.as_generic()
        except Exception as exc:
            column_name = str(column_info.get("name") or "")
            raise RuntimeError(
                "SQLite -> PostgreSQL migration cannot genericize reflected type "
                f"{reflected_type!r} for {table_name}.{column_name}"
            ) from exc

    metadata.reflect(bind=source_engine)
    return metadata


def _string_overflows(source_engine, tables) -> dict[tuple[str, str], int]:
    """Find SQLite strings that exceed their declared VARCHAR length.

    SQLite treats VARCHAR(N) as an affinity hint and does not enforce N, while
    PostgreSQL enforces it. Legacy AutoSellerAI databases therefore may contain
    valid long JSON/text values in columns declared VARCHAR(200), even though
    the current ORM model correctly uses TEXT.
    """
    overflows: dict[tuple[str, str], int] = {}
    with source_engine.connect() as conn:
        for table in tables:
            candidates = [
                column
                for column in table.columns
                if isinstance(column.type, String)
                and getattr(column.type, "length", None)
            ]
            if not candidates:
                continue

            expressions = [
                func.max(func.length(cast(column, Text))).label(column.name)
                for column in candidates
            ]
            maxima = conn.execute(select(*expressions)).mappings().one()
            for column in candidates:
                declared = int(column.type.length or 0)
                actual = int(maxima.get(column.name) or 0)
                if declared > 0 and actual > declared:
                    overflows[(table.name, column.name)] = actual
    return overflows


def _promote_overflow_columns(metadata: MetaData, overflows: dict[tuple[str, str], int]) -> None:
    """Promote overflowing reflected VARCHAR columns to TEXT in target metadata."""
    for (table_name, column_name), _actual in overflows.items():
        table = metadata.tables.get(table_name)
        if table is None or column_name not in table.c:
            continue
        table.c[column_name].type = Text()


def _widen_existing_target_columns(target_engine, overflows: dict[tuple[str, str], int]) -> None:
    """Repair VARCHAR columns left by an earlier failed PostgreSQL bootstrap.

    create_all(checkfirst=True) never alters an existing column, so a prior
    failed attempt may have already created VARCHAR(200). Widen those specific
    overflow columns to TEXT before retrying data copy. This is lossless.
    """
    if not overflows or target_engine.dialect.name != "postgresql":
        return

    with target_engine.begin() as conn:
        inspector = inspect(conn)
        existing_tables = set(inspector.get_table_names())
        preparer = conn.dialect.identifier_preparer

        for (table_name, column_name), actual in sorted(overflows.items()):
            if table_name not in existing_tables:
                continue
            columns = {column["name"]: column for column in inspector.get_columns(table_name)}
            target_column = columns.get(column_name)
            if target_column is None:
                continue

            target_type = target_column.get("type")
            if isinstance(target_type, Text) and getattr(target_type, "length", None) is None:
                continue

            qtable = preparer.quote(table_name)
            qcolumn = preparer.quote(column_name)
            conn.execute(
                text(
                    f"ALTER TABLE {qtable} ALTER COLUMN {qcolumn} "
                    f"TYPE TEXT USING {qcolumn}::text"
                )
            )
            print(
                "[db-bootstrap] widened "
                f"{table_name}.{column_name} to TEXT "
                f"(source max length={actual})"
            )

def _migration_tables(metadata: MetaData):
    """Return source tables in foreign-key dependency order.

    ``MetaData.tables`` preserves reflection/insertion order, not parent/child
    dependency order. PostgreSQL enforces foreign keys during COPY/INSERT, so
    parent rows must be loaded before dependent child rows.
    ``MetaData.sorted_tables`` performs the required topological ordering.
    """
    return [
        table
        for table in metadata.sorted_tables
        if not table.name.startswith("sqlite_") and table.name != MARKER_TABLE
    ]


def _source_path() -> Path | None:
    for path in SOURCE_CANDIDATES:
        if path.exists() and path.stat().st_size > 0:
            return path
    return None


def _is_complete(engine) -> bool:
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS autoseller_migration_meta "
            "(key VARCHAR(100) PRIMARY KEY, value VARCHAR(500) NOT NULL)"
        ))
        value = conn.execute(
            text("SELECT value FROM autoseller_migration_meta WHERE key=:key"),
            {"key": MARKER_KEY},
        ).scalar_one_or_none()
        return value == "complete"


def _has_existing_rows(engine, table_names: list[str]) -> bool:
    with engine.connect() as conn:
        existing = set(inspect(conn).get_table_names())
        preparer = conn.dialect.identifier_preparer
        for name in table_names:
            if name not in existing:
                continue
            qname = preparer.quote(name)
            count = int(conn.execute(text(f"SELECT COUNT(*) FROM {qname}")).scalar_one() or 0)
            if count > 0:
                return True
    return False


def _repair_sequences(conn, tables) -> None:
    preparer = conn.dialect.identifier_preparer
    for table in tables:
        pk = list(table.primary_key.columns)
        if len(pk) != 1:
            continue
        column = pk[0]
        try:
            is_integer = column.type.python_type is int
        except NotImplementedError:
            is_integer = False
        if not is_integer:
            continue
        sequence = conn.execute(
            text("SELECT pg_get_serial_sequence(:table_name, :column_name)"),
            {"table_name": table.name, "column_name": column.name},
        ).scalar_one_or_none()
        if not sequence:
            continue
        qtable = preparer.quote(table.name)
        qcolumn = preparer.quote(column.name)
        max_id = int(
            conn.execute(text(f"SELECT COALESCE(MAX({qcolumn}), 0) FROM {qtable}")).scalar_one() or 0
        )
        if max_id > 0:
            conn.execute(
                text("SELECT setval(CAST(:sequence AS regclass), :value, true)"),
                {"sequence": sequence, "value": max_id},
            )


def migrate() -> None:
    target = create_engine(TARGET_URL, pool_pre_ping=True, future=True)
    if _is_complete(target):
        print("[db-bootstrap] PostgreSQL migration already complete")
        return

    source_path = _source_path()
    if source_path is None:
        print("[db-bootstrap] no SQLite source found; PostgreSQL starts empty")
        with target.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO autoseller_migration_meta(key,value) VALUES(:key,'complete') "
                    "ON CONFLICT (key) DO UPDATE SET value='complete'"
                ),
                {"key": MARKER_KEY},
            )
        return

    source = create_engine(
        f"sqlite:///{source_path}",
        connect_args={"check_same_thread": False, "timeout": 60},
        future=True,
    )
    metadata = _reflect_portable_metadata(source)
    tables = _migration_tables(metadata)
    overflows = _string_overflows(source, tables)
    _promote_overflow_columns(metadata, overflows)
    tables = _migration_tables(metadata)

    if _has_existing_rows(target, [table.name for table in tables]):
        raise RuntimeError(
            "PostgreSQL has application rows but the SQLite migration is not marked complete."
        )

    metadata.create_all(target)
    _widen_existing_target_columns(target, overflows)
    print(f"[db-bootstrap] migrating {source_path} to PostgreSQL")

    with source.connect() as src, target.begin() as dst:
        for table in tables:
            rows = src.execute(select(table)).mappings().all()
            if not rows:
                continue
            for offset in range(0, len(rows), 500):
                dst.execute(table.insert(), [dict(row) for row in rows[offset:offset + 500]])
            print(f"[db-bootstrap] {table.name}: {len(rows)} rows")
        _repair_sequences(dst, tables)
        dst.execute(
            text(
                "INSERT INTO autoseller_migration_meta(key,value) VALUES(:key,'complete') "
                "ON CONFLICT (key) DO UPDATE SET value='complete'"
            ),
            {"key": MARKER_KEY},
        )

    print("[db-bootstrap] SQLite to PostgreSQL migration complete")


if __name__ == "__main__":
    migrate()
