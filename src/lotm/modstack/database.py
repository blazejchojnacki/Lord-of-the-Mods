"""
@file src/lotm/modstack/database.py
@brief SQLite WAL schema initialization, connection guards, and low-level data access for modstack.db.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Final, Self

from .exceptions import ModStackError
from .filesystem import (
    _FILE_ATTRIBUTE_DIRECTORY,
    _FILE_ATTRIBUTE_REPARSE_POINT,
    get_file_attributes,
)
from .paths import normalize_path_key, to_extended_path

SCHEMA_USER_VERSION: Final[int] = 1
DB_FILENAME: Final[str] = "modstack.db"
BUSY_TIMEOUT_MS: Final[int] = 5000

_SCHEMA_DDL: Final[str] = """
CREATE TABLE store_metadata (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE roots (
    root_id         TEXT PRIMARY KEY,
    filesystem_path TEXT NOT NULL
);

CREATE TABLE mods (
    mod_id           TEXT PRIMARY KEY COLLATE NOCASE,
    status           TEXT NOT NULL CHECK (status IN (
                         'disabled', 'enabling', 'enabled', 'disabling', 'disabling_rollback', 'reloading'
                     )),
    order_index      INTEGER UNIQUE,
    origin           TEXT NOT NULL CHECK (origin IN ('managed', 'discovered')),
    has_payload      INTEGER NOT NULL DEFAULT 1 CHECK (has_payload IN (0, 1)),
    development_mode INTEGER NOT NULL DEFAULT 0 CHECK (development_mode IN (0, 1)),
    CHECK ((status = 'disabled' AND order_index IS NULL) OR (status != 'disabled' AND order_index IS NOT NULL)),
    CHECK (has_payload = 1 OR development_mode = 0)
);

CREATE UNIQUE INDEX idx_single_inflight_mod
ON mods(1)
WHERE status IN ('enabling', 'disabling', 'disabling_rollback', 'reloading');

CREATE UNIQUE INDEX idx_single_development_mod
ON mods(1)
WHERE development_mode = 1;

CREATE TABLE mod_dependencies (
    mod_id          TEXT NOT NULL REFERENCES mods(mod_id) ON DELETE CASCADE,
    required_mod_id TEXT NOT NULL COLLATE NOCASE,
    PRIMARY KEY (mod_id, required_mod_id)
);

CREATE INDEX idx_mod_dependencies_required ON mod_dependencies(required_mod_id);

CREATE TABLE stack_entries (
    normalized_key   TEXT NOT NULL,
    depth            INTEGER NOT NULL,
    root_id          TEXT NOT NULL REFERENCES roots(root_id),
    relative_path    TEXT NOT NULL,
    mod_id           TEXT NOT NULL REFERENCES mods(mod_id),
    operation_type   TEXT NOT NULL CHECK (operation_type IN ('deploy', 'remove', 'require')),
    stage            TEXT NOT NULL CHECK (stage IN ('evacuated', 'committed', 'cleared', 'restored')),
    required_hash    TEXT,
    expected_hash    TEXT,
    archived_hash    TEXT,
    is_mutable       INTEGER NOT NULL DEFAULT 0 CHECK (is_mutable IN (0, 1)),
    transfer_used    TEXT CHECK (transfer_used IN ('hardlink', 'copy', 'move')),
    archived         INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
    restore_readonly INTEGER NOT NULL DEFAULT 0 CHECK (restore_readonly IN (0, 1)),
    PRIMARY KEY (normalized_key, depth),
    UNIQUE (mod_id, normalized_key),
    CHECK (archived = 0 OR archived_hash IS NOT NULL)
);

CREATE INDEX idx_stack_entries_mod ON stack_entries(mod_id);

CREATE TABLE transaction_intent (
    id                  INTEGER PRIMARY KEY CHECK (id = 1),
    mod_id              TEXT NOT NULL REFERENCES mods(mod_id),
    transaction_action  TEXT NOT NULL CHECK (transaction_action IN ('enable', 'disable', 'disable_rollback', 'reload')),
    wave                TEXT NOT NULL CHECK (wave IN (
                            'evacuate', 'place', 'clear', 'restore',
                            'reload_stage_target', 'reload_stage_lib', 'reload_stage_archive', 'reload_commit_lib'
                        )),
    normalized_key      TEXT NOT NULL,
    depth               INTEGER NOT NULL,
    root_id             TEXT NOT NULL,
    relative_path       TEXT NOT NULL,
    operation_type      TEXT NOT NULL CHECK (operation_type IN ('deploy', 'remove', 'require')),
    primitive           TEXT NOT NULL CHECK (primitive IN ('move', 'hardlink', 'copy', 'unlink')),
    source_path         TEXT,
    destination_path    TEXT,
    surviving_link_path TEXT,
    temp_path           TEXT,
    file_hash           TEXT NOT NULL,
    is_mutable          INTEGER NOT NULL DEFAULT 0 CHECK (is_mutable IN (0, 1)),
    set_readonly        INTEGER NOT NULL DEFAULT 0 CHECK (set_readonly IN (0, 1)),
    restore_readonly    INTEGER NOT NULL DEFAULT 0 CHECK (restore_readonly IN (0, 1))
);

CREATE TABLE reload_backup (
    normalized_key       TEXT PRIMARY KEY,
    mod_id               TEXT NOT NULL REFERENCES mods(mod_id),
    reload_change        TEXT NOT NULL CHECK (reload_change IN ('add', 'update', 'remove')),
    depth                INTEGER NOT NULL,
    root_id              TEXT NOT NULL,
    relative_path        TEXT NOT NULL,
    old_operation_type   TEXT,
    old_required_hash    TEXT,
    old_expected_hash    TEXT,
    old_archived_hash    TEXT,
    old_is_mutable       INTEGER NOT NULL DEFAULT 0,
    old_transfer_used    TEXT,
    old_archived         INTEGER NOT NULL DEFAULT 0,
    old_restore_readonly INTEGER NOT NULL DEFAULT 0,
    staged_old_target    INTEGER NOT NULL DEFAULT 0,
    staged_old_library   INTEGER NOT NULL DEFAULT 0,
    staged_old_archive   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE revisions (
    revision_id     TEXT NOT NULL,
    mod_id          TEXT NOT NULL COLLATE NOCASE,
    normalized_key  TEXT NOT NULL,
    root_id         TEXT NOT NULL,
    relative_path   TEXT NOT NULL,
    reason          TEXT NOT NULL CHECK (reason IN (
                        'sync', 'mutable_save', 'reload_overwrite', 'quarantine', 'restore_backup'
                    )),
    hash_value      TEXT NOT NULL,
    created_at_utc  TEXT NOT NULL,
    archive_relpath TEXT NOT NULL,
    PRIMARY KEY (revision_id, normalized_key)
);

CREATE INDEX idx_revisions_mod ON revisions(mod_id);

CREATE TABLE file_status_cache (
    normalized_key TEXT PRIMARY KEY,
    size_bytes     INTEGER NOT NULL,
    mtime_ns       TEXT NOT NULL,
    ctime_ns       TEXT NOT NULL,
    st_dev         TEXT NOT NULL,
    st_ino         TEXT NOT NULL,
    hash_value     TEXT NOT NULL
);
"""


def _escape_like_prefix(prefix: str) -> str:
    """Escape SQL LIKE metacharacters so ``root_id`` prefixes with ``_`` or ``%`` match literally."""
    return prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _encode_stat_int(value: int) -> str:
    """Encode an arbitrary-width integer stat field as canonical lowercase hex."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"Stat cache field must be an int, got {type(value).__name__}.")
    return hex(value)


class ModStackDB:
    """Thin SQLite WAL connection and query helper for ``modstack.db``."""

    def __init__(self, db_path: Path, *, create: bool = False) -> None:
        self._db_path = db_path
        attrs = get_file_attributes(db_path)
        if create:
            if attrs is not None:
                raise ModStackError(f"ModStack database already exists: {db_path}")
        else:
            if attrs is None:
                raise FileNotFoundError(f"ModStack database does not exist: {db_path}")
            if (attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0:
                raise ModStackError(
                    f"Refusing to open reparse point database: {db_path}"
                )
            if (attrs & _FILE_ATTRIBUTE_DIRECTORY) != 0:
                raise ModStackError(
                    f"ModStack database path is not a regular file: {db_path}"
                )

        conn = sqlite3.connect(to_extended_path(db_path), isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS};")
            if create:
                conn.execute("PRAGMA synchronous = FULL;")
                conn.execute("PRAGMA journal_mode = WAL;")
                conn.execute("BEGIN IMMEDIATE;")
                try:
                    for stmt in _SCHEMA_DDL.split(";"):
                        sql = stmt.strip()
                        if sql:
                            conn.execute(sql)
                    conn.execute(f"PRAGMA user_version = {SCHEMA_USER_VERSION};")
                    conn.execute("COMMIT;")
                except BaseException:  # pragma: no cover - DDL failure rollback
                    conn.execute("ROLLBACK;")
                    raise
            else:
                try:
                    conn.execute("PRAGMA synchronous = FULL;")
                    row = conn.execute("PRAGMA user_version;").fetchone()
                except sqlite3.DatabaseError as exc:
                    raise ModStackError(
                        f"Corrupt or invalid SQLite database {db_path}: {exc}"
                    ) from exc
                version = int(row[0]) if row is not None else 0
                if version != SCHEMA_USER_VERSION:
                    raise ModStackError(
                        f"Unsupported or uninitialized modstack.db schema version {version} "
                        f"(expected {SCHEMA_USER_VERSION}): {db_path}"
                    )
        except BaseException:
            conn.close()
            raise

        self._conn: sqlite3.Connection | None = conn

    @property
    def db_path(self) -> Path:
        """Return the path to ``modstack.db``."""
        return self._db_path

    @property
    def closed(self) -> bool:
        """Return True if the SQLite connection has been closed."""
        return self._conn is None

    @property
    def connection(self) -> sqlite3.Connection:
        """Return the active SQLite connection or raise ``ModStackError`` if closed."""
        if self._conn is None:
            raise ModStackError("ModStack database connection is closed.")
        return self._conn

    def close(self) -> None:
        """Close the SQLite connection."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        self.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Execute an explicit ``BEGIN IMMEDIATE`` SQLite write transaction."""
        conn = self.connection
        conn.execute("BEGIN IMMEDIATE;")
        try:
            yield conn
            conn.execute("COMMIT;")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise

    def get_metadata(self, key: str) -> str | None:
        """Fetch a value from ``store_metadata`` or return ``None``."""
        row = self.connection.execute(
            "SELECT value FROM store_metadata WHERE key = ?;", (key,)
        ).fetchone()
        return str(row["value"]) if row is not None else None

    def set_metadata(self, key: str, value: str) -> None:
        """Insert or update a ``store_metadata`` key/value pair."""
        self.connection.execute(
            "INSERT INTO store_metadata (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value;",
            (key, value),
        )

    def get_roots(self) -> dict[str, Path]:
        """Return all registered ``root_id -> Path`` mappings ordered by ``root_id``."""
        rows = self.connection.execute(
            "SELECT root_id, filesystem_path FROM roots ORDER BY root_id;"
        ).fetchall()
        return {str(r["root_id"]): Path(str(r["filesystem_path"])) for r in rows}

    def upsert_root(self, root_id: str, filesystem_path: Path) -> None:
        """Insert or update a root mapping in ``roots``."""
        self.connection.execute(
            "INSERT INTO roots (root_id, filesystem_path) VALUES (?, ?) "
            "ON CONFLICT(root_id) DO UPDATE SET filesystem_path = excluded.filesystem_path;",
            (root_id, str(filesystem_path)),
        )

    def get_cached_hash(
        self,
        normalized_key: str,
        *,
        size_bytes: int,
        mtime_ns: int,
        ctime_ns: int,
        st_dev: int,
        st_ino: int,
    ) -> str | None:
        """Return cached ``xxh3_64`` digest when all file stat fields match exactly."""
        row = self.connection.execute(
            "SELECT hash_value FROM file_status_cache "
            "WHERE normalized_key = ? AND size_bytes = ? AND mtime_ns = ? "
            "AND ctime_ns = ? AND st_dev = ? AND st_ino = ?;",
            (
                normalized_key,
                size_bytes,
                _encode_stat_int(mtime_ns),
                _encode_stat_int(ctime_ns),
                _encode_stat_int(st_dev),
                _encode_stat_int(st_ino),
            ),
        ).fetchone()
        return str(row["hash_value"]) if row is not None else None

    def upsert_cached_hash(
        self,
        normalized_key: str,
        *,
        size_bytes: int,
        mtime_ns: int,
        ctime_ns: int,
        st_dev: int,
        st_ino: int,
        hash_value: str,
    ) -> None:
        """Insert or replace a ``file_status_cache`` row."""
        self.connection.execute(
            "INSERT INTO file_status_cache "
            "(normalized_key, size_bytes, mtime_ns, ctime_ns, st_dev, st_ino, hash_value) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(normalized_key) DO UPDATE SET "
            "size_bytes = excluded.size_bytes, mtime_ns = excluded.mtime_ns, "
            "ctime_ns = excluded.ctime_ns, st_dev = excluded.st_dev, "
            "st_ino = excluded.st_ino, hash_value = excluded.hash_value;",
            (
                normalized_key,
                size_bytes,
                _encode_stat_int(mtime_ns),
                _encode_stat_int(ctime_ns),
                _encode_stat_int(st_dev),
                _encode_stat_int(st_ino),
                hash_value,
            ),
        )

    def invalidate_cache_keys(self, normalized_keys: Sequence[str]) -> int:
        """Delete ``file_status_cache`` rows for the given normalized path keys."""
        if not normalized_keys:
            return 0
        cur = self.connection.executemany(
            "DELETE FROM file_status_cache WHERE normalized_key = ?;",
            [(k,) for k in normalized_keys],
        )
        return cur.rowcount

    def invalidate_cache_for_root(self, root_id: str) -> int:
        """Delete all ``file_status_cache`` rows belonging to ``root_id``."""
        prefix = _escape_like_prefix(normalize_path_key(root_id) + "/") + "%"
        cur = self.connection.execute(
            "DELETE FROM file_status_cache WHERE normalized_key LIKE ? ESCAPE '\\';",
            (prefix,),
        )
        return cur.rowcount

    def get_pending_intent(self) -> sqlite3.Row | None:
        """Return the active ``transaction_intent`` row (id = 1), or ``None``."""
        row = self.connection.execute(
            "SELECT * FROM transaction_intent WHERE id = 1;"
        ).fetchone()
        return row if isinstance(row, sqlite3.Row) else None

    def get_inflight_mod(self) -> sqlite3.Row | None:
        """Return any mod currently in an in-flight status, or ``None``."""
        row = self.connection.execute(
            "SELECT * FROM mods WHERE status IN "
            "('enabling', 'disabling', 'disabling_rollback', 'reloading');"
        ).fetchone()
        return row if isinstance(row, sqlite3.Row) else None


__all__ = [
    "BUSY_TIMEOUT_MS",
    "DB_FILENAME",
    "SCHEMA_USER_VERSION",
    "ModStackDB",
]
