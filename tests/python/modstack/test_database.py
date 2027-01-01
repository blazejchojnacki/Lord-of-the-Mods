"""
@file tests/python/modstack/test_database.py
@brief Unit tests for ModStackDB SQLite WAL schema, PRAGMAs, cache invalidation, and constraints.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import sqlite3
import subprocess
from pathlib import Path
from typing import Any

import pytest

from lotm.modstack import ModStackError
from lotm.modstack.database import (
    BUSY_TIMEOUT_MS,
    SCHEMA_USER_VERSION,
    ModStackDB,
    _encode_stat_int,
)


def test_db_create_open_pragmas_and_guards(tmp_path: Path) -> None:
    """Verify database creation, WAL/PRAGMA setup, schema version checks, and closed-handle guards."""
    db_path = tmp_path / "modstack.db"

    # Opening a missing DB raises FileNotFoundError without creating a 0-byte file
    with pytest.raises(FileNotFoundError):
        ModStackDB(db_path, create=False)
    assert not db_path.exists()

    # Opening a directory raises ModStackError
    with pytest.raises(ModStackError, match="regular file"):
        ModStackDB(tmp_path, create=False)

    db = ModStackDB(db_path, create=True)
    assert db.db_path == db_path
    assert db.closed is False

    # Verify required SQLite PRAGMAs
    assert (
        db.connection.execute("PRAGMA user_version;").fetchone()[0]
        == SCHEMA_USER_VERSION
    )
    assert (
        str(db.connection.execute("PRAGMA journal_mode;").fetchone()[0]).lower()
        == "wal"
    )
    assert db.connection.execute("PRAGMA foreign_keys;").fetchone()[0] == 1
    assert db.connection.execute("PRAGMA synchronous;").fetchone()[0] == 2
    assert (
        db.connection.execute("PRAGMA busy_timeout;").fetchone()[0] == BUSY_TIMEOUT_MS
    )

    # Creating over an existing DB fails
    with pytest.raises(ModStackError, match="already exists"):
        ModStackDB(db_path, create=True)

    db.close()
    assert db.closed is True
    db.close()  # idempotent close
    with pytest.raises(ModStackError, match="closed"):
        _ = db.connection

    # Re-opening existing DB succeeds via context manager and closes cleanly
    with ModStackDB(db_path, create=False) as reopened:
        assert reopened.connection.execute("PRAGMA foreign_keys;").fetchone()[0] == 1
        assert (
            reopened.connection.execute("PRAGMA busy_timeout;").fetchone()[0]
            == BUSY_TIMEOUT_MS
        )
    assert reopened.closed is True

    # Reparse-point database path is rejected
    outside = tmp_path / "outside"
    outside.mkdir()
    junc_db = tmp_path / "junc_db"
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(junc_db), str(outside)],
        check=True,
        capture_output=True,
        text=True,
    )
    try:
        with pytest.raises(ModStackError, match="reparse point"):
            ModStackDB(junc_db, create=False)
    finally:
        junc_db.rmdir()

    # >MAX_PATH database create and reopen work via extended-length paths
    deep_dir = tmp_path / ("d" * 70) / ("e" * 70) / ("f" * 70) / ("g" * 70)
    ext_deep = Path(f"\\\\?\\{deep_dir.resolve()}")
    ext_deep.mkdir(parents=True)
    deep_db = deep_dir / "modstack.db"
    assert len(str(deep_db)) > 260
    try:
        with ModStackDB(deep_db, create=True) as ddb:
            assert ddb.connection.execute("PRAGMA user_version;").fetchone()[0] == (
                SCHEMA_USER_VERSION
            )
        with ModStackDB(deep_db, create=False) as ddb:
            assert ddb.closed is False
    finally:
        for suffix in ("", "-wal", "-shm"):
            Path(f"\\\\?\\{deep_db.resolve()}{suffix}").unlink(missing_ok=True)
        for cur in (
            ext_deep,
            ext_deep.parent,
            ext_deep.parent.parent,
            ext_deep.parent.parent.parent,
        ):
            if cur.exists():
                cur.rmdir()

    # Corrupt non-SQLite database raises ModStackError
    corrupt_db = tmp_path / "corrupt.db"
    corrupt_db.write_bytes(b"not a valid sqlite database payload" * 4)
    with pytest.raises(ModStackError, match="Corrupt or invalid SQLite"):
        ModStackDB(corrupt_db, create=False)

    # Unsupported user_version fails cleanly on open
    raw = sqlite3.connect(str(db_path))
    raw.execute("PRAGMA user_version = 99;")
    raw.commit()
    raw.close()
    with pytest.raises(ModStackError, match="schema version 99"):
        ModStackDB(db_path, create=False)


def test_db_metadata_roots_transactions_and_cache_invalidation(tmp_path: Path) -> None:
    """Verify metadata/root upserts, transaction commit/rollback, and escaped LIKE cache invalidation."""
    db = ModStackDB(tmp_path / "modstack.db", create=True)
    try:
        assert db.get_metadata("cross_volume_policy") is None
        with db.transaction():
            db.set_metadata("cross_volume_policy", "error")
            db.set_metadata("cross_volume_policy", "copy")
            db.upsert_root("game", Path("C:/Game"))
            db.upsert_root("my_root", Path("C:/MyRoot"))
            db.upsert_root("myXroot", Path("C:/MyXRoot"))
            db.upsert_root("game", Path("C:/GameUpdated"))

        assert db.get_metadata("cross_volume_policy") == "copy"
        roots = db.get_roots()
        assert roots == {
            "game": Path("C:/GameUpdated"),
            "myXroot": Path("C:/MyXRoot"),
            "my_root": Path("C:/MyRoot"),
        }

        # Transaction rollback undoes uncommitted writes
        with pytest.raises(RuntimeError, match="boom"), db.transaction():
            db.set_metadata("cross_volume_policy", "move")
            raise RuntimeError("boom")
        assert db.get_metadata("cross_volume_policy") == "copy"

        # Cache upsert, hit, stat mismatch miss, key invalidation, and escaped LIKE root invalidation
        with db.transaction():
            db.upsert_cached_hash(
                "GAME/A.INI",
                size_bytes=10,
                mtime_ns=100,
                ctime_ns=90,
                st_dev=1,
                st_ino=2,
                hash_value="0123456789abcdef",
            )
            db.upsert_cached_hash(
                "GAME/A.INI",
                size_bytes=12,
                mtime_ns=101,
                ctime_ns=90,
                st_dev=1,
                st_ino=2,
                hash_value="fedcba9876543210",
            )
            db.upsert_cached_hash(
                "MY_ROOT/B.INI",
                size_bytes=5,
                mtime_ns=10,
                ctime_ns=10,
                st_dev=1,
                st_ino=3,
                hash_value="0123456789abcdef",
            )
            db.upsert_cached_hash(
                "MYXROOT/C.INI",
                size_bytes=5,
                mtime_ns=10,
                ctime_ns=10,
                st_dev=1,
                st_ino=4,
                hash_value="0123456789abcdef",
            )

        assert (
            db.get_cached_hash(
                "GAME/A.INI",
                size_bytes=12,
                mtime_ns=101,
                ctime_ns=90,
                st_dev=1,
                st_ino=2,
            )
            == "fedcba9876543210"
        )
        assert (
            db.get_cached_hash(
                "GAME/A.INI",
                size_bytes=999,
                mtime_ns=101,
                ctime_ns=90,
                st_dev=1,
                st_ino=2,
            )
            is None
        )

        assert db.invalidate_cache_keys(()) == 0
        assert db.invalidate_cache_keys(["GAME/A.INI"]) == 1
        # Escaping '_' ensures invalidating 'my_root' leaves 'myXroot' untouched
        assert db.invalidate_cache_for_root("my_root") == 1
        assert (
            db.get_cached_hash(
                "MYXROOT/C.INI",
                size_bytes=5,
                mtime_ns=10,
                ctime_ns=10,
                st_dev=1,
                st_ino=4,
            )
            == "0123456789abcdef"
        )
    finally:
        db.close()


def test_db_schema_invariants_and_partial_unique_indexes(tmp_path: Path) -> None:
    """Verify SQLite CHECK constraints, COLLATE NOCASE mod_id uniqueness, and partial unique indexes."""
    db = ModStackDB(tmp_path / "modstack.db", create=True)
    try:
        assert db.get_pending_intent() is None
        assert db.get_inflight_mod() is None

        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO roots (root_id, filesystem_path) VALUES ('game', 'C:/Game');"
            )
            conn.execute(
                "INSERT INTO mods (mod_id, status, order_index, origin, has_payload, development_mode) "
                "VALUES ('Edain', 'enabling', 1, 'managed', 1, 1);"
            )

        inflight = db.get_inflight_mod()
        assert inflight is not None
        assert inflight["mod_id"] == "Edain"

        # Case-insensitive mod_id uniqueness
        with pytest.raises(sqlite3.IntegrityError):
            db.connection.execute(
                "INSERT INTO mods (mod_id, status, order_index, origin, has_payload, development_mode) "
                "VALUES ('edain', 'disabled', NULL, 'managed', 1, 0);"
            )

        # Single in-flight mod partial unique index
        with pytest.raises(sqlite3.IntegrityError):
            db.connection.execute(
                "INSERT INTO mods (mod_id, status, order_index, origin, has_payload, development_mode) "
                "VALUES ('Other', 'disabling', 2, 'managed', 1, 0);"
            )

        # Single global development_mode partial unique index
        with pytest.raises(sqlite3.IntegrityError):
            db.connection.execute(
                "INSERT INTO mods (mod_id, status, order_index, origin, has_payload, development_mode) "
                "VALUES ('Other', 'disabled', NULL, 'managed', 1, 1);"
            )

        # Snapshot-only mod cannot enable development_mode
        with pytest.raises(sqlite3.IntegrityError):
            db.connection.execute(
                "INSERT INTO mods (mod_id, status, order_index, origin, has_payload, development_mode) "
                "VALUES ('Vanilla', 'enabled', 2, 'managed', 0, 1);"
            )

        # stack_entries CHECK (archived = 0 OR archived_hash IS NOT NULL)
        with pytest.raises(sqlite3.IntegrityError):
            db.connection.execute(
                "INSERT INTO stack_entries "
                "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, stage, archived, archived_hash) "
                "VALUES ('GAME/A.INI', 1, 'game', 'a.ini', 'Edain', 'deploy', 'evacuated', 1, NULL);"
            )

        # transaction_intent singleton row (id = 1)
        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO transaction_intent "
                "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, relative_path, "
                "operation_type, primitive, source_path, destination_path, surviving_link_path, temp_path, "
                "file_hash, is_mutable, set_readonly, restore_readonly) "
                "VALUES (1, 'Edain', 'enable', 'place', 'GAME/A.INI', 1, 'game', 'a.ini', "
                "'deploy', 'copy', 'lib/a.ini', 'game/a.ini', NULL, 'game/.tmp', '0123456789abcdef', 0, 1, 0);"
            )
        intent = db.get_pending_intent()
        assert intent is not None
        assert intent["primitive"] == "copy"

        with pytest.raises(sqlite3.IntegrityError):
            db.connection.execute(
                "INSERT INTO transaction_intent "
                "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, relative_path, "
                "operation_type, primitive, file_hash) "
                "VALUES (2, 'Edain', 'enable', 'place', 'GAME/B.INI', 1, 'game', 'b.ini', "
                "'deploy', 'copy', '0123456789abcdef');"
            )

        # mods status/order_index CHECK constraint
        with pytest.raises(sqlite3.IntegrityError):
            db.connection.execute(
                "INSERT INTO mods (mod_id, status, order_index, origin, has_payload, development_mode) "
                "VALUES ('BadOrder', 'disabled', 9, 'managed', 1, 0);"
            )
        with pytest.raises(sqlite3.IntegrityError):
            db.connection.execute(
                "INSERT INTO mods (mod_id, status, order_index, origin, has_payload, development_mode) "
                "VALUES ('BadOrder2', 'enabled', NULL, 'managed', 1, 0);"
            )

        # revisions and reload_backup CHECK constraints
        with pytest.raises(sqlite3.IntegrityError):
            db.connection.execute(
                "INSERT INTO revisions "
                "(revision_id, mod_id, normalized_key, root_id, relative_path, reason, hash_value, created_at_utc, archive_relpath) "
                "VALUES ('r1', 'Edain', 'GAME/A.INI', 'game', 'a.ini', 'invalid_reason', '0123456789abcdef', '2026-01-01T00:00:00Z', 'r1/game/a.ini');"
            )
        with pytest.raises(sqlite3.IntegrityError):
            db.connection.execute(
                "INSERT INTO reload_backup "
                "(normalized_key, mod_id, reload_change, depth, root_id, relative_path) "
                "VALUES ('GAME/A.INI', 'Edain', 'invalid_change', 1, 'game', 'a.ini');"
            )

        # mod_dependencies ON DELETE CASCADE
        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO mods (mod_id, status, order_index, origin, has_payload, development_mode) "
                "VALUES ('ChildMod', 'disabled', NULL, 'managed', 1, 0);"
            )
            conn.execute(
                "INSERT INTO mod_dependencies (mod_id, required_mod_id) "
                "VALUES ('ChildMod', 'Edain');"
            )
        with db.transaction() as conn:
            conn.execute("DELETE FROM mods WHERE mod_id = 'ChildMod';")
        remaining = db.connection.execute(
            "SELECT COUNT(*) FROM mod_dependencies WHERE mod_id = 'ChildMod';"
        ).fetchone()[0]
        assert remaining == 0
    finally:
        db.close()


def test_file_status_cache_wide_stat_integers_and_validation(tmp_path: Path) -> None:
    """Verify arbitrary-width stat integers round-trip losslessly as canonical hex TEXT."""
    assert _encode_stat_int(0) == "0x0"
    assert _encode_stat_int(-1) == "-0x1"
    assert _encode_stat_int(12550600815753082661) == "0xae2cb0f22cb0b725"
    assert _encode_stat_int(2**64 - 1) == "0xffffffffffffffff"
    assert _encode_stat_int(2**128 - 1) == "0xffffffffffffffffffffffffffffffff"
    assert _encode_stat_int(-11644473600000000000) == "-0xa1997b0b4c6a0000"

    bad_values: tuple[Any, ...] = (True, False, 1.5, "0x1", None)
    for bad in bad_values:
        with pytest.raises(TypeError, match="Stat cache field must be an int"):
            _encode_stat_int(bad)

    db = ModStackDB(tmp_path / "modstack.db", create=True)
    try:
        u64_dev = 12550600815753082661
        u64_max = 2**64 - 1
        u128_max = 2**128 - 1
        filetime_zero_ns = -11644473600000000000
        future_mtime_ns = 2**63
        future_ctime_ns = 2**63 + 12345

        with db.transaction():
            db.upsert_cached_hash(
                "GAME/U64.INI",
                size_bytes=42,
                mtime_ns=filetime_zero_ns,
                ctime_ns=future_ctime_ns,
                st_dev=u64_dev,
                st_ino=u64_max,
                hash_value="1111111111111111",
            )
            db.upsert_cached_hash(
                "GAME/U128.INI",
                size_bytes=128,
                mtime_ns=future_mtime_ns,
                ctime_ns=filetime_zero_ns,
                st_dev=u64_max,
                st_ino=u128_max,
                hash_value="2222222222222222",
            )

        assert (
            db.get_cached_hash(
                "GAME/U64.INI",
                size_bytes=42,
                mtime_ns=filetime_zero_ns,
                ctime_ns=future_ctime_ns,
                st_dev=u64_dev,
                st_ino=u64_max,
            )
            == "1111111111111111"
        )
        assert (
            db.get_cached_hash(
                "GAME/U128.INI",
                size_bytes=128,
                mtime_ns=future_mtime_ns,
                ctime_ns=filetime_zero_ns,
                st_dev=u64_max,
                st_ino=u128_max,
            )
            == "2222222222222222"
        )

        # Verify SQLite storage classes and canonical lowercase hex text representation
        row = db.connection.execute(
            "SELECT typeof(size_bytes), typeof(mtime_ns), typeof(ctime_ns), "
            "typeof(st_dev), typeof(st_ino), mtime_ns, ctime_ns, st_dev, st_ino "
            "FROM file_status_cache WHERE normalized_key = 'GAME/U128.INI';"
        ).fetchone()
        assert tuple(row) == (
            "integer",
            "text",
            "text",
            "text",
            "text",
            "0x8000000000000000",
            "-0xa1997b0b4c6a0000",
            "0xffffffffffffffff",
            "0xffffffffffffffffffffffffffffffff",
        )

        # Adjacent huge integers must not collide on any field
        assert (
            db.get_cached_hash(
                "GAME/U128.INI",
                size_bytes=128,
                mtime_ns=future_mtime_ns,
                ctime_ns=filetime_zero_ns,
                st_dev=u64_max - 1,
                st_ino=u128_max,
            )
            is None
        )
        assert (
            db.get_cached_hash(
                "GAME/U128.INI",
                size_bytes=128,
                mtime_ns=future_mtime_ns,
                ctime_ns=filetime_zero_ns,
                st_dev=u64_max,
                st_ino=u128_max - 1,
            )
            is None
        )
        assert (
            db.get_cached_hash(
                "GAME/U128.INI",
                size_bytes=128,
                mtime_ns=future_mtime_ns - 1,
                ctime_ns=filetime_zero_ns,
                st_dev=u64_max,
                st_ino=u128_max,
            )
            is None
        )
        assert (
            db.get_cached_hash(
                "GAME/U128.INI",
                size_bytes=128,
                mtime_ns=future_mtime_ns,
                ctime_ns=filetime_zero_ns - 1,
                st_dev=u64_max,
                st_ino=u128_max,
            )
            is None
        )

        # Both cache methods reject bool and non-int values for each hex-encoded field
        for field_name in ("mtime_ns", "ctime_ns", "st_dev", "st_ino"):
            for bad in (True, False, 1.0, "0x0", None):
                kwargs: dict[str, Any] = {
                    "size_bytes": 1,
                    "mtime_ns": 0,
                    "ctime_ns": 0,
                    "st_dev": 0,
                    "st_ino": 0,
                }
                kwargs[field_name] = bad
                with pytest.raises(TypeError, match="Stat cache field must be an int"):
                    db.get_cached_hash("GAME/BAD.INI", **kwargs)
                with pytest.raises(TypeError, match="Stat cache field must be an int"):
                    db.upsert_cached_hash(
                        "GAME/BAD.INI", hash_value="0000000000000000", **kwargs
                    )
    finally:
        db.close()
