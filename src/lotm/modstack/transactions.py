"""
@file src/lotm/modstack/transactions.py
@brief Two-wave enable/disable transactions, pre-flight drift resolution, and mod import/removal.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal

from .database import ModStackDB
from .exceptions import (
    DependencyLockError,
    DriftError,
    ManifestValidationError,
    ModStackCancelledError,
    ModStackError,
    MutableDriftError,
    RecoveryRequiredError,
    RequirementError,
)
from .filesystem import (
    _FILE_ATTRIBUTE_DIRECTORY,
    StoreLock,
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
    stream_copy_with_hash,
    unlink_file,
)
from .models import (
    CancelCallback,
    DriftRecord,
    DriftResolution,
    FileOperationType,
    ManifestEntry,
    ModManifest,
    ModOrigin,
    ModRecord,
    ModStatus,
    ProgressCallback,
    ProgressEvent,
    TransferMode,
)
from .paths import canonicalize_directory, is_path_within, normalize_path_key
from .planning import plan_disable_internal, plan_enable_internal
from .recovery import (
    probe_file_state,
    recover_stage1_intent,
    run_disable_rollback_waves,
    run_disable_waves,
)
from .store_ops import (
    active_require_map,
    archive_dir,
    archive_to_revisions,
    assert_no_running_game,
    ensure_dir_exists,
    get_manifest,
    get_mod_record,
    library_dir,
    next_order_index,
    next_path_depth,
    remove_tree_safe,
    require_no_pending_recovery,
    resolve_mod_row,
    revisions_dir,
    save_manifest_clearing_ro,
)


def _resolve_drift_choice(
    drift: DriftRecord,
    drift_resolutions: Mapping[str, DriftResolution] | DriftResolution | None,
) -> DriftResolution | None:
    """Resolve and type-validate the ``DriftResolution`` configured for ``drift``."""
    if drift_resolutions is None:
        return None
    if isinstance(drift_resolutions, DriftResolution):
        return drift_resolutions
    if not isinstance(drift_resolutions, Mapping):
        raise TypeError(
            "drift_resolutions must be a DriftResolution, a mapping of path keys to "
            f"DriftResolution, or None; got {type(drift_resolutions).__name__}."
        )
    path_key = f"{drift.root_id}/{drift.relative_path}"
    choice: object = None
    if path_key in drift_resolutions:
        choice = drift_resolutions[path_key]
    else:
        norm = normalize_path_key(path_key)
        for key, value in drift_resolutions.items():
            if normalize_path_key(key) == norm:
                choice = value
                break
    if choice is None:
        return None
    if not isinstance(choice, DriftResolution):
        raise TypeError(
            f"Invalid drift resolution for {path_key!r}: expected DriftResolution, "
            f"got {type(choice).__name__}."
        )
    return choice


def validate_and_apply_preflight_drifts(
    db: ModStackDB,
    store_dir: Path,
    canonical_id: str,
    drift_records: Sequence[DriftRecord],
    *,
    dev_mode: bool,
    drift_resolutions: Mapping[str, DriftResolution] | DriftResolution | None,
    action_label: str,
    allow_library_discard: bool = False,
) -> list[str]:
    """Validate drift resolutions and apply durable SAVE / QUARANTINE writes while enabled."""
    all_roots = db.get_roots()
    lib_dir = library_dir(store_dir, canonical_id)
    active_reqs = active_require_map(db, exclude_mod_id=canonical_id)

    resolved_actions: list[tuple[DriftRecord, DriftResolution]] = []
    unresolved_mutable: list[DriftRecord] = []
    for drift in drift_records:
        choice = _resolve_drift_choice(drift, drift_resolutions)
        is_mut_or_dev = drift.is_mutable or dev_mode
        if choice is None:
            if is_mut_or_dev:
                unresolved_mutable.append(drift)
                continue
            raise DriftError(
                f"Immutable file drift detected at {drift.root_id}/{drift.relative_path!r} "
                f"(expected {drift.expected_hash!r}, actual {drift.actual_hash!r}).",
                root_id=drift.root_id,
                relative_path=drift.relative_path,
                expected_hash=drift.expected_hash,
                actual_hash=drift.actual_hash,
                owner_mod_id=canonical_id,
            )
        if choice == DriftResolution.ABORT:
            if is_mut_or_dev:
                raise MutableDriftError((drift,))
            raise DriftError(
                f"{action_label} aborted due to drift at {drift.root_id}/{drift.relative_path!r}.",
                root_id=drift.root_id,
                relative_path=drift.relative_path,
                expected_hash=drift.expected_hash,
                actual_hash=drift.actual_hash,
                owner_mod_id=canonical_id,
            )
        if choice == DriftResolution.SAVE and (
            not is_mut_or_dev
            or drift.actual_hash is None
            or drift.expected_hash is None
        ):
            raise DriftError(
                f"DriftResolution.SAVE is only allowed for existing mutable or "
                f"developer-mode deployed files ({drift.root_id}/{drift.relative_path!r}).",
                root_id=drift.root_id,
                relative_path=drift.relative_path,
                expected_hash=drift.expected_hash,
                actual_hash=drift.actual_hash,
                owner_mod_id=canonical_id,
            )
        nk = normalize_path_key(f"{drift.root_id}/{drift.relative_path}")
        if choice == DriftResolution.SAVE:
            for req_owner, req_hash in active_reqs.get(nk, ()):
                if req_hash is None or (
                    req_hash != "*" and drift.actual_hash != req_hash
                ):
                    raise RequirementError(
                        f"DriftResolution.SAVE for {drift.root_id}/{drift.relative_path!r} "
                        f"to hash {drift.actual_hash!r} violates active REQUIRE "
                        f"({req_hash!r}) held by {req_owner!r}.",
                        mod_id=canonical_id,
                        root_id=drift.root_id,
                        relative_path=drift.relative_path,
                        required_hash=req_hash,
                        actual_hash=drift.actual_hash,
                        blocking_mod_id=req_owner,
                    )
        if (
            choice in (DriftResolution.DISCARD, DriftResolution.QUARANTINE)
            and not allow_library_discard
            and drift.expected_hash is not None
        ):
            se_check = db.connection.execute(
                "SELECT transfer_used FROM stack_entries "
                "WHERE mod_id = ? AND normalized_key = ?;",
                (canonical_id, nk),
            ).fetchone()
            t_used_check = (
                str(se_check["transfer_used"])
                if se_check is not None and se_check["transfer_used"] is not None
                else None
            )
            if t_used_check == TransferMode.MOVE.value:
                raise DriftError(
                    f"Cannot {choice.value} drifted MOVE-deployed file "
                    f"{drift.root_id}/{drift.relative_path!r}: no clean library copy exists. "
                    "Use SAVE in developer mode or restore the original file manually.",
                    root_id=drift.root_id,
                    relative_path=drift.relative_path,
                    expected_hash=drift.expected_hash,
                    actual_hash=drift.actual_hash,
                    owner_mod_id=canonical_id,
                )
            if t_used_check == TransferMode.HARDLINK.value:
                target_check = all_roots[drift.root_id] / Path(drift.relative_path)
                lib_check = lib_dir / drift.root_id / Path(drift.relative_path)
                if (
                    probe_file_state(target_check) == "regular"
                    and probe_file_state(lib_check) == "regular"
                    and get_file_identity(target_check)[3:5]
                    == get_file_identity(lib_check)[3:5]
                ):
                    raise DriftError(
                        f"Cannot {choice.value} drifted shared-inode HARDLINK file "
                        f"{drift.root_id}/{drift.relative_path!r}: library copy was modified in-place. "
                        "Use SAVE in developer mode or restore the original file manually.",
                        root_id=drift.root_id,
                        relative_path=drift.relative_path,
                        expected_hash=drift.expected_hash,
                        actual_hash=drift.actual_hash,
                        owner_mod_id=canonical_id,
                    )
        resolved_actions.append((drift, choice))

    if unresolved_mutable:
        raise MutableDriftError(tuple(unresolved_mutable))

    saved_manifest_updates: dict[str, str] = {}
    archived_revs: list[str] = []
    batch_rev_id = uuid.uuid4().hex[:16]
    try:
        for drift, choice in resolved_actions:
            target = all_roots[drift.root_id] / Path(drift.relative_path)
            nk = normalize_path_key(f"{drift.root_id}/{drift.relative_path}")
            if choice == DriftResolution.SAVE:
                assert drift.actual_hash is not None
                lib_file = lib_dir / drift.root_id / Path(drift.relative_path)
                assert_no_reparse_points(lib_dir, lib_file)

                se_row = db.connection.execute(
                    "SELECT transfer_used FROM stack_entries "
                    "WHERE mod_id = ? AND normalized_key = ?;",
                    (canonical_id, nk),
                ).fetchone()
                t_used = (
                    str(se_row["transfer_used"])
                    if se_row is not None and se_row["transfer_used"] is not None
                    else None
                )
                lib_exists = probe_file_state(lib_file) == "regular"
                same_inode = (
                    t_used == TransferMode.HARDLINK.value
                    and lib_exists
                    and get_file_identity(target)[3:5]
                    == get_file_identity(lib_file)[3:5]
                )

                if t_used == TransferMode.MOVE.value or same_inode:
                    # Single-copy move or shared-inode hardlink: preserve inode / single copy
                    new_hash = hash_file_checked(target)
                else:
                    if lib_exists:
                        rev = archive_to_revisions(
                            db,
                            store_dir,
                            canonical_id,
                            drift.root_id,
                            drift.relative_path,
                            lib_file,
                            reason="mutable_save",
                            revision_id=batch_rev_id,
                        )
                        if rev.revision_id not in archived_revs:
                            archived_revs.append(rev.revision_id)
                    ensure_parent_dirs_safe(lib_dir, lib_file)
                    new_hash = stream_copy_with_hash(
                        target, lib_file, set_dest_readonly=False
                    )

                saved_manifest_updates[nk] = new_hash
                size_b, mtime_ns, ctime_ns, st_dev, st_ino = get_file_identity(target)
                with db.transaction() as conn:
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
            elif choice == DriftResolution.QUARANTINE and drift.actual_hash is not None:
                rev = archive_to_revisions(
                    db,
                    store_dir,
                    canonical_id,
                    drift.root_id,
                    drift.relative_path,
                    target,
                    reason="quarantine",
                    revision_id=batch_rev_id,
                )
                if rev.revision_id not in archived_revs:
                    archived_revs.append(rev.revision_id)
    finally:
        if saved_manifest_updates:
            old_manifest = get_manifest(db, store_dir, canonical_id)
            new_entries = tuple(
                ManifestEntry(
                    root_id=e.root_id,
                    relative_path=e.relative_path,
                    required=e.required,
                    expected=saved_manifest_updates.get(e.normalized_key, e.expected),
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

    return archived_revs


def enable_mod(
    db: ModStackDB,
    store_dir: Path,
    mod_id: str,
    *,
    check_running_game: bool,
    transfer: TransferMode | None = None,
    on_progress: ProgressCallback | None = None,
    is_cancelled: CancelCallback | None = None,
) -> ModRecord:
    """Validate preconditions and activate ``mod_id`` via two-wave transactional execution."""
    with StoreLock(store_dir):
        plan, manifest, observed_hashes, touched_roots = plan_enable_internal(
            db,
            store_dir,
            mod_id,
            check_running_game=check_running_game,
            transfer=transfer,
        )
        canonical_id = plan.mod_id
        if plan.blocking_mods:
            raise DependencyLockError(
                f"Cannot enable {canonical_id!r}: required mod(s) not enabled: "
                f"{', '.join(plan.blocking_mods)}.",
                mod_id=canonical_id,
                blocking_mods=plan.blocking_mods,
            )

        assert_no_running_game(touched_roots, enabled=check_running_game)

        if is_cancelled is not None and is_cancelled():
            raise ModStackCancelledError("Enable cancelled before transaction start.")

        mod_row = resolve_mod_row(db, canonical_id)
        dev_mode = bool(int(mod_row["development_mode"]))
        all_roots = db.get_roots()
        lib_dir = library_dir(store_dir, canonical_id)
        arc_dir = archive_dir(store_dir, canonical_id)

        next_order = next_order_index(db)
        depths = {
            entry.normalized_key: next_path_depth(db.connection, entry.normalized_key)
            for entry in manifest.entries
        }

        with db.transaction() as conn:
            conn.execute(
                "UPDATE mods SET status = ?, order_index = ? WHERE mod_id = ?;",
                (ModStatus.ENABLING.value, next_order, canonical_id),
            )

        entry_by_key = {e.normalized_key: e for e in manifest.entries}
        total_files = len(plan.actions)
        completed = 0

        try:
            for act in plan.actions:
                if not act.archive_needed:
                    continue
                if is_cancelled is not None and is_cancelled():
                    raise ModStackCancelledError(
                        "Enable cancelled during Wave 1 (evacuate)."
                    )

                nk = normalize_path_key(f"{act.root_id}/{act.relative_path}")
                entry = entry_by_key[nk]
                root_path = all_roots[act.root_id]
                target = root_path / Path(act.relative_path)
                arc_dest = arc_dir / act.root_id / Path(act.relative_path)
                obs_hash = observed_hashes[nk]
                assert obs_hash is not None
                live_hash = hash_file_checked(target, is_cancelled=is_cancelled)
                if live_hash != obs_hash:
                    raise DriftError(
                        f"Target file changed before evacuation for {act.root_id}/{act.relative_path!r}: "
                        f"expected {obs_hash}, got {live_hash}.",
                        root_id=act.root_id,
                        relative_path=act.relative_path,
                        expected_hash=obs_hash,
                        actual_hash=live_hash,
                        owner_mod_id=canonical_id,
                    )
                restore_ro = is_readonly(target)
                ensure_dir_exists(arc_dir)
                ensure_parent_dirs_safe(arc_dir, arc_dest)
                tmp = make_sibling_temp_path(arc_dest)

                with db.transaction() as conn:
                    conn.execute(
                        "INSERT INTO transaction_intent "
                        "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, "
                        "relative_path, operation_type, primitive, source_path, destination_path, "
                        "surviving_link_path, temp_path, file_hash, is_mutable, set_readonly, restore_readonly) "
                        "VALUES (1, ?, 'enable', 'evacuate', ?, ?, ?, ?, ?, 'move', ?, ?, NULL, ?, ?, ?, ?, ?);",
                        (
                            canonical_id,
                            nk,
                            depths[nk],
                            act.root_id,
                            act.relative_path,
                            act.operation_type.value,
                            str(target),
                            str(arc_dest),
                            str(tmp),
                            live_hash,
                            int(act.is_mutable),
                            int(restore_ro),
                            int(restore_ro),
                        ),
                    )

                try:
                    move_file_with_hash(
                        target,
                        arc_dest,
                        temp_path=tmp,
                        set_dest_readonly=restore_ro,
                        expected_hash=live_hash,
                        is_cancelled=is_cancelled,
                    )
                except DriftError as exc:
                    with db.transaction() as conn:
                        conn.execute("DELETE FROM transaction_intent WHERE id = 1;")
                    raise DriftError(
                        f"Target file changed during evacuation for {act.root_id}/{act.relative_path!r}: "
                        f"expected {live_hash}, got {exc.actual_hash}.",
                        root_id=act.root_id,
                        relative_path=act.relative_path,
                        expected_hash=live_hash,
                        actual_hash=exc.actual_hash,
                        owner_mod_id=canonical_id,
                    ) from exc

                with db.transaction() as conn:
                    conn.execute(
                        "INSERT INTO stack_entries "
                        "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                        "stage, required_hash, expected_hash, archived_hash, is_mutable, "
                        "transfer_used, archived, restore_readonly) "
                        "VALUES (?, ?, ?, ?, ?, ?, 'evacuated', ?, ?, ?, ?, ?, 1, ?);",
                        (
                            nk,
                            depths[nk],
                            act.root_id,
                            act.relative_path,
                            canonical_id,
                            act.operation_type.value,
                            entry.required,
                            entry.expected
                            if act.operation_type == FileOperationType.DEPLOY
                            else None,
                            obs_hash,
                            int(act.is_mutable),
                            act.transfer_mode.value
                            if act.transfer_mode is not None
                            else None,
                            int(restore_ro),
                        ),
                    )
                    db.invalidate_cache_keys((nk,))
                    conn.execute("DELETE FROM transaction_intent WHERE id = 1;")

            for act in plan.actions:
                if is_cancelled is not None and is_cancelled():
                    raise ModStackCancelledError(
                        "Enable cancelled during Wave 2 (place)."
                    )

                nk = normalize_path_key(f"{act.root_id}/{act.relative_path}")
                entry = entry_by_key[nk]
                root_path = all_roots[act.root_id]
                target = root_path / Path(act.relative_path)

                if act.operation_type == FileOperationType.REMOVE:
                    with db.transaction() as conn:
                        conn.execute(
                            "UPDATE stack_entries SET stage = 'committed', transfer_used = NULL "
                            "WHERE mod_id = ? AND normalized_key = ?;",
                            (canonical_id, nk),
                        )
                        db.invalidate_cache_keys((nk,))
                elif act.operation_type == FileOperationType.REQUIRE:
                    with db.transaction() as conn:
                        conn.execute(
                            "INSERT INTO stack_entries "
                            "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                            "stage, required_hash, expected_hash, archived_hash, is_mutable, "
                            "transfer_used, archived, restore_readonly) "
                            "VALUES (?, ?, ?, ?, ?, 'require', 'committed', ?, '=', NULL, 0, NULL, 0, 0);",
                            (
                                nk,
                                depths[nk],
                                act.root_id,
                                act.relative_path,
                                canonical_id,
                                entry.required,
                            ),
                        )
                else:
                    assert act.transfer_mode is not None
                    assert entry.expected is not None
                    lib_file = lib_dir / act.root_id / Path(act.relative_path)
                    ensure_parent_dirs_safe(root_path, target)
                    mode = act.transfer_mode
                    set_ro = (
                        not act.is_mutable
                        and not dev_mode
                        and mode != TransferMode.MOVE
                    )
                    place_tmp: Path | None = (
                        make_sibling_temp_path(target)
                        if mode in (TransferMode.COPY, TransferMode.MOVE)
                        else None
                    )

                    with db.transaction() as conn:
                        conn.execute(
                            "INSERT INTO transaction_intent "
                            "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, "
                            "relative_path, operation_type, primitive, source_path, destination_path, "
                            "surviving_link_path, temp_path, file_hash, is_mutable, set_readonly, restore_readonly) "
                            "VALUES (1, ?, 'enable', 'place', ?, ?, ?, ?, 'deploy', ?, ?, ?, NULL, ?, ?, ?, ?, 0);",
                            (
                                canonical_id,
                                nk,
                                depths[nk],
                                act.root_id,
                                act.relative_path,
                                mode.value,
                                str(lib_file),
                                str(target),
                                str(place_tmp) if place_tmp is not None else None,
                                entry.expected,
                                int(act.is_mutable),
                                int(set_ro),
                            ),
                        )

                    if mode == TransferMode.HARDLINK:
                        create_hardlink(lib_file, target, set_dest_readonly=set_ro)
                    elif mode == TransferMode.COPY:
                        try:
                            stream_copy_with_hash(
                                lib_file,
                                target,
                                temp_path=place_tmp,
                                set_dest_readonly=set_ro,
                                expected_hash=entry.expected,
                                is_cancelled=is_cancelled,
                            )
                        except DriftError as exc:
                            with db.transaction() as conn:
                                conn.execute(
                                    "DELETE FROM transaction_intent WHERE id = 1;"
                                )
                            raise DriftError(
                                f"Library payload changed during copy for {entry.path_key!r}: "
                                f"expected {entry.expected}, got {exc.actual_hash}.",
                                root_id=act.root_id,
                                relative_path=act.relative_path,
                                expected_hash=entry.expected,
                                actual_hash=exc.actual_hash,
                                owner_mod_id=canonical_id,
                            ) from exc
                    else:
                        try:
                            move_file_with_hash(
                                lib_file,
                                target,
                                temp_path=place_tmp,
                                set_dest_readonly=False,
                                expected_hash=entry.expected,
                                is_cancelled=is_cancelled,
                            )
                        except DriftError as exc:
                            with db.transaction() as conn:
                                conn.execute(
                                    "DELETE FROM transaction_intent WHERE id = 1;"
                                )
                            raise DriftError(
                                f"Library payload changed during cross-volume move for {entry.path_key!r}: "
                                f"expected {entry.expected}, got {exc.actual_hash}.",
                                root_id=act.root_id,
                                relative_path=act.relative_path,
                                expected_hash=entry.expected,
                                actual_hash=exc.actual_hash,
                                owner_mod_id=canonical_id,
                            ) from exc

                    size_b, mtime_ns, ctime_ns, st_dev, st_ino = get_file_identity(
                        target
                    )
                    with db.transaction() as conn:
                        conn.execute(
                            "INSERT INTO stack_entries "
                            "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                            "stage, required_hash, expected_hash, archived_hash, is_mutable, "
                            "transfer_used, archived, restore_readonly) "
                            "VALUES (?, ?, ?, ?, ?, 'deploy', 'committed', ?, ?, NULL, ?, ?, 0, 0) "
                            "ON CONFLICT(mod_id, normalized_key) DO UPDATE SET "
                            "stage = 'committed', expected_hash = excluded.expected_hash, "
                            "transfer_used = excluded.transfer_used;",
                            (
                                nk,
                                depths[nk],
                                act.root_id,
                                act.relative_path,
                                canonical_id,
                                entry.required,
                                entry.expected,
                                int(act.is_mutable),
                                mode.value,
                            ),
                        )
                        db.upsert_cached_hash(
                            nk,
                            size_bytes=size_b,
                            mtime_ns=mtime_ns,
                            ctime_ns=ctime_ns,
                            st_dev=st_dev,
                            st_ino=st_ino,
                            hash_value=entry.expected,
                        )
                        conn.execute("DELETE FROM transaction_intent WHERE id = 1;")

                completed += 1
                if on_progress is not None:
                    on_progress(
                        ProgressEvent(
                            mod_id=canonical_id,
                            action="enable",
                            completed_files=completed,
                            total_files=total_files,
                            completed_bytes=0,
                            total_bytes=0,
                            current_path=f"{act.root_id}/{act.relative_path}",
                        )
                    )

            with db.transaction() as conn:
                conn.execute(
                    "UPDATE mods SET status = ? WHERE mod_id = ?;",
                    (ModStatus.ENABLED.value, canonical_id),
                )
        except BaseException:
            try:
                recover_stage1_intent(db, store_dir, all_roots)
                run_disable_waves(
                    db,
                    store_dir,
                    all_roots,
                    canonical_id,
                    dev_mode=dev_mode,
                    transaction_action="disable",
                )
            except BaseException as rb_exc:
                raise RecoveryRequiredError(
                    f"Inline rollback after failed enable of {canonical_id!r} failed: {rb_exc}",
                    mod_id=canonical_id,
                ) from rb_exc
            raise

        return get_mod_record(db, store_dir, canonical_id)


def disable_mod(
    db: ModStackDB,
    store_dir: Path,
    mod_id: str,
    *,
    check_running_game: bool,
    drift_resolutions: Mapping[str, DriftResolution] | DriftResolution | None = None,
    on_progress: ProgressCallback | None = None,
    is_cancelled: CancelCallback | None = None,
) -> ModRecord:
    """Validate locks/drift and deactivate ``mod_id`` via two-wave transactional execution."""
    with StoreLock(store_dir):
        plan, rows, dev_mode, touched_roots = plan_disable_internal(
            db,
            store_dir,
            mod_id,
            check_running_game=check_running_game,
        )
        canonical_id = plan.mod_id
        if plan.blocking_mods:
            raise DependencyLockError(
                f"Cannot disable {canonical_id!r}: blocked by {', '.join(plan.blocking_mods)}.",
                mod_id=canonical_id,
                blocking_mods=plan.blocking_mods,
            )

        assert_no_running_game(touched_roots, enabled=check_running_game)

        if is_cancelled is not None and is_cancelled():
            raise ModStackCancelledError("Disable cancelled before transaction start.")

        all_roots = db.get_roots()
        lib_dir = library_dir(store_dir, canonical_id)
        arc_dir = archive_dir(store_dir, canonical_id)

        validate_and_apply_preflight_drifts(
            db,
            store_dir,
            canonical_id,
            plan.drift_records,
            dev_mode=dev_mode,
            drift_resolutions=drift_resolutions,
            action_label="Disable",
        )

        rows = db.connection.execute(
            "SELECT * FROM stack_entries WHERE mod_id = ? ORDER BY normalized_key;",
            (canonical_id,),
        ).fetchall()

        with db.transaction() as conn:
            conn.execute(
                "UPDATE mods SET status = ? WHERE mod_id = ?;",
                (ModStatus.DISABLING.value, canonical_id),
            )

        total_files = len(rows)
        completed = 0
        try:
            for row in rows:
                if is_cancelled is not None and is_cancelled():
                    raise ModStackCancelledError(
                        "Disable cancelled during Wave 1 (clear)."
                    )

                norm_key = str(row["normalized_key"])
                root_id = str(row["root_id"])
                rel_path = str(row["relative_path"])
                depth = int(row["depth"])
                op = str(row["operation_type"])
                is_mut = bool(int(row["is_mutable"]))
                t_used = row["transfer_used"]
                root_path = all_roots[root_id]
                target = root_path / Path(rel_path)

                if op == FileOperationType.DEPLOY.value:
                    lib_file = lib_dir / root_id / Path(rel_path)
                    assert_no_reparse_points(root_path, target)
                    assert_no_reparse_points(lib_dir, lib_file)
                    attrs = get_file_attributes(target)
                    if attrs is not None and (attrs & _FILE_ATTRIBUTE_DIRECTORY) == 0:
                        obs_hash = hash_file_checked(target, is_cancelled=is_cancelled)
                        if t_used == TransferMode.MOVE.value:
                            ensure_parent_dirs_safe(lib_dir, lib_file)
                            tmp = make_sibling_temp_path(lib_file)
                            set_lib_ro = not is_mut and not dev_mode
                            with db.transaction() as conn:
                                conn.execute(
                                    "INSERT INTO transaction_intent "
                                    "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, "
                                    "relative_path, operation_type, primitive, source_path, destination_path, "
                                    "surviving_link_path, temp_path, file_hash, is_mutable, set_readonly, restore_readonly) "
                                    "VALUES (1, ?, 'disable', 'clear', ?, ?, ?, ?, 'deploy', 'move', ?, ?, NULL, ?, ?, ?, ?, 0);",
                                    (
                                        canonical_id,
                                        norm_key,
                                        depth,
                                        root_id,
                                        rel_path,
                                        str(target),
                                        str(lib_file),
                                        str(tmp),
                                        obs_hash,
                                        int(is_mut),
                                        int(set_lib_ro),
                                    ),
                                )
                            move_file_with_hash(
                                target,
                                lib_file,
                                temp_path=tmp,
                                set_dest_readonly=set_lib_ro,
                                is_cancelled=is_cancelled,
                            )
                            prune_empty_dirs(target.parent, root_path)
                        else:
                            surviving = (
                                str(lib_file)
                                if t_used == TransferMode.HARDLINK.value
                                else None
                            )
                            target_ro = is_readonly(target)
                            with db.transaction() as conn:
                                conn.execute(
                                    "INSERT INTO transaction_intent "
                                    "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, "
                                    "relative_path, operation_type, primitive, source_path, destination_path, "
                                    "surviving_link_path, temp_path, file_hash, is_mutable, set_readonly, restore_readonly) "
                                    "VALUES (1, ?, 'disable', 'clear', ?, ?, ?, ?, 'deploy', 'unlink', ?, NULL, ?, NULL, ?, ?, 0, ?);",
                                    (
                                        canonical_id,
                                        norm_key,
                                        depth,
                                        root_id,
                                        rel_path,
                                        str(target),
                                        surviving,
                                        obs_hash,
                                        int(is_mut),
                                        int(target_ro),
                                    ),
                                )
                            unlink_file(
                                target,
                                surviving_link_path=lib_file
                                if surviving is not None
                                else None,
                                restore_surviving_readonly=(
                                    t_used == TransferMode.HARDLINK.value
                                    and not dev_mode
                                ),
                            )
                            prune_empty_dirs(target.parent, root_path)
                elif op == FileOperationType.REMOVE.value:
                    # Clear any intruder file on a REMOVE path before Wave 2 restores archive/
                    assert_no_reparse_points(root_path, target)
                    if probe_file_state(target) == "regular":
                        obs_hash = hash_file_checked(target, is_cancelled=is_cancelled)
                        target_ro = is_readonly(target)
                        with db.transaction() as conn:
                            conn.execute(
                                "INSERT INTO transaction_intent "
                                "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, "
                                "relative_path, operation_type, primitive, source_path, destination_path, "
                                "surviving_link_path, temp_path, file_hash, is_mutable, set_readonly, restore_readonly) "
                                "VALUES (1, ?, 'disable', 'clear', ?, ?, ?, ?, 'remove', 'unlink', ?, NULL, NULL, NULL, ?, 0, 0, ?);",
                                (
                                    canonical_id,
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
                        prune_empty_dirs(target.parent, root_path)

                with db.transaction() as conn:
                    conn.execute(
                        "UPDATE stack_entries SET stage = 'cleared' "
                        "WHERE mod_id = ? AND normalized_key = ?;",
                        (canonical_id, norm_key),
                    )
                    db.invalidate_cache_keys((norm_key,))
                    conn.execute("DELETE FROM transaction_intent WHERE id = 1;")

            for row in rows:
                if is_cancelled is not None and is_cancelled():
                    raise ModStackCancelledError(
                        "Disable cancelled during Wave 2 (restore)."
                    )

                norm_key = str(row["normalized_key"])
                root_id = str(row["root_id"])
                rel_path = str(row["relative_path"])
                depth = int(row["depth"])
                op = str(row["operation_type"])
                is_mut_int = int(row["is_mutable"])

                if bool(int(row["archived"])):
                    archived_hash = str(row["archived_hash"])
                    restore_ro = bool(int(row["restore_readonly"]))
                    arc_file = arc_dir / root_id / Path(rel_path)
                    root_path = all_roots[root_id]
                    target = root_path / Path(rel_path)
                    assert_no_reparse_points(arc_dir, arc_file)
                    assert_no_reparse_points(root_path, target)
                    if get_file_attributes(arc_file) is None:
                        raise DriftError(
                            f"Archive backup missing for {canonical_id!r}: {arc_file}",
                            root_id=root_id,
                            relative_path=rel_path,
                            expected_hash=archived_hash,
                            actual_hash=None,
                            owner_mod_id=canonical_id,
                        )
                    actual_arc_hash = hash_file_checked(
                        arc_file, is_cancelled=is_cancelled
                    )
                    if actual_arc_hash != archived_hash:
                        raise DriftError(
                            f"Archive backup hash mismatch for {canonical_id!r}: "
                            f"expected {archived_hash}, got {actual_arc_hash}.",
                            root_id=root_id,
                            relative_path=rel_path,
                            expected_hash=archived_hash,
                            actual_hash=actual_arc_hash,
                            owner_mod_id=canonical_id,
                        )
                    ensure_parent_dirs_safe(root_path, target)
                    tmp = make_sibling_temp_path(target)
                    with db.transaction() as conn:
                        conn.execute(
                            "INSERT INTO transaction_intent "
                            "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, "
                            "relative_path, operation_type, primitive, source_path, destination_path, "
                            "surviving_link_path, temp_path, file_hash, is_mutable, set_readonly, restore_readonly) "
                            "VALUES (1, ?, 'disable', 'restore', ?, ?, ?, ?, ?, 'move', ?, ?, NULL, ?, ?, ?, ?, 0);",
                            (
                                canonical_id,
                                norm_key,
                                depth,
                                root_id,
                                rel_path,
                                op,
                                str(arc_file),
                                str(target),
                                str(tmp),
                                archived_hash,
                                is_mut_int,
                                int(restore_ro),
                            ),
                        )
                    move_file_with_hash(
                        arc_file,
                        target,
                        temp_path=tmp,
                        set_dest_readonly=restore_ro,
                        is_cancelled=is_cancelled,
                    )
                    prune_empty_dirs(arc_file.parent, store_dir / "archive")
                    with db.transaction() as conn:
                        conn.execute(
                            "UPDATE stack_entries SET stage = 'restored' "
                            "WHERE mod_id = ? AND normalized_key = ?;",
                            (canonical_id, norm_key),
                        )
                        db.invalidate_cache_keys((norm_key,))
                        conn.execute("DELETE FROM transaction_intent WHERE id = 1;")

                completed += 1
                if on_progress is not None:
                    on_progress(
                        ProgressEvent(
                            mod_id=canonical_id,
                            action="disable",
                            completed_files=completed,
                            total_files=total_files,
                            completed_bytes=0,
                            total_bytes=0,
                            current_path=f"{root_id}/{rel_path}",
                        )
                    )

            all_keys = [str(r["normalized_key"]) for r in rows]
            with db.transaction() as conn:
                conn.execute(
                    "DELETE FROM stack_entries WHERE mod_id = ?;", (canonical_id,)
                )
                conn.execute(
                    "UPDATE mods SET status = ?, order_index = NULL WHERE mod_id = ?;",
                    (ModStatus.DISABLED.value, canonical_id),
                )
                db.invalidate_cache_keys(all_keys)

            if get_file_attributes(arc_dir) is not None:
                prune_empty_dirs(arc_dir, store_dir / "archive")

        except BaseException:
            try:
                with db.transaction() as conn:
                    conn.execute(
                        "UPDATE mods SET status = ? WHERE mod_id = ?;",
                        (ModStatus.DISABLING_ROLLBACK.value, canonical_id),
                    )
                recover_stage1_intent(db, store_dir, all_roots)
                run_disable_rollback_waves(
                    db,
                    store_dir,
                    all_roots,
                    canonical_id,
                    dev_mode=dev_mode,
                )
            except BaseException as rb_exc:
                raise RecoveryRequiredError(
                    f"Inline rollback after failed disable of {canonical_id!r} failed: {rb_exc}",
                    mod_id=canonical_id,
                ) from rb_exc
            raise

        return get_mod_record(db, store_dir, canonical_id)


def import_mod(
    db: ModStackDB,
    store_dir: Path,
    source_directory: Path,
    *,
    ingest_mode: Literal["copy", "move"] = "copy",
    on_progress: ProgressCallback | None = None,
    is_cancelled: CancelCallback | None = None,
) -> ModRecord:
    """Validate and ingest a Template-1 mod directory into ``library/<mod_id>/``."""
    if ingest_mode not in ("copy", "move"):
        raise ValueError(
            f"Invalid ingest_mode {ingest_mode!r}; expected 'copy' or 'move'."
        )
    src_dir = canonicalize_directory(source_directory)
    if is_path_within(src_dir, store_dir) or is_path_within(store_dir, src_dir):
        raise ModStackError(
            f"Import source directory {src_dir} cannot overlap store directory {store_dir}."
        )
    manifest_path = src_dir / "manifest.json"
    assert_no_reparse_points(src_dir, manifest_path)
    if probe_file_state(manifest_path) != "regular":
        raise ManifestValidationError(
            f"Source directory missing regular manifest.json: {src_dir}"
        )
    manifest = ModManifest.load(manifest_path)

    with StoreLock(store_dir):
        require_no_pending_recovery(db)
        existing = db.connection.execute(
            "SELECT mod_id FROM mods WHERE mod_id = ?;", (manifest.mod_id,)
        ).fetchone()
        if existing is not None:
            raise ModStackError(
                f"Mod {manifest.mod_id!r} is already registered "
                f"(case-insensitive match: {existing['mod_id']!r})."
            )

        dest_dir = library_dir(store_dir, manifest.mod_id)
        if get_file_attributes(dest_dir) is not None:
            raise ModStackError(
                f"Library directory already exists for {manifest.mod_id!r}: {dest_dir}"
            )

        deploy_entries = [
            e for e in manifest.entries if e.operation_type == FileOperationType.DEPLOY
        ]
        for entry in deploy_entries:
            if is_cancelled is not None and is_cancelled():
                raise ModStackCancelledError("Import cancelled during validation.")
            src_file = src_dir / entry.root_id / Path(entry.relative_path)
            assert_no_reparse_points(src_dir, src_file)
            if probe_file_state(src_file) != "regular":
                raise DriftError(
                    f"Missing payload in source directory for {entry.path_key!r}: {src_file}",
                    root_id=entry.root_id,
                    relative_path=entry.relative_path,
                    expected_hash=entry.expected,
                    actual_hash=None,
                    owner_mod_id=manifest.mod_id,
                )
            actual = hash_file_checked(src_file, is_cancelled=is_cancelled)
            if actual != entry.expected:
                raise DriftError(
                    f"Payload hash mismatch in source directory for {entry.path_key!r}: "
                    f"expected {entry.expected}, got {actual}.",
                    root_id=entry.root_id,
                    relative_path=entry.relative_path,
                    expected_hash=entry.expected,
                    actual_hash=actual,
                    owner_mod_id=manifest.mod_id,
                )

        ensure_dir_exists(dest_dir)
        moved_pairs: list[tuple[Path, Path]] = []
        completed = 0
        total = len(deploy_entries)
        try:
            for entry in deploy_entries:
                if is_cancelled is not None and is_cancelled():
                    raise ModStackCancelledError("Import cancelled during transfer.")
                src_file = src_dir / entry.root_id / Path(entry.relative_path)
                dst_file = dest_dir / entry.root_id / Path(entry.relative_path)
                ensure_parent_dirs_safe(dest_dir, dst_file)
                dest_ro = not entry.mutable
                if ingest_mode == "copy":
                    try:
                        stream_copy_with_hash(
                            src_file,
                            dst_file,
                            set_dest_readonly=dest_ro,
                            expected_hash=entry.expected,
                            is_cancelled=is_cancelled,
                        )
                    except DriftError as exc:
                        raise DriftError(
                            f"Source payload changed during import copy for {entry.path_key!r}: "
                            f"expected {entry.expected}, got {exc.actual_hash}.",
                            root_id=entry.root_id,
                            relative_path=entry.relative_path,
                            expected_hash=entry.expected,
                            actual_hash=exc.actual_hash,
                            owner_mod_id=manifest.mod_id,
                        ) from exc
                else:
                    try:
                        move_file_with_hash(
                            src_file,
                            dst_file,
                            set_dest_readonly=dest_ro,
                            expected_hash=entry.expected,
                            is_cancelled=is_cancelled,
                        )
                    except DriftError as exc:
                        raise DriftError(
                            f"Source payload changed during import move for {entry.path_key!r}: "
                            f"expected {entry.expected}, got {exc.actual_hash}.",
                            root_id=entry.root_id,
                            relative_path=entry.relative_path,
                            expected_hash=entry.expected,
                            actual_hash=exc.actual_hash,
                            owner_mod_id=manifest.mod_id,
                        ) from exc
                    moved_pairs.append((src_file, dst_file))
                completed += 1
                if on_progress is not None:
                    on_progress(
                        ProgressEvent(
                            mod_id=manifest.mod_id,
                            action="import",
                            completed_files=completed,
                            total_files=total,
                            completed_bytes=0,
                            total_bytes=0,
                            current_path=entry.path_key,
                        )
                    )

            manifest.save(dest_dir / "manifest.json")

            with db.transaction() as conn:
                conn.execute(
                    "INSERT INTO mods "
                    "(mod_id, status, order_index, origin, has_payload, development_mode) "
                    "VALUES (?, ?, NULL, ?, 1, 0);",
                    (
                        manifest.mod_id,
                        ModStatus.DISABLED.value,
                        ModOrigin.MANAGED.value,
                    ),
                )
                for req in manifest.requires_mods:
                    conn.execute(
                        "INSERT INTO mod_dependencies (mod_id, required_mod_id) VALUES (?, ?);",
                        (manifest.mod_id, req),
                    )
        except BaseException:
            for orig_src, moved_dst in reversed(moved_pairs):
                if get_file_attributes(moved_dst) is not None:
                    try:
                        ensure_parent_dirs_safe(src_dir, orig_src)
                        move_file_with_hash(
                            moved_dst, orig_src, set_dest_readonly=False
                        )
                    except (
                        OSError,
                        ModStackError,
                    ):  # pragma: no cover - best-effort restore
                        pass
            remove_tree_safe(dest_dir)
            raise

        return get_mod_record(db, store_dir, manifest.mod_id)


def remove_mod(
    db: ModStackDB,
    store_dir: Path,
    mod_id: str,
    *,
    delete_revisions: bool = False,
) -> None:
    """Remove a disabled mod from ``library/<mod_id>/`` and ``modstack.db``."""
    with StoreLock(store_dir):
        require_no_pending_recovery(db)
        row = resolve_mod_row(db, mod_id)
        canonical_id = str(row["mod_id"])
        status = ModStatus(str(row["status"]))
        if status != ModStatus.DISABLED:
            raise ModStackError(
                f"Cannot remove mod {canonical_id!r} while status is {status.value!r}; disable it first."
            )

        remove_tree_safe(library_dir(store_dir, canonical_id))
        if delete_revisions:
            remove_tree_safe(revisions_dir(store_dir, canonical_id))

        with db.transaction() as conn:
            conn.execute("DELETE FROM mods WHERE mod_id = ?;", (canonical_id,))
            if delete_revisions:
                conn.execute("DELETE FROM revisions WHERE mod_id = ?;", (canonical_id,))


__all__ = [
    "disable_mod",
    "enable_mod",
    "import_mod",
    "remove_mod",
    "validate_and_apply_preflight_drifts",
]
