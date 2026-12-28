"""Per-engine cache of reflected SQLAlchemy tables (Phase 2A, 28.12.2026).

Profiling (docs/performance_profiling_phase1.md) measured ~1270 pg_catalog reflection
statements per dry-run patient: every extract/loader call re-reflected the same
tables through a fresh ``MetaData(schema=...).autoload_with``. Reflection output is
plain table structure - reusing the materialized ``Table`` for the lifetime of one
Engine changes no SQL semantics, no validation and no read-only guarantee.

Isolation contract: one cache per Engine object (weak key, so disposed/GC'd engines
drop their entries), keyed by (schema, table name). Two engines - even on the same
URL or against different databases - never share entries, and there is no global
cross-engine cache. Within one engine the cache assumes the table structure does not
change mid-process; every CLI run builds its own engine.
"""

from __future__ import annotations

import threading
from weakref import WeakKeyDictionary

from sqlalchemy import MetaData, Table
from sqlalchemy.engine import Connection, Engine

_CACHES: "WeakKeyDictionary[Engine, dict[tuple[str, str], Table]]" = WeakKeyDictionary()
_CACHE_LOCK = threading.Lock()


def _cache_engine(bind: Connection | Engine) -> Engine:
    engine = getattr(bind, "engine", bind)
    if not isinstance(engine, Engine):
        raise TypeError("reflected_table requires a SQLAlchemy Engine or Connection")
    return engine


def reflected_table(bind: Connection | Engine, schema: str, table_name: str) -> Table:
    """Reflect ``schema.table_name`` at most once per Engine and reuse the Table."""
    if not schema or not table_name:
        raise ValueError("schema and table_name must be non-empty")
    engine = _cache_engine(bind)
    key = (schema, table_name)
    with _CACHE_LOCK:
        cache = _CACHES.setdefault(engine, {})
        cached = cache.get(key)
        if cached is not None:
            return cached
        metadata = MetaData(schema=schema)
        table = Table(table_name, metadata, autoload_with=bind)
        cache[key] = table
        return table


def cached_reflection_keys(engine: Engine) -> list[tuple[str, str]]:
    """Introspection helper for tests: which (schema, table) entries this engine holds."""
    cache = _CACHES.get(_cache_engine(engine), {})
    return sorted(cache)


def clear_reflection_cache(engine: Engine) -> None:
    """Drop this engine's cached reflections (test isolation helper)."""
    with _CACHE_LOCK:
        _CACHES.pop(_cache_engine(engine), None)
