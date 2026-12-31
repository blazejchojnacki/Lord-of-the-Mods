"""
@file src/lotm/modstack/revisions.py
@brief Revision listing, restoration, deletion, and pruning for lotm.modstack.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from .database import ModStackDB
from .exceptions import (
    DependencyLockError,
    DriftError,
    ModStackError,
    RequirementError,
    TransferPolicyError,
)
from .filesystem import (
    StoreLock,
    assert_no_reparse_points,
    create_hardlink,
    ensure_parent_dirs_safe,
    get_file_attributes,
    get_file_identity,
    hash_file_checked,
    prune_empty_dirs,
    stream_copy_with_hash,
    unlink_file,
)
from .models import (
    FileOperationType,
    LibraryRevision,
    ManifestEntry,
    ModManifest,
    ModStatus,
    TransferMode,
)
from .paths import (
    normalize_path_key,
    split_and_validate_path_key,
    to_display_path,
)
from .recovery import probe_file_state
from .store_ops import (
    active_require_map,
    archive_to_revisions,
    assert_no_running_game,
    get_locks,
    get_manifest,
    library_dir,
    remove_tree_safe,
    require_no_pending_recovery,
    resolve_mod_row,
    revisions_dir,
    save_manifest_clearing_ro,
)


def _parse_utc_timestamp(value: str) -> datetime:
    """Parse an ISO-8601 timestamp string into a timezone-aware UTC ``datetime``."""
    if not isinstance(value, str) or not value:
        raise ValueError("Timestamp must be a non-empty ISO-8601 string.")
    raw = value[:-1] + "+00:00" if value.endswith("Z") else value
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def list_revisions(
    db: ModStackDB,
    store_dir: Path,
    mod_id: str | None = None,
) -> tuple[LibraryRevision, ...]:
    """List recorded revisions in ``revisions/``, optionally filtered by ``mod_id``."""
    if mod_id is not None:
        rows = db.connection.execute(
            "SELECT * FROM revisions WHERE mod_id = ? "
            "ORDER BY created_at_utc DESC, revision_id, normalized_key;",
            (mod_id,),
        ).fetchall()
    else:
        rows = db.connection.execute(
            "SELECT * FROM revisions "
            "ORDER BY created_at_utc DESC, mod_id COLLATE NOCASE, revision_id, normalized_key;"
        ).fetchall()

    return tuple(
        LibraryRevision(
            revision_id=str(r["revision_id"]),
            mod_id=str(r["mod_id"]),
            root_id=str(r["root_id"]),
            relative_path=str(r["relative_path"]),
            reason=str(r["reason"]),
            hash_value=str(r["hash_value"]),
            created_at_utc=str(r["created_at_utc"]),
            archive_path=to_display_path(
                revisions_dir(store_dir, str(r["mod_id"]))
                / Path(str(r["archive_relpath"]))
            ),
        )
        for r in rows
    )


def restore_library_revision(
    db: ModStackDB,
    store_dir: Path,
    revision_id: str,
    path_key: str,
    *,
    check_running_game: bool = True,
) -> None:
    """
    Restore a single archived revision file back into ``library/<mod_id>/`` (and active target root
    when the owning mod is in unlocked developer mode), backing up replaced bytes as ``'restore_backup'``.
    """
    if not isinstance(revision_id, str) or not revision_id:
        raise ValueError("revision_id must be a non-empty string.")
    if not isinstance(path_key, str):
        raise TypeError(f"path_key must be a string, got {type(path_key).__name__}.")
    split_and_validate_path_key(path_key)
    norm_key = normalize_path_key(path_key)

    with StoreLock(store_dir):
        require_no_pending_recovery(db)
        rev_row = db.connection.execute(
            "SELECT * FROM revisions WHERE revision_id = ? AND normalized_key = ?;",
            (revision_id, norm_key),
        ).fetchone()
        if rev_row is None:
            raise ModStackError(
                f"No revision matching revision_id={revision_id!r}, path_key={path_key!r}."
            )

        mod_row = resolve_mod_row(db, str(rev_row["mod_id"]))
        canonical_id = str(mod_row["mod_id"])
        status = ModStatus(str(mod_row["status"]))
        has_payload = bool(int(mod_row["has_payload"]))
        dev_mode = bool(int(mod_row["development_mode"]))

        if not has_payload:
            raise TransferPolicyError(
                f"Cannot restore revision for snapshot-only mod {canonical_id!r} (has_payload=0).",
                requested_mode="restore_library_revision",
            )
        if status == ModStatus.ENABLED:
            if not dev_mode:
                raise ModStackError(
                    f"Cannot restore revision for active mod {canonical_id!r} outside development mode; "
                    "disable it or enable development mode first."
                )
            locks = get_locks(db, canonical_id)
            if locks:
                raise DependencyLockError(
                    f"Cannot restore revision for {canonical_id!r}: blocked by {', '.join(locks)}.",
                    mod_id=canonical_id,
                    blocking_mods=locks,
                )

        old_manifest = get_manifest(db, store_dir, canonical_id)
        matching_entry = next(
            (e for e in old_manifest.entries if e.normalized_key == norm_key),
            None,
        )
        if (
            matching_entry is None
            or matching_entry.operation_type != FileOperationType.DEPLOY
        ):
            raise ModStackError(
                f"Cannot restore revision for {path_key!r}: path is not a DEPLOY entry in "
                f"{canonical_id!r}'s manifest."
            )

        rid = str(rev_row["root_id"])
        rel = matching_entry.relative_path
        expected_hash = str(rev_row["hash_value"])
        rev_root = revisions_dir(store_dir, canonical_id)
        src_rev = rev_root / Path(str(rev_row["archive_relpath"]))
        assert_no_reparse_points(rev_root, src_rev)
        if probe_file_state(src_rev) != "regular":
            raise DriftError(
                f"Revision archive file missing: {src_rev}",
                root_id=rid,
                relative_path=rel,
                expected_hash=expected_hash,
                actual_hash=None,
                owner_mod_id=canonical_id,
            )
        actual_rev_hash = hash_file_checked(src_rev)
        if actual_rev_hash != expected_hash:
            raise DriftError(
                f"Revision archive hash mismatch at {src_rev}: "
                f"expected {expected_hash}, got {actual_rev_hash}.",
                root_id=rid,
                relative_path=rel,
                expected_hash=expected_hash,
                actual_hash=actual_rev_hash,
                owner_mod_id=canonical_id,
            )

        all_roots = db.get_roots()
        lib_dir = library_dir(store_dir, canonical_id)
        lib_dest = lib_dir / rid / Path(rel)
        assert_no_reparse_points(lib_dir, lib_dest)

        active_dev = status == ModStatus.ENABLED and dev_mode
        transfer_used: str | None = None
        if active_dev:
            active_reqs = active_require_map(db, exclude_mod_id=canonical_id)
            for req_owner, req_hash in active_reqs.get(norm_key, ()):
                if req_hash is None or (req_hash != "*" and expected_hash != req_hash):
                    raise RequirementError(
                        f"Restoring {rid}/{rel!r} to hash {expected_hash} violates active "
                        f"REQUIRE ({req_hash!r}) held by {req_owner!r}.",
                        mod_id=canonical_id,
                        root_id=rid,
                        relative_path=rel,
                        required_hash=req_hash,
                        actual_hash=expected_hash,
                        blocking_mod_id=req_owner,
                    )
            if rid in all_roots:
                assert_no_running_game(
                    {rid: all_roots[rid]}, enabled=check_running_game
                )
            se_row = db.connection.execute(
                "SELECT transfer_used FROM stack_entries "
                "WHERE mod_id = ? AND normalized_key = ?;",
                (canonical_id, norm_key),
            ).fetchone()
            if se_row is not None and se_row["transfer_used"] is not None:
                transfer_used = str(se_row["transfer_used"])

        restored_disk = False
        try:
            if active_dev and rid in all_roots:
                target = all_roots[rid] / Path(rel)
                assert_no_reparse_points(all_roots[rid], target)
                if transfer_used == TransferMode.MOVE.value:
                    if probe_file_state(target) == "regular":
                        archive_to_revisions(
                            db,
                            store_dir,
                            canonical_id,
                            rid,
                            rel,
                            target,
                            reason="restore_backup",
                        )
                    ensure_parent_dirs_safe(all_roots[rid], target)
                    stream_copy_with_hash(src_rev, target, set_dest_readonly=False)
                elif transfer_used == TransferMode.HARDLINK.value:
                    if probe_file_state(lib_dest) == "regular":
                        archive_to_revisions(
                            db,
                            store_dir,
                            canonical_id,
                            rid,
                            rel,
                            lib_dest,
                            reason="restore_backup",
                        )
                    ensure_parent_dirs_safe(lib_dir, lib_dest)
                    stream_copy_with_hash(src_rev, lib_dest, set_dest_readonly=False)
                    if probe_file_state(target) == "regular":
                        unlink_file(target)
                    ensure_parent_dirs_safe(all_roots[rid], target)
                    create_hardlink(lib_dest, target, set_dest_readonly=False)
                else:
                    if probe_file_state(lib_dest) == "regular":
                        archive_to_revisions(
                            db,
                            store_dir,
                            canonical_id,
                            rid,
                            rel,
                            lib_dest,
                            reason="restore_backup",
                        )
                    ensure_parent_dirs_safe(lib_dir, lib_dest)
                    stream_copy_with_hash(src_rev, lib_dest, set_dest_readonly=False)
                    ensure_parent_dirs_safe(all_roots[rid], target)
                    stream_copy_with_hash(src_rev, target, set_dest_readonly=False)

                restored_disk = True
                size_b, mtime_ns, ctime_ns, st_dev, st_ino = get_file_identity(target)
                with db.transaction() as conn:
                    conn.execute(
                        "UPDATE stack_entries SET expected_hash = ? "
                        "WHERE mod_id = ? AND normalized_key = ?;",
                        (expected_hash, canonical_id, norm_key),
                    )
                    db.upsert_cached_hash(
                        norm_key,
                        size_bytes=size_b,
                        mtime_ns=mtime_ns,
                        ctime_ns=ctime_ns,
                        st_dev=st_dev,
                        st_ino=st_ino,
                        hash_value=expected_hash,
                    )
            else:
                if probe_file_state(lib_dest) == "regular":
                    archive_to_revisions(
                        db,
                        store_dir,
                        canonical_id,
                        rid,
                        rel,
                        lib_dest,
                        reason="restore_backup",
                    )
                ensure_parent_dirs_safe(lib_dir, lib_dest)
                dest_ro = not matching_entry.mutable and not dev_mode
                stream_copy_with_hash(src_rev, lib_dest, set_dest_readonly=dest_ro)
                restored_disk = True
        finally:
            if restored_disk:
                new_entries = tuple(
                    ManifestEntry(
                        root_id=e.root_id,
                        relative_path=e.relative_path,
                        required=e.required,
                        expected=expected_hash
                        if e.normalized_key == norm_key
                        else e.expected,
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


def delete_revision(
    db: ModStackDB,
    store_dir: Path,
    revision_id: str,
    path_key: str | None = None,
) -> int:
    """
    Delete a recorded revision (or a single ``path_key`` within it) from disk and ``modstack.db``.

    Returns the number of deleted ``revisions`` rows.
    """
    if not isinstance(revision_id, str) or not revision_id:
        raise ValueError("revision_id must be a non-empty string.")
    filter_nk: str | None = None
    if path_key is not None:
        if not isinstance(path_key, str):
            raise TypeError(
                f"path_key must be a string or None, got {type(path_key).__name__}."
            )
        split_and_validate_path_key(path_key)
        filter_nk = normalize_path_key(path_key)

    with StoreLock(store_dir):
        require_no_pending_recovery(db)
        if filter_nk is not None:
            rows = db.connection.execute(
                "SELECT * FROM revisions WHERE revision_id = ? AND normalized_key = ?;",
                (revision_id, filter_nk),
            ).fetchall()
        else:
            rows = db.connection.execute(
                "SELECT * FROM revisions WHERE revision_id = ?;",
                (revision_id,),
            ).fetchall()

        if not rows:
            return 0

        revs_base = store_dir / "revisions"
        for r in rows:
            mid = str(r["mod_id"])
            mod_rev_root = revisions_dir(store_dir, mid)
            file_path = mod_rev_root / Path(str(r["archive_relpath"]))
            assert_no_reparse_points(revs_base, file_path)
            if probe_file_state(file_path) == "regular":
                unlink_file(file_path)
                prune_empty_dirs(file_path.parent, revs_base)

        with db.transaction() as conn:
            if filter_nk is not None:
                cur = conn.execute(
                    "DELETE FROM revisions WHERE revision_id = ? AND normalized_key = ?;",
                    (revision_id, filter_nk),
                )
            else:
                cur = conn.execute(
                    "DELETE FROM revisions WHERE revision_id = ?;",
                    (revision_id,),
                )
            return cur.rowcount


def prune_revisions(
    db: ModStackDB,
    store_dir: Path,
    *,
    mod_id: str | None = None,
    keep_latest: int | None = None,
    older_than_utc: str | None = None,
) -> int:
    """
    Prune revisions beyond ``keep_latest`` per mod and/or older than ``older_than_utc``.

    Removes on-disk revision directories before deleting rows from ``revisions`` and
    returns the number of deleted revision rows.
    """
    if keep_latest is None and older_than_utc is None:
        raise ValueError("Specify at least one of keep_latest or older_than_utc.")
    if keep_latest is not None:
        if isinstance(keep_latest, bool) or not isinstance(keep_latest, int):
            raise TypeError(
                f"keep_latest must be an integer or None, got {type(keep_latest).__name__}."
            )
        if keep_latest < 0:
            raise ValueError("keep_latest must be >= 0.")

    cutoff_dt: datetime | None = None
    if older_than_utc is not None:
        if not isinstance(older_than_utc, str):
            raise TypeError(
                f"older_than_utc must be an ISO-8601 string or None, got {type(older_than_utc).__name__}."
            )
        cutoff_dt = _parse_utc_timestamp(older_than_utc)

    with StoreLock(store_dir):
        require_no_pending_recovery(db)
        if mod_id is not None:
            mod_rows = db.connection.execute(
                "SELECT DISTINCT mod_id FROM revisions WHERE mod_id = ?;", (mod_id,)
            ).fetchall()
        else:
            mod_rows = db.connection.execute(
                "SELECT DISTINCT mod_id FROM revisions ORDER BY mod_id COLLATE NOCASE;"
            ).fetchall()

        deleted_rows = 0
        for m_row in mod_rows:
            mid = str(m_row["mod_id"])
            rev_groups = db.connection.execute(
                "SELECT revision_id, MAX(created_at_utc) AS ts "
                "FROM revisions WHERE mod_id = ? "
                "GROUP BY revision_id "
                "ORDER BY ts DESC, revision_id DESC;",
                (mid,),
            ).fetchall()
            to_prune: list[str] = []
            for idx, group in enumerate(rev_groups):
                rev_id = str(group["revision_id"])
                over_count = keep_latest is not None and idx >= keep_latest
                is_old = cutoff_dt is not None and (
                    _parse_utc_timestamp(str(group["ts"])) < cutoff_dt
                )
                if over_count or is_old:
                    to_prune.append(rev_id)

            mod_rev_root = revisions_dir(store_dir, mid)
            for rev_id in to_prune:
                rev_dir = mod_rev_root / rev_id
                if get_file_attributes(rev_dir) is not None:
                    remove_tree_safe(rev_dir)
                with db.transaction() as conn:
                    cur = conn.execute(
                        "DELETE FROM revisions WHERE mod_id = ? AND revision_id = ?;",
                        (mid, rev_id),
                    )
                    deleted_rows += cur.rowcount
            if get_file_attributes(mod_rev_root) is not None:
                prune_empty_dirs(mod_rev_root, store_dir / "revisions")
        return deleted_rows


__all__ = [
    "delete_revision",
    "list_revisions",
    "prune_revisions",
    "restore_library_revision",
]
