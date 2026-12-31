"""
@file src/lotm/modstack/devmode.py
@brief Single global developer mode lifecycle (set_development_mode) and bidirectional sync for lotm.modstack.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
import sqlite3
import uuid
from pathlib import Path

from .database import ModStackDB
from .exceptions import (
    DependencyLockError,
    DevelopmentModeError,
    DriftError,
    ModStackCancelledError,
    RequirementError,
)
from .filesystem import (
    StoreLock,
    assert_no_reparse_points,
    create_hardlink,
    ensure_parent_dirs_safe,
    get_file_attributes,
    get_file_identity,
    hash_file_checked,
    is_readonly,
    make_sibling_temp_path,
    replace_file_atomic,
    set_readonly,
    stream_copy_with_hash,
    unlink_file,
    volume_supports_hardlinks,
)
from .models import (
    CancelCallback,
    FileOperationType,
    ManifestEntry,
    ModManifest,
    ModRecord,
    ModStatus,
    ProgressCallback,
    ProgressEvent,
    SyncDirection,
    SyncSummary,
    TransferMode,
)
from .paths import to_extended_path
from .recovery import probe_file_state
from .store_ops import (
    active_require_map,
    archive_to_revisions,
    assert_no_running_game,
    get_locks,
    get_manifest,
    get_mod_record,
    library_dir,
    require_no_pending_recovery,
    resolve_mod_row,
    save_manifest_clearing_ro,
)


def set_development_mode(
    db: ModStackDB,
    store_dir: Path,
    mod_id: str,
    enabled: bool,
    *,
    check_running_game: bool = True,
) -> ModRecord:
    """
    Toggle single global developer mode for ``mod_id``.

    Enabling is permitted on any unlocked ``enabled`` or ``disabled`` mod with ``has_payload == 1``.
    Disabling requires zero target-vs-DB drift (when enabled) and zero ``library/``-vs-``manifest.json``
    drift, then restores ``FILE_ATTRIBUTE_READONLY`` on immutable deployed and library payloads.
    """
    if not isinstance(enabled, bool):
        raise TypeError(f"enabled must be a bool, got {type(enabled).__name__}.")

    with StoreLock(store_dir):
        require_no_pending_recovery(db)
        mod_row = resolve_mod_row(db, mod_id)
        canonical_id = str(mod_row["mod_id"])
        status = ModStatus(str(mod_row["status"]))
        has_payload = bool(int(mod_row["has_payload"]))
        currently_dev = bool(int(mod_row["development_mode"]))
        lib_dir = library_dir(store_dir, canonical_id)
        all_roots = db.get_roots()

        if enabled:
            active_dev = db.connection.execute(
                "SELECT mod_id FROM mods WHERE development_mode = 1;"
            ).fetchone()
            if active_dev is not None:
                active_id = str(active_dev["mod_id"])
                if active_id == canonical_id:
                    return get_mod_record(db, store_dir, canonical_id)
                raise DevelopmentModeError(
                    f"Cannot enable development mode for {canonical_id!r}: "
                    f"{active_id!r} is already in development mode.",
                    mod_id=canonical_id,
                    active_development_mod_id=active_id,
                )

            if not has_payload:
                raise DevelopmentModeError(
                    f"Snapshot-only mod {canonical_id!r} cannot enter development mode; "
                    "run materialize_payloads() first.",
                    mod_id=canonical_id,
                )

            if status == ModStatus.ENABLED:
                locks = get_locks(db, canonical_id)
                if locks:
                    raise DependencyLockError(
                        f"Cannot enable development mode for {canonical_id!r}: "
                        f"blocked by {', '.join(locks)}.",
                        mod_id=canonical_id,
                        blocking_mods=locks,
                    )
                rows = db.connection.execute(
                    "SELECT * FROM stack_entries WHERE mod_id = ? AND operation_type = 'deploy' "
                    "ORDER BY normalized_key;",
                    (canonical_id,),
                ).fetchall()
                touched_roots = {
                    str(r["root_id"]): all_roots[str(r["root_id"])] for r in rows
                }
                assert_no_running_game(touched_roots, enabled=check_running_game)
                for row in rows:
                    rid = str(row["root_id"])
                    rel = str(row["relative_path"])
                    target = all_roots[rid] / Path(rel)
                    assert_no_reparse_points(all_roots[rid], target)
                    if probe_file_state(target) == "regular" and is_readonly(target):
                        set_readonly(target, False)

            manifest = get_manifest(db, store_dir, canonical_id)
            manifest_path = lib_dir / "manifest.json"
            if probe_file_state(manifest_path) == "regular" and is_readonly(
                manifest_path
            ):
                set_readonly(manifest_path, False)
            for entry in manifest.entries:
                if entry.operation_type != FileOperationType.DEPLOY:
                    continue
                lib_file = lib_dir / entry.root_id / Path(entry.relative_path)
                assert_no_reparse_points(lib_dir, lib_file)
                if probe_file_state(lib_file) == "regular" and is_readonly(lib_file):
                    set_readonly(lib_file, False)

            with db.transaction() as conn:
                conn.execute(
                    "UPDATE mods SET development_mode = 1 WHERE mod_id = ?;",
                    (canonical_id,),
                )
            return get_mod_record(db, store_dir, canonical_id)

        # Disabling developer mode
        if not currently_dev:
            return get_mod_record(db, store_dir, canonical_id)

        manifest = get_manifest(db, store_dir, canonical_id)
        moved_keys: set[str] = set()
        active_deploy_rows: list[sqlite3.Row] = []

        if status == ModStatus.ENABLED:
            active_rows = db.connection.execute(
                "SELECT * FROM stack_entries WHERE mod_id = ? ORDER BY normalized_key;",
                (canonical_id,),
            ).fetchall()
            touched_roots = {
                str(r["root_id"]): all_roots[str(r["root_id"])] for r in active_rows
            }
            assert_no_running_game(touched_roots, enabled=check_running_game)

            for row in active_rows:
                rid = str(row["root_id"])
                rel = str(row["relative_path"])
                nk = str(row["normalized_key"])
                op = str(row["operation_type"])
                target = all_roots[rid] / Path(rel)
                assert_no_reparse_points(all_roots[rid], target)

                if op == FileOperationType.DEPLOY.value:
                    active_deploy_rows.append(row)
                    if row["transfer_used"] == TransferMode.MOVE.value:
                        moved_keys.add(nk)
                    exp = str(row["expected_hash"])
                    if probe_file_state(target) != "regular":
                        raise DriftError(
                            f"Cannot exit development mode for {canonical_id!r}: "
                            f"deployed target missing at {rid}/{rel!r}. Run sync() first.",
                            root_id=rid,
                            relative_path=rel,
                            expected_hash=exp,
                            actual_hash=None,
                            owner_mod_id=canonical_id,
                        )
                    actual = hash_file_checked(target)
                    if actual != exp:
                        raise DriftError(
                            f"Cannot exit development mode for {canonical_id!r}: "
                            f"unsynced target drift at {rid}/{rel!r} "
                            f"(expected {exp}, actual {actual}). Run sync() first.",
                            root_id=rid,
                            relative_path=rel,
                            expected_hash=exp,
                            actual_hash=actual,
                            owner_mod_id=canonical_id,
                        )
                elif op == FileOperationType.REMOVE.value and (
                    probe_file_state(target) == "regular"
                ):
                    actual_rem = hash_file_checked(target)
                    raise DriftError(
                        f"Cannot exit development mode for {canonical_id!r}: "
                        f"unexpected file present on REMOVE path {rid}/{rel!r}.",
                        root_id=rid,
                        relative_path=rel,
                        expected_hash=None,
                        actual_hash=actual_rem,
                        owner_mod_id=canonical_id,
                    )

        # Verify zero library/-vs-manifest.json drift for non-moved DEPLOY entries
        for entry in manifest.entries:
            if (
                entry.operation_type != FileOperationType.DEPLOY
                or entry.normalized_key in moved_keys
            ):
                continue
            lib_file = lib_dir / entry.root_id / Path(entry.relative_path)
            assert_no_reparse_points(lib_dir, lib_file)
            if probe_file_state(lib_file) != "regular":
                raise DriftError(
                    f"Cannot exit development mode for {canonical_id!r}: "
                    f"library payload missing at {entry.path_key!r}. Run sync() first.",
                    root_id=entry.root_id,
                    relative_path=entry.relative_path,
                    expected_hash=entry.expected,
                    actual_hash=None,
                    owner_mod_id=canonical_id,
                )
            lib_hash = hash_file_checked(lib_file)
            if lib_hash != entry.expected:
                raise DriftError(
                    f"Cannot exit development mode for {canonical_id!r}: "
                    f"unsynced library drift at {entry.path_key!r} "
                    f"(expected {entry.expected}, actual {lib_hash}). Run sync() first.",
                    root_id=entry.root_id,
                    relative_path=entry.relative_path,
                    expected_hash=entry.expected,
                    actual_hash=lib_hash,
                    owner_mod_id=canonical_id,
                )

        # Restore FILE_ATTRIBUTE_READONLY on immutable library and deployed files
        for entry in manifest.entries:
            if (
                entry.operation_type != FileOperationType.DEPLOY
                or entry.normalized_key in moved_keys
            ):
                continue
            lib_file = lib_dir / entry.root_id / Path(entry.relative_path)
            if probe_file_state(lib_file) == "regular":
                set_readonly(lib_file, not entry.mutable)

        for row in active_deploy_rows:
            rid = str(row["root_id"])
            rel = str(row["relative_path"])
            is_mut = bool(int(row["is_mutable"]))
            t_used = row["transfer_used"]
            target = all_roots[rid] / Path(rel)
            if probe_file_state(target) == "regular":
                set_readonly(target, not is_mut and t_used != TransferMode.MOVE.value)

        with db.transaction() as conn:
            conn.execute(
                "UPDATE mods SET development_mode = 0 WHERE mod_id = ?;",
                (canonical_id,),
            )
        return get_mod_record(db, store_dir, canonical_id)


def _flush_manifest_updates(
    db: ModStackDB,
    store_dir: Path,
    canonical_id: str,
    manifest_updates: dict[str, str],
) -> None:
    """Rewrite ``manifest.json`` with updated ``expected`` digests when non-empty."""
    if not manifest_updates:
        return
    old_manifest = get_manifest(db, store_dir, canonical_id)
    new_entries = tuple(
        ManifestEntry(
            root_id=e.root_id,
            relative_path=e.relative_path,
            required=e.required,
            expected=manifest_updates.get(e.normalized_key, e.expected),
            mutable=e.mutable,
        )
        for e in old_manifest.entries
    )
    updated_manifest = ModManifest(
        template=old_manifest.template,
        mod_id=old_manifest.mod_id,
        transfer=old_manifest.transfer,
        requires_mods=old_manifest.requires_mods,
        entries=new_entries,
    )
    save_manifest_clearing_ro(store_dir, canonical_id, updated_manifest)


def _atomic_relink_hardlink(
    lib_file: Path,
    target: Path,
    *,
    canonical_id: str,
    root_id: str,
    rel_path: str,
    expected_hash: str,
    is_cancelled: CancelCallback | None,
) -> str:
    """Verify ``lib_file`` matches ``expected_hash`` and atomically replace ``target`` with a hardlink."""
    live_lib_hash = hash_file_checked(lib_file, is_cancelled=is_cancelled)
    if live_lib_hash != expected_hash:
        raise DriftError(
            f"Library payload changed during sync for {root_id}/{rel_path!r}: "
            f"expected {expected_hash}, got {live_lib_hash}.",
            root_id=root_id,
            relative_path=rel_path,
            expected_hash=expected_hash,
            actual_hash=live_lib_hash,
            owner_mod_id=canonical_id,
        )
    tmp_link = make_sibling_temp_path(target)
    committed = False
    try:
        create_hardlink(lib_file, tmp_link, set_dest_readonly=False)
        replace_file_atomic(tmp_link, target, set_dest_readonly=False)
        committed = True
    finally:
        if not committed and get_file_attributes(tmp_link) is not None:
            unlink_file(tmp_link)
    return live_lib_hash


def sync_mod(
    db: ModStackDB,
    store_dir: Path,
    mod_id: str,
    *,
    check_running_game: bool = True,
    direction: SyncDirection = SyncDirection.AUTO,
    on_progress: ProgressCallback | None = None,
    is_cancelled: CancelCallback | None = None,
) -> SyncSummary:
    """
    Synchronize developer-mode edits for ``mod_id``.

    Supports both ``enabled`` (unlocked) and ``disabled`` mods in developer mode.
    """
    if not isinstance(direction, SyncDirection):
        raise TypeError(
            f"direction must be a SyncDirection, got {type(direction).__name__}."
        )

    with StoreLock(store_dir):
        require_no_pending_recovery(db)
        mod_row = resolve_mod_row(db, mod_id)
        canonical_id = str(mod_row["mod_id"])
        status = ModStatus(str(mod_row["status"]))
        if not bool(int(mod_row["development_mode"])):
            active_dev = db.connection.execute(
                "SELECT mod_id FROM mods WHERE development_mode = 1;"
            ).fetchone()
            raise DevelopmentModeError(
                f"Mod {canonical_id!r} must be in development mode to sync.",
                mod_id=canonical_id,
                active_development_mod_id=str(active_dev["mod_id"])
                if active_dev is not None
                else None,
            )

        lib_dir = library_dir(store_dir, canonical_id)
        if is_cancelled is not None and is_cancelled():
            raise ModStackCancelledError("Sync cancelled before start.")

        # Disabled dev-mode sync: rehash library/<mod_id>/ DEPLOY payloads and update manifest.json
        if status == ModStatus.DISABLED:
            manifest = get_manifest(db, store_dir, canonical_id)
            deploy_entries = [
                e
                for e in manifest.entries
                if e.operation_type == FileOperationType.DEPLOY
            ]
            total_disabled = len(deploy_entries)
            updated_hashes_dis: list[str] = []
            unchanged_dis = 0
            manifest_updates_dis: dict[str, str] = {}
            try:
                for idx, entry in enumerate(deploy_entries, start=1):
                    if is_cancelled is not None and is_cancelled():
                        raise ModStackCancelledError("Sync cancelled.")
                    lib_file = lib_dir / entry.root_id / Path(entry.relative_path)
                    assert_no_reparse_points(lib_dir, lib_file)
                    if probe_file_state(lib_file) != "regular":
                        raise DriftError(
                            f"Library payload missing during disabled sync: {lib_file}",
                            root_id=entry.root_id,
                            relative_path=entry.relative_path,
                            expected_hash=entry.expected,
                            actual_hash=None,
                            owner_mod_id=canonical_id,
                        )
                    actual = hash_file_checked(lib_file, is_cancelled=is_cancelled)
                    if actual == entry.expected:
                        unchanged_dis += 1
                    else:
                        updated_hashes_dis.append(entry.path_key)
                        manifest_updates_dis[entry.normalized_key] = actual
                    if on_progress is not None:
                        on_progress(
                            ProgressEvent(
                                mod_id=canonical_id,
                                action="sync",
                                completed_files=idx,
                                total_files=total_disabled,
                                completed_bytes=0,
                                total_bytes=0,
                                current_path=entry.path_key,
                            )
                        )
            finally:
                _flush_manifest_updates(
                    db, store_dir, canonical_id, manifest_updates_dis
                )

            return SyncSummary(
                mod_id=canonical_id,
                updated_hashes=tuple(updated_hashes_dis),
                copied_to_library=(),
                archived_revisions=(),
                unchanged_count=unchanged_dis,
            )

        # Enabled dev-mode sync: require unlocked mod
        locks = get_locks(db, canonical_id)
        if locks:
            raise DependencyLockError(
                f"Cannot sync {canonical_id!r}: blocked by {', '.join(locks)}.",
                mod_id=canonical_id,
                blocking_mods=locks,
            )

        all_roots = db.get_roots()
        rows = db.connection.execute(
            "SELECT * FROM stack_entries WHERE mod_id = ? AND operation_type = 'deploy' "
            "ORDER BY normalized_key;",
            (canonical_id,),
        ).fetchall()
        touched_roots = {str(r["root_id"]): all_roots[str(r["root_id"])] for r in rows}
        assert_no_running_game(touched_roots, enabled=check_running_game)

        active_reqs = active_require_map(db, exclude_mod_id=canonical_id)

        plan_items: list[
            tuple[sqlite3.Row, Path, Path, str, str | None, str | None, bool, str]
        ] = []
        for row in rows:
            if is_cancelled is not None and is_cancelled():
                raise ModStackCancelledError("Sync cancelled during scan.")
            rid = str(row["root_id"])
            rel = str(row["relative_path"])
            nk = str(row["normalized_key"])
            exp = str(row["expected_hash"])
            t_used = row["transfer_used"]
            target = all_roots[rid] / Path(rel)
            lib_file = lib_dir / rid / Path(rel)
            assert_no_reparse_points(all_roots[rid], target)
            assert_no_reparse_points(lib_dir, lib_file)

            t_state = probe_file_state(target)
            l_state = probe_file_state(lib_file)
            if t_state == "non_regular" or l_state == "non_regular":
                raise DriftError(
                    f"Non-regular path encountered during sync for {rid}/{rel!r}.",
                    root_id=rid,
                    relative_path=rel,
                    expected_hash=exp,
                    actual_hash=None,
                    owner_mod_id=canonical_id,
                )

            t_hash = (
                hash_file_checked(target, is_cancelled=is_cancelled)
                if t_state == "regular"
                else None
            )
            l_hash = (
                hash_file_checked(lib_file, is_cancelled=is_cancelled)
                if l_state == "regular"
                else None
            )
            same_inode = (
                t_state == "regular"
                and l_state == "regular"
                and t_used == TransferMode.HARDLINK.value
                and get_file_identity(target)[3:5] == get_file_identity(lib_file)[3:5]
            )

            prospective_hash: str
            if t_used == TransferMode.MOVE.value:
                if t_hash is None:
                    raise DriftError(
                        f"Moved target file missing during sync: {target}",
                        root_id=rid,
                        relative_path=rel,
                        expected_hash=exp,
                        actual_hash=None,
                        owner_mod_id=canonical_id,
                    )
                prospective_hash = t_hash
            elif same_inode:
                assert t_hash is not None
                prospective_hash = t_hash
            else:
                if t_hash is None and l_hash is None:
                    raise DriftError(
                        f"Both target and library payloads missing for {rid}/{rel!r}.",
                        root_id=rid,
                        relative_path=rel,
                        expected_hash=exp,
                        actual_hash=None,
                        owner_mod_id=canonical_id,
                    )
                if t_hash is None:
                    if direction == SyncDirection.FROM_TARGET:
                        raise DriftError(
                            f"Target file missing for FROM_TARGET sync: {target}",
                            root_id=rid,
                            relative_path=rel,
                            expected_hash=exp,
                            actual_hash=None,
                            owner_mod_id=canonical_id,
                        )
                    assert l_hash is not None
                    prospective_hash = l_hash
                elif l_hash is None:
                    if direction == SyncDirection.FROM_LIBRARY:
                        raise DriftError(
                            f"Library payload missing for FROM_LIBRARY sync: {lib_file}",
                            root_id=rid,
                            relative_path=rel,
                            expected_hash=exp,
                            actual_hash=None,
                            owner_mod_id=canonical_id,
                        )
                    prospective_hash = t_hash
                elif t_hash == l_hash:
                    prospective_hash = t_hash
                elif t_hash != exp and l_hash == exp:
                    prospective_hash = (
                        l_hash if direction == SyncDirection.FROM_LIBRARY else t_hash
                    )
                elif l_hash != exp and t_hash == exp:
                    prospective_hash = (
                        t_hash if direction == SyncDirection.FROM_TARGET else l_hash
                    )
                else:
                    if direction == SyncDirection.AUTO:
                        raise DriftError(
                            f"Two-way conflict during sync for {rid}/{rel!r}: "
                            f"target={t_hash}, library={l_hash}, expected={exp}. "
                            "Specify SyncDirection.FROM_TARGET or SyncDirection.FROM_LIBRARY.",
                            root_id=rid,
                            relative_path=rel,
                            expected_hash=exp,
                            actual_hash=t_hash,
                            owner_mod_id=canonical_id,
                        )
                    prospective_hash = (
                        t_hash if direction == SyncDirection.FROM_TARGET else l_hash
                    )

            for req_owner, req_hash in active_reqs.get(nk, ()):
                if req_hash is None or (
                    req_hash != "*" and prospective_hash != req_hash
                ):
                    raise RequirementError(
                        f"Sync of {rid}/{rel!r} to hash {prospective_hash} violates active "
                        f"REQUIRE ({req_hash!r}) held by {req_owner!r}.",
                        mod_id=canonical_id,
                        root_id=rid,
                        relative_path=rel,
                        required_hash=req_hash,
                        actual_hash=prospective_hash,
                        blocking_mod_id=req_owner,
                    )

            plan_items.append(
                (
                    row,
                    target,
                    lib_file,
                    exp,
                    t_hash,
                    l_hash,
                    same_inode,
                    prospective_hash,
                )
            )

        updated_hashes: list[str] = []
        copied_to_library: list[str] = []
        archived_revisions: list[str] = []
        unchanged_count = 0
        manifest_updates: dict[str, str] = {}
        batch_rev_id = uuid.uuid4().hex[:16]
        total = len(plan_items)

        try:
            for idx, (
                row,
                target,
                lib_file,
                exp,
                t_hash,
                l_hash,
                same_inode,
                prospective_hash,
            ) in enumerate(plan_items, start=1):
                if is_cancelled is not None and is_cancelled():
                    raise ModStackCancelledError("Sync cancelled.")
                rid = str(row["root_id"])
                rel = str(row["relative_path"])
                nk = str(row["normalized_key"])
                path_key = f"{rid}/{rel}"
                t_used = row["transfer_used"]
                new_hash = exp
                target_rewritten = False
                relink_hardlink = (
                    t_used == TransferMode.HARDLINK.value
                    and not same_inode
                    and os.lstat(to_extended_path(lib_dir)).st_dev
                    == os.lstat(to_extended_path(all_roots[rid])).st_dev
                    and volume_supports_hardlinks(all_roots[rid])
                )

                if t_used == TransferMode.MOVE.value or same_inode:
                    assert t_hash is not None
                    if t_hash == exp:
                        unchanged_count += 1
                    else:
                        new_hash = t_hash
                        updated_hashes.append(path_key)
                        manifest_updates[nk] = new_hash
                elif t_hash == exp and l_hash == exp:
                    if relink_hardlink:
                        _atomic_relink_hardlink(
                            lib_file,
                            target,
                            canonical_id=canonical_id,
                            root_id=rid,
                            rel_path=rel,
                            expected_hash=prospective_hash,
                            is_cancelled=is_cancelled,
                        )
                        target_rewritten = True
                    else:
                        unchanged_count += 1
                elif t_hash is not None and t_hash == l_hash:
                    if relink_hardlink:
                        new_hash = _atomic_relink_hardlink(
                            lib_file,
                            target,
                            canonical_id=canonical_id,
                            root_id=rid,
                            rel_path=rel,
                            expected_hash=prospective_hash,
                            is_cancelled=is_cancelled,
                        )
                        target_rewritten = True
                    else:
                        new_hash = t_hash
                    updated_hashes.append(path_key)
                    manifest_updates[nk] = new_hash
                else:
                    copy_target_to_lib: bool
                    if t_hash is None:
                        copy_target_to_lib = False
                    elif l_hash is None or direction == SyncDirection.FROM_TARGET:
                        copy_target_to_lib = True
                    elif direction == SyncDirection.FROM_LIBRARY:
                        copy_target_to_lib = False
                    else:
                        copy_target_to_lib = t_hash != exp

                    if copy_target_to_lib:
                        assert t_hash is not None
                        if l_hash is not None:
                            rev = archive_to_revisions(
                                db,
                                store_dir,
                                canonical_id,
                                rid,
                                rel,
                                lib_file,
                                reason="sync",
                                revision_id=batch_rev_id,
                            )
                            if rev.revision_id not in archived_revisions:
                                archived_revisions.append(rev.revision_id)
                        ensure_parent_dirs_safe(lib_dir, lib_file)
                        new_hash = stream_copy_with_hash(
                            target,
                            lib_file,
                            set_dest_readonly=False,
                            expected_hash=prospective_hash,
                            is_cancelled=is_cancelled,
                        )
                        if relink_hardlink:
                            _atomic_relink_hardlink(
                                lib_file,
                                target,
                                canonical_id=canonical_id,
                                root_id=rid,
                                rel_path=rel,
                                expected_hash=prospective_hash,
                                is_cancelled=is_cancelled,
                            )
                            target_rewritten = True
                        copied_to_library.append(path_key)
                        if new_hash != exp:
                            updated_hashes.append(path_key)
                            manifest_updates[nk] = new_hash
                    else:
                        assert l_hash is not None
                        ensure_parent_dirs_safe(all_roots[rid], target)
                        if relink_hardlink:
                            new_hash = _atomic_relink_hardlink(
                                lib_file,
                                target,
                                canonical_id=canonical_id,
                                root_id=rid,
                                rel_path=rel,
                                expected_hash=prospective_hash,
                                is_cancelled=is_cancelled,
                            )
                        else:
                            new_hash = stream_copy_with_hash(
                                lib_file,
                                target,
                                set_dest_readonly=False,
                                expected_hash=prospective_hash,
                                is_cancelled=is_cancelled,
                            )
                        target_rewritten = True
                        if new_hash != exp:
                            updated_hashes.append(path_key)
                            manifest_updates[nk] = new_hash

                if new_hash != exp or target_rewritten:
                    size_b, mtime_ns, ctime_ns, st_dev, st_ino = get_file_identity(
                        target
                    )
                    with db.transaction() as conn:
                        if new_hash != exp:
                            conn.execute(
                                "UPDATE stack_entries SET expected_hash = ? "
                                "WHERE mod_id = ? AND normalized_key = ?;",
                                (new_hash, canonical_id, nk),
                            )
                        db.upsert_cached_hash(
                            nk,
                            size_bytes=size_b,
                            mtime_ns=mtime_ns,
                            ctime_ns=ctime_ns,
                            st_dev=st_dev,
                            st_ino=st_ino,
                            hash_value=new_hash,
                        )

                if on_progress is not None:
                    on_progress(
                        ProgressEvent(
                            mod_id=canonical_id,
                            action="sync",
                            completed_files=idx,
                            total_files=total,
                            completed_bytes=0,
                            total_bytes=0,
                            current_path=path_key,
                        )
                    )
        finally:
            _flush_manifest_updates(db, store_dir, canonical_id, manifest_updates)

        return SyncSummary(
            mod_id=canonical_id,
            updated_hashes=tuple(updated_hashes),
            copied_to_library=tuple(copied_to_library),
            archived_revisions=tuple(archived_revisions),
            unchanged_count=unchanged_count,
        )


__all__ = [
    "set_development_mode",
    "sync_mod",
]
