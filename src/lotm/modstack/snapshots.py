"""
@file src/lotm/modstack/snapshots.py
@brief Baseline game snapshots (initiate_game, materialize_payloads) and library discovery for lotm.modstack.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

from .database import ModStackDB
from .exceptions import (
    DependencyLockError,
    DriftError,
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
    get_file_identity,
    hash_file_checked,
    prune_empty_dirs,
    stream_copy_with_hash,
    unlink_file,
)
from .models import (
    MANIFEST_TEMPLATE_VERSION,
    CancelCallback,
    FileOperationType,
    LibraryScanResult,
    ManifestEntry,
    ModManifest,
    ModOrigin,
    ModRecord,
    ModStatus,
    ProgressCallback,
    ProgressEvent,
    TransferMode,
)
from .paths import (
    normalize_path_key,
    split_and_validate_path_key,
    to_extended_path,
    validate_mod_id,
)
from .recovery import probe_file_state
from .store_ops import (
    archive_dir,
    assert_no_running_game,
    ensure_dir_exists,
    get_mod_record,
    library_dir,
    next_order_index,
    next_path_depth,
    remove_tree_safe,
    require_no_pending_recovery,
    resolve_mod_row,
    scan_root_files,
)


def initiate_game(
    db: ModStackDB,
    store_dir: Path,
    mod_id: str,
    roots: Sequence[str],
    *,
    copy_payloads: bool = False,
    allow_active_mods: bool = False,
    check_running_game: bool = True,
    on_progress: ProgressCallback | None = None,
    is_cancelled: CancelCallback | None = None,
) -> ModRecord:
    """Capture an existing game installation across selected roots as an active baseline mod."""
    validate_mod_id(mod_id)
    if not isinstance(copy_payloads, bool):
        raise TypeError(
            f"copy_payloads must be a bool, got {type(copy_payloads).__name__}."
        )
    if not isinstance(allow_active_mods, bool):
        raise TypeError(
            f"allow_active_mods must be a bool, got {type(allow_active_mods).__name__}."
        )
    if isinstance(roots, (str, bytes)) or not isinstance(roots, Sequence):
        raise TypeError("roots must be a non-empty sequence of root ID strings.")
    if not roots:
        raise ValueError("roots cannot be empty.")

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
                    f"Cannot initiate_game {mod_id!r} while active mod(s) are enabled: "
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
        selected_ids: list[str] = []
        for rid in roots:
            if not isinstance(rid, str):
                raise TypeError(
                    f"roots entries must be strings, got {type(rid).__name__}."
                )
            if rid not in all_roots:
                raise ModStackError(f"Root {rid!r} is not registered.")
            if rid not in selected_ids:
                selected_ids.append(rid)

        touched_roots = {rid: all_roots[rid] for rid in selected_ids}
        assert_no_running_game(touched_roots, enabled=check_running_game)

        if is_cancelled is not None and is_cancelled():
            raise ModStackCancelledError("initiate_game cancelled before start.")

        scanned: list[tuple[str, str, str, Path]] = []
        for rid in selected_ids:
            root_files = scan_root_files(store_dir, all_roots[rid])
            for rel_norm in sorted(root_files):
                rel_posix, fs_path = root_files[rel_norm]
                path_key = f"{rid}/{rel_posix}"
                split_and_validate_path_key(path_key, mod_id=mod_id)
                nk = normalize_path_key(path_key)
                scanned.append((nk, rid, rel_posix, fs_path))

        if not scanned:
            raise ModStackError(
                f"No regular files found in selected roots {selected_ids!r} to snapshot for {mod_id!r}."
            )

        existing_owners: list[str] = []
        colliding_paths: list[str] = []
        for nk, rid, rel_posix, _ in scanned:
            row = db.connection.execute(
                "SELECT mod_id FROM stack_entries "
                "WHERE normalized_key = ? AND operation_type != 'require' "
                "ORDER BY depth DESC LIMIT 1;",
                (nk,),
            ).fetchone()
            if row is not None:
                owner = str(row["mod_id"])
                if owner not in existing_owners:
                    existing_owners.append(owner)
                colliding_paths.append(f"{rid}/{rel_posix}")
        if colliding_paths:
            raise DependencyLockError(
                f"Cannot initiate_game {mod_id!r}: {len(colliding_paths)} path(s) "
                "already tracked by active mod(s).",
                mod_id=mod_id,
                blocking_mods=tuple(sorted(existing_owners, key=str.lower)),
                blocking_paths=tuple(colliding_paths),
            )

        ensure_dir_exists(dest_dir)
        total_files = len(scanned)
        manifest_entries: list[ManifestEntry] = []
        identities: dict[str, tuple[int, int, int, int, int, str]] = {}
        try:
            for idx, (nk, rid, rel_posix, fs_path) in enumerate(scanned, start=1):
                if is_cancelled is not None and is_cancelled():
                    raise ModStackCancelledError("initiate_game cancelled.")
                if copy_payloads:
                    lib_dest = dest_dir / rid / Path(rel_posix)
                    ensure_parent_dirs_safe(dest_dir, lib_dest)
                    digest = stream_copy_with_hash(
                        fs_path,
                        lib_dest,
                        set_dest_readonly=True,
                        is_cancelled=is_cancelled,
                    )
                else:
                    digest = hash_file_checked(fs_path, is_cancelled=is_cancelled)
                size_b, mtime_ns, ctime_ns, st_dev, st_ino = get_file_identity(fs_path)
                identities[nk] = (size_b, mtime_ns, ctime_ns, st_dev, st_ino, digest)
                manifest_entries.append(
                    ManifestEntry(
                        root_id=rid,
                        relative_path=rel_posix,
                        required=None,
                        expected=digest,
                        mutable=False,
                    )
                )
                if on_progress is not None:
                    on_progress(
                        ProgressEvent(
                            mod_id=mod_id,
                            action="initiate_game",
                            completed_files=idx,
                            total_files=total_files,
                            completed_bytes=0,
                            total_bytes=0,
                            current_path=f"{rid}/{rel_posix}",
                        )
                    )

            manifest = ModManifest(
                template=MANIFEST_TEMPLATE_VERSION,
                mod_id=mod_id,
                transfer=TransferMode.COPY,
                requires_mods=(),
                entries=tuple(manifest_entries),
            )
            manifest.save(dest_dir / "manifest.json")

            next_order = next_order_index(db)
            transfer_col = TransferMode.COPY.value if copy_payloads else None
            with db.transaction() as conn:
                conn.execute(
                    "INSERT INTO mods "
                    "(mod_id, status, order_index, origin, has_payload, development_mode) "
                    "VALUES (?, ?, ?, ?, ?, 0);",
                    (
                        mod_id,
                        ModStatus.ENABLED.value,
                        next_order,
                        ModOrigin.MANAGED.value,
                        int(copy_payloads),
                    ),
                )
                for nk, rid, rel_posix, _ in scanned:
                    size_b, mtime_ns, ctime_ns, st_dev, st_ino, digest = identities[nk]
                    depth = next_path_depth(conn, nk)
                    conn.execute(
                        "INSERT INTO stack_entries "
                        "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                        "stage, required_hash, expected_hash, archived_hash, is_mutable, "
                        "transfer_used, archived, restore_readonly) "
                        "VALUES (?, ?, ?, ?, ?, 'deploy', 'committed', NULL, ?, NULL, 0, ?, 0, 0);",
                        (nk, depth, rid, rel_posix, mod_id, digest, transfer_col),
                    )
                    db.upsert_cached_hash(
                        nk,
                        size_bytes=size_b,
                        mtime_ns=mtime_ns,
                        ctime_ns=ctime_ns,
                        st_dev=st_dev,
                        st_ino=st_ino,
                        hash_value=digest,
                    )
        except BaseException:
            remove_tree_safe(dest_dir)
            raise

        return get_mod_record(db, store_dir, mod_id)


def materialize_payloads(
    db: ModStackDB,
    store_dir: Path,
    mod_id: str,
    *,
    check_running_game: bool = True,
    on_progress: ProgressCallback | None = None,
    is_cancelled: CancelCallback | None = None,
) -> ModRecord:
    """
    Copy verified original files of a snapshot-only mod (``has_payload=0``) into
    ``library/<mod_id>/``, reading from target roots when unshadowed or from the
    lowest-depth overriding mod's ``archive/`` backup when shadowed.
    """
    with StoreLock(store_dir):
        require_no_pending_recovery(db)
        mod_row = resolve_mod_row(db, mod_id)
        canonical_id = str(mod_row["mod_id"])
        if bool(int(mod_row["has_payload"])):
            return get_mod_record(db, store_dir, canonical_id)
        status = ModStatus(str(mod_row["status"]))
        if status != ModStatus.ENABLED:
            raise ModStackError(
                f"Cannot materialize payloads for {canonical_id!r} in status {status.value!r}."
            )

        all_roots = db.get_roots()
        rows = db.connection.execute(
            "SELECT * FROM stack_entries "
            "WHERE mod_id = ? AND operation_type = 'deploy' "
            "ORDER BY normalized_key;",
            (canonical_id,),
        ).fetchall()

        # Resolve each entry's verified source file (target root or lowest overriding mod's archive/)
        sources: list[tuple[str, str, str, Path]] = []
        touched_roots: dict[str, Path] = {}
        for row in rows:
            nk = str(row["normalized_key"])
            rid = str(row["root_id"])
            rel = str(row["relative_path"])
            exp = str(row["expected_hash"])
            upper = db.connection.execute(
                "SELECT mod_id, root_id, relative_path, archived, archived_hash "
                "FROM stack_entries "
                "WHERE normalized_key = ? AND depth > ? AND operation_type != 'require' "
                "ORDER BY depth ASC LIMIT 1;",
                (nk, int(row["depth"])),
            ).fetchone()

            if upper is not None:
                upper_mod_id = str(upper["mod_id"])
                if not bool(int(upper["archived"])):
                    raise DriftError(
                        f"Overriding mod {upper_mod_id!r} did not archive displaced file for "
                        f"{rid}/{rel!r}; cannot materialize {canonical_id!r}.",
                        root_id=rid,
                        relative_path=rel,
                        expected_hash=exp,
                        actual_hash=None,
                        owner_mod_id=canonical_id,
                    )
                upper_arc_root = archive_dir(store_dir, upper_mod_id)
                src_path = (
                    upper_arc_root
                    / str(upper["root_id"])
                    / Path(str(upper["relative_path"]))
                )
                assert_no_reparse_points(upper_arc_root, src_path)
            else:
                root_path = all_roots[rid]
                touched_roots[rid] = root_path
                src_path = root_path / Path(rel)
                assert_no_reparse_points(root_path, src_path)

            sources.append((rid, rel, exp, src_path))

        assert_no_running_game(touched_roots, enabled=check_running_game)
        if is_cancelled is not None and is_cancelled():
            raise ModStackCancelledError("materialize_payloads cancelled before start.")

        # Pre-verify all source files match stack_entries.expected_hash before copying
        for rid, rel, exp, src_path in sources:
            if probe_file_state(src_path) != "regular":
                raise DriftError(
                    f"Missing source file during materialize_payloads: {src_path}",
                    root_id=rid,
                    relative_path=rel,
                    expected_hash=exp,
                    actual_hash=None,
                    owner_mod_id=canonical_id,
                )
            actual = hash_file_checked(src_path, is_cancelled=is_cancelled)
            if actual != exp:
                raise DriftError(
                    f"Source hash mismatch during materialize_payloads at {rid}/{rel!r}: "
                    f"expected {exp}, got {actual}.",
                    root_id=rid,
                    relative_path=rel,
                    expected_hash=exp,
                    actual_hash=actual,
                    owner_mod_id=canonical_id,
                )

        lib_dir = library_dir(store_dir, canonical_id)
        ensure_dir_exists(lib_dir)

        created_files: list[Path] = []
        total = len(sources)
        try:
            for idx, (rid, rel, exp, src_path) in enumerate(sources, start=1):
                if is_cancelled is not None and is_cancelled():
                    raise ModStackCancelledError("materialize_payloads cancelled.")
                lib_dest = lib_dir / rid / Path(rel)
                ensure_parent_dirs_safe(lib_dir, lib_dest)
                try:
                    stream_copy_with_hash(
                        src_path,
                        lib_dest,
                        set_dest_readonly=True,
                        expected_hash=exp,
                        is_cancelled=is_cancelled,
                    )
                except DriftError as exc:
                    raise DriftError(
                        f"Source file changed while materializing {rid}/{rel!r}: "
                        f"expected {exp}, got {exc.actual_hash}.",
                        root_id=rid,
                        relative_path=rel,
                        expected_hash=exp,
                        actual_hash=exc.actual_hash,
                        owner_mod_id=canonical_id,
                    ) from exc
                created_files.append(lib_dest)
                if on_progress is not None:
                    on_progress(
                        ProgressEvent(
                            mod_id=canonical_id,
                            action="materialize_payloads",
                            completed_files=idx,
                            total_files=total,
                            completed_bytes=0,
                            total_bytes=0,
                            current_path=f"{rid}/{rel}",
                        )
                    )

            with db.transaction() as conn:
                conn.execute(
                    "UPDATE mods SET has_payload = 1 WHERE mod_id = ?;",
                    (canonical_id,),
                )
                conn.execute(
                    "UPDATE stack_entries SET transfer_used = 'copy' "
                    "WHERE mod_id = ? AND operation_type = 'deploy' AND transfer_used IS NULL;",
                    (canonical_id,),
                )
        except BaseException:
            for path in reversed(created_files):
                if get_file_attributes(path) is not None:
                    unlink_file(path)
                    prune_empty_dirs(path.parent, lib_dir)
            raise

        return get_mod_record(db, store_dir, canonical_id)


def list_unregistered_library_mods(
    db: ModStackDB,
    store_dir: Path,
) -> tuple[str, ...]:
    """Return sorted ``library/<mod_id>/`` folder names containing ``manifest.json`` not yet in ``mods``."""
    lib_root = store_dir / "library"
    if get_file_attributes(lib_root) is None:
        return ()
    registered_lower = {
        str(r["mod_id"]).lower()
        for r in db.connection.execute("SELECT mod_id FROM mods;").fetchall()
    }
    unregistered: list[str] = []
    with os.scandir(to_extended_path(lib_root)) as it:
        entries = list(it)
    for entry in entries:
        child = lib_root / entry.name
        attrs = get_file_attributes(child)
        if (
            attrs is None
            or (attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0
            or (attrs & _FILE_ATTRIBUTE_DIRECTORY) == 0
        ):
            continue
        if entry.name.lower() in registered_lower:
            continue
        if probe_file_state(child / "manifest.json") == "regular":
            unregistered.append(entry.name)
    return tuple(sorted(unregistered, key=str.lower))


def _scan_library_impl(
    db: ModStackDB,
    store_dir: Path,
    *,
    register: bool,
) -> LibraryScanResult:
    """Scan ``library/`` folders and optionally register valid discovered mods."""
    lib_root = store_dir / "library"
    registered_rows = db.connection.execute(
        "SELECT mod_id FROM mods ORDER BY mod_id COLLATE NOCASE;"
    ).fetchall()
    registered_ids = [str(r["mod_id"]) for r in registered_rows]
    registered_lower = {mid.lower() for mid in registered_ids}

    unregistered_valid: list[str] = []
    newly_registered: list[str] = []
    invalid: list[tuple[str, str]] = []

    if get_file_attributes(lib_root) is not None:
        with os.scandir(to_extended_path(lib_root)) as it:
            entries = sorted(it, key=lambda e: e.name.lower())
        for entry in entries:
            child = lib_root / entry.name
            attrs = get_file_attributes(child)
            if (
                attrs is None
                or (attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0
                or (attrs & _FILE_ATTRIBUTE_DIRECTORY) == 0
            ):
                continue
            if entry.name.lower() in registered_lower:
                continue
            try:
                manifest_path = child / "manifest.json"
                assert_no_reparse_points(child, manifest_path)
                if probe_file_state(manifest_path) != "regular":
                    raise ManifestValidationError(
                        f"Missing or invalid manifest.json in {child}."
                    )
                manifest = ModManifest.load(manifest_path)
                if manifest.mod_id.lower() != entry.name.lower():
                    raise ManifestValidationError(
                        f"Manifest mod_id {manifest.mod_id!r} does not match directory name {entry.name!r}.",
                        mod_id=manifest.mod_id,
                    )
                for m_entry in manifest.entries:
                    if m_entry.operation_type != FileOperationType.DEPLOY:
                        continue
                    payload_path = child / m_entry.root_id / Path(m_entry.relative_path)
                    assert_no_reparse_points(child, payload_path)
                    if probe_file_state(payload_path) != "regular":
                        raise DriftError(
                            f"Missing payload {m_entry.path_key!r} in {child}.",
                            root_id=m_entry.root_id,
                            relative_path=m_entry.relative_path,
                            expected_hash=m_entry.expected,
                            actual_hash=None,
                            owner_mod_id=manifest.mod_id,
                        )
                    actual = hash_file_checked(payload_path)
                    if actual != m_entry.expected:
                        raise DriftError(
                            f"Payload hash mismatch for {m_entry.path_key!r}: "
                            f"expected {m_entry.expected}, got {actual}.",
                            root_id=m_entry.root_id,
                            relative_path=m_entry.relative_path,
                            expected_hash=m_entry.expected,
                            actual_hash=actual,
                            owner_mod_id=manifest.mod_id,
                        )
                if register:
                    with db.transaction() as conn:
                        conn.execute(
                            "INSERT INTO mods "
                            "(mod_id, status, order_index, origin, has_payload, development_mode) "
                            "VALUES (?, ?, NULL, ?, 1, 0);",
                            (
                                manifest.mod_id,
                                ModStatus.DISABLED.value,
                                ModOrigin.DISCOVERED.value,
                            ),
                        )
                        for req in manifest.requires_mods:
                            conn.execute(
                                "INSERT INTO mod_dependencies (mod_id, required_mod_id) VALUES (?, ?);",
                                (manifest.mod_id, req),
                            )
                    registered_lower.add(manifest.mod_id.lower())
                    newly_registered.append(manifest.mod_id)
                else:
                    unregistered_valid.append(manifest.mod_id)
            except (ModStackError, OSError) as exc:
                invalid.append((entry.name, str(exc)))

    all_reg = sorted(registered_ids + newly_registered, key=str.lower)
    return LibraryScanResult(
        registered=tuple(all_reg),
        unregistered=tuple(sorted(unregistered_valid, key=str.lower)),
        invalid=tuple(invalid),
    )


def scan_library(
    db: ModStackDB,
    store_dir: Path,
    *,
    register: bool = True,
) -> LibraryScanResult:
    """Inspect ``library/`` for unregistered mods, acquiring ``StoreLock`` only when ``register=True``."""
    if not isinstance(register, bool):
        raise TypeError(f"register must be a bool, got {type(register).__name__}.")
    if register:
        with StoreLock(store_dir):
            require_no_pending_recovery(db)
            return _scan_library_impl(db, store_dir, register=True)
    return _scan_library_impl(db, store_dir, register=False)


__all__ = [
    "initiate_game",
    "list_unregistered_library_mods",
    "materialize_payloads",
    "scan_library",
]
