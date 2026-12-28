"""Phase 2A tests: read_only_scope connection reuse and the per-engine reflection cache.

Synthetic SQLite only (per repo test policy): no .env, no network, no real database.
"""

import inspect
import os
import re
import tempfile
import threading
import unittest

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

import extract.postgres_utils as postgres_utils
from extract.postgres_utils import read_only_connection, read_only_scope
from shared.table_reflection import (
    cached_reflection_keys,
    clear_reflection_cache,
    reflected_table,
)


def _file_engine():
    """File-backed SQLite with NullPool: every connect is a genuinely new connection."""
    handle, path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(handle)
    engine = create_engine(f"sqlite:///{path}", poolclass=NullPool)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE widget (id INTEGER PRIMARY KEY, label TEXT)"))

    def _cleanup():
        engine.dispose()
        os.unlink(path)

    return engine, _cleanup


class ReadOnlyScopeTests(unittest.TestCase):
    def setUp(self):
        self.engine, self._cleanup = _file_engine()
        self.addCleanup(self._cleanup)

    def test_scope_reuses_one_connection_for_nested_reads(self):
        with read_only_scope(self.engine) as scope_connection:
            with read_only_connection(self.engine) as nested:
                self.assertIs(nested, scope_connection)
            self.assertEqual(
                scope_connection.execute(text("SELECT 1")).scalar(), 1
            )

    def test_without_scope_reads_keep_their_own_connections(self):
        with read_only_connection(self.engine) as first:
            pass
        with read_only_connection(self.engine) as second:
            pass
        self.assertIsNot(first, second)

    def test_nested_scope_same_engine_reuses_connection(self):
        with read_only_scope(self.engine) as outer:
            with read_only_scope(self.engine) as inner:
                self.assertIs(inner, outer)

    def test_second_scope_for_other_engine_is_refused(self):
        other, other_cleanup = _file_engine()
        self.addCleanup(other_cleanup)
        with read_only_scope(self.engine):
            with self.assertRaises(RuntimeError):
                with read_only_scope(other):
                    pass

    def test_scope_never_hands_its_connection_to_a_different_engine(self):
        other, other_cleanup = _file_engine()
        self.addCleanup(other_cleanup)
        with read_only_scope(self.engine) as scoped:
            with read_only_connection(other) as foreign:
                self.assertIsNot(foreign, scoped)

    def test_error_inside_scope_propagates_and_clears_the_thread_state(self):
        with self.assertRaises(RuntimeError):
            with read_only_scope(self.engine):
                raise RuntimeError("boom")
        self.assertIsNone(getattr(postgres_utils._ACTIVE_SCOPE, "connection", None))
        with read_only_connection(self.engine) as connection:
            self.assertEqual(connection.execute(text("SELECT 1")).scalar(), 1)

    def test_scope_transaction_is_rolled_back_never_committed(self):
        with self.assertRaises(RuntimeError):
            with read_only_scope(self.engine) as connection:
                connection.execute(text("INSERT INTO widget (label) VALUES ('planted')"))
                raise RuntimeError("abort after the write attempt")
        with read_only_connection(self.engine) as connection:
            surviving = connection.execute(
                text("SELECT COUNT(*) FROM widget WHERE label='planted'")
            ).scalar()
        self.assertEqual(surviving, 0)

    def test_scope_rolls_back_even_on_the_happy_path(self):
        with read_only_scope(self.engine) as connection:
            connection.execute(text("INSERT INTO widget (label) VALUES ('happy')"))
        with read_only_connection(self.engine) as connection:
            surviving = connection.execute(
                text("SELECT COUNT(*) FROM widget WHERE label='happy'")
            ).scalar()
        self.assertEqual(surviving, 0)

    def test_thread_locals_isolate_scopes_between_threads(self):
        results: dict[str, object] = {}
        worker_ready = threading.Event()

        def worker():
            with read_only_scope(self.engine) as connection:
                results["thread_sees_scope"] = (
                    getattr(postgres_utils._ACTIVE_SCOPE, "connection", None) is not None
                )
                results["value"] = connection.execute(text("SELECT 42")).scalar()
                worker_ready.set()

        thread = threading.Thread(target=worker)
        thread.start()
        worker_ready.wait(timeout=5)
        thread.join(timeout=5)
        results["main_outside"] = (
            getattr(postgres_utils._ACTIVE_SCOPE, "connection", None)
        )
        self.assertTrue(results["thread_sees_scope"])
        self.assertIsNone(results["main_outside"])
        self.assertEqual(results["value"], 42)


class ReadOnlyScopeSourceGuardTests(unittest.TestCase):
    def test_scope_source_has_no_commit_or_write_sql(self):
        source = inspect.getsource(read_only_scope)
        code = source.replace(inspect.getdoc(read_only_scope), "")
        self.assertNotIn(".commit(", code)
        self.assertIsNone(
            re.search(r"\b(INSERT|UPDATE|DELETE|MERGE|TRUNCATE|ALTER|DROP)\b", code)
        )

    def test_write_runner_stays_untouched_by_the_scope(self):
        import run_single_patient_omop_load

        source = inspect.getsource(run_single_patient_omop_load)
        self.assertNotIn("read_only_scope", source)


class ReflectionCacheTests(unittest.TestCase):
    def setUp(self):
        self.engine, self._cleanup = _file_engine()
        self.addCleanup(clear_reflection_cache, self.engine)
        self.addCleanup(self._cleanup)

    def _count_statements(self, engine, callable_):
        counter = {"n": 0}

        from sqlalchemy import event

        @event.listens_for(engine, "before_cursor_execute")
        def _count(conn, cursor, statement, parameters, context, executemany):
            counter["n"] += 1

        try:
            callable_()
        finally:
            event.remove(engine, "before_cursor_execute", _count)
        return counter["n"]

    def test_second_reflection_emits_no_statements(self):
        with self.engine.connect() as connection:
            first = self._count_statements(
                self.engine,
                lambda: reflected_table(connection, "main", "widget"),
            )
            second = self._count_statements(
                self.engine,
                lambda: reflected_table(connection, "main", "widget"),
            )
        self.assertGreater(first, 0)
        self.assertEqual(second, 0)

    def test_cached_table_is_the_same_object_with_real_columns(self):
        with self.engine.connect() as connection:
            table = reflected_table(connection, "main", "widget")
            again = reflected_table(connection, "main", "widget")
        self.assertIs(table, again)
        self.assertEqual(sorted(table.columns.keys()), ["id", "label"])
        self.assertEqual(table.schema, "main")

    def test_table_names_are_separate_cache_keys_and_failures_do_not_poison(self):
        with self.engine.connect() as connection:
            reflected_table(connection, "main", "widget")
            with self.assertRaises(Exception):
                reflected_table(connection, "main", "missing_widget")
        keys = cached_reflection_keys(self.engine)
        self.assertIn(("main", "widget"), keys)
        self.assertNotIn(("main", "missing_widget"), keys)
        with self.engine.connect() as connection:
            again = reflected_table(connection, "main", "widget")
        self.assertEqual(sorted(again.columns.keys()), ["id", "label"])

    def test_engines_do_not_share_cache_entries(self):
        with self.engine.connect() as connection:
            reflected_table(connection, "main", "widget")
        other, other_cleanup = _file_engine()
        self.addCleanup(clear_reflection_cache, other)
        self.addCleanup(other_cleanup)
        with other.connect() as connection:
            statements = self._count_statements(
                other, lambda: reflected_table(connection, "main", "widget")
            )
        self.assertGreater(statements, 0)
        self.assertEqual(cached_reflection_keys(other), [("main", "widget")])
        self.assertEqual(cached_reflection_keys(self.engine), [("main", "widget")])

    def test_bind_accepts_engine_and_connection(self):
        direct = reflected_table(self.engine, "main", "widget")
        with self.engine.connect() as connection:
            via_connection = reflected_table(connection, "main", "widget")
        self.assertIs(direct, via_connection)

    def test_rejects_empty_names_and_foreign_bind(self):
        with self.assertRaises(ValueError):
            reflected_table(self.engine, "", "widget")
        with self.assertRaises(ValueError):
            reflected_table(self.engine, "main", "")
        with self.assertRaises(TypeError):
            reflected_table("not-a-bind", "main", "widget")


if __name__ == "__main__":
    unittest.main()
