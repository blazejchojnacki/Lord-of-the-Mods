"""
@file src/lotm/modstack/authoring.py
@brief Template-1 manifest authoring, directory registration, game capture, and snapshot/manifest diffing.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import fnmatch
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from .database import ModStackDB
from .exceptions import (
    DependencyLockError,
    ManifestValidationError,
    ModStackCancelledError,
    ModStackError,
)
from .filesystem import (
    _FILE_ATTRIBUTE_DIRECTORY,
    _FILE_ATTRIBUTE_REPARSE_POINT,
    StoreLock,
    assert_no_reparse_points,
    ensure_parent_dirs_safe,
    get_file_attributes,
    hash_file_checked,
    move_file_with_hash,
    prune_empty_dirs,
    stream_copy_with_hash,
)
from .models import (
    MANIFEST_TEMPLATE_VERSION,
    CancelCallback,
    FileOperationType,
    ManifestDiffResult,
    ManifestEntry,
    ModManifest,
    ModOrigin,
    ModStatus,
    ProgressCallback,
    ProgressEvent,
    TransferMode,
)
from .paths import (
    canonicalize_directory,
    is_hex_digest,
    is_path_within,
    normalize_path_key,
    split_and_validate_path_key,
    to_display_path,
    to_extended_path,
    validate_mod_id,
    validate_root_id,
)
from .recovery import probe_file_state
from .store_ops import (
    assert_no_running_game,
    ensure_dir_exists,
    library_dir,
    remove_tree_safe,
    require_no_pending_recovery,
    scan_root_files,
)

_DEFAULT_REQUIRED_MAP: dict[str, str | None] = {
    "?": "?",
    "null": None,
    "*": "*",
}


def _validate_str_sequence(
    value: Sequence[str],
    *,
    param_name: str,
) -> tuple[str, ...]:
    """Validate that ``value`` is a sequence of strings and not a bare ``str`` or ``bytes``."""
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise TypeError(
            f"{param_name} must be a sequence of strings, not {type(value).__name__}."
        )
    items: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise TypeError(
                f"{param_name} entries must be strings, got {type(item).__name__}."
            )
        items.append(item)
    return tuple(items)


def _matches_mutable_globs(
    path_key: str,
    relative_path: str,
    mutable_globs: Sequence[str],
) -> bool:
    """Return True if ``path_key`` or ``relative_path`` matches any glob pattern case-insensitively."""
    key_lower = path_key.lower()
    rel_lower = relative_path.lower()
    for raw_pat in mutable_globs:
        pat = raw_pat.replace("\\", "/").lower()
        if fnmatch.fnmatchcase(key_lower, pat) or fnmatch.fnmatchcase(rel_lower, pat):
            return True
    return False


def _scan_staging_directory(
    src_dir: Path,
    *,
    mod_id: str,
) -> dict[str, tuple[str, str, Path]]:
    """
    Scan regular files under ``<src_dir>/<root_id>/...``, rejecting reparse points and stray files.

    Returns ``{normalized_key: (root_id, relative_posix, display_path)}``.
    """
    scanned: dict[str, tuple[str, str, Path]] = {}
    with os.scandir(to_extended_path(src_dir)) as it:
        top_entries = sorted(it, key=lambda e: e.name.lower())

    for top in top_entries:
        child = src_dir / top.name
        child_attrs = get_file_attributes(child)
        if child_attrs is None:  # pragma: no cover - concurrent delete
            continue
        if (child_attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0:
            raise ModStackError(
                f"Reparse point (symlink/junction) forbidden in staging directory: {child}"
            )
        if (child_attrs & _FILE_ATTRIBUTE_DIRECTORY) == 0:
            if top.name.lower() == "manifest.json":
                continue
            raise ManifestValidationError(
                f"Unexpected top-level file {top.name!r} in staging directory {src_dir}; "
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
                        f"Reparse point (symlink/junction) forbidden while scanning: {sub_path}"
                    )
                rel_posix = f"{rel_prefix}/{sub.name}" if rel_prefix else sub.name
                if (sub_attrs & _FILE_ATTRIBUTE_DIRECTORY) != 0:
                    stack.append((sub_path, rel_posix))
                else:
                    path_key = f"{root_id}/{rel_posix}"
                    split_and_validate_path_key(path_key, mod_id=mod_id)
                    nk = normalize_path_key(path_key)
                    scanned[nk] = (root_id, rel_posix, to_display_path(sub_path))
    return scanned


def _baseline_deploy_map(baseline: ModManifest | None) -> dict[str, str]:
    """Return ``{normalized_key: expected_hash}`` for ``DEPLOY`` entries in ``baseline``."""
    if baseline is None:
        return {}
    result: dict[str, str] = {}
    for entry in baseline.entries:
        if (
            entry.operation_type == FileOperationType.DEPLOY
            and entry.expected is not None
        ):
            result[entry.normalized_key] = entry.expected
    return result


def register_mod_from_directory(
    db: ModStackDB,
    store_dir: Path,
    mod_id: str,
    source_directory: Path,
    *,
    transfer: TransferMode = TransferMode.HARDLINK,
    requires_mods: Sequence[str] = (),
    baseline: ModManifest | None = None,
    default_required: Literal["?", "null", "*"] = "?",
    mutable_globs: Sequence[str] = (),
    ingest_mode: Literal["copy", "move"] = "copy",
    on_progress: ProgressCallback | None = None,
    is_cancelled: CancelCallback | None = None,
) -> ModManifest:
    """
    Build a Template-1 manifest from ``source_directory``, ingest payloads into ``library/<mod_id>/``,
    and register the mod as ``status='disabled', origin='managed', has_payload=1``.
    """
    validate_mod_id(mod_id)
    if not isinstance(transfer, TransferMode):
        raise TypeError(
            f"transfer must be a TransferMode, got {type(transfer).__name__}."
        )
    req_mods = _validate_str_sequence(requires_mods, param_name="requires_mods")
    if baseline is not None and not isinstance(baseline, ModManifest):
        raise TypeError(
            f"baseline must be a ModManifest or None, got {type(baseline).__name__}."
        )
    if not isinstance(default_required, str):
        raise TypeError(
            f"default_required must be a string, got {type(default_required).__name__}."
        )
    if default_required not in _DEFAULT_REQUIRED_MAP:
        raise ValueError(
            f"Invalid default_required {default_required!r}; expected '?', 'null', or '*'."
        )
    mut_globs = _validate_str_sequence(mutable_globs, param_name="mutable_globs")
    if ingest_mode not in ("copy", "move"):
        raise ValueError(
            f"Invalid ingest_mode {ingest_mode!r}; expected 'copy' or 'move'."
        )

    src_dir = canonicalize_directory(source_directory)
    if is_path_within(src_dir, store_dir) or is_path_within(store_dir, src_dir):
        raise ModStackError(
            f"Source directory {src_dir} cannot overlap store directory {store_dir}."
        )

    with StoreLock(store_dir):
        require_no_pending_recovery(db)
        existing = db.connection.execute(
            "SELECT mod_id FROM mods WHERE mod_id = ?;", (mod_id,)
        ).fetchone()
        if existing is not None:
            raise ModStackError(
                f"Mod {mod_id!r} is already registered "
                f"(case-insensitive match: {existing['mod_id']!r})."
            )

        dest_dir = library_dir(store_dir, mod_id)
        if get_file_attributes(dest_dir) is not None:
            raise ModStackError(
                f"Library directory already exists for {mod_id!r}: {dest_dir}"
            )

        if is_cancelled is not None and is_cancelled():
            raise ModStackCancelledError(
                "register_mod_from_directory cancelled before start."
            )

        scanned = _scan_staging_directory(src_dir, mod_id=mod_id)
        if not scanned and not req_mods:
            raise ManifestValidationError(
                f"Staging directory {src_dir} contains no payload files and requires_mods is empty.",
                mod_id=mod_id,
            )

        base_map = _baseline_deploy_map(baseline)
        default_req_val = _DEFAULT_REQUIRED_MAP[default_required]
        ordered_keys = sorted(scanned)
        total_files = len(ordered_keys)

        ensure_dir_exists(dest_dir)
        moved_pairs: list[tuple[Path, Path]] = []
        entries: list[ManifestEntry] = []
        try:
            for idx, nk in enumerate(ordered_keys, start=1):
                if is_cancelled is not None and is_cancelled():
                    raise ModStackCancelledError(
                        "register_mod_from_directory cancelled."
                    )
                rid, rel_posix, src_file = scanned[nk]
                path_key = f"{rid}/{rel_posix}"
                is_mut = _matches_mutable_globs(path_key, rel_posix, mut_globs)
                dst_file = dest_dir / rid / Path(rel_posix)
                ensure_parent_dirs_safe(dest_dir, dst_file)

                if ingest_mode == "copy":
                    digest = stream_copy_with_hash(
                        src_file,
                        dst_file,
                        set_dest_readonly=not is_mut,
                        is_cancelled=is_cancelled,
                    )
                else:
                    was_xvol, moved_hash = move_file_with_hash(
                        src_file,
                        dst_file,
                        set_dest_readonly=not is_mut,
                        is_cancelled=is_cancelled,
                    )
                    moved_pairs.append((src_file, dst_file))
                    digest = (
                        moved_hash
                        if was_xvol and moved_hash is not None
                        else hash_file_checked(dst_file, is_cancelled=is_cancelled)
                    )

                req_val = base_map.get(nk) if baseline is not None else default_req_val
                entries.append(
                    ManifestEntry(
                        root_id=rid,
                        relative_path=rel_posix,
                        required=req_val,
                        expected=digest,
                        mutable=is_mut,
                    )
                )
                if on_progress is not None:
                    on_progress(
                        ProgressEvent(
                            mod_id=mod_id,
                            action="register_mod_from_directory",
                            completed_files=idx,
                            total_files=total_files,
                            completed_bytes=0,
                            total_bytes=0,
                            current_path=path_key,
                        )
                    )

            manifest = ModManifest(
                template=MANIFEST_TEMPLATE_VERSION,
                mod_id=mod_id,
                transfer=transfer,
                requires_mods=req_mods,
                entries=tuple(entries),
            )
            manifest.save(dest_dir / "manifest.json")

            with db.transaction() as conn:
                conn.execute(
                    "INSERT INTO mods "
                    "(mod_id, status, order_index, origin, has_payload, development_mode) "
                    "VALUES (?, ?, NULL, ?, 1, 0);",
                    (
                        mod_id,
                        ModStatus.DISABLED.value,
                        ModOrigin.MANAGED.value,
                    ),
                )
                for req in req_mods:
                    conn.execute(
                        "INSERT INTO mod_dependencies (mod_id, required_mod_id) VALUES (?, ?);",
                        (mod_id, req),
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

        return manifest


def capture_installed_mod(
    db: ModStackDB,
    store_dir: Path,
    mod_id: str,
    *,
    transfer: TransferMode = TransferMode.COPY,
    requires_mods: Sequence[str] = (),
    baseline: ModManifest | None = None,
    selected_paths: Sequence[str] | None = None,
    mutable_globs: Sequence[str] = (),
    ingest_mode: Literal["copy", "move"] = "copy",
    allow_active_mods: bool = False,
    check_running_game: bool = True,
    on_progress: ProgressCallback | None = None,
    is_cancelled: CancelCallback | None = None,
) -> ModManifest:
    """
    Capture an already-installed mod from target roots into ``library/<mod_id>/`` and register
    it as ``status='disabled', origin='managed', has_payload=1``.
    """
    validate_mod_id(mod_id)
    if not isinstance(transfer, TransferMode):
        raise TypeError(
            f"transfer must be a TransferMode, got {type(transfer).__name__}."
        )
    req_mods = _validate_str_sequence(requires_mods, param_name="requires_mods")
    if baseline is not None and not isinstance(baseline, ModManifest):
        raise TypeError(
            f"baseline must be a ModManifest or None, got {type(baseline).__name__}."
        )
    sel_paths: tuple[str, ...] | None = None
    if selected_paths is not None:
        sel_paths = _validate_str_sequence(selected_paths, param_name="selected_paths")
    mut_globs = _validate_str_sequence(mutable_globs, param_name="mutable_globs")
    if ingest_mode not in ("copy", "move"):
        raise ValueError(
            f"Invalid ingest_mode {ingest_mode!r}; expected 'copy' or 'move'."
        )
    if not isinstance(allow_active_mods, bool):
        raise TypeError(
            f"allow_active_mods must be a bool, got {type(allow_active_mods).__name__}."
        )

    with StoreLock(store_dir):
        require_no_pending_recovery(db)
        existing = db.connection.execute(
            "SELECT mod_id FROM mods WHERE mod_id = ?;", (mod_id,)
        ).fetchone()
        if existing is not None:
            raise ModStackError(
                f"Mod {mod_id!r} is already registered "
                f"(case-insensitive match: {existing['mod_id']!r})."
            )

        if not allow_active_mods:
            active_rows = db.connection.execute(
                "SELECT mod_id FROM mods WHERE status != 'disabled' ORDER BY mod_id COLLATE NOCASE;"
            ).fetchall()
            if active_rows:
                active_ids = tuple(str(r["mod_id"]) for r in active_rows)
                raise DependencyLockError(
                    f"Cannot capture_installed_mod {mod_id!r} while active mod(s) are enabled: "
                    f"{', '.join(active_ids)}. Pass allow_active_mods=True to override.",
                    mod_id=mod_id,
                    blocking_mods=active_ids,
                )

        dest_dir = library_dir(store_dir, mod_id)
        if get_file_attributes(dest_dir) is not None:
            raise ModStackError(
                f"Library directory already exists for {mod_id!r}: {dest_dir}"
            )

        all_roots = db.get_roots()
        base_map = _baseline_deploy_map(baseline)
        base_entry_meta: dict[str, tuple[str, str, str]] = {}
        if baseline is not None:
            for e in baseline.entries:
                if (
                    e.operation_type == FileOperationType.DEPLOY
                    and e.expected is not None
                ):
                    base_entry_meta[e.normalized_key] = (
                        e.root_id,
                        e.relative_path,
                        e.expected,
                    )

        # Build candidate file sets
        disk_items: dict[str, tuple[str, str, Path]] = {}
        touched_roots: dict[str, Path] = {}
        remove_entries: dict[str, ManifestEntry] = {}

        if sel_paths is not None:
            for raw_key in sel_paths:
                rid, rel = split_and_validate_path_key(raw_key, mod_id=mod_id)
                if rid not in all_roots:
                    raise ModStackError(f"Root {rid!r} is not registered.")
                root_path = all_roots[rid]
                touched_roots[rid] = root_path
                target = root_path / Path(rel)
                if is_path_within(target, store_dir):
                    raise ManifestValidationError(
                        f"Selected capture path {rid}/{rel!r} targets protected ModStack store directory.",
                        mod_id=mod_id,
                        path_key=f"{rid}/{rel}",
                    )
                assert_no_reparse_points(root_path, target)
                nk = normalize_path_key(f"{rid}/{rel}")
                state = probe_file_state(target)
                if state == "regular":
                    disk_items[nk] = (rid, rel, to_display_path(target))
                elif state == "absent" and nk in base_map:
                    remove_entries[nk] = ManifestEntry(
                        root_id=rid,
                        relative_path=rel,
                        required=base_map[nk],
                        expected=None,
                        mutable=False,
                    )
                else:
                    raise ModStackError(
                        f"Selected capture path is missing or not a regular file: {target}"
                    )
        else:
            roots_to_scan = (
                sorted({e.root_id for e in baseline.entries})
                if baseline is not None and baseline.entries
                else sorted(all_roots)
            )
            for rid in roots_to_scan:
                if rid not in all_roots:
                    raise ModStackError(
                        f"Baseline references unregistered root {rid!r}."
                    )
                touched_roots[rid] = all_roots[rid]
                found = scan_root_files(store_dir, all_roots[rid])
                for rel_norm in sorted(found):
                    rel_posix, fs_path = found[rel_norm]
                    path_key = f"{rid}/{rel_posix}"
                    split_and_validate_path_key(path_key, mod_id=mod_id)
                    disk_items[normalize_path_key(path_key)] = (
                        rid,
                        rel_posix,
                        fs_path,
                    )
            if baseline is not None:
                for nk in sorted(base_entry_meta):
                    if nk not in disk_items:
                        rid, rel, b_hash = base_entry_meta[nk]
                        remove_entries[nk] = ManifestEntry(
                            root_id=rid,
                            relative_path=rel,
                            required=b_hash,
                            expected=None,
                            mutable=False,
                        )

        assert_no_running_game(touched_roots, enabled=check_running_game)
        if is_cancelled is not None and is_cancelled():
            raise ModStackCancelledError(
                "capture_installed_mod cancelled before start."
            )

        # Filter unchanged files when comparing against baseline (unless explicitly selected)
        deploy_candidates: list[tuple[str, str, str, Path, str | None, str]] = []
        ordered_disk_keys = sorted(disk_items)
        for nk in ordered_disk_keys:
            if is_cancelled is not None and is_cancelled():
                raise ModStackCancelledError("capture_installed_mod cancelled.")
            rid, rel_posix, fs_path = disk_items[nk]
            digest = hash_file_checked(fs_path, is_cancelled=is_cancelled)
            if (
                baseline is not None
                and sel_paths is None
                and base_map.get(nk) == digest
            ):
                continue
            req_val = base_map.get(nk) if baseline is not None else None
            deploy_candidates.append((nk, rid, rel_posix, fs_path, req_val, digest))

        if not deploy_candidates and not remove_entries and not req_mods:
            raise ManifestValidationError(
                f"No changes or files found to capture for {mod_id!r}.",
                mod_id=mod_id,
            )

        ensure_dir_exists(dest_dir)
        moved_pairs: list[tuple[Path, Path, Path]] = []
        deploy_entries: list[ManifestEntry] = []
        total_ops = len(deploy_candidates)
        try:
            for idx, (
                nk,
                rid,
                rel_posix,
                fs_path,
                req_val,
                expected_digest,
            ) in enumerate(deploy_candidates, start=1):
                if is_cancelled is not None and is_cancelled():
                    raise ModStackCancelledError("capture_installed_mod cancelled.")
                path_key = f"{rid}/{rel_posix}"
                is_mut = _matches_mutable_globs(path_key, rel_posix, mut_globs)
                dst_file = dest_dir / rid / Path(rel_posix)
                ensure_parent_dirs_safe(dest_dir, dst_file)

                if ingest_mode == "copy":
                    digest = stream_copy_with_hash(
                        fs_path,
                        dst_file,
                        set_dest_readonly=not is_mut,
                        expected_hash=expected_digest,
                        is_cancelled=is_cancelled,
                    )
                else:
                    was_xvol, moved_hash = move_file_with_hash(
                        fs_path,
                        dst_file,
                        set_dest_readonly=not is_mut,
                        expected_hash=expected_digest,
                        is_cancelled=is_cancelled,
                    )
                    moved_pairs.append((all_roots[rid], fs_path, dst_file))
                    digest = (
                        moved_hash
                        if was_xvol and moved_hash is not None
                        else hash_file_checked(dst_file, is_cancelled=is_cancelled)
                    )

                deploy_entries.append(
                    ManifestEntry(
                        root_id=rid,
                        relative_path=rel_posix,
                        required=req_val,
                        expected=digest,
                        mutable=is_mut,
                    )
                )
                if on_progress is not None:
                    on_progress(
                        ProgressEvent(
                            mod_id=mod_id,
                            action="capture_installed_mod",
                            completed_files=idx,
                            total_files=total_ops,
                            completed_bytes=0,
                            total_bytes=0,
                            current_path=path_key,
                        )
                    )

            all_entries = tuple(
                sorted(
                    [*deploy_entries, *remove_entries.values()],
                    key=lambda e: e.normalized_key,
                )
            )
            manifest = ModManifest(
                template=MANIFEST_TEMPLATE_VERSION,
                mod_id=mod_id,
                transfer=transfer,
                requires_mods=req_mods,
                entries=all_entries,
            )
            manifest.save(dest_dir / "manifest.json")

            with db.transaction() as conn:
                conn.execute(
                    "INSERT INTO mods "
                    "(mod_id, status, order_index, origin, has_payload, development_mode) "
                    "VALUES (?, ?, NULL, ?, 1, 0);",
                    (
                        mod_id,
                        ModStatus.DISABLED.value,
                        ModOrigin.MANAGED.value,
                    ),
                )
                for req in req_mods:
                    conn.execute(
                        "INSERT INTO mod_dependencies (mod_id, required_mod_id) VALUES (?, ?);",
                        (mod_id, req),
                    )
            for root_path, orig_src, _moved_dst in moved_pairs:
                prune_empty_dirs(orig_src.parent, root_path)
        except BaseException:
            for root_path, orig_src, moved_dst in reversed(moved_pairs):
                if get_file_attributes(moved_dst) is not None:
                    try:
                        ensure_parent_dirs_safe(root_path, orig_src)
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

        return manifest


def diff_snapshots(
    base: ModManifest,
    target: ModManifest,
    *,
    new_mod_id: str,
    transfer: TransferMode = TransferMode.HARDLINK,
    requires_mods: Sequence[str] = (),
    roots: Sequence[str] | None = None,
) -> ModManifest:
    """
    Compare two complete snapshot manifests and emit a Template-1 delta manifest.

    Parameters
    ----------
    base : ModManifest
        Baseline snapshot manifest (must contain ``DEPLOY`` entries only).
    target : ModManifest
        Target snapshot manifest (must contain ``DEPLOY`` entries only).
    new_mod_id : str
        Identifier for the generated delta manifest.
    transfer : TransferMode, default=TransferMode.HARDLINK
        Default deployment transfer mode recorded in the delta manifest.
    requires_mods : Sequence[str], default=()
        Optional prerequisite mod IDs for the delta manifest.
    roots : Sequence[str] | None, default=None
        Optional explicit subset of ``root_id`` values to compare; when omitted, ``base``
        and ``target`` must cover the exact same set of roots.

    Returns
    -------
    ModManifest
        Delta manifest containing added/modified ``DEPLOY`` and deleted ``REMOVE`` entries.
    """
    if not isinstance(base, ModManifest) or not isinstance(target, ModManifest):
        raise TypeError("base and target must be ModManifest instances.")
    validate_mod_id(new_mod_id)
    if not isinstance(transfer, TransferMode):
        raise TypeError(
            f"transfer must be a TransferMode, got {type(transfer).__name__}."
        )
    req_mods = _validate_str_sequence(requires_mods, param_name="requires_mods")

    selected_roots: set[str] | None = None
    if roots is not None:
        root_tuple = _validate_str_sequence(roots, param_name="roots")
        if not root_tuple:
            raise ValueError("roots cannot be empty when specified.")
        for rid in root_tuple:
            validate_root_id(rid, mod_id=new_mod_id)
        selected_roots = set(root_tuple)

    for label, manifest in (("base", base), ("target", target)):
        for e in manifest.entries:
            if e.operation_type != FileOperationType.DEPLOY:
                raise ManifestValidationError(
                    f"Snapshot manifest {label!r} must contain DEPLOY entries only "
                    f"(found {e.operation_type.value!r} at {e.path_key!r}).",
                    mod_id=manifest.mod_id,
                    path_key=e.path_key,
                )

    base_roots = {e.root_id for e in base.entries}
    target_roots = {e.root_id for e in target.entries}
    if selected_roots is None and base_roots != target_roots:
        raise ManifestValidationError(
            f"Snapshot roots mismatch: base={sorted(base_roots)}, target={sorted(target_roots)}. "
            "Pass roots=... to compare an explicit root subset.",
            mod_id=new_mod_id,
        )

    base_map = {
        e.normalized_key: e
        for e in base.entries
        if selected_roots is None or e.root_id in selected_roots
    }
    target_map = {
        e.normalized_key: e
        for e in target.entries
        if selected_roots is None or e.root_id in selected_roots
    }

    entries: list[ManifestEntry] = []
    for nk in sorted(set(base_map) | set(target_map)):
        b_entry = base_map.get(nk)
        t_entry = target_map.get(nk)
        if b_entry is None and t_entry is not None:
            entries.append(
                ManifestEntry(
                    root_id=t_entry.root_id,
                    relative_path=t_entry.relative_path,
                    required=None,
                    expected=t_entry.expected,
                    mutable=t_entry.mutable,
                )
            )
        elif b_entry is not None and t_entry is None:
            entries.append(
                ManifestEntry(
                    root_id=b_entry.root_id,
                    relative_path=b_entry.relative_path,
                    required=b_entry.expected,
                    expected=None,
                    mutable=False,
                )
            )
        else:
            assert b_entry is not None and t_entry is not None
            if (
                b_entry.expected != t_entry.expected
                or b_entry.mutable != t_entry.mutable
            ):
                entries.append(
                    ManifestEntry(
                        root_id=t_entry.root_id,
                        relative_path=t_entry.relative_path,
                        required=b_entry.expected,
                        expected=t_entry.expected,
                        mutable=t_entry.mutable,
                    )
                )

    return ModManifest(
        template=MANIFEST_TEMPLATE_VERSION,
        mod_id=new_mod_id,
        transfer=transfer,
        requires_mods=req_mods,
        entries=tuple(entries),
    )


def diff_mod_manifests(
    base: ModManifest,
    target: ModManifest,
    *,
    new_mod_id: str,
    baseline: ModManifest | None = None,
    transfer: TransferMode = TransferMode.HARDLINK,
    requires_mods: Sequence[str] = (),
) -> ManifestDiffResult:
    """
    Compute a Template-1 delta manifest such that enabling ``base`` then ``delta`` yields
    the same effective state as enabling ``target`` alone.

    Parameters
    ----------
    base : ModManifest
        Currently active base mod manifest.
    target : ModManifest
        Desired target mod manifest.
    new_mod_id : str
        Identifier for the generated delta manifest.
    baseline : ModManifest | None, default=None
        Optional baseline snapshot manifest used to resolve wildcard restorations
        (``required: '*'`` / ``'?'``) and ``base=REMOVE`` restorations.
    transfer : TransferMode, default=TransferMode.HARDLINK
        Default deployment transfer mode for the delta manifest.
    requires_mods : Sequence[str], default=()
        Optional prerequisite mod IDs for the delta manifest.

    Returns
    -------
    ManifestDiffResult
        Delta manifest plus required payload keys from ``target`` and ``baseline`` and
        any unresolved wildcard paths.
    """
    if not isinstance(base, ModManifest) or not isinstance(target, ModManifest):
        raise TypeError("base and target must be ModManifest instances.")
    if baseline is not None and not isinstance(baseline, ModManifest):
        raise TypeError(
            f"baseline must be a ModManifest or None, got {type(baseline).__name__}."
        )
    validate_mod_id(new_mod_id)
    if not isinstance(transfer, TransferMode):
        raise TypeError(
            f"transfer must be a TransferMode, got {type(transfer).__name__}."
        )
    req_mods = _validate_str_sequence(requires_mods, param_name="requires_mods")

    base_map = {e.normalized_key: e for e in base.entries}
    target_map = {e.normalized_key: e for e in target.entries}
    baseline_hashes = _baseline_deploy_map(baseline)

    entries: list[ManifestEntry] = []
    from_target: list[str] = []
    from_baseline: list[str] = []
    unresolved: list[str] = []

    for nk in sorted(set(base_map) | set(target_map)):
        base_entry = base_map.get(nk)
        target_entry = target_map.get(nk)
        bl_hash = baseline_hashes.get(nk)

        if base_entry is None and target_entry is not None:
            entries.append(target_entry)
            if target_entry.operation_type == FileOperationType.DEPLOY:
                from_target.append(target_entry.path_key)
            continue

        if base_entry is not None and target_entry is None:
            b_op = base_entry.operation_type
            if b_op == FileOperationType.REQUIRE:
                continue
            if b_op == FileOperationType.DEPLOY:
                if base_entry.required is None:
                    entries.append(
                        ManifestEntry(
                            root_id=base_entry.root_id,
                            relative_path=base_entry.relative_path,
                            required=base_entry.expected,
                            expected=None,
                            mutable=False,
                        )
                    )
                elif is_hex_digest(base_entry.required):
                    entries.append(
                        ManifestEntry(
                            root_id=base_entry.root_id,
                            relative_path=base_entry.relative_path,
                            required=base_entry.expected,
                            expected=base_entry.required,
                            mutable=False,
                        )
                    )
                    from_baseline.append(base_entry.path_key)
                elif bl_hash is not None:
                    entries.append(
                        ManifestEntry(
                            root_id=base_entry.root_id,
                            relative_path=base_entry.relative_path,
                            required=base_entry.expected,
                            expected=bl_hash,
                            mutable=False,
                        )
                    )
                    from_baseline.append(base_entry.path_key)
                elif baseline is not None and base_entry.required == "?":
                    entries.append(
                        ManifestEntry(
                            root_id=base_entry.root_id,
                            relative_path=base_entry.relative_path,
                            required=base_entry.expected,
                            expected=None,
                            mutable=False,
                        )
                    )
                else:
                    unresolved.append(base_entry.path_key)
            else:
                if is_hex_digest(base_entry.required):
                    entries.append(
                        ManifestEntry(
                            root_id=base_entry.root_id,
                            relative_path=base_entry.relative_path,
                            required=None,
                            expected=base_entry.required,
                            mutable=False,
                        )
                    )
                    from_baseline.append(base_entry.path_key)
                elif bl_hash is not None:
                    entries.append(
                        ManifestEntry(
                            root_id=base_entry.root_id,
                            relative_path=base_entry.relative_path,
                            required=None,
                            expected=bl_hash,
                            mutable=False,
                        )
                    )
                    from_baseline.append(base_entry.path_key)
                else:
                    unresolved.append(base_entry.path_key)
            continue

        assert base_entry is not None and target_entry is not None
        b_op = base_entry.operation_type
        t_op = target_entry.operation_type

        if b_op == FileOperationType.DEPLOY and t_op == FileOperationType.DEPLOY:
            if (
                base_entry.expected != target_entry.expected
                or base_entry.mutable != target_entry.mutable
            ):
                entries.append(
                    ManifestEntry(
                        root_id=target_entry.root_id,
                        relative_path=target_entry.relative_path,
                        required=base_entry.expected,
                        expected=target_entry.expected,
                        mutable=target_entry.mutable,
                    )
                )
                from_target.append(target_entry.path_key)
        elif b_op == FileOperationType.DEPLOY and t_op == FileOperationType.REMOVE:
            entries.append(
                ManifestEntry(
                    root_id=target_entry.root_id,
                    relative_path=target_entry.relative_path,
                    required=base_entry.expected,
                    expected=None,
                    mutable=False,
                )
            )
        elif b_op == FileOperationType.REMOVE and t_op == FileOperationType.DEPLOY:
            entries.append(
                ManifestEntry(
                    root_id=target_entry.root_id,
                    relative_path=target_entry.relative_path,
                    required=None,
                    expected=target_entry.expected,
                    mutable=target_entry.mutable,
                )
            )
            from_target.append(target_entry.path_key)
        elif b_op == FileOperationType.REMOVE and t_op == FileOperationType.REMOVE:
            continue
        elif b_op == FileOperationType.REQUIRE and t_op == FileOperationType.REQUIRE:
            if base_entry.required == target_entry.required:
                continue
            if base_entry.required is None or target_entry.required is None:
                raise ManifestValidationError(
                    f"Contradictory REQUIRE transition on {target_entry.path_key!r}: "
                    f"base requires {base_entry.required!r}, target requires {target_entry.required!r}.",
                    mod_id=new_mod_id,
                    path_key=target_entry.path_key,
                )
            if is_hex_digest(base_entry.required) and is_hex_digest(
                target_entry.required
            ):
                raise ManifestValidationError(
                    f"Contradictory REQUIRE hashes on {target_entry.path_key!r}: "
                    f"base requires {base_entry.required!r}, target requires {target_entry.required!r}.",
                    mod_id=new_mod_id,
                    path_key=target_entry.path_key,
                )
            if base_entry.required == "*" and is_hex_digest(target_entry.required):
                entries.append(target_entry)
        elif b_op == FileOperationType.REQUIRE and t_op == FileOperationType.DEPLOY:
            if (
                base_entry.required is None
                or (base_entry.required == "*" and target_entry.required is None)
                or (
                    is_hex_digest(base_entry.required)
                    and (
                        target_entry.expected != base_entry.required
                        or target_entry.required is None
                        or (
                            is_hex_digest(target_entry.required)
                            and target_entry.required != base_entry.required
                        )
                    )
                )
            ):
                raise ManifestValidationError(
                    f"Contradictory REQUIRE->DEPLOY transition on {target_entry.path_key!r}: "
                    f"active base REQUIRE ({base_entry.required!r}) forbids DEPLOY "
                    f"(required={target_entry.required!r}, expected={target_entry.expected!r}).",
                    mod_id=new_mod_id,
                    path_key=target_entry.path_key,
                )
            entries.append(target_entry)
            from_target.append(target_entry.path_key)
        elif b_op == FileOperationType.REQUIRE and t_op == FileOperationType.REMOVE:
            raise ManifestValidationError(
                f"Contradictory REQUIRE->REMOVE transition on {target_entry.path_key!r}: "
                f"active base REQUIRE ({base_entry.required!r}) forbids REMOVE.",
                mod_id=new_mod_id,
                path_key=target_entry.path_key,
            )
        elif b_op == FileOperationType.DEPLOY and t_op == FileOperationType.REQUIRE:
            if target_entry.required is None:
                entries.append(
                    ManifestEntry(
                        root_id=target_entry.root_id,
                        relative_path=target_entry.relative_path,
                        required=base_entry.expected,
                        expected=None,
                        mutable=False,
                    )
                )
            elif target_entry.required in ("*", base_entry.expected):
                entries.append(target_entry)
            elif is_hex_digest(target_entry.required):
                if (
                    base_entry.required == target_entry.required
                    or bl_hash == target_entry.required
                ):
                    entries.append(
                        ManifestEntry(
                            root_id=target_entry.root_id,
                            relative_path=target_entry.relative_path,
                            required=base_entry.expected,
                            expected=target_entry.required,
                            mutable=False,
                        )
                    )
                    from_baseline.append(target_entry.path_key)
                elif base_entry.required in ("*", "?") and baseline is None:
                    unresolved.append(target_entry.path_key)
                else:
                    raise ManifestValidationError(
                        f"Contradictory DEPLOY->REQUIRE transition on {target_entry.path_key!r}: "
                        f"cannot satisfy target REQUIRE ({target_entry.required!r}) from base.",
                        mod_id=new_mod_id,
                        path_key=target_entry.path_key,
                    )
        else:
            # REMOVE -> REQUIRE
            if target_entry.required is None:
                entries.append(target_entry)
            elif is_hex_digest(target_entry.required):
                if (
                    base_entry.required == target_entry.required
                    or bl_hash == target_entry.required
                ):
                    entries.append(
                        ManifestEntry(
                            root_id=target_entry.root_id,
                            relative_path=target_entry.relative_path,
                            required=None,
                            expected=target_entry.required,
                            mutable=False,
                        )
                    )
                    from_baseline.append(target_entry.path_key)
                elif base_entry.required == "*" and baseline is None:
                    unresolved.append(target_entry.path_key)
                else:
                    raise ManifestValidationError(
                        f"Contradictory REMOVE->REQUIRE transition on {target_entry.path_key!r}: "
                        f"cannot satisfy target REQUIRE ({target_entry.required!r}) from base.",
                        mod_id=new_mod_id,
                        path_key=target_entry.path_key,
                    )
            else:
                # target_entry.required == "*"
                if is_hex_digest(base_entry.required):
                    entries.append(
                        ManifestEntry(
                            root_id=target_entry.root_id,
                            relative_path=target_entry.relative_path,
                            required=None,
                            expected=base_entry.required,
                            mutable=False,
                        )
                    )
                    from_baseline.append(target_entry.path_key)
                elif bl_hash is not None:
                    entries.append(
                        ManifestEntry(
                            root_id=target_entry.root_id,
                            relative_path=target_entry.relative_path,
                            required=None,
                            expected=bl_hash,
                            mutable=False,
                        )
                    )
                    from_baseline.append(target_entry.path_key)
                else:
                    unresolved.append(target_entry.path_key)

    delta = ModManifest(
        template=MANIFEST_TEMPLATE_VERSION,
        mod_id=new_mod_id,
        transfer=transfer,
        requires_mods=req_mods,
        entries=tuple(entries),
    )
    return ManifestDiffResult(
        manifest=delta,
        required_payloads_from_target=tuple(from_target),
        required_payloads_from_baseline=tuple(from_baseline),
        unresolved_wildcards=tuple(unresolved),
    )


__all__ = [
    "capture_installed_mod",
    "diff_mod_manifests",
    "diff_snapshots",
    "register_mod_from_directory",
]
