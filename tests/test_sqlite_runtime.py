from __future__ import annotations

import threading
import time

from sqlalchemy import Integer, String, create_engine, event
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from app.sqlite_runtime import ensure_sqlite_wal, is_sqlite_contention_error, sqlite_writer_guard


class _Base(DeclarativeBase):
    pass


class _Row(_Base):
    __tablename__ = "runtime_rows"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    value: Mapped[str] = mapped_column(String(100))


def test_sqlite_connections_enable_connection_local_pragmas_and_explicit_wal(tmp_path):
    db_path = tmp_path / "runtime.db"
    engine = create_engine(f"sqlite:///{db_path}")

    assert ensure_sqlite_wal(engine)

    with engine.connect() as conn:
        busy_timeout = conn.exec_driver_sql("PRAGMA busy_timeout").scalar_one()
        journal_mode = str(conn.exec_driver_sql("PRAGMA journal_mode").scalar_one()).lower()
        foreign_keys = conn.exec_driver_sql("PRAGMA foreign_keys").scalar_one()
        synchronous = conn.exec_driver_sql("PRAGMA synchronous").scalar_one()

    assert busy_timeout == 30_000
    assert journal_mode == "wal"
    assert foreign_keys == 1
    assert synchronous == 1  # SQLite NORMAL


def test_wal_bootstrap_runs_once_not_on_every_connection(tmp_path):
    db_path = tmp_path / "wal-once.db"
    engine = create_engine(f"sqlite:///{db_path}")
    journal_mode_statements: list[str] = []

    @event.listens_for(engine, "before_cursor_execute")
    def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
        normalized = " ".join(str(statement).strip().lower().split())
        if normalized.startswith("pragma journal_mode=wal"):
            journal_mode_statements.append(normalized)

    assert ensure_sqlite_wal(engine)
    assert ensure_sqlite_wal(engine)

    # Opening additional pooled connections must not perform a database-wide
    # journal-mode transition again.
    for _ in range(3):
        with engine.connect() as conn:
            assert conn.exec_driver_sql("SELECT 1").scalar_one() == 1

    assert journal_mode_statements == ["pragma journal_mode=wal"]


def test_only_transient_sqlite_contention_is_classified_for_retry():
    locked = OperationalError("INSERT", {}, Exception("database is locked"))
    busy = OperationalError("INSERT", {}, Exception("database is busy"))
    already_exists = OperationalError("CREATE", {}, Exception("table threads_posts already exists"))
    unrelated = OperationalError("SELECT", {}, Exception("no such table: missing"))

    assert is_sqlite_contention_error(locked)
    assert is_sqlite_contention_error(busy)
    assert is_sqlite_contention_error(already_exists)
    assert not is_sqlite_contention_error(unrelated)


def test_orm_writers_are_serialized_instead_of_raising_database_locked(tmp_path):
    db_path = tmp_path / "writers.db"
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    ensure_sqlite_wal(engine)
    _Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False)

    first_flushed = threading.Event()
    allow_first_commit = threading.Event()
    errors: list[BaseException] = []

    def first_writer() -> None:
        try:
            with SessionLocal() as db:
                db.add(_Row(value="first"))
                db.flush()  # acquires the global SQLite writer mutex
                first_flushed.set()
                assert allow_first_commit.wait(timeout=3)
                db.commit()
        except BaseException as exc:  # pragma: no cover - asserted below
            errors.append(exc)

    second_done = threading.Event()

    def second_writer() -> None:
        try:
            assert first_flushed.wait(timeout=3)
            with SessionLocal() as db:
                db.add(_Row(value="second"))
                db.commit()  # must wait for first writer, not fail with SQLITE_BUSY
            second_done.set()
        except BaseException as exc:  # pragma: no cover - asserted below
            errors.append(exc)

    t1 = threading.Thread(target=first_writer)
    t2 = threading.Thread(target=second_writer)
    t1.start()
    t2.start()

    assert first_flushed.wait(timeout=3)
    time.sleep(0.1)
    assert not second_done.is_set()

    allow_first_commit.set()
    t1.join(timeout=3)
    t2.join(timeout=3)

    assert not errors
    assert second_done.is_set()

    with SessionLocal() as db:
        values = [row.value for row in db.query(_Row).order_by(_Row.id).all()]
    assert values == ["first", "second"]


def test_writer_serialization_works_across_separate_engines(tmp_path):
    """Simulate two app components using independent engines on the same DB file."""
    db_path = tmp_path / "multi-engine.db"
    engine_a = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    engine_b = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    ensure_sqlite_wal(engine_a)
    ensure_sqlite_wal(engine_b)
    _Base.metadata.create_all(engine_a)

    SessionA = sessionmaker(bind=engine_a, autoflush=False)
    SessionB = sessionmaker(bind=engine_b, autoflush=False)
    first_flushed = threading.Event()
    release_first = threading.Event()
    second_done = threading.Event()
    errors: list[BaseException] = []

    def writer_a() -> None:
        try:
            with SessionA() as db:
                db.add(_Row(value="engine-a"))
                db.flush()
                first_flushed.set()
                assert release_first.wait(timeout=3)
                db.commit()
        except BaseException as exc:  # pragma: no cover - asserted below
            errors.append(exc)

    def writer_b() -> None:
        try:
            assert first_flushed.wait(timeout=3)
            with SessionB() as db:
                db.add(_Row(value="engine-b"))
                db.commit()
            second_done.set()
        except BaseException as exc:  # pragma: no cover - asserted below
            errors.append(exc)

    t1 = threading.Thread(target=writer_a)
    t2 = threading.Thread(target=writer_b)
    t1.start()
    t2.start()

    assert first_flushed.wait(timeout=3)
    time.sleep(0.1)
    assert not second_done.is_set()
    release_first.set()
    t1.join(timeout=3)
    t2.join(timeout=3)

    assert not errors
    assert second_done.is_set()


def test_writer_guard_locks_before_select_for_read_modify_write(tmp_path):
    """A guarded transaction must own the writer mutex before its first SELECT."""
    db_path = tmp_path / "guard-before-read.db"
    engine_a = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    engine_b = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    ensure_sqlite_wal(engine_a)
    ensure_sqlite_wal(engine_b)
    _Base.metadata.create_all(engine_a)
    SessionA = sessionmaker(bind=engine_a, autoflush=False)
    SessionB = sessionmaker(bind=engine_b, autoflush=False)

    with SessionA() as seed:
        seed.add(_Row(value="original"))
        seed.commit()

    first_read = threading.Event()
    allow_first_commit = threading.Event()
    second_done = threading.Event()
    errors: list[BaseException] = []

    def guarded_writer() -> None:
        try:
            with SessionA() as db:
                with sqlite_writer_guard(db):
                    row = db.query(_Row).first()
                    assert row is not None
                    first_read.set()
                    assert allow_first_commit.wait(timeout=3)
                    row.value = "guarded"
                    db.commit()
        except BaseException as exc:  # pragma: no cover - asserted below
            errors.append(exc)

    def competing_writer() -> None:
        try:
            assert first_read.wait(timeout=3)
            with SessionB() as db:
                db.add(_Row(value="competitor"))
                db.commit()
            second_done.set()
        except BaseException as exc:  # pragma: no cover - asserted below
            errors.append(exc)

    t1 = threading.Thread(target=guarded_writer)
    t2 = threading.Thread(target=competing_writer)
    t1.start()
    t2.start()

    assert first_read.wait(timeout=3)
    time.sleep(0.1)
    assert not second_done.is_set()
    allow_first_commit.set()
    t1.join(timeout=3)
    t2.join(timeout=3)

    assert not errors
    assert second_done.is_set()



def test_writer_guard_does_not_add_redundant_begin_immediate(tmp_path):
    db_path = tmp_path / "guard-no-begin-immediate.db"
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    ensure_sqlite_wal(engine)
    _Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False)

    statements: list[str] = []

    @event.listens_for(engine, "before_cursor_execute")
    def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(" ".join(str(statement).strip().upper().split()))

    with SessionLocal() as db:
        with sqlite_writer_guard(db):
            assert db.query(_Row).count() == 0
            db.add(_Row(value="guarded"))
            db.commit()

    assert "BEGIN IMMEDIATE" not in statements
    assert any(statement.startswith("INSERT") for statement in statements)


def test_writer_lock_is_filesystem_based_without_distributed_timeout(tmp_path):
    import app.sqlite_runtime as runtime

    handle = runtime._acquire_database_file_lock(tmp_path / "writer-lock.db")
    try:
        assert handle.file_fd >= 0
        assert not hasattr(handle, "redis_lock")
    finally:
        runtime._release_database_file_lock(handle)

    source = __import__("inspect").getsource(runtime._acquire_database_file_lock)
    assert "Timed out waiting for AutoSellerAI SQLite distributed writer lock" not in source
    assert "flock" in source



def test_postgres_create_all_uses_transaction_advisory_lock():
    import inspect
    import app.sqlite_runtime as runtime

    helper = inspect.getsource(runtime._create_all_with_postgres_lock)
    wrapper = inspect.getsource(runtime._create_all_with_retry)

    assert "pg_advisory_xact_lock" in helper
    assert "_POSTGRES_SCHEMA_LOCK_KEY" in helper
    assert 'engine.dialect.name == "postgresql"' in wrapper
    assert "_create_all_with_postgres_lock" in wrapper
