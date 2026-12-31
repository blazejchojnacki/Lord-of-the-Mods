"""
@file src/lotm/modstack/recovery.py
@brief Two-stage crash recovery (Stage 1 transaction_intent, Stage 2 mods.status) and shared wave execution helpers.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from .database import ModStackDB
from .exceptions import ModStackError, RecoveryRequiredError
from .filesystem import (
    _FILE_ATTRIBUTE_DIRECTORY,
    _FILE_ATTRIBUTE_REPARSE_POINT,
    assert_no_reparse_points,
    create_hardlink,
    ensure_parent_dirs_safe,
    get_file_attributes,
    get_file_identity,
    hash_file_checked,
    is_readonly,
    make_sibling_temp_path,
    move_file_with_hash,
    prune_empty_dirs,
    purge_orphan_temp_files,
    set_readonly,
    stream_copy_with_hash,
    unlink_file,
)
from .models import ModManifest, ModStatus, RecoveryReport
from .paths import is_path_within, to_extended_path


def probe_file_state(path: Path) -> Literal["absent", "regular", "non_regular"]:
    """Classify ``path`` as ``'absent'``, ``'regular'``, or ``'non_regular'`` (directory/reparse point)."""
    attrs = get_file_attributes(path)
    if attrs is None:
        return "absent"
    if (attrs & (_FILE_ATTRIBUTE_DIRECTORY | _FILE_ATTRIBUTE_REPARSE_POINT)) != 0:
        return "non_regular"
    return "regular"


def _file_exists_regular(path: Path) -> bool:
    """Return True if ``path`` exists on disk as a non-directory, non-reparse regular file."""
    return probe_file_state(path) == "regular"


def _prune_boundary_for_path(
    src_path: Path,
    store_directory: Path,
    roots: Mapping[str, Path],
    mod_id: str,
    root_id: str,
) -> Path | None:
    """Return the safe empty-directory pruning boundary for ``src_path`` under Option (a) store-in-root."""
    if is_path_within(src_path, store_directory):
        lib_mod = store_directory / "library" / mod_id
        if is_path_within(src_path, lib_mod):
            return lib_mod
        arc_mod = store_directory / "archive" / mod_id
        if is_path_within(src_path, arc_mod):
            return arc_mod
        return store_directory
    return roots.get(root_id)


def _assert_file_hash(
    path: Path,
    expected_hash: str,
    *,
    mod_id: str,
    path_key: str,
    label: str,
) -> None:
    """Verify ``path`` exists as a regular file matching ``expected_hash`` or raise RecoveryRequiredError."""
    if not _file_exists_regular(path):
        raise RecoveryRequiredError(
            f"Recovery failed: {label} missing or invalid at {path}.",
            mod_id=mod_id,
            path_key=path_key,
        )
    actual = hash_file_checked(path)
    if actual != expected_hash:
        raise RecoveryRequiredError(
            f"Recovery failed: {label} hash mismatch at {path} "
            f"(expected {expected_hash}, got {actual}).",
            mod_id=mod_id,
            path_key=path_key,
        )


def _commit_intent_db_state(db: ModStackDB, intent: sqlite3.Row) -> None:
    """Commit the DB stage transition associated with a completed ``transaction_intent`` row."""
    mod_id = str(intent["mod_id"])
    action = str(intent["transaction_action"])
    wave = str(intent["wave"])
    norm_key = str(intent["normalized_key"])
    depth = int(intent["depth"])
    root_id = str(intent["root_id"])
    rel_path = str(intent["relative_path"])
    op_type = str(intent["operation_type"])
    primitive = str(intent["primitive"])
    file_hash = str(intent["file_hash"])
    is_mutable = int(intent["is_mutable"])
    restore_ro = int(intent["restore_readonly"])

    with db.transaction() as conn:
        if wave == "evacuate":
            if action == "disable_rollback":
                conn.execute(
                    "UPDATE stack_entries SET stage = 'cleared' "
                    "WHERE mod_id = ? AND normalized_key = ?;",
                    (mod_id, norm_key),
                )
            else:
                conn.execute(
                    "INSERT INTO stack_entries "
                    "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                    "stage, archived, archived_hash, is_mutable, restore_readonly) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'evacuated', 1, ?, ?, ?) "
                    "ON CONFLICT(mod_id, normalized_key) DO UPDATE SET "
                    "stage = 'evacuated', archived = 1, archived_hash = excluded.archived_hash, "
                    "restore_readonly = excluded.restore_readonly;",
                    (
                        norm_key,
                        depth,
                        root_id,
                        rel_path,
                        mod_id,
                        op_type,
                        file_hash,
                        is_mutable,
                        restore_ro,
                    ),
                )
                if action == "reload":
                    conn.execute(
                        "UPDATE reload_backup SET staged_old_archive = 1 "
                        "WHERE normalized_key = ? AND reload_change = 'add';",
                        (norm_key,),
                    )
        elif wave == "place":
            transfer_used = primitive if op_type == "deploy" else None
            conn.execute(
                "INSERT INTO stack_entries "
                "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                "stage, expected_hash, is_mutable, transfer_used, archived, restore_readonly) "
                "VALUES (?, ?, ?, ?, ?, ?, 'committed', ?, ?, ?, 0, 0) "
                "ON CONFLICT(mod_id, normalized_key) DO UPDATE SET "
                "relative_path = excluded.relative_path, stage = 'committed', "
                "expected_hash = excluded.expected_hash, transfer_used = excluded.transfer_used;",
                (
                    norm_key,
                    depth,
                    root_id,
                    rel_path,
                    mod_id,
                    op_type,
                    file_hash if op_type == "deploy" else None,
                    is_mutable,
                    transfer_used,
                ),
            )
            if action == "reload":
                conn.execute(
                    "UPDATE reload_backup SET staged_old_target = 1 "
                    "WHERE normalized_key = ? AND reload_change = 'add';",
                    (norm_key,),
                )
        elif wave == "clear":
            conn.execute(
                "UPDATE stack_entries SET stage = 'cleared' "
                "WHERE mod_id = ? AND normalized_key = ?;",
                (mod_id, norm_key),
            )
        elif wave == "restore":
            conn.execute(
                "UPDATE stack_entries SET stage = 'restored' "
                "WHERE mod_id = ? AND normalized_key = ?;",
                (mod_id, norm_key),
            )
        elif wave == "reload_stage_target":
            conn.execute(
                "UPDATE reload_backup SET staged_old_target = 1 "
                "WHERE normalized_key = ?;",
                (norm_key,),
            )
        elif wave == "reload_stage_lib":
            conn.execute(
                "UPDATE reload_backup SET staged_old_library = 1 "
                "WHERE normalized_key = ?;",
                (norm_key,),
            )
        elif wave == "reload_stage_archive":
            conn.execute(
                "UPDATE reload_backup SET staged_old_archive = 1 "
                "WHERE normalized_key = ?;",
                (norm_key,),
            )
        elif wave == "reload_commit_lib" and primitive == "copy":
            conn.execute(
                "UPDATE reload_backup SET staged_old_library = 1 "
                "WHERE normalized_key = ? AND reload_change = 'add';",
                (norm_key,),
            )

        db.invalidate_cache_keys((norm_key,))
        conn.execute("DELETE FROM transaction_intent WHERE id = 1;")


def _delete_intent_only(db: ModStackDB, norm_key: str) -> None:
    """Delete the active ``transaction_intent`` row and invalidate its cache entry."""
    with db.transaction() as conn:
        db.invalidate_cache_keys((norm_key,))
        conn.execute("DELETE FROM transaction_intent WHERE id = 1;")


def journaled_reload_unlink(
    db: ModStackDB,
    *,
    mod_id: str,
    norm_key: str,
    depth: int,
    root_id: str,
    rel_path: str,
    op_type: str,
    src_path: Path,
    is_mutable: int,
) -> None:
    """Unlink ``src_path`` during reload or rollback guarded by ``transaction_intent``."""
    obs_hash = hash_file_checked(src_path)
    src_ro = is_readonly(src_path)
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO transaction_intent "
            "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, "
            "relative_path, operation_type, primitive, source_path, destination_path, "
            "surviving_link_path, temp_path, file_hash, is_mutable, set_readonly, restore_readonly) "
            "VALUES (1, ?, 'reload', 'reload_commit_lib', ?, ?, ?, ?, ?, 'unlink', ?, NULL, NULL, NULL, ?, ?, 0, ?);",
            (
                mod_id,
                norm_key,
                depth,
                root_id,
                rel_path,
                op_type,
                str(src_path),
                obs_hash,
                is_mutable,
                int(src_ro),
            ),
        )
    unlink_file(src_path)
    with db.transaction() as conn:
        db.invalidate_cache_keys((norm_key,))
        conn.execute("DELETE FROM transaction_intent WHERE id = 1;")


def journaled_reload_move(
    db: ModStackDB,
    *,
    mod_id: str,
    norm_key: str,
    depth: int,
    root_id: str,
    rel_path: str,
    op_type: str,
    src_path: Path,
    dst_path: Path,
    is_mutable: int,
    set_ro: bool,
) -> None:
    """
    Move ``src_path`` to ``dst_path`` during reload rollback guarded by ``transaction_intent``.

    Unlinks any existing regular file at ``dst_path`` under its own intent first so Stage 1
    recovery never sees mismatched dual files at ``src_path`` and ``dst_path``.
    """
    if probe_file_state(dst_path) == "regular":
        journaled_reload_unlink(
            db,
            mod_id=mod_id,
            norm_key=norm_key,
            depth=depth,
            root_id=root_id,
            rel_path=rel_path,
            op_type=op_type,
            src_path=dst_path,
            is_mutable=is_mutable,
        )
    obs_hash = hash_file_checked(src_path)
    tmp = make_sibling_temp_path(dst_path)
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO transaction_intent "
            "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, "
            "relative_path, operation_type, primitive, source_path, destination_path, "
            "surviving_link_path, temp_path, file_hash, is_mutable, set_readonly, restore_readonly) "
            "VALUES (1, ?, 'reload', 'reload_commit_lib', ?, ?, ?, ?, ?, 'move', ?, ?, NULL, ?, ?, ?, ?, 0);",
            (
                mod_id,
                norm_key,
                depth,
                root_id,
                rel_path,
                op_type,
                str(src_path),
                str(dst_path),
                str(tmp),
                obs_hash,
                is_mutable,
                int(set_ro),
            ),
        )
    move_file_with_hash(src_path, dst_path, temp_path=tmp, set_dest_readonly=set_ro)
    with db.transaction() as conn:
        db.invalidate_cache_keys((norm_key,))
        conn.execute("DELETE FROM transaction_intent WHERE id = 1;")


def recover_stage1_intent(
    db: ModStackDB,
    store_directory: Path,
    roots: Mapping[str, Path],
) -> tuple[bool, str, str | None, str | None]:
    """
    Execute Stage 1 crash recovery over ``transaction_intent``.

    Returns ``(had_intent, action_taken, mod_id, path_key)``.
    """
    purge_orphan_temp_files(store_directory)

    intent = db.get_pending_intent()
    if intent is None:
        return (False, "none", None, None)

    mod_id = str(intent["mod_id"])
    wave = str(intent["wave"])
    norm_key = str(intent["normalized_key"])
    root_id = str(intent["root_id"])
    rel_path = str(intent["relative_path"])
    path_key = f"{root_id}/{rel_path}"
    primitive = str(intent["primitive"])
    src_raw = intent["source_path"]
    dst_raw = intent["destination_path"]
    surviving_raw = intent["surviving_link_path"]
    temp_raw = intent["temp_path"]
    expected_hash = str(intent["file_hash"])
    set_ro = bool(int(intent["set_readonly"]))
    restore_ro = bool(int(intent["restore_readonly"]))

    # Remove explicit temp_path if it lives outside store_directory (e.g., in target root)
    if temp_raw is not None:
        tmp_path = Path(str(temp_raw))
        tmp_state = probe_file_state(tmp_path)
        if tmp_state == "non_regular":
            raise RecoveryRequiredError(
                f"Stage 1 recovery: temp_path is a directory or reparse point at {tmp_path}.",
                mod_id=mod_id,
                path_key=path_key,
            )
        if tmp_state == "regular":
            unlink_file(tmp_path)

    src_path = Path(str(src_raw)) if src_raw is not None else None
    dst_path = Path(str(dst_raw)) if dst_raw is not None else None
    src_state = probe_file_state(src_path) if src_path is not None else "absent"
    dst_state = probe_file_state(dst_path) if dst_path is not None else "absent"
    if src_state == "non_regular":
        raise RecoveryRequiredError(
            f"Stage 1 recovery: source_path is a directory or reparse point at {src_path}.",
            mod_id=mod_id,
            path_key=path_key,
        )
    if dst_state == "non_regular":
        raise RecoveryRequiredError(
            f"Stage 1 recovery: destination_path is a directory or reparse point at {dst_path}.",
            mod_id=mod_id,
            path_key=path_key,
        )
    src_exists = src_state == "regular"
    dst_exists = dst_state == "regular"

    if primitive == "move":
        if src_exists and not dst_exists and src_path is not None:
            if hash_file_checked(src_path) != expected_hash:
                raise RecoveryRequiredError(
                    f"Stage 1 move recovery: source hash mismatch for {path_key}.",
                    mod_id=mod_id,
                    path_key=path_key,
                )
            if wave == "evacuate" and restore_ro:
                set_readonly(src_path, True)
            _delete_intent_only(db, norm_key)
            return (True, "reverted_move", mod_id, path_key)

        if not src_exists and dst_exists and dst_path is not None:
            if hash_file_checked(dst_path) != expected_hash:
                raise RecoveryRequiredError(
                    f"Stage 1 move recovery: destination hash mismatch for {path_key}.",
                    mod_id=mod_id,
                    path_key=path_key,
                )
            set_readonly(dst_path, set_ro)
            if wave == "clear" and src_path is not None:
                boundary = _prune_boundary_for_path(
                    src_path, store_directory, roots, mod_id, root_id
                )
                if boundary is not None:
                    prune_empty_dirs(src_path.parent, boundary)
            _commit_intent_db_state(db, intent)
            return (True, "committed_move", mod_id, path_key)

        if (
            src_exists
            and dst_exists
            and src_path is not None
            and dst_path is not None
            and temp_raw is not None
        ):
            src_hash = hash_file_checked(src_path)
            dst_hash = hash_file_checked(dst_path)
            if src_hash == expected_hash and dst_hash == expected_hash:
                unlink_file(src_path)
                set_readonly(dst_path, set_ro)
                if wave == "clear":
                    boundary = _prune_boundary_for_path(
                        src_path, store_directory, roots, mod_id, root_id
                    )
                    if boundary is not None:
                        prune_empty_dirs(src_path.parent, boundary)
                _commit_intent_db_state(db, intent)
                return (True, "completed_cross_volume_move", mod_id, path_key)

        raise RecoveryRequiredError(
            f"Stage 1 move recovery: ambiguous disk state for {path_key}.",
            mod_id=mod_id,
            path_key=path_key,
        )

    if primitive == "hardlink":
        if src_exists and not dst_exists and src_path is not None:
            if hash_file_checked(src_path) != expected_hash:
                raise RecoveryRequiredError(
                    f"Stage 1 hardlink recovery: source hash mismatch for {path_key}.",
                    mod_id=mod_id,
                    path_key=path_key,
                )
            _delete_intent_only(db, norm_key)
            return (True, "reverted_hardlink", mod_id, path_key)

        if src_exists and dst_exists and src_path is not None and dst_path is not None:
            src_hash = hash_file_checked(src_path)
            dst_hash = hash_file_checked(dst_path)
            src_id = get_file_identity(src_path)[3:5]
            dst_id = get_file_identity(dst_path)[3:5]
            if (
                src_hash == expected_hash
                and dst_hash == expected_hash
                and src_id == dst_id
            ):
                set_readonly(dst_path, set_ro)
                _commit_intent_db_state(db, intent)
                return (True, "committed_hardlink", mod_id, path_key)

        raise RecoveryRequiredError(
            f"Stage 1 hardlink recovery: ambiguous or mismatched state for {path_key}.",
            mod_id=mod_id,
            path_key=path_key,
        )

    if primitive == "copy":
        if src_exists and not dst_exists and src_path is not None:
            if hash_file_checked(src_path) != expected_hash:
                raise RecoveryRequiredError(
                    f"Stage 1 copy recovery: source hash mismatch for {path_key}.",
                    mod_id=mod_id,
                    path_key=path_key,
                )
            _delete_intent_only(db, norm_key)
            return (True, "reverted_copy", mod_id, path_key)

        if src_exists and dst_exists and src_path is not None and dst_path is not None:
            src_hash = hash_file_checked(src_path)
            dst_hash = hash_file_checked(dst_path)
            if src_hash == expected_hash and dst_hash == expected_hash:
                set_readonly(dst_path, set_ro)
                _commit_intent_db_state(db, intent)
                return (True, "committed_copy", mod_id, path_key)

        raise RecoveryRequiredError(
            f"Stage 1 copy recovery: ambiguous or mismatched state for {path_key}.",
            mod_id=mod_id,
            path_key=path_key,
        )

    # primitive == "unlink"
    if src_exists and src_path is not None:
        if hash_file_checked(src_path) != expected_hash:
            raise RecoveryRequiredError(
                f"Stage 1 unlink recovery: source hash mismatch for {path_key}.",
                mod_id=mod_id,
                path_key=path_key,
            )
        if restore_ro:
            set_readonly(src_path, True)
        _delete_intent_only(db, norm_key)
        return (True, "reverted_unlink", mod_id, path_key)

    if src_path is not None and not src_exists:
        boundary = _prune_boundary_for_path(
            src_path, store_directory, roots, mod_id, root_id
        )
        if boundary is not None:
            prune_empty_dirs(src_path.parent, boundary)
        if surviving_raw is not None:
            surviving_path = Path(str(surviving_raw))
            if not _file_exists_regular(surviving_path):
                raise RecoveryRequiredError(
                    f"Stage 1 unlink recovery: surviving hardlink vanished at {surviving_path}.",
                    mod_id=mod_id,
                    path_key=path_key,
                )
            mod_row = db.connection.execute(
                "SELECT development_mode FROM mods WHERE mod_id = ?;", (mod_id,)
            ).fetchone()
            dev_mode = (
                bool(int(mod_row["development_mode"])) if mod_row is not None else False
            )
            if not dev_mode:
                set_readonly(surviving_path, True)
        _commit_intent_db_state(db, intent)
        return (True, "committed_unlink", mod_id, path_key)

    raise RecoveryRequiredError(  # pragma: no cover - DDL requires source_path for unlink
        f"Stage 1 unlink recovery: missing source_path for {path_key}.",
        mod_id=mod_id,
        path_key=path_key,
    )


def _archive_file_path(
    store_directory: Path, mod_id: str, root_id: str, relative_path: str
) -> Path:
    """Return the archive backup path for a mod entry inside ``store_directory``."""
    return store_directory / "archive" / mod_id / root_id / Path(relative_path)


def _library_file_path(
    store_directory: Path, mod_id: str, root_id: str, relative_path: str
) -> Path:
    """Return the library payload path for a mod entry inside ``store_directory``."""
    return store_directory / "library" / mod_id / root_id / Path(relative_path)


def _target_file_path(
    roots: Mapping[str, Path], root_id: str, relative_path: str
) -> Path:
    """Resolve the target path for a mod entry under its registered root."""
    root_path = roots.get(root_id)
    if root_path is None:
        raise RecoveryRequiredError(
            f"Registered root {root_id!r} not found during recovery.",
            path_key=f"{root_id}/{relative_path}",
        )
    return root_path / Path(relative_path)


def run_disable_waves(
    db: ModStackDB,
    store_directory: Path,
    roots: Mapping[str, Path],
    mod_id: str,
    *,
    dev_mode: bool,
    transaction_action: str = "disable",
) -> None:
    """
    Execute Disable Wave 1 (clear) and Wave 2 (restore) over ``stack_entries`` for ``mod_id``,
    finalizing ``mods.status = 'disabled'`` and deleting rows + empty archive directory.

    Used by Stage 2 recovery for both ``'enabling'`` (rollback) and ``'disabling'`` (roll-forward).
    """
    archive_mod_dir = store_directory / "archive" / mod_id
    library_mod_dir = store_directory / "library" / mod_id
    rows = db.connection.execute(
        "SELECT * FROM stack_entries WHERE mod_id = ? ORDER BY normalized_key;",
        (mod_id,),
    ).fetchall()

    # Wave 1: clear any committed deployed entries (or intruder files on REMOVE rows)
    for row in rows:
        stage = str(row["stage"])
        op_type = str(row["operation_type"])
        norm_key = str(row["normalized_key"])
        root_id = str(row["root_id"])
        rel_path = str(row["relative_path"])
        depth = int(row["depth"])
        is_mutable = bool(int(row["is_mutable"]))
        transfer_used = row["transfer_used"]

        if stage == "committed":
            if op_type == "deploy":
                target = _target_file_path(roots, root_id, rel_path)
                lib_file = _library_file_path(
                    store_directory, mod_id, root_id, rel_path
                )
                assert_no_reparse_points(roots[root_id], target)
                assert_no_reparse_points(library_mod_dir, lib_file)
                target_state = probe_file_state(target)
                if target_state == "non_regular":
                    raise RecoveryRequiredError(
                        f"Recovery failed: target path is a directory or reparse point at {target}.",
                        mod_id=mod_id,
                        path_key=f"{root_id}/{rel_path}",
                    )
                if target_state == "regular":
                    obs_hash = hash_file_checked(target)
                    if transfer_used == "move":
                        ensure_parent_dirs_safe(library_mod_dir, lib_file)
                        tmp = make_sibling_temp_path(lib_file)
                        set_lib_ro = not is_mutable and not dev_mode
                        with db.transaction() as conn:
                            conn.execute(
                                "INSERT INTO transaction_intent "
                                "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, "
                                "relative_path, operation_type, primitive, source_path, destination_path, "
                                "surviving_link_path, temp_path, file_hash, is_mutable, set_readonly, restore_readonly) "
                                "VALUES (1, ?, ?, 'clear', ?, ?, ?, ?, ?, 'move', ?, ?, NULL, ?, ?, ?, ?, 0);",
                                (
                                    mod_id,
                                    transaction_action,
                                    norm_key,
                                    depth,
                                    root_id,
                                    rel_path,
                                    op_type,
                                    str(target),
                                    str(lib_file),
                                    str(tmp),
                                    obs_hash,
                                    int(is_mutable),
                                    int(set_lib_ro),
                                ),
                            )
                        move_file_with_hash(
                            target,
                            lib_file,
                            temp_path=tmp,
                            set_dest_readonly=set_lib_ro,
                        )
                        prune_empty_dirs(target.parent, roots[root_id])
                    else:
                        surviving = (
                            str(lib_file) if transfer_used == "hardlink" else None
                        )
                        target_ro = is_readonly(target)
                        with db.transaction() as conn:
                            conn.execute(
                                "INSERT INTO transaction_intent "
                                "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, "
                                "relative_path, operation_type, primitive, source_path, destination_path, "
                                "surviving_link_path, temp_path, file_hash, is_mutable, set_readonly, restore_readonly) "
                                "VALUES (1, ?, ?, 'clear', ?, ?, ?, ?, ?, 'unlink', ?, NULL, ?, NULL, ?, ?, 0, ?);",
                                (
                                    mod_id,
                                    transaction_action,
                                    norm_key,
                                    depth,
                                    root_id,
                                    rel_path,
                                    op_type,
                                    str(target),
                                    surviving,
                                    obs_hash,
                                    int(is_mutable),
                                    int(target_ro),
                                ),
                            )
                        unlink_file(
                            target,
                            surviving_link_path=lib_file
                            if surviving is not None
                            else None,
                            restore_surviving_readonly=(
                                transfer_used == "hardlink" and not dev_mode
                            ),
                        )
                        prune_empty_dirs(target.parent, roots[root_id])
                with db.transaction() as conn:
                    conn.execute(
                        "UPDATE stack_entries SET stage = 'cleared' "
                        "WHERE mod_id = ? AND normalized_key = ?;",
                        (mod_id, norm_key),
                    )
                    db.invalidate_cache_keys((norm_key,))
                    conn.execute("DELETE FROM transaction_intent WHERE id = 1;")
            elif op_type == "remove":
                target = _target_file_path(roots, root_id, rel_path)
                assert_no_reparse_points(roots[root_id], target)
                target_state = probe_file_state(target)
                if target_state == "non_regular":
                    raise RecoveryRequiredError(
                        f"Recovery failed: target path is a directory or reparse point at {target}.",
                        mod_id=mod_id,
                        path_key=f"{root_id}/{rel_path}",
                    )
                if target_state == "regular":
                    obs_hash = hash_file_checked(target)
                    target_ro = is_readonly(target)
                    with db.transaction() as conn:
                        conn.execute(
                            "INSERT INTO transaction_intent "
                            "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, "
                            "relative_path, operation_type, primitive, source_path, destination_path, "
                            "surviving_link_path, temp_path, file_hash, is_mutable, set_readonly, restore_readonly) "
                            "VALUES (1, ?, ?, 'clear', ?, ?, ?, ?, 'remove', 'unlink', ?, NULL, NULL, NULL, ?, 0, 0, ?);",
                            (
                                mod_id,
                                transaction_action,
                                norm_key,
                                depth,
                                root_id,
                                rel_path,
                                str(target),
                                obs_hash,
                                int(target_ro),
                            ),
                        )
                    unlink_file(target)
                    prune_empty_dirs(target.parent, roots[root_id])
                with db.transaction() as conn:
                    conn.execute(
                        "UPDATE stack_entries SET stage = 'cleared' "
                        "WHERE mod_id = ? AND normalized_key = ?;",
                        (mod_id, norm_key),
                    )
                    db.invalidate_cache_keys((norm_key,))
                    conn.execute("DELETE FROM transaction_intent WHERE id = 1;")
            else:
                with db.transaction() as conn:
                    conn.execute(
                        "UPDATE stack_entries SET stage = 'cleared' "
                        "WHERE mod_id = ? AND normalized_key = ?;",
                        (mod_id, norm_key),
                    )
                    db.invalidate_cache_keys((norm_key,))

    # Wave 2: restore any archived files from archive/<mod_id>/ back to target root
    rows_after_clear = db.connection.execute(
        "SELECT * FROM stack_entries WHERE mod_id = ? AND archived = 1 "
        "AND stage IN ('evacuated', 'cleared') ORDER BY normalized_key;",
        (mod_id,),
    ).fetchall()
    for row in rows_after_clear:
        norm_key = str(row["normalized_key"])
        root_id = str(row["root_id"])
        rel_path = str(row["relative_path"])
        depth = int(row["depth"])
        op_type = str(row["operation_type"])
        is_mut_int = int(row["is_mutable"])
        archived_hash = str(row["archived_hash"])
        restore_ro = bool(int(row["restore_readonly"]))
        path_key = f"{root_id}/{rel_path}"

        arc_file = _archive_file_path(store_directory, mod_id, root_id, rel_path)
        target = _target_file_path(roots, root_id, rel_path)
        assert_no_reparse_points(archive_mod_dir, arc_file)
        assert_no_reparse_points(roots[root_id], target)
        _assert_file_hash(
            arc_file,
            archived_hash,
            mod_id=mod_id,
            path_key=path_key,
            label="archive backup",
        )
        ensure_parent_dirs_safe(roots[root_id], target)
        tmp = make_sibling_temp_path(target)
        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO transaction_intent "
                "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, "
                "relative_path, operation_type, primitive, source_path, destination_path, "
                "surviving_link_path, temp_path, file_hash, is_mutable, set_readonly, restore_readonly) "
                "VALUES (1, ?, ?, 'restore', ?, ?, ?, ?, ?, 'move', ?, ?, NULL, ?, ?, ?, ?, 0);",
                (
                    mod_id,
                    transaction_action,
                    norm_key,
                    depth,
                    root_id,
                    rel_path,
                    op_type,
                    str(arc_file),
                    str(target),
                    str(tmp),
                    archived_hash,
                    is_mut_int,
                    int(restore_ro),
                ),
            )
        move_file_with_hash(
            arc_file, target, temp_path=tmp, set_dest_readonly=restore_ro
        )
        prune_empty_dirs(arc_file.parent, store_directory / "archive")
        with db.transaction() as conn:
            conn.execute(
                "UPDATE stack_entries SET stage = 'restored' "
                "WHERE mod_id = ? AND normalized_key = ?;",
                (mod_id, norm_key),
            )
            db.invalidate_cache_keys((norm_key,))
            conn.execute("DELETE FROM transaction_intent WHERE id = 1;")

    all_keys = [str(r["normalized_key"]) for r in rows]
    with db.transaction() as conn:
        conn.execute("DELETE FROM stack_entries WHERE mod_id = ?;", (mod_id,))
        conn.execute(
            "UPDATE mods SET status = ?, order_index = NULL WHERE mod_id = ?;",
            (ModStatus.DISABLED.value, mod_id),
        )
        db.invalidate_cache_keys(all_keys)

    if get_file_attributes(archive_mod_dir) is not None:
        prune_empty_dirs(archive_mod_dir, store_directory / "archive")


def run_disable_rollback_waves(
    db: ModStackDB,
    store_directory: Path,
    roots: Mapping[str, Path],
    mod_id: str,
    *,
    dev_mode: bool,
) -> None:
    """
    Finish rolling back an interrupted ``disable`` (``status = 'disabling_rollback'``)
    back to ``status = 'enabled'`` using preserved ``stack_entries`` metadata.
    """
    archive_mod_dir = store_directory / "archive" / mod_id
    rows = db.connection.execute(
        "SELECT * FROM stack_entries WHERE mod_id = ? ORDER BY normalized_key;",
        (mod_id,),
    ).fetchall()

    # Inverse Wave 1: re-evacuate any restored targets back into archive/<mod_id>/
    for row in rows:
        if str(row["stage"]) != "restored":
            continue
        norm_key = str(row["normalized_key"])
        root_id = str(row["root_id"])
        rel_path = str(row["relative_path"])
        depth = int(row["depth"])
        op_type = str(row["operation_type"])
        is_mutable = int(row["is_mutable"])
        archived_hash = str(row["archived_hash"])
        restore_ro = int(row["restore_readonly"])
        path_key = f"{root_id}/{rel_path}"

        target = _target_file_path(roots, root_id, rel_path)
        arc_file = _archive_file_path(store_directory, mod_id, root_id, rel_path)
        assert_no_reparse_points(roots[root_id], target)
        assert_no_reparse_points(archive_mod_dir, arc_file)
        _assert_file_hash(
            target,
            archived_hash,
            mod_id=mod_id,
            path_key=path_key,
            label="restored target",
        )
        ensure_parent_dirs_safe(archive_mod_dir, arc_file)
        tmp = make_sibling_temp_path(arc_file)
        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO transaction_intent "
                "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, "
                "relative_path, operation_type, primitive, source_path, destination_path, "
                "surviving_link_path, temp_path, file_hash, is_mutable, set_readonly, restore_readonly) "
                "VALUES (1, ?, 'disable_rollback', 'evacuate', ?, ?, ?, ?, ?, 'move', ?, ?, NULL, ?, ?, ?, 0, ?);",
                (
                    mod_id,
                    norm_key,
                    depth,
                    root_id,
                    rel_path,
                    op_type,
                    str(target),
                    str(arc_file),
                    str(tmp),
                    archived_hash,
                    is_mutable,
                    restore_ro,
                ),
            )
        move_file_with_hash(target, arc_file, temp_path=tmp, set_dest_readonly=False)
        prune_empty_dirs(target.parent, roots[root_id])
        with db.transaction() as conn:
            conn.execute(
                "UPDATE stack_entries SET stage = 'cleared' "
                "WHERE mod_id = ? AND normalized_key = ?;",
                (mod_id, norm_key),
            )
            db.invalidate_cache_keys((norm_key,))
            conn.execute("DELETE FROM transaction_intent WHERE id = 1;")

    # Inverse Wave 2: re-place any cleared deployed entries from library/<mod_id>/
    rows_cleared = db.connection.execute(
        "SELECT * FROM stack_entries WHERE mod_id = ? AND stage = 'cleared' "
        "ORDER BY normalized_key;",
        (mod_id,),
    ).fetchall()
    for row in rows_cleared:
        norm_key = str(row["normalized_key"])
        root_id = str(row["root_id"])
        rel_path = str(row["relative_path"])
        depth = int(row["depth"])
        op_type = str(row["operation_type"])
        is_mutable = bool(int(row["is_mutable"]))
        transfer_used = row["transfer_used"]
        expected_hash = row["expected_hash"]
        path_key = f"{root_id}/{rel_path}"

        if op_type == "deploy":
            assert expected_hash is not None
            exp_hash = str(expected_hash)
            lib_file = _library_file_path(store_directory, mod_id, root_id, rel_path)
            target = _target_file_path(roots, root_id, rel_path)
            assert_no_reparse_points(store_directory / "library" / mod_id, lib_file)
            assert_no_reparse_points(roots[root_id], target)
            _assert_file_hash(
                lib_file,
                exp_hash,
                mod_id=mod_id,
                path_key=path_key,
                label="library payload",
            )
            ensure_parent_dirs_safe(roots[root_id], target)
            mode = str(transfer_used) if transfer_used is not None else "copy"
            set_ro = not is_mutable and not dev_mode and mode != "move"
            place_tmp: Path | None = (
                make_sibling_temp_path(target) if mode in ("copy", "move") else None
            )
            with db.transaction() as conn:
                conn.execute(
                    "INSERT INTO transaction_intent "
                    "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, "
                    "relative_path, operation_type, primitive, source_path, destination_path, "
                    "surviving_link_path, temp_path, file_hash, is_mutable, set_readonly, restore_readonly) "
                    "VALUES (1, ?, 'disable_rollback', 'place', ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, 0);",
                    (
                        mod_id,
                        norm_key,
                        depth,
                        root_id,
                        rel_path,
                        op_type,
                        mode,
                        str(lib_file),
                        str(target),
                        str(place_tmp) if place_tmp is not None else None,
                        exp_hash,
                        int(is_mutable),
                        int(set_ro),
                    ),
                )
            if mode == "hardlink":
                create_hardlink(lib_file, target, set_dest_readonly=set_ro)
            elif mode == "copy":
                stream_copy_with_hash(
                    lib_file, target, temp_path=place_tmp, set_dest_readonly=set_ro
                )
            else:
                move_file_with_hash(
                    lib_file, target, temp_path=place_tmp, set_dest_readonly=False
                )
            with db.transaction() as conn:
                conn.execute(
                    "UPDATE stack_entries SET stage = 'committed' "
                    "WHERE mod_id = ? AND normalized_key = ?;",
                    (mod_id, norm_key),
                )
                db.invalidate_cache_keys((norm_key,))
                conn.execute("DELETE FROM transaction_intent WHERE id = 1;")
        else:
            with db.transaction() as conn:
                conn.execute(
                    "UPDATE stack_entries SET stage = 'committed' "
                    "WHERE mod_id = ? AND normalized_key = ?;",
                    (mod_id, norm_key),
                )
                db.invalidate_cache_keys((norm_key,))

    with db.transaction() as conn:
        conn.execute(
            "UPDATE mods SET status = ? WHERE mod_id = ?;",
            (ModStatus.ENABLED.value, mod_id),
        )


def run_reload_rollback(
    db: ModStackDB,
    store_directory: Path,
    roots: Mapping[str, Path],
    mod_id: str,
    *,
    dev_mode: bool,
) -> None:
    """
    Roll back an interrupted ``reload`` (``status = 'reloading'``) using ``reload_backup``
    and ``archive/<mod_id>/.reload_staging/``, journaling filesystem moves and unlinks
    in ``transaction_intent`` before returning ``mods.status = 'enabled'``.
    """
    staging_root = store_directory / "archive" / mod_id / ".reload_staging"
    library_mod_dir = store_directory / "library" / mod_id
    archive_mod_dir = store_directory / "archive" / mod_id

    backups = db.connection.execute(
        "SELECT * FROM reload_backup WHERE mod_id = ? ORDER BY normalized_key;",
        (mod_id,),
    ).fetchall()

    touched_keys: list[str] = []
    for bk in backups:
        norm_key = str(bk["normalized_key"])
        touched_keys.append(norm_key)
        change = str(bk["reload_change"])
        depth = int(bk["depth"])
        root_id = str(bk["root_id"])
        rel_path = str(bk["relative_path"])
        old_op = bk["old_operation_type"]
        old_req = bk["old_required_hash"]
        old_exp = bk["old_expected_hash"]
        old_arc_hash = bk["old_archived_hash"]
        old_mut = int(bk["old_is_mutable"])
        old_transfer = bk["old_transfer_used"]
        old_archived = int(bk["old_archived"])
        old_restore_ro = int(bk["old_restore_readonly"])
        staged_target = bool(int(bk["staged_old_target"]))
        staged_lib = bool(int(bk["staged_old_library"]))
        staged_arc = bool(int(bk["staged_old_archive"]))
        intent_op = str(old_op) if old_op is not None else "deploy"

        target = _target_file_path(roots, root_id, rel_path)
        lib_file = _library_file_path(store_directory, mod_id, root_id, rel_path)
        arc_file = _archive_file_path(store_directory, mod_id, root_id, rel_path)
        assert_no_reparse_points(roots[root_id], target)
        assert_no_reparse_points(library_mod_dir, lib_file)
        assert_no_reparse_points(archive_mod_dir, arc_file)

        if change == "add":
            # Only remove target if this reload actually placed it (staged_old_target == 1)
            if staged_target and _file_exists_regular(target):
                journaled_reload_unlink(
                    db,
                    mod_id=mod_id,
                    norm_key=norm_key,
                    depth=depth,
                    root_id=root_id,
                    rel_path=rel_path,
                    op_type=intent_op,
                    src_path=target,
                    is_mutable=old_mut,
                )
                prune_empty_dirs(target.parent, roots[root_id])

            # Restore displaced original target if evacuated into archive/<mod_id>/
            if staged_arc and _file_exists_regular(arc_file):
                ensure_parent_dirs_safe(roots[root_id], target)
                journaled_reload_move(
                    db,
                    mod_id=mod_id,
                    norm_key=norm_key,
                    depth=depth,
                    root_id=root_id,
                    rel_path=rel_path,
                    op_type=intent_op,
                    src_path=arc_file,
                    dst_path=target,
                    is_mutable=old_mut,
                    set_ro=bool(old_restore_ro),
                )
                prune_empty_dirs(arc_file.parent, store_directory / "archive")

            # Remove library file only when external reload created it (staged_old_library == 1)
            if staged_lib and _file_exists_regular(lib_file):
                journaled_reload_unlink(
                    db,
                    mod_id=mod_id,
                    norm_key=norm_key,
                    depth=depth,
                    root_id=root_id,
                    rel_path=rel_path,
                    op_type=intent_op,
                    src_path=lib_file,
                    is_mutable=old_mut,
                )
                prune_empty_dirs(lib_file.parent, library_mod_dir)

            with db.transaction() as conn:
                conn.execute(
                    "DELETE FROM stack_entries WHERE mod_id = ? AND normalized_key = ?;",
                    (mod_id, norm_key),
                )
            continue

        # Restore staged archive file (for update or remove)
        staged_arc_path = staging_root / "archive" / root_id / Path(rel_path)
        if staged_arc and _file_exists_regular(staged_arc_path):
            ensure_parent_dirs_safe(archive_mod_dir, arc_file)
            journaled_reload_move(
                db,
                mod_id=mod_id,
                norm_key=norm_key,
                depth=depth,
                root_id=root_id,
                rel_path=rel_path,
                op_type=intent_op,
                src_path=staged_arc_path,
                dst_path=arc_file,
                is_mutable=old_mut,
                set_ro=False,
            )

        # For removed entries with archived backup where target was absent pre-reload, unlink restored target
        if (
            change == "remove"
            and staged_arc
            and not staged_target
            and _file_exists_regular(target)
        ):
            journaled_reload_unlink(
                db,
                mod_id=mod_id,
                norm_key=norm_key,
                depth=depth,
                root_id=root_id,
                rel_path=rel_path,
                op_type=intent_op,
                src_path=target,
                is_mutable=old_mut,
            )
            prune_empty_dirs(target.parent, roots[root_id])

        # Restore staged library file (or remove orphan v2 library file on MOVE update rollback)
        staged_lib_path = staging_root / "library" / root_id / Path(rel_path)
        if staged_lib and _file_exists_regular(staged_lib_path):
            ensure_parent_dirs_safe(library_mod_dir, lib_file)
            journaled_reload_move(
                db,
                mod_id=mod_id,
                norm_key=norm_key,
                depth=depth,
                root_id=root_id,
                rel_path=rel_path,
                op_type=intent_op,
                src_path=staged_lib_path,
                dst_path=lib_file,
                is_mutable=old_mut,
                set_ro=False,
            )
        elif (
            change == "update"
            and old_transfer == "move"
            and not staged_lib
            and _file_exists_regular(lib_file)
        ):
            journaled_reload_unlink(
                db,
                mod_id=mod_id,
                norm_key=norm_key,
                depth=depth,
                root_id=root_id,
                rel_path=rel_path,
                op_type=intent_op,
                src_path=lib_file,
                is_mutable=old_mut,
            )
            prune_empty_dirs(lib_file.parent, library_mod_dir)

        # Restore staged target file (or re-link internal HARDLINK target dropped during case-only rename)
        staged_target_path = staging_root / "target" / root_id / Path(rel_path)
        if staged_target and _file_exists_regular(staged_target_path):
            ensure_parent_dirs_safe(roots[root_id], target)
            set_ro = (
                old_op == "deploy"
                and not bool(old_mut)
                and not dev_mode
                and old_transfer != "move"
            )
            journaled_reload_move(
                db,
                mod_id=mod_id,
                norm_key=norm_key,
                depth=depth,
                root_id=root_id,
                rel_path=rel_path,
                op_type=intent_op,
                src_path=staged_target_path,
                dst_path=target,
                is_mutable=old_mut,
                set_ro=set_ro,
            )
        elif (
            change == "update"
            and old_op == "deploy"
            and old_transfer == "hardlink"
            and not staged_target
            and not _file_exists_regular(target)
            and _file_exists_regular(lib_file)
        ):
            ensure_parent_dirs_safe(roots[root_id], target)
            lib_hash = hash_file_checked(lib_file)
            set_ro = not bool(old_mut) and not dev_mode
            with db.transaction() as conn:
                conn.execute(
                    "INSERT INTO transaction_intent "
                    "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, "
                    "relative_path, operation_type, primitive, source_path, destination_path, "
                    "surviving_link_path, temp_path, file_hash, is_mutable, set_readonly, restore_readonly) "
                    "VALUES (1, ?, 'reload', 'reload_commit_lib', ?, ?, ?, ?, 'deploy', 'hardlink', ?, ?, NULL, NULL, ?, ?, ?, 0);",
                    (
                        mod_id,
                        norm_key,
                        depth,
                        root_id,
                        rel_path,
                        str(lib_file),
                        str(target),
                        lib_hash,
                        old_mut,
                        int(set_ro),
                    ),
                )
            create_hardlink(lib_file, target, set_dest_readonly=set_ro)
            with db.transaction() as conn:
                conn.execute("DELETE FROM transaction_intent WHERE id = 1;")

        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO stack_entries "
                "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                "stage, required_hash, expected_hash, archived_hash, is_mutable, "
                "transfer_used, archived, restore_readonly) "
                "VALUES (?, ?, ?, ?, ?, ?, 'committed', ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(mod_id, normalized_key) DO UPDATE SET "
                "relative_path = excluded.relative_path, operation_type = excluded.operation_type, "
                "stage = 'committed', required_hash = excluded.required_hash, "
                "expected_hash = excluded.expected_hash, archived_hash = excluded.archived_hash, "
                "is_mutable = excluded.is_mutable, transfer_used = excluded.transfer_used, "
                "archived = excluded.archived, restore_readonly = excluded.restore_readonly;",
                (
                    norm_key,
                    depth,
                    root_id,
                    rel_path,
                    mod_id,
                    old_op,
                    old_req,
                    old_exp,
                    old_arc_hash,
                    old_mut,
                    old_transfer,
                    old_archived,
                    old_restore_ro,
                ),
            )

    # Restore original manifest.json and mod_dependencies if staged
    staged_manifest = staging_root / "manifest.json"
    if _file_exists_regular(staged_manifest):
        loaded = ModManifest.load(staged_manifest)
        manifest_dest = library_mod_dir / "manifest.json"
        if is_readonly(manifest_dest):
            set_readonly(manifest_dest, False)
        loaded.save(manifest_dest)
        with db.transaction() as conn:
            conn.execute("DELETE FROM mod_dependencies WHERE mod_id = ?;", (mod_id,))
            for req in loaded.requires_mods:
                conn.execute(
                    "INSERT INTO mod_dependencies (mod_id, required_mod_id) VALUES (?, ?);",
                    (mod_id, req),
                )
        unlink_file(staged_manifest)

    # Remove remaining empty staging dirs
    if get_file_attributes(staging_root) is not None:
        remove_empty_tree(staging_root)

    with db.transaction() as conn:
        conn.execute("DELETE FROM reload_backup WHERE mod_id = ?;", (mod_id,))
        conn.execute(
            "UPDATE mods SET status = ? WHERE mod_id = ?;",
            (ModStatus.ENABLED.value, mod_id),
        )
        db.invalidate_cache_keys(touched_keys)


def remove_empty_tree(root_dir: Path) -> None:
    """Remove empty subdirectories bottom-up including ``root_dir`` without following reparse points."""
    if get_file_attributes(root_dir) is None:
        return
    dirs: list[Path] = []
    stack: list[Path] = [root_dir]
    while stack:
        cur = stack.pop()
        attrs = get_file_attributes(cur)
        if attrs is None or (attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0:
            continue
        if (attrs & _FILE_ATTRIBUTE_DIRECTORY) == 0:
            continue
        dirs.append(cur)
        for child in Path(to_extended_path(cur)).iterdir():
            c_path = cur / child.name
            c_attrs = get_file_attributes(c_path)
            if (
                c_attrs is not None
                and (c_attrs & _FILE_ATTRIBUTE_DIRECTORY) != 0
                and (c_attrs & _FILE_ATTRIBUTE_REPARSE_POINT) == 0
            ):
                stack.append(c_path)
    for directory in reversed(dirs):
        try:
            if is_readonly(directory):
                set_readonly(directory, False)
            Path(to_extended_path(directory)).rmdir()
        except OSError:
            pass


def recover_store(
    db: ModStackDB,
    store_directory: Path,
    roots: Mapping[str, Path],
) -> RecoveryReport:
    """Run full Stage 1 (``transaction_intent``) and Stage 2 (``mods.status``) crash recovery."""
    had_intent, intent_action, intent_mod, intent_path = recover_stage1_intent(
        db, store_directory, roots
    )

    inflight = db.get_inflight_mod()
    if inflight is None:
        return RecoveryReport(
            had_pending_transaction=had_intent,
            action_taken=intent_action,
            mod_id=intent_mod,
            path_key=intent_path,
        )

    mod_id = str(inflight["mod_id"])
    status = ModStatus(str(inflight["status"]))
    dev_mode = bool(int(inflight["development_mode"]))

    if status == ModStatus.ENABLING:
        run_disable_waves(
            db,
            store_directory,
            roots,
            mod_id,
            dev_mode=dev_mode,
            transaction_action="disable",
        )
        return RecoveryReport(
            had_pending_transaction=True,
            action_taken="rolled_back_enable",
            mod_id=mod_id,
            path_key=intent_path,
        )

    if status == ModStatus.DISABLING:
        run_disable_waves(
            db,
            store_directory,
            roots,
            mod_id,
            dev_mode=dev_mode,
            transaction_action="disable",
        )
        return RecoveryReport(
            had_pending_transaction=True,
            action_taken="completed_disable",
            mod_id=mod_id,
            path_key=intent_path,
        )

    if status == ModStatus.DISABLING_ROLLBACK:
        run_disable_rollback_waves(
            db,
            store_directory,
            roots,
            mod_id,
            dev_mode=dev_mode,
        )
        return RecoveryReport(
            had_pending_transaction=True,
            action_taken="rolled_back_disable",
            mod_id=mod_id,
            path_key=intent_path,
        )

    if status == ModStatus.RELOADING:
        run_reload_rollback(
            db,
            store_directory,
            roots,
            mod_id,
            dev_mode=dev_mode,
        )
        return RecoveryReport(
            had_pending_transaction=True,
            action_taken="rolled_back_reload",
            mod_id=mod_id,
            path_key=intent_path,
        )

    raise ModStackError(  # pragma: no cover - unreachable under DB CHECK constraint
        f"Unexpected in-flight mod status {status.value!r} for {mod_id!r}."
    )


__all__ = [
    "journaled_reload_move",
    "journaled_reload_unlink",
    "probe_file_state",
    "recover_stage1_intent",
    "recover_store",
    "remove_empty_tree",
    "run_disable_rollback_waves",
    "run_disable_waves",
    "run_reload_rollback",
]
