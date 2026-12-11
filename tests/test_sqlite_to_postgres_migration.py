from __future__ import annotations

import importlib

from sqlalchemy import create_engine
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable


def _migration_module(monkeypatch):
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+psycopg://autoseller:test@localhost:5432/autoseller",
    )
    return importlib.import_module("scripts.migrate_sqlite_to_postgres")


def test_reflected_sqlite_datetime_is_genericized_for_postgresql(tmp_path, monkeypatch):
    migration = _migration_module(monkeypatch)
    db_path = tmp_path / "legacy.db"
    source = create_engine(f"sqlite:///{db_path}", future=True)

    with source.begin() as conn:
        conn.exec_driver_sql(
            """
            CREATE TABLE migration_datetime_fixture (
                id INTEGER PRIMARY KEY,
                created_at DATETIME NOT NULL,
                payload BLOB,
                amount NUMERIC(12, 2),
                note TEXT
            )
            """
        )

    metadata = migration._reflect_portable_metadata(source)
    table = metadata.tables["migration_datetime_fixture"]
    ddl = str(CreateTable(table).compile(dialect=postgresql.dialect())).upper()

    assert "CREATED_AT DATETIME" not in ddl
    assert "CREATED_AT TIMESTAMP" in ddl
    assert "BYTEA" in ddl
    assert table.c.created_at.type.__class__.__module__.startswith("sqlalchemy.sql.sqltypes")
    assert table.c.payload.type.__class__.__module__.startswith("sqlalchemy.sql.sqltypes")


def test_portable_reflection_keeps_sqlite_rows_readable(tmp_path, monkeypatch):
    migration = _migration_module(monkeypatch)
    db_path = tmp_path / "legacy-rows.db"
    source = create_engine(f"sqlite:///{db_path}", future=True)

    with source.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE migration_datetime_fixture "
            "(id INTEGER PRIMARY KEY, created_at DATETIME NOT NULL, note TEXT)"
        )
        conn.exec_driver_sql(
            "INSERT INTO migration_datetime_fixture(id, created_at, note) "
            "VALUES (1, '2026-12-11 16:00:00', 'portable')"
        )

    metadata = migration._reflect_portable_metadata(source)
    table = metadata.tables["migration_datetime_fixture"]
    with source.connect() as conn:
        row = conn.execute(table.select()).mappings().one()

    assert row["id"] == 1
    assert row["created_at"].year == 2026
    assert row["note"] == "portable"



def test_migration_tables_are_ordered_by_foreign_key_dependencies(tmp_path, monkeypatch):
    migration = _migration_module(monkeypatch)
    db_path = tmp_path / "legacy-fk-order.db"
    source = create_engine(f"sqlite:///{db_path}", future=True)

    with source.begin() as conn:
        conn.exec_driver_sql(
            """
            CREATE TABLE zz_parent (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL
            )
            """
        )
        conn.exec_driver_sql(
            """
            CREATE TABLE aa_child (
                id INTEGER PRIMARY KEY,
                parent_id INTEGER NOT NULL,
                note TEXT,
                FOREIGN KEY(parent_id) REFERENCES zz_parent(id)
            )
            """
        )

    metadata = migration._reflect_portable_metadata(source)
    ordered = [table.name for table in migration._migration_tables(metadata)]

    assert ordered.index("zz_parent") < ordered.index("aa_child")



def test_oversized_sqlite_varchar_is_promoted_to_text(tmp_path, monkeypatch):
    migration = _migration_module(monkeypatch)
    db_path = tmp_path / "legacy-width.db"
    source = create_engine(f"sqlite:///{db_path}", future=True)

    with source.begin() as conn:
        conn.exec_driver_sql(
            """
            CREATE TABLE legacy_width_fixture (
                id INTEGER PRIMARY KEY,
                payload VARCHAR(5) NOT NULL,
                short_value VARCHAR(10) NOT NULL
            )
            """
        )
        conn.exec_driver_sql(
            "INSERT INTO legacy_width_fixture(id, payload, short_value) "
            "VALUES (1, '0123456789ABCDEF', 'ok')"
        )

    metadata = migration._reflect_portable_metadata(source)
    tables = migration._migration_tables(metadata)
    overflows = migration._string_overflows(source, tables)

    assert overflows[("legacy_width_fixture", "payload")] == 16
    assert ("legacy_width_fixture", "short_value") not in overflows

    migration._promote_overflow_columns(metadata, overflows)
    table = metadata.tables["legacy_width_fixture"]
    ddl = str(CreateTable(table).compile(dialect=postgresql.dialect())).upper()

    assert "PAYLOAD TEXT" in ddl
    assert "SHORT_VALUE VARCHAR(10)" in ddl
