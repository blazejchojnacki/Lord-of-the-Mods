"""
@file src/lotm/modstack/reload.py
@brief Transactional in-place developer-mode mod reload planning, execution, staging, and rollback.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
import sqlite3
import uuid
from collections.abc import Mapping
from pathlib import Path

from .database import ModStackDB
from .exceptions import (
    DependencyLockError,
    DevelopmentModeError,
    DriftError,
    ManifestValidationError,
    ModStackCancelledError,
    ModStackError,
    RecoveryRequiredError,
    RequirementError,
    TransferPolicyError,
)
from .filesystem import (
    _FILE_ATTRIBUTE_DIRECTORY,
    _FILE_ATTRIBUTE_REPARSE_POINT,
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
)
from .models import (
    CancelCallback,
    DriftRecord,
    DriftResolution,
    FileOperationType,
    ManifestEntry,
    ModManifest,
    ModStatus,
    PlannedAction,
    ProgressCallback,
    ProgressEvent,
    ProjectedFile,
    ReloadSummary,
    TransactionPlan,
    TransferMode,
)
from .paths import (
    canonicalize_directory,
    is_path_within,
    normalize_path_key,
    split_and_validate_path_key,
    to_display_path,
    to_extended_path,
    validate_root_id,
)
from .planning import projected_files
from .recovery import (
    journaled_reload_unlink,
    probe_file_state,
    recover_stage1_intent,
    remove_empty_tree,
    run_reload_rollback,
)
from .store_ops import (
    active_require_map,
    archive_dir,
    archive_to_revisions,
    assert_no_running_game,
    ensure_dir_exists,
    get_locks,
    get_manifest,
    library_dir,
    next_path_depth,
    read_hash_with_optional_cache,
    remove_tree_safe,
    require_no_pending_recovery,
    resolve_mod_row,
    resolve_transfer_mode,
    running_game_check,
    save_manifest_clearing_ro,
)
from .transactions import validate_and_apply_preflight_drifts


def _scan_reload_source_directory(
    src_dir: Path,
    *,
    mod_id: str,
) -> dict[str, tuple[str, str, Path, str]]:
    """
    Scan ``<src_dir>/<root_id>/...`` for regular payload files, ignoring top-level ``manifest.json``.

    Returns ``{normalized_key: (root_id, relative_posix, display_path, xxh3_64_hash)}``.
    """
    scanned: dict[str, tuple[str, str, Path, str]] = {}
    with os.scandir(to_extended_path(src_dir)) as it:
        top_entries = sorted(it, key=lambda e: e.name.lower())

    for top in top_entries:
        child = src_dir / top.name
        child_attrs = get_file_attributes(child)
        if child_attrs is None:  # pragma: no cover - concurrent delete
            continue
        if (child_attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0:
            raise ModStackError(
                f"Reparse point (symlink/junction) forbidden in reload source: {child}"
            )
        if (child_attrs & _FILE_ATTRIBUTE_DIRECTORY) == 0:
            if top.name.lower() == "manifest.json":
                continue
            raise ManifestValidationError(
                f"Unexpected top-level file {top.name!r} in reload source {src_dir}; "
                "place payloads inside '<root_id>/' subdirectories.",
                mod_id=mod_id,
            )
        root_id = validate_root_id(top.name, mod_id=mod_id)
        stack: list[tuple[Path, str]] = [(child, "")]
        while stack:
            cur_dir, rel_prefix = stack.pop()
            with os.scandir(to_extended_path(cur_dir)) as sub_it:
                sub_entries = list(sub_it)
            for sub in sub_entries:
                sub_path = cur_dir / sub.name
                sub_attrs = get_file_attributes(sub_path)
                if sub_attrs is None:  # pragma: no cover - concurrent delete
                    continue
                if (sub_attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0:
                    raise ModStackError(
                        f"Reparse point (symlink/junction) forbidden in reload source: {sub_path}"
                    )
                rel_posix = f"{rel_prefix}/{sub.name}" if rel_prefix else sub.name
                if (sub_attrs & _FILE_ATTRIBUTE_DIRECTORY) != 0:
                    stack.append((sub_path, rel_posix))
                else:
                    path_key = f"{root_id}/{rel_posix}"
                    split_and_validate_path_key(path_key, mod_id=mod_id)
                    nk = normalize_path_key(path_key)
                    digest = hash_file_checked(sub_path)
                    scanned[nk] = (
                        root_id,
                        rel_posix,
                        to_display_path(sub_path),
                        digest,
                    )
    return scanned


def plan_reload_internal(
    db: ModStackDB,
    store_dir: Path,
    mod_id: str,
    *,
    source_directory: Path | None = None,
    check_running_game: bool = True,
) -> tuple[
    TransactionPlan,
    ModManifest,
    Path,
    bool,
    dict[str, sqlite3.Row],
    dict[str, tuple[str, str, Path, str]],
    list[str],
    list[str],
    list[str],
    list[str],
    dict[str, str | None],
    dict[str, Path],
]:
    """Compute a validated read-only dry-run plan for in-place developer-mode ``reload(mod_id)``."""
    require_no_pending_recovery(db)
    mod_row = resolve_mod_row(db, mod_id)
    canonical_id = str(mod_row["mod_id"])
    status = ModStatus(str(mod_row["status"]))
    if status != ModStatus.ENABLED:
        raise ModStackError(
            f"Mod {canonical_id!r} cannot be reloaded from status {status.value!r}."
        )
    if not bool(int(mod_row["has_payload"])):
        raise TransferPolicyError(
            f"Snapshot-only mod {canonical_id!r} cannot be reloaded while has_payload=0; "
            "run materialize_payloads() first.",
            requested_mode="reload",
        )
    if not bool(int(mod_row["development_mode"])):
        active_dev = db.connection.execute(
            "SELECT mod_id FROM mods WHERE development_mode = 1;"
        ).fetchone()
        raise DevelopmentModeError(
            f"Mod {canonical_id!r} must be in development mode to reload.",
            mod_id=canonical_id,
            active_development_mod_id=str(active_dev["mod_id"])
            if active_dev is not None
            else None,
        )

    lib_dir = canonicalize_directory(library_dir(store_dir, canonical_id))
    external_source = source_directory is not None
    if source_directory is not None:
        src_dir = canonicalize_directory(source_directory)
        if is_path_within(src_dir, store_dir) or is_path_within(store_dir, src_dir):
            raise ModStackError(
                f"External reload source {src_dir} cannot overlap store directory {store_dir}."
            )
    else:
        src_dir = lib_dir

    old_manifest = get_manifest(db, store_dir, canonical_id)
    old_rows = db.connection.execute(
        "SELECT * FROM stack_entries WHERE mod_id = ? ORDER BY normalized_key;",
        (canonical_id,),
    ).fetchall()

    old_deploy_by_key: dict[str, sqlite3.Row] = {}
    preserved_non_deploy: dict[str, sqlite3.Row] = {}
    for r in old_rows:
        nk = str(r["normalized_key"])
        if str(r["operation_type"]) == FileOperationType.DEPLOY.value:
            old_deploy_by_key[nk] = r
        else:
            preserved_non_deploy[nk] = r

    if not external_source and any(
        r["transfer_used"] == TransferMode.MOVE.value
        for r in old_deploy_by_key.values()
    ):
        raise TransferPolicyError(
            f"Cannot reload {canonical_id!r} from library/ when move-deployed entries exist; "
            "provide an explicit source_directory instead.",
            requested_mode=TransferMode.MOVE.value,
        )

    scanned_files = _scan_reload_source_directory(src_dir, mod_id=canonical_id)
    if (
        not scanned_files
        and not preserved_non_deploy
        and not old_manifest.requires_mods
    ):
        raise ManifestValidationError(
            f"Reload source {src_dir} contains no payload files and mod {canonical_id!r} "
            "has no preserved REMOVE/REQUIRE or requires_mods entries.",
            mod_id=canonical_id,
        )

    for nk, (rid, rel, _, _) in scanned_files.items():
        if nk in preserved_non_deploy:
            raise ManifestValidationError(
                f"Reload file {rid}/{rel!r} collides with preserved "
                f"{preserved_non_deploy[nk]['operation_type']} entry in {canonical_id!r}.",
                mod_id=canonical_id,
                path_key=f"{rid}/{rel}",
            )

    added: list[str] = []
    updated: list[str] = []
    removed: list[str] = []
    unchanged: list[str] = []

    for nk in sorted(set(old_deploy_by_key) | set(scanned_files)):
        old_row = old_deploy_by_key.get(nk)
        scan_item = scanned_files.get(nk)
        if old_row is None and scan_item is not None:
            added.append(nk)
        elif old_row is not None and scan_item is None:
            removed.append(nk)
        else:
            assert old_row is not None and scan_item is not None
            _, new_rel, _, new_hash = scan_item
            old_rel = str(old_row["relative_path"])
            old_exp = str(old_row["expected_hash"])
            if new_hash == old_exp and new_rel == old_rel:
                unchanged.append(nk)
            else:
                updated.append(nk)

    blocking_mods = list(get_locks(db, canonical_id))
    all_roots = db.get_roots()
    active_reqs = active_require_map(db, exclude_mod_id=canonical_id)
    old_manifest_entries = {e.normalized_key: e for e in old_manifest.entries}

    actions: list[PlannedAction] = []
    drifts: list[DriftRecord] = []
    observed_add_hashes: dict[str, str | None] = {}
    touched_roots: dict[str, Path] = {}

    # Inspect removed DEPLOY entries
    for nk in removed:
        old_row = old_deploy_by_key[nk]
        rid = str(old_row["root_id"])
        rel = str(old_row["relative_path"])
        exp = str(old_row["expected_hash"])
        is_mut = bool(int(old_row["is_mutable"]))
        archived = bool(int(old_row["archived"]))
        root_path = all_roots[rid]
        touched_roots[rid] = root_path
        target = root_path / Path(rel)
        assert_no_reparse_points(root_path, target)

        actual = (
            read_hash_with_optional_cache(db, target, nk, full_hash=False)
            if probe_file_state(target) == "regular"
            else None
        )
        if actual != exp:
            drifts.append(DriftRecord(rid, rel, exp, actual, canonical_id, is_mut))

        resulting_hash = str(old_row["archived_hash"]) if archived else None
        for req_owner, req_hash in active_reqs.get(nk, ()):
            if req_hash is None and resulting_hash is not None:
                raise RequirementError(
                    f"Cannot remove {rid}/{rel!r} in reload: restoring backup violates "
                    f"active absent REQUIRE held by {req_owner!r}.",
                    mod_id=canonical_id,
                    root_id=rid,
                    relative_path=rel,
                    required_hash=None,
                    actual_hash=resulting_hash,
                    blocking_mod_id=req_owner,
                )
            if req_hash == "*" and resulting_hash is None:
                raise RequirementError(
                    f"Cannot remove {rid}/{rel!r} in reload: removing file violates "
                    f"active '*' REQUIRE held by {req_owner!r}.",
                    mod_id=canonical_id,
                    root_id=rid,
                    relative_path=rel,
                    required_hash="*",
                    actual_hash=None,
                    blocking_mod_id=req_owner,
                )
            if req_hash not in (None, "*") and resulting_hash != req_hash:
                raise RequirementError(
                    f"Cannot remove {rid}/{rel!r} in reload: resulting hash {resulting_hash!r} "
                    f"violates active REQUIRE ({req_hash!r}) held by {req_owner!r}.",
                    mod_id=canonical_id,
                    root_id=rid,
                    relative_path=rel,
                    required_hash=req_hash,
                    actual_hash=resulting_hash,
                    blocking_mod_id=req_owner,
                )

        actions.append(
            PlannedAction(
                operation_type=FileOperationType.REMOVE,
                root_id=rid,
                relative_path=rel,
                transfer_mode=TransferMode(str(old_row["transfer_used"]))
                if old_row["transfer_used"]
                else None,
                required_hash=str(old_row["required_hash"])
                if old_row["required_hash"] is not None
                else None,
                expected_hash=None,
                is_mutable=is_mut,
                archive_needed=archived,
            )
        )

    # Inspect updated DEPLOY entries
    for nk in updated:
        old_row = old_deploy_by_key[nk]
        rid, new_rel, src_file, new_hash = scanned_files[nk]
        old_rel = str(old_row["relative_path"])
        old_exp = str(old_row["expected_hash"])
        is_mut = bool(int(old_row["is_mutable"]))
        t_used = old_row["transfer_used"]
        root_path = all_roots[rid]
        touched_roots[rid] = root_path
        old_target = root_path / Path(old_rel)
        new_target = root_path / Path(new_rel)
        assert_no_reparse_points(root_path, old_target)
        assert_no_reparse_points(root_path, new_target)

        for req_owner, req_hash in active_reqs.get(nk, ()):
            if req_hash is None or (req_hash != "*" and new_hash != req_hash):
                raise RequirementError(
                    f"Cannot update {rid}/{new_rel!r} in reload: violates active REQUIRE "
                    f"({req_hash!r}) held by {req_owner!r}.",
                    mod_id=canonical_id,
                    root_id=rid,
                    relative_path=new_rel,
                    required_hash=req_hash,
                    actual_hash=new_hash,
                    blocking_mod_id=req_owner,
                )

        t_state = probe_file_state(old_target)
        if t_state == "non_regular":
            raise ModStackError(
                f"Target path is a directory or reparse point, cannot reload: {old_target}"
            )
        same_inode_internal = (
            not external_source
            and t_state == "regular"
            and t_used == TransferMode.HARDLINK.value
            and get_file_identity(old_target)[3:5] == get_file_identity(src_file)[3:5]
        )
        if not same_inode_internal:
            actual_t = (
                read_hash_with_optional_cache(db, old_target, nk, full_hash=False)
                if t_state == "regular"
                else None
            )
            if actual_t != old_exp:
                drifts.append(
                    DriftRecord(rid, old_rel, old_exp, actual_t, canonical_id, is_mut)
                )

        old_m_entry = old_manifest_entries.get(nk)
        entry_req = old_m_entry.required if old_m_entry is not None else "?"
        new_entry_obj = ManifestEntry(
            root_id=rid,
            relative_path=new_rel,
            required=entry_req,
            expected=new_hash,
            mutable=is_mut,
        )
        t_mode = resolve_transfer_mode(
            db, new_entry_obj, old_manifest, None, root_path, lib_dir
        )
        actions.append(
            PlannedAction(
                operation_type=FileOperationType.DEPLOY,
                root_id=rid,
                relative_path=new_rel,
                transfer_mode=t_mode,
                required_hash=entry_req,
                expected_hash=new_hash,
                is_mutable=is_mut,
                archive_needed=False,
            )
        )

    # Inspect added DEPLOY entries
    for nk in added:
        rid, rel, _, new_hash = scanned_files[nk]
        if rid not in all_roots:
            raise ModStackError(
                f"Reload source for {canonical_id!r} references unregistered root {rid!r}."
            )
        root_path = all_roots[rid]
        touched_roots[rid] = root_path
        target = root_path / Path(rel)
        if is_path_within(target, store_dir):
            raise ManifestValidationError(
                f"Reload file {rid}/{rel!r} targets protected ModStack store directory.",
                mod_id=canonical_id,
                path_key=f"{rid}/{rel}",
            )
        assert_no_reparse_points(root_path, target)

        for req_owner, req_hash in active_reqs.get(nk, ()):
            if req_hash is None or (req_hash != "*" and new_hash != req_hash):
                raise RequirementError(
                    f"Cannot add {rid}/{rel!r} in reload: violates active REQUIRE "
                    f"({req_hash!r}) held by {req_owner!r}.",
                    mod_id=canonical_id,
                    root_id=rid,
                    relative_path=rel,
                    required_hash=req_hash,
                    actual_hash=new_hash,
                    blocking_mod_id=req_owner,
                )

        t_state = probe_file_state(target)
        if t_state == "non_regular":
            raise ModStackError(
                f"Target path is a directory or reparse point, cannot reload: {target}"
            )
        obs_hash = (
            read_hash_with_optional_cache(db, target, nk, full_hash=False)
            if t_state == "regular"
            else None
        )
        observed_add_hashes[nk] = obs_hash
        req_val: str | None = "?" if obs_hash is not None else None
        new_entry_obj = ManifestEntry(
            root_id=rid,
            relative_path=rel,
            required=req_val,
            expected=new_hash,
            mutable=False,
        )
        t_mode = resolve_transfer_mode(
            db, new_entry_obj, old_manifest, None, root_path, lib_dir
        )
        actions.append(
            PlannedAction(
                operation_type=FileOperationType.DEPLOY,
                root_id=rid,
                relative_path=rel,
                transfer_mode=t_mode,
                required_hash=req_val,
                expected_hash=new_hash,
                is_mutable=False,
                archive_needed=obs_hash is not None,
            )
        )

    # Build projected_files across touched roots
    projected_map: dict[str, ProjectedFile] = {}
    for rid in sorted(touched_roots):
        for pf in projected_files(db, store_dir, rid):
            projected_map[normalize_path_key(f"{pf.root_id}/{pf.relative_path}")] = pf

    for nk in removed:
        old_row = old_deploy_by_key[nk]
        rid = str(old_row["root_id"])
        rel = str(old_row["relative_path"])
        if bool(int(old_row["archived"])):
            lower = db.connection.execute(
                "SELECT mod_id, operation_type FROM stack_entries "
                "WHERE normalized_key = ? AND depth < ? AND operation_type != 'require' "
                "ORDER BY depth DESC LIMIT 1;",
                (nk, int(old_row["depth"])),
            ).fetchone()
            owner_id = (
                str(lower["mod_id"])
                if lower is not None
                and str(lower["operation_type"]) == FileOperationType.DEPLOY.value
                else None
            )
            arc_file = archive_dir(store_dir, canonical_id) / rid / Path(rel)
            projected_map[nk] = ProjectedFile(
                root_id=rid,
                relative_path=rel,
                filesystem_path=to_display_path(arc_file),
                owner_mod_id=owner_id,
                expected_hash=str(old_row["archived_hash"]),
            )
        else:
            projected_map.pop(nk, None)

    for nk in updated + added:
        rid, rel, src_file, new_hash = scanned_files[nk]
        projected_map[nk] = ProjectedFile(
            root_id=rid,
            relative_path=rel,
            filesystem_path=src_file,
            owner_mod_id=canonical_id,
            expected_hash=new_hash,
        )

    proc_matches, proc_warnings = running_game_check(
        touched_roots, enabled=check_running_game
    )
    warnings = list(proc_warnings)
    for pid, exe, rid in proc_matches:
        warnings.append(f"Running process (pid={pid}) detected in root {rid!r}: {exe}")

    plan = TransactionPlan(
        action="reload",
        mod_id=canonical_id,
        actions=tuple(actions),
        requirements=tuple(
            e
            for e in old_manifest.entries
            if e.operation_type == FileOperationType.REQUIRE
        ),
        projected_files=tuple(projected_map[k] for k in sorted(projected_map)),
        blocking_mods=tuple(sorted(blocking_mods, key=str.lower)),
        drift_records=tuple(drifts),
        warnings=tuple(warnings),
    )
    return (
        plan,
        old_manifest,
        src_dir,
        external_source,
        old_deploy_by_key,
        scanned_files,
        added,
        updated,
        removed,
        unchanged,
        observed_add_hashes,
        touched_roots,
    )


def _stage_file_with_intent(
    db: ModStackDB,
    *,
    mod_id: str,
    wave: str,
    norm_key: str,
    depth: int,
    root_id: str,
    rel_path: str,
    op_type: str,
    src_path: Path,
    dst_path: Path,
    is_mutable: int,
    is_cancelled: CancelCallback | None,
) -> None:
    """Move ``src_path`` into reload staging guarded by a ``transaction_intent`` row."""
    obs_hash = hash_file_checked(src_path, is_cancelled=is_cancelled)
    tmp = make_sibling_temp_path(dst_path)
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO transaction_intent "
            "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, "
            "relative_path, operation_type, primitive, source_path, destination_path, "
            "surviving_link_path, temp_path, file_hash, is_mutable, set_readonly, restore_readonly) "
            "VALUES (1, ?, 'reload', ?, ?, ?, ?, ?, ?, 'move', ?, ?, NULL, ?, ?, ?, 0, 0);",
            (
                mod_id,
                wave,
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
            ),
        )
    move_file_with_hash(
        src_path,
        dst_path,
        temp_path=tmp,
        set_dest_readonly=False,
        is_cancelled=is_cancelled,
    )
    col_map = {
        "reload_stage_target": "staged_old_target",
        "reload_stage_lib": "staged_old_library",
        "reload_stage_archive": "staged_old_archive",
    }
    col = col_map[wave]
    with db.transaction() as conn:
        conn.execute(
            f"UPDATE reload_backup SET {col} = 1 WHERE normalized_key = ?;",
            (norm_key,),
        )
        db.invalidate_cache_keys((norm_key,))
        conn.execute("DELETE FROM transaction_intent WHERE id = 1;")


def _journaled_copy_with_verify(
    db: ModStackDB,
    *,
    mod_id: str,
    wave: str,
    norm_key: str,
    depth: int,
    root_id: str,
    rel_path: str,
    src_path: Path,
    dst_path: Path,
    expected_hash: str,
    is_mutable: int,
    is_cancelled: CancelCallback | None,
    mark_add_lib: bool = False,
) -> None:
    """Copy ``src_path`` to ``dst_path`` under ``transaction_intent`` and verify TOCTOU hash."""
    tmp = make_sibling_temp_path(dst_path)
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO transaction_intent "
            "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, "
            "relative_path, operation_type, primitive, source_path, destination_path, "
            "surviving_link_path, temp_path, file_hash, is_mutable, set_readonly, restore_readonly) "
            "VALUES (1, ?, 'reload', ?, ?, ?, ?, ?, 'deploy', 'copy', ?, ?, NULL, ?, ?, ?, 0, 0);",
            (
                mod_id,
                wave,
                norm_key,
                depth,
                root_id,
                rel_path,
                str(src_path),
                str(dst_path),
                str(tmp),
                expected_hash,
                is_mutable,
            ),
        )
    try:
        stream_copy_with_hash(
            src_path,
            dst_path,
            temp_path=tmp,
            set_dest_readonly=False,
            expected_hash=expected_hash,
            is_cancelled=is_cancelled,
        )
    except DriftError as exc:
        with db.transaction() as conn:
            conn.execute("DELETE FROM transaction_intent WHERE id = 1;")
        raise DriftError(
            f"Reload payload changed during copy for {root_id}/{rel_path!r}: "
            f"expected {expected_hash}, got {exc.actual_hash}.",
            root_id=root_id,
            relative_path=rel_path,
            expected_hash=expected_hash,
            actual_hash=exc.actual_hash,
            owner_mod_id=mod_id,
        ) from exc
    with db.transaction() as conn:
        if mark_add_lib:
            conn.execute(
                "UPDATE reload_backup SET staged_old_library = 1 WHERE normalized_key = ?;",
                (norm_key,),
            )
        db.invalidate_cache_keys((norm_key,))
        conn.execute("DELETE FROM transaction_intent WHERE id = 1;")


def _journaled_place_deploy(
    db: ModStackDB,
    *,
    mod_id: str,
    norm_key: str,
    depth: int,
    root_id: str,
    rel_path: str,
    mode: TransferMode,
    lib_file: Path,
    target: Path,
    expected_hash: str,
    is_mutable: int,
    is_cancelled: CancelCallback | None,
    mark_add_target: bool = False,
) -> None:
    """Place a dev-mode DEPLOY payload at ``target`` under ``transaction_intent``."""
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
            "VALUES (1, ?, 'reload', 'place', ?, ?, ?, ?, 'deploy', ?, ?, ?, NULL, ?, ?, ?, 0, 0);",
            (
                mod_id,
                norm_key,
                depth,
                root_id,
                rel_path,
                mode.value,
                str(lib_file),
                str(target),
                str(place_tmp) if place_tmp is not None else None,
                expected_hash,
                is_mutable,
            ),
        )
    if mode == TransferMode.HARDLINK:
        create_hardlink(lib_file, target, set_dest_readonly=False)
    elif mode == TransferMode.COPY:
        try:
            stream_copy_with_hash(
                lib_file,
                target,
                temp_path=place_tmp,
                set_dest_readonly=False,
                expected_hash=expected_hash,
                is_cancelled=is_cancelled,
            )
        except DriftError as exc:
            with db.transaction() as conn:
                conn.execute("DELETE FROM transaction_intent WHERE id = 1;")
            raise DriftError(
                f"Library payload changed during reload copy for {root_id}/{rel_path!r}: "
                f"expected {expected_hash}, got {exc.actual_hash}.",
                root_id=root_id,
                relative_path=rel_path,
                expected_hash=expected_hash,
                actual_hash=exc.actual_hash,
                owner_mod_id=mod_id,
            ) from exc
    else:
        try:
            move_file_with_hash(
                lib_file,
                target,
                temp_path=place_tmp,
                set_dest_readonly=False,
                expected_hash=expected_hash,
                is_cancelled=is_cancelled,
            )
        except DriftError as exc:
            with db.transaction() as conn:
                conn.execute("DELETE FROM transaction_intent WHERE id = 1;")
            raise DriftError(
                f"Library payload changed during reload move for {root_id}/{rel_path!r}: "
                f"expected {expected_hash}, got {exc.actual_hash}.",
                root_id=root_id,
                relative_path=rel_path,
                expected_hash=expected_hash,
                actual_hash=exc.actual_hash,
                owner_mod_id=mod_id,
            ) from exc

    with db.transaction() as conn:
        if mark_add_target:
            conn.execute(
                "UPDATE reload_backup SET staged_old_target = 1 WHERE normalized_key = ?;",
                (norm_key,),
            )
        conn.execute("DELETE FROM transaction_intent WHERE id = 1;")


def reload_mod(
    db: ModStackDB,
    store_dir: Path,
    mod_id: str,
    *,
    source_directory: Path | None = None,
    check_running_game: bool = True,
    drift_resolutions: Mapping[str, DriftResolution] | DriftResolution | None = None,
    on_progress: ProgressCallback | None = None,
    is_cancelled: CancelCallback | None = None,
) -> ReloadSummary:
    """Apply an in-place transactional reload of an active developer-mode mod."""
    with StoreLock(store_dir):
        (
            plan,
            old_manifest,
            _src_dir,
            external_source,
            old_deploy_by_key,
            scanned_files,
            added,
            updated,
            removed,
            unchanged,
            observed_add_hashes,
            touched_roots,
        ) = plan_reload_internal(
            db,
            store_dir,
            mod_id,
            source_directory=source_directory,
            check_running_game=check_running_game,
        )
        canonical_id = plan.mod_id
        if plan.blocking_mods:
            raise DependencyLockError(
                f"Cannot reload {canonical_id!r}: blocked by {', '.join(plan.blocking_mods)}.",
                mod_id=canonical_id,
                blocking_mods=plan.blocking_mods,
            )

        assert_no_running_game(touched_roots, enabled=check_running_game)

        if is_cancelled is not None and is_cancelled():
            raise ModStackCancelledError("Reload cancelled before transaction start.")

        all_roots = db.get_roots()
        lib_dir = canonicalize_directory(library_dir(store_dir, canonical_id))
        arc_dir = archive_dir(store_dir, canonical_id)
        staging_root = arc_dir / ".reload_staging"

        pre_save_expected = {
            nk: str(old_deploy_by_key[nk]["expected_hash"]) for nk in updated
        }
        archived_revs = validate_and_apply_preflight_drifts(
            db,
            store_dir,
            canonical_id,
            plan.drift_records,
            dev_mode=True,
            drift_resolutions=drift_resolutions,
            action_label="Reload",
            allow_library_discard=external_source,
        )

        # Refresh old_deploy_by_key and old_manifest after any pre-flight SAVE writes
        old_manifest = get_manifest(db, store_dir, canonical_id)
        old_manifest_entries = {e.normalized_key: e for e in old_manifest.entries}
        old_deploy_by_key = {
            str(r["normalized_key"]): r
            for r in db.connection.execute(
                "SELECT * FROM stack_entries WHERE mod_id = ? AND operation_type = 'deploy' "
                "ORDER BY normalized_key;",
                (canonical_id,),
            ).fetchall()
        }

        if not external_source and updated:
            still_updated: list[str] = []
            for nk in updated:
                new_exp = str(old_deploy_by_key[nk]["expected_hash"])
                if new_exp != pre_save_expected[nk]:
                    rid_u, new_rel_u, src_u, _old_scan_h = scanned_files[nk]
                    old_rel_u = str(old_deploy_by_key[nk]["relative_path"])
                    scanned_files[nk] = (rid_u, new_rel_u, src_u, new_exp)
                    if new_rel_u == old_rel_u:
                        unchanged.append(nk)
                        continue
                still_updated.append(nk)
            updated = still_updated

        if not added and not updated and not removed:
            return ReloadSummary(
                mod_id=canonical_id,
                updated=(),
                added=(),
                removed=(),
                unchanged_count=len(unchanged),
                archived_revisions=tuple(archived_revs),
            )

        ensure_dir_exists(staging_root)
        old_manifest.save(staging_root / "manifest.json")

        with db.transaction() as conn:
            conn.execute(
                "UPDATE mods SET status = ? WHERE mod_id = ?;",
                (ModStatus.RELOADING.value, canonical_id),
            )

        total_changes = len(removed) + len(updated) + len(added)
        completed = 0
        updated_keys_out: list[str] = []
        added_keys_out: list[str] = []
        removed_keys_out: list[str] = []
        new_added_required: dict[str, str | None] = {}
        batch_rev_id = uuid.uuid4().hex[:16]

        try:
            # Remove dropped DEPLOY entries
            for nk in removed:
                if is_cancelled is not None and is_cancelled():
                    raise ModStackCancelledError(
                        "Reload cancelled while removing entries."
                    )
                old_row = old_deploy_by_key[nk]
                rid = str(old_row["root_id"])
                rel = str(old_row["relative_path"])
                depth = int(old_row["depth"])
                old_mut = int(old_row["is_mutable"])
                old_archived = bool(int(old_row["archived"]))
                old_restore_ro = bool(int(old_row["restore_readonly"]))
                root_path = all_roots[rid]
                target = root_path / Path(rel)
                lib_file = lib_dir / rid / Path(rel)
                arc_file = arc_dir / rid / Path(rel)

                with db.transaction() as conn:
                    conn.execute(
                        "INSERT INTO reload_backup "
                        "(normalized_key, mod_id, reload_change, depth, root_id, relative_path, "
                        "old_operation_type, old_required_hash, old_expected_hash, old_archived_hash, "
                        "old_is_mutable, old_transfer_used, old_archived, old_restore_readonly) "
                        "VALUES (?, ?, 'remove', ?, ?, ?, 'deploy', ?, ?, ?, ?, ?, ?, ?);",
                        (
                            nk,
                            canonical_id,
                            depth,
                            rid,
                            rel,
                            old_row["required_hash"],
                            old_row["expected_hash"],
                            old_row["archived_hash"],
                            old_mut,
                            old_row["transfer_used"],
                            int(old_archived),
                            int(old_restore_ro),
                        ),
                    )

                if probe_file_state(target) == "regular":
                    if external_source:
                        rev = archive_to_revisions(
                            db,
                            store_dir,
                            canonical_id,
                            rid,
                            rel,
                            target,
                            reason="reload_overwrite",
                            revision_id=batch_rev_id,
                        )
                        if rev.revision_id not in archived_revs:
                            archived_revs.append(rev.revision_id)
                    stg_target = staging_root / "target" / rid / Path(rel)
                    ensure_parent_dirs_safe(staging_root, stg_target)
                    _stage_file_with_intent(
                        db,
                        mod_id=canonical_id,
                        wave="reload_stage_target",
                        norm_key=nk,
                        depth=depth,
                        root_id=rid,
                        rel_path=rel,
                        op_type="deploy",
                        src_path=target,
                        dst_path=stg_target,
                        is_mutable=old_mut,
                        is_cancelled=is_cancelled,
                    )
                    prune_empty_dirs(target.parent, root_path)

                if external_source and probe_file_state(lib_file) == "regular":
                    stg_lib = staging_root / "library" / rid / Path(rel)
                    ensure_parent_dirs_safe(staging_root, stg_lib)
                    _stage_file_with_intent(
                        db,
                        mod_id=canonical_id,
                        wave="reload_stage_lib",
                        norm_key=nk,
                        depth=depth,
                        root_id=rid,
                        rel_path=rel,
                        op_type="deploy",
                        src_path=lib_file,
                        dst_path=stg_lib,
                        is_mutable=old_mut,
                        is_cancelled=is_cancelled,
                    )
                    prune_empty_dirs(lib_file.parent, lib_dir)

                if old_archived:
                    archived_hash = str(old_row["archived_hash"])
                    if probe_file_state(arc_file) != "regular":
                        raise DriftError(
                            f"Archive backup missing during reload remove: {arc_file}",
                            root_id=rid,
                            relative_path=rel,
                            expected_hash=archived_hash,
                            actual_hash=None,
                            owner_mod_id=canonical_id,
                        )
                    actual_arc = hash_file_checked(arc_file, is_cancelled=is_cancelled)
                    if actual_arc != archived_hash:
                        raise DriftError(
                            f"Archive backup hash mismatch during reload remove: "
                            f"expected {archived_hash}, got {actual_arc}.",
                            root_id=rid,
                            relative_path=rel,
                            expected_hash=archived_hash,
                            actual_hash=actual_arc,
                            owner_mod_id=canonical_id,
                        )
                    stg_arc = staging_root / "archive" / rid / Path(rel)
                    ensure_parent_dirs_safe(staging_root, stg_arc)
                    stream_copy_with_hash(
                        arc_file,
                        stg_arc,
                        set_dest_readonly=False,
                        is_cancelled=is_cancelled,
                    )
                    with db.transaction() as conn:
                        conn.execute(
                            "UPDATE reload_backup SET staged_old_archive = 1 WHERE normalized_key = ?;",
                            (nk,),
                        )
                    ensure_parent_dirs_safe(root_path, target)
                    restore_tmp = make_sibling_temp_path(target)
                    with db.transaction() as conn:
                        conn.execute(
                            "INSERT INTO transaction_intent "
                            "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, "
                            "relative_path, operation_type, primitive, source_path, destination_path, "
                            "surviving_link_path, temp_path, file_hash, is_mutable, set_readonly, restore_readonly) "
                            "VALUES (1, ?, 'reload', 'restore', ?, ?, ?, ?, 'deploy', 'move', ?, ?, NULL, ?, ?, ?, ?, 0);",
                            (
                                canonical_id,
                                nk,
                                depth,
                                rid,
                                rel,
                                str(arc_file),
                                str(target),
                                str(restore_tmp),
                                archived_hash,
                                old_mut,
                                int(old_restore_ro),
                            ),
                        )
                    move_file_with_hash(
                        arc_file,
                        target,
                        temp_path=restore_tmp,
                        set_dest_readonly=old_restore_ro,
                        is_cancelled=is_cancelled,
                    )
                    prune_empty_dirs(arc_file.parent, store_dir / "archive")
                    with db.transaction() as conn:
                        conn.execute("DELETE FROM transaction_intent WHERE id = 1;")

                with db.transaction() as conn:
                    conn.execute(
                        "DELETE FROM stack_entries WHERE mod_id = ? AND normalized_key = ?;",
                        (canonical_id, nk),
                    )
                    db.invalidate_cache_keys((nk,))

                removed_keys_out.append(f"{rid}/{rel}")
                completed += 1
                if on_progress is not None:
                    on_progress(
                        ProgressEvent(
                            mod_id=canonical_id,
                            action="reload",
                            completed_files=completed,
                            total_files=total_changes,
                            completed_bytes=0,
                            total_bytes=0,
                            current_path=f"{rid}/{rel}",
                        )
                    )

            # Update modified or case-renamed DEPLOY entries
            for nk in updated:
                if is_cancelled is not None and is_cancelled():
                    raise ModStackCancelledError(
                        "Reload cancelled while updating entries."
                    )
                old_row = old_deploy_by_key[nk]
                rid, new_rel, src_file, new_hash = scanned_files[nk]
                old_rel = str(old_row["relative_path"])
                depth = int(old_row["depth"])
                old_mut = int(old_row["is_mutable"])
                old_t_used = old_row["transfer_used"]
                root_path = all_roots[rid]
                old_target = root_path / Path(old_rel)
                new_target = root_path / Path(new_rel)
                old_lib = lib_dir / rid / Path(old_rel)
                new_lib = lib_dir / rid / Path(new_rel)

                with db.transaction() as conn:
                    conn.execute(
                        "INSERT INTO reload_backup "
                        "(normalized_key, mod_id, reload_change, depth, root_id, relative_path, "
                        "old_operation_type, old_required_hash, old_expected_hash, old_archived_hash, "
                        "old_is_mutable, old_transfer_used, old_archived, old_restore_readonly) "
                        "VALUES (?, ?, 'update', ?, ?, ?, 'deploy', ?, ?, ?, ?, ?, ?, ?);",
                        (
                            nk,
                            canonical_id,
                            depth,
                            rid,
                            old_rel,
                            old_row["required_hash"],
                            old_row["expected_hash"],
                            old_row["archived_hash"],
                            old_mut,
                            old_t_used,
                            int(old_row["archived"]),
                            int(old_row["restore_readonly"]),
                        ),
                    )

                same_inode_internal = (
                    not external_source
                    and probe_file_state(old_target) == "regular"
                    and old_t_used == TransferMode.HARDLINK.value
                    and get_file_identity(old_target)[3:5]
                    == get_file_identity(src_file)[3:5]
                )

                if same_inode_internal:
                    if new_rel != old_rel:
                        journaled_reload_unlink(
                            db,
                            mod_id=canonical_id,
                            norm_key=nk,
                            depth=depth,
                            root_id=rid,
                            rel_path=old_rel,
                            op_type="deploy",
                            src_path=old_target,
                            is_mutable=old_mut,
                        )
                        ensure_parent_dirs_safe(root_path, new_target)
                        _journaled_place_deploy(
                            db,
                            mod_id=canonical_id,
                            norm_key=nk,
                            depth=depth,
                            root_id=rid,
                            rel_path=new_rel,
                            mode=TransferMode.HARDLINK,
                            lib_file=new_lib,
                            target=new_target,
                            expected_hash=new_hash,
                            is_mutable=old_mut,
                            is_cancelled=is_cancelled,
                        )
                    eff_mode = TransferMode.HARDLINK
                else:
                    if probe_file_state(old_target) == "regular":
                        stg_target = staging_root / "target" / rid / Path(old_rel)
                        ensure_parent_dirs_safe(staging_root, stg_target)
                        _stage_file_with_intent(
                            db,
                            mod_id=canonical_id,
                            wave="reload_stage_target",
                            norm_key=nk,
                            depth=depth,
                            root_id=rid,
                            rel_path=old_rel,
                            op_type="deploy",
                            src_path=old_target,
                            dst_path=stg_target,
                            is_mutable=old_mut,
                            is_cancelled=is_cancelled,
                        )
                        prune_empty_dirs(old_target.parent, root_path)

                    if external_source:
                        if probe_file_state(old_lib) == "regular":
                            rev = archive_to_revisions(
                                db,
                                store_dir,
                                canonical_id,
                                rid,
                                old_rel,
                                old_lib,
                                reason="reload_overwrite",
                                revision_id=batch_rev_id,
                            )
                            if rev.revision_id not in archived_revs:
                                archived_revs.append(rev.revision_id)
                            stg_lib = staging_root / "library" / rid / Path(old_rel)
                            ensure_parent_dirs_safe(staging_root, stg_lib)
                            _stage_file_with_intent(
                                db,
                                mod_id=canonical_id,
                                wave="reload_stage_lib",
                                norm_key=nk,
                                depth=depth,
                                root_id=rid,
                                rel_path=old_rel,
                                op_type="deploy",
                                src_path=old_lib,
                                dst_path=stg_lib,
                                is_mutable=old_mut,
                                is_cancelled=is_cancelled,
                            )
                        ensure_parent_dirs_safe(lib_dir, new_lib)
                        _journaled_copy_with_verify(
                            db,
                            mod_id=canonical_id,
                            wave="reload_commit_lib",
                            norm_key=nk,
                            depth=depth,
                            root_id=rid,
                            rel_path=new_rel,
                            src_path=src_file,
                            dst_path=new_lib,
                            expected_hash=new_hash,
                            is_mutable=old_mut,
                            is_cancelled=is_cancelled,
                        )

                    old_m_entry = old_manifest_entries.get(nk)
                    entry_req = old_m_entry.required if old_m_entry is not None else "?"
                    new_entry_obj = ManifestEntry(
                        root_id=rid,
                        relative_path=new_rel,
                        required=entry_req,
                        expected=new_hash,
                        mutable=bool(old_mut),
                    )
                    resolved = resolve_transfer_mode(
                        db, new_entry_obj, old_manifest, None, root_path, lib_dir
                    )
                    assert resolved is not None
                    eff_mode = resolved
                    ensure_parent_dirs_safe(root_path, new_target)
                    _journaled_place_deploy(
                        db,
                        mod_id=canonical_id,
                        norm_key=nk,
                        depth=depth,
                        root_id=rid,
                        rel_path=new_rel,
                        mode=eff_mode,
                        lib_file=new_lib,
                        target=new_target,
                        expected_hash=new_hash,
                        is_mutable=old_mut,
                        is_cancelled=is_cancelled,
                    )

                size_b, mtime_ns, ctime_ns, st_dev, st_ino = get_file_identity(
                    new_target
                )
                with db.transaction() as conn:
                    conn.execute(
                        "UPDATE stack_entries SET relative_path = ?, stage = 'committed', "
                        "expected_hash = ?, transfer_used = ? "
                        "WHERE mod_id = ? AND normalized_key = ?;",
                        (new_rel, new_hash, eff_mode.value, canonical_id, nk),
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

                updated_keys_out.append(f"{rid}/{new_rel}")
                completed += 1
                if on_progress is not None:
                    on_progress(
                        ProgressEvent(
                            mod_id=canonical_id,
                            action="reload",
                            completed_files=completed,
                            total_files=total_changes,
                            completed_bytes=0,
                            total_bytes=0,
                            current_path=f"{rid}/{new_rel}",
                        )
                    )

            # Add new DEPLOY entries
            for nk in added:
                if is_cancelled is not None and is_cancelled():
                    raise ModStackCancelledError(
                        "Reload cancelled while adding entries."
                    )
                rid, rel, src_file, new_hash = scanned_files[nk]
                depth = next_path_depth(db.connection, nk)
                root_path = all_roots[rid]
                target = root_path / Path(rel)
                lib_file = lib_dir / rid / Path(rel)
                arc_file = arc_dir / rid / Path(rel)
                obs_hash = observed_add_hashes.get(nk)
                restore_ro_flag = (
                    int(is_readonly(target)) if obs_hash is not None else 0
                )

                with db.transaction() as conn:
                    conn.execute(
                        "INSERT INTO reload_backup "
                        "(normalized_key, mod_id, reload_change, depth, root_id, relative_path, "
                        "old_restore_readonly) "
                        "VALUES (?, ?, 'add', ?, ?, ?, ?);",
                        (nk, canonical_id, depth, rid, rel, restore_ro_flag),
                    )

                archived_flag = 0
                archived_hash_val: str | None = None
                req_val: str | None = None
                if obs_hash is not None:
                    live_hash = hash_file_checked(target, is_cancelled=is_cancelled)
                    if live_hash != obs_hash:
                        raise DriftError(
                            f"Target file changed before reload evacuation for {rid}/{rel!r}: "
                            f"expected {obs_hash}, got {live_hash}.",
                            root_id=rid,
                            relative_path=rel,
                            expected_hash=obs_hash,
                            actual_hash=live_hash,
                            owner_mod_id=canonical_id,
                        )
                    req_val = "?"
                    ensure_dir_exists(arc_dir)
                    ensure_parent_dirs_safe(arc_dir, arc_file)
                    evac_tmp = make_sibling_temp_path(arc_file)
                    with db.transaction() as conn:
                        conn.execute(
                            "INSERT INTO transaction_intent "
                            "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, "
                            "relative_path, operation_type, primitive, source_path, destination_path, "
                            "surviving_link_path, temp_path, file_hash, is_mutable, set_readonly, restore_readonly) "
                            "VALUES (1, ?, 'reload', 'evacuate', ?, ?, ?, ?, 'deploy', 'move', ?, ?, NULL, ?, ?, 0, ?, ?);",
                            (
                                canonical_id,
                                nk,
                                depth,
                                rid,
                                rel,
                                str(target),
                                str(arc_file),
                                str(evac_tmp),
                                live_hash,
                                restore_ro_flag,
                                restore_ro_flag,
                            ),
                        )
                    try:
                        move_file_with_hash(
                            target,
                            arc_file,
                            temp_path=evac_tmp,
                            set_dest_readonly=bool(restore_ro_flag),
                            expected_hash=live_hash,
                            is_cancelled=is_cancelled,
                        )
                    except DriftError as exc:
                        with db.transaction() as conn:
                            conn.execute("DELETE FROM transaction_intent WHERE id = 1;")
                        raise DriftError(
                            f"Target file changed during reload evacuation for {rid}/{rel!r}: "
                            f"expected {live_hash}, got {exc.actual_hash}.",
                            root_id=rid,
                            relative_path=rel,
                            expected_hash=live_hash,
                            actual_hash=exc.actual_hash,
                            owner_mod_id=canonical_id,
                        ) from exc
                    with db.transaction() as conn:
                        conn.execute(
                            "UPDATE reload_backup SET staged_old_archive = 1 WHERE normalized_key = ?;",
                            (nk,),
                        )
                        conn.execute("DELETE FROM transaction_intent WHERE id = 1;")
                    archived_flag = 1
                    archived_hash_val = live_hash

                new_added_required[nk] = req_val

                if external_source:
                    ensure_parent_dirs_safe(lib_dir, lib_file)
                    _journaled_copy_with_verify(
                        db,
                        mod_id=canonical_id,
                        wave="reload_commit_lib",
                        norm_key=nk,
                        depth=depth,
                        root_id=rid,
                        rel_path=rel,
                        src_path=src_file,
                        dst_path=lib_file,
                        expected_hash=new_hash,
                        is_mutable=0,
                        is_cancelled=is_cancelled,
                        mark_add_lib=True,
                    )

                new_entry_obj = ManifestEntry(
                    root_id=rid,
                    relative_path=rel,
                    required=req_val,
                    expected=new_hash,
                    mutable=False,
                )
                add_mode = resolve_transfer_mode(
                    db, new_entry_obj, old_manifest, None, root_path, lib_dir
                )
                assert add_mode is not None
                ensure_parent_dirs_safe(root_path, target)
                _journaled_place_deploy(
                    db,
                    mod_id=canonical_id,
                    norm_key=nk,
                    depth=depth,
                    root_id=rid,
                    rel_path=rel,
                    mode=add_mode,
                    lib_file=lib_file,
                    target=target,
                    expected_hash=new_hash,
                    is_mutable=0,
                    is_cancelled=is_cancelled,
                    mark_add_target=True,
                )

                size_b, mtime_ns, ctime_ns, st_dev, st_ino = get_file_identity(target)
                with db.transaction() as conn:
                    conn.execute(
                        "INSERT INTO stack_entries "
                        "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                        "stage, required_hash, expected_hash, archived_hash, is_mutable, "
                        "transfer_used, archived, restore_readonly) "
                        "VALUES (?, ?, ?, ?, ?, 'deploy', 'committed', ?, ?, ?, 0, ?, ?, ?);",
                        (
                            nk,
                            depth,
                            rid,
                            rel,
                            canonical_id,
                            req_val,
                            new_hash,
                            archived_hash_val,
                            add_mode.value,
                            archived_flag,
                            restore_ro_flag,
                        ),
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

                added_keys_out.append(f"{rid}/{rel}")
                completed += 1
                if on_progress is not None:
                    on_progress(
                        ProgressEvent(
                            mod_id=canonical_id,
                            action="reload",
                            completed_files=completed,
                            total_files=total_changes,
                            completed_bytes=0,
                            total_bytes=0,
                            current_path=f"{rid}/{rel}",
                        )
                    )

            # Build and save updated manifest.json preserving REMOVE/REQUIRE entries
            updated_entries: list[ManifestEntry] = []
            for e in old_manifest.entries:
                if e.operation_type != FileOperationType.DEPLOY:
                    updated_entries.append(e)
                elif e.normalized_key in scanned_files:
                    rid, rel, _, new_hash = scanned_files[e.normalized_key]
                    updated_entries.append(
                        ManifestEntry(
                            root_id=rid,
                            relative_path=rel,
                            required=e.required,
                            expected=new_hash,
                            mutable=e.mutable,
                        )
                    )
            for nk in added:
                rid, rel, _, new_hash = scanned_files[nk]
                updated_entries.append(
                    ManifestEntry(
                        root_id=rid,
                        relative_path=rel,
                        required=new_added_required[nk],
                        expected=new_hash,
                        mutable=False,
                    )
                )

            final_manifest = ModManifest(
                template=old_manifest.template,
                mod_id=old_manifest.mod_id,
                transfer=old_manifest.transfer,
                requires_mods=old_manifest.requires_mods,
                entries=tuple(updated_entries),
            )
            save_manifest_clearing_ro(store_dir, canonical_id, final_manifest)

            with db.transaction() as conn:
                conn.execute(
                    "DELETE FROM reload_backup WHERE mod_id = ?;", (canonical_id,)
                )
                conn.execute(
                    "UPDATE mods SET status = ? WHERE mod_id = ?;",
                    (ModStatus.ENABLED.value, canonical_id),
                )

            if get_file_attributes(staging_root) is not None:
                remove_tree_safe(staging_root)
            if get_file_attributes(arc_dir) is not None:
                remove_empty_tree(arc_dir)
                prune_empty_dirs(arc_dir, store_dir / "archive")

        except BaseException:
            try:
                recover_stage1_intent(db, store_dir, all_roots)
                run_reload_rollback(
                    db,
                    store_dir,
                    all_roots,
                    canonical_id,
                    dev_mode=True,
                )
            except BaseException as rb_exc:
                raise RecoveryRequiredError(
                    f"Inline rollback after failed reload of {canonical_id!r} failed: {rb_exc}",
                    mod_id=canonical_id,
                ) from rb_exc
            raise

        return ReloadSummary(
            mod_id=canonical_id,
            updated=tuple(updated_keys_out),
            added=tuple(added_keys_out),
            removed=tuple(removed_keys_out),
            unchanged_count=len(unchanged),
            archived_revisions=tuple(archived_revs),
        )


__all__ = [
    "plan_reload_internal",
    "reload_mod",
]
