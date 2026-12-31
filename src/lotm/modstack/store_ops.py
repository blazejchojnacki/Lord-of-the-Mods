"""
@file src/lotm/modstack/store_ops.py
@brief Shared store filesystem, DB query, DAG/lock, and revision helpers for lotm.modstack.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
import sqlite3
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

from .database import ModStackDB
from .exceptions import (
    FileLockError,
    ModStackError,
    RecoveryRequiredError,
    TransferPolicyError,
)
from .filesystem import (
    _FILE_ATTRIBUTE_DIRECTORY,
    _FILE_ATTRIBUTE_REPARSE_POINT,
    ERROR_SHARING_VIOLATION,
    detect_running_processes_in_roots,
    ensure_parent_dirs_safe,
    get_file_attributes,
    get_file_identity,
    hash_file_checked,
    is_readonly,
    set_readonly,
    stream_copy_with_hash,
    unlink_file,
    volume_supports_hardlinks,
)
from .models import (
    CancelCallback,
    CrossVolumePolicy,
    FileOperationType,
    LibraryRevision,
    ManifestEntry,
    ModManifest,
    ModOrigin,
    ModRecord,
    ModStatus,
    TransferMode,
)
from .paths import (
    is_path_within,
    normalize_path_key,
    to_display_path,
    to_extended_path,
)


def ensure_dir_exists(path: Path) -> None:
    """Create ``path`` (and parents) via Win32 extended paths while rejecting reparse points."""
    attrs = get_file_attributes(path)
    if attrs is not None:
        if (attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0:
            raise ModStackError(f"Reparse point forbidden at store directory: {path}")
        if (attrs & _FILE_ATTRIBUTE_DIRECTORY) == 0:
            raise NotADirectoryError(f"Expected directory, found file: {path}")
        return
    os.makedirs(to_extended_path(path), exist_ok=True)


def remove_tree_safe(root_dir: Path) -> None:
    """Recursively remove files and directories under ``root_dir`` without following reparse points."""
    attrs = get_file_attributes(root_dir)
    if attrs is None:
        return
    if (attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0:
        raise ModStackError(f"Refusing to remove reparse point: {root_dir}")
    if (attrs & _FILE_ATTRIBUTE_DIRECTORY) == 0:
        unlink_file(root_dir)
        return

    dirs: list[Path] = []
    stack: list[Path] = [root_dir]
    while stack:
        cur = stack.pop()
        dirs.append(cur)
        with os.scandir(to_extended_path(cur)) as it:
            entries = list(it)
        for entry in entries:
            child = cur / entry.name
            child_attrs = get_file_attributes(child)
            if child_attrs is None:  # pragma: no cover - concurrent delete
                continue
            if (child_attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0:
                raise ModStackError(f"Refusing to remove reparse point: {child}")
            if (child_attrs & _FILE_ATTRIBUTE_DIRECTORY) != 0:
                stack.append(child)
            else:
                unlink_file(child)

    for directory in reversed(dirs):
        if is_readonly(directory):
            set_readonly(directory, False)
        os.rmdir(to_extended_path(directory))


def require_no_pending_recovery(db: ModStackDB) -> None:
    """Raise ``RecoveryRequiredError`` if an intent or in-flight mod requires recovery."""
    intent = db.get_pending_intent()
    if intent is not None:
        raise RecoveryRequiredError(
            "Pending transaction_intent detected; run recover() before continuing.",
            mod_id=str(intent["mod_id"]),
            path_key=f"{intent['root_id']}/{intent['relative_path']}",
        )
    inflight = db.get_inflight_mod()
    if inflight is not None:
        raise RecoveryRequiredError(
            f"Mod {inflight['mod_id']!r} is in-flight ({inflight['status']!r}); "
            "run recover() before continuing.",
            mod_id=str(inflight["mod_id"]),
        )


def cross_volume_policy(db: ModStackDB) -> CrossVolumePolicy:
    """Return the configured ``CrossVolumePolicy`` stored in metadata."""
    raw = db.get_metadata("cross_volume_policy")
    if raw is None:
        return CrossVolumePolicy.ERROR
    return CrossVolumePolicy(raw)


def resolve_mod_row(db: ModStackDB, mod_id: str) -> sqlite3.Row:
    """Look up a registered mod row by ``mod_id`` (case-insensitive) or raise ``ModStackError``."""
    row = db.connection.execute(
        "SELECT * FROM mods WHERE mod_id = ?;", (mod_id,)
    ).fetchone()
    if not isinstance(row, sqlite3.Row):
        raise ModStackError(f"Mod {mod_id!r} is not registered.")
    return row


def library_dir(store_dir: Path, mod_id: str) -> Path:
    """Return ``store/library/<mod_id>``."""
    return store_dir / "library" / mod_id


def archive_dir(store_dir: Path, mod_id: str) -> Path:
    """Return ``store/archive/<mod_id>``."""
    return store_dir / "archive" / mod_id


def revisions_dir(store_dir: Path, mod_id: str) -> Path:
    """Return ``store/revisions/<mod_id>``."""
    return store_dir / "revisions" / mod_id


def save_manifest_clearing_ro(
    store_dir: Path,
    mod_id: str,
    manifest: ModManifest,
) -> None:
    """Clear read-only on ``library/<mod_id>/manifest.json`` if needed and write atomically."""
    manifest_path = library_dir(store_dir, mod_id) / "manifest.json"
    if is_readonly(manifest_path):
        set_readonly(manifest_path, False)
    manifest.save(manifest_path)


def read_hash_with_optional_cache(
    db: ModStackDB,
    path: Path,
    normalized_key: str,
    *,
    full_hash: bool = False,
    is_cancelled: CancelCallback | None = None,
) -> str:
    """Compute file hash, reading ``file_status_cache`` when ``full_hash=False``."""
    if not full_hash:
        size_b, mtime_ns, ctime_ns, st_dev, st_ino = get_file_identity(path)
        cached = db.get_cached_hash(
            normalized_key,
            size_bytes=size_b,
            mtime_ns=mtime_ns,
            ctime_ns=ctime_ns,
            st_dev=st_dev,
            st_ino=st_ino,
        )
        if cached is not None:
            return cached
    return hash_file_checked(path, is_cancelled=is_cancelled)


def resolve_transfer_mode(
    db: ModStackDB,
    entry: ManifestEntry,
    manifest: ModManifest,
    override: TransferMode | None,
    root_path: Path,
    lib_dir: Path,
) -> TransferMode | None:
    """Resolve the effective ``TransferMode`` for ``entry`` respecting mutability and volume policy."""
    if entry.operation_type != FileOperationType.DEPLOY:
        return None
    if entry.mutable:
        return TransferMode.COPY

    requested = override if override is not None else manifest.transfer
    if requested != TransferMode.HARDLINK:
        return requested

    lib_dev = os.lstat(to_extended_path(lib_dir)).st_dev
    root_dev = os.lstat(to_extended_path(root_path)).st_dev
    if lib_dev == root_dev and volume_supports_hardlinks(root_path):
        return TransferMode.HARDLINK

    policy = cross_volume_policy(db)
    if policy == CrossVolumePolicy.COPY:
        return TransferMode.COPY
    if policy == CrossVolumePolicy.MOVE:
        return TransferMode.MOVE
    reason = (
        "Hardlink on non-hardlink-capable filesystem"
        if lib_dev == root_dev
        else "Hardlink across different volumes"
    )
    raise TransferPolicyError(
        f"{reason} blocked by cross_volume_policy='error' for {entry.path_key!r}.",
        root_id=entry.root_id,
        relative_path=entry.relative_path,
        requested_mode=TransferMode.HARDLINK.value,
    )


def scan_root_files(
    store_dir: Path,
    root_path: Path,
) -> dict[str, tuple[str, Path]]:
    """
    Walk regular files under ``root_path`` excluding ``store_dir`` (Option a).

    Returns ``{normalize_path_key(rel_posix): (rel_posix, display_path)}``.
    """
    files: dict[str, tuple[str, Path]] = {}
    stack: list[tuple[Path, str]] = [(root_path, "")]
    while stack:
        cur_dir, rel_prefix = stack.pop()
        if is_path_within(cur_dir, store_dir):
            continue
        attrs = get_file_attributes(cur_dir)
        if attrs is None or (attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0:
            continue
        with os.scandir(to_extended_path(cur_dir)) as it:
            entries = list(it)
        for entry in entries:
            child = cur_dir / entry.name
            if is_path_within(child, store_dir):
                continue
            child_attrs = get_file_attributes(child)
            if (
                child_attrs is None
                or (child_attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0
            ):
                continue
            rel_posix = f"{rel_prefix}/{entry.name}" if rel_prefix else entry.name
            if (child_attrs & _FILE_ATTRIBUTE_DIRECTORY) != 0:
                stack.append((child, rel_posix))
            else:
                files[normalize_path_key(rel_posix)] = (
                    rel_posix,
                    to_display_path(child),
                )
    return files


def running_game_check(
    roots_subset: Mapping[str, Path],
    *,
    enabled: bool,
) -> tuple[tuple[tuple[int, Path, str], ...], tuple[str, ...]]:
    """Detect running executables inside ``roots_subset`` when process checks are enabled."""
    if not enabled or not roots_subset:
        return ((), ())
    return detect_running_processes_in_roots(roots_subset)


def assert_no_running_game(
    roots_subset: Mapping[str, Path],
    *,
    enabled: bool,
) -> None:
    """Raise ``FileLockError`` if a running process is detected inside ``roots_subset``."""
    proc_matches, _ = running_game_check(roots_subset, enabled=enabled)
    if proc_matches:
        pid, exe, rid = proc_matches[0]
        raise FileLockError(
            exe,
            ERROR_SHARING_VIOLATION,
            message=(
                f"Running process (pid={pid}) detected in target root {rid!r}: {exe}"
            ),
        )


def archive_to_revisions(
    db: ModStackDB,
    store_dir: Path,
    mod_id: str,
    root_id: str,
    relative_path: str,
    source_file: Path,
    *,
    reason: str,
    revision_id: str | None = None,
) -> LibraryRevision:
    """Copy ``source_file`` into ``revisions/<mod_id>/<rev_id>/<root_id>/<rel>`` and record DB row."""
    rev_id = revision_id or uuid.uuid4().hex[:16]
    rev_rel = Path(rev_id) / root_id / Path(relative_path)
    rev_root = revisions_dir(store_dir, mod_id)
    rev_dest = rev_root / rev_rel
    ensure_dir_exists(rev_root)
    ensure_parent_dirs_safe(rev_root, rev_dest)
    digest = stream_copy_with_hash(source_file, rev_dest, set_dest_readonly=False)
    created_at = datetime.now(UTC).isoformat()
    norm_key = normalize_path_key(f"{root_id}/{relative_path}")
    archive_relpath = rev_rel.as_posix()
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO revisions "
            "(revision_id, mod_id, normalized_key, root_id, relative_path, reason, "
            "hash_value, created_at_utc, archive_relpath) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);",
            (
                rev_id,
                mod_id,
                norm_key,
                root_id,
                relative_path,
                reason,
                digest,
                created_at,
                archive_relpath,
            ),
        )
    return LibraryRevision(
        revision_id=rev_id,
        mod_id=mod_id,
        root_id=root_id,
        relative_path=relative_path,
        reason=reason,
        hash_value=digest,
        created_at_utc=created_at,
        archive_path=to_display_path(rev_dest),
    )


def active_require_map(
    db: ModStackDB,
    *,
    exclude_mod_id: str | None = None,
) -> dict[str, list[tuple[str, str | None]]]:
    """Return ``{normalized_key: [(owner_mod_id, required_hash), ...]}`` for active REQUIRE rows."""
    req_rows = db.connection.execute(
        "SELECT normalized_key, mod_id, required_hash FROM stack_entries "
        "WHERE operation_type = 'require';"
    ).fetchall()
    active_reqs: dict[str, list[tuple[str, str | None]]] = {}
    exclude_lower = exclude_mod_id.lower() if exclude_mod_id is not None else None
    for r in req_rows:
        owner = str(r["mod_id"])
        if exclude_lower is not None and owner.lower() == exclude_lower:
            continue
        nk = str(r["normalized_key"])
        active_reqs.setdefault(nk, []).append(
            (
                owner,
                str(r["required_hash"]) if r["required_hash"] is not None else None,
            )
        )
    return active_reqs


def next_order_index(db: ModStackDB) -> int:
    """Return the next available monotonic ``mods.order_index`` value."""
    row = db.connection.execute("SELECT MAX(order_index) AS m FROM mods;").fetchone()
    if row is not None and row["m"] is not None:
        return int(row["m"]) + 1
    return 1


def next_path_depth(conn: sqlite3.Connection, normalized_key: str) -> int:
    """Return the next available ``stack_entries.depth`` for ``normalized_key``."""
    row = conn.execute(
        "SELECT MAX(depth) AS d FROM stack_entries WHERE normalized_key = ?;",
        (normalized_key,),
    ).fetchone()
    if row is not None and row["d"] is not None:
        return int(row["d"]) + 1
    return 1


def get_manifest(db: ModStackDB, store_dir: Path, mod_id: str) -> ModManifest:
    """Load and return the Template-1 ``ModManifest`` for a registered mod."""
    row = resolve_mod_row(db, mod_id)
    canonical_id = str(row["mod_id"])
    manifest_path = library_dir(store_dir, canonical_id) / "manifest.json"
    if get_file_attributes(manifest_path) is None:
        raise ModStackError(
            f"Manifest file missing for registered mod {canonical_id!r}: {manifest_path}"
        )
    return ModManifest.load(manifest_path)


def get_locks(db: ModStackDB, mod_id: str) -> tuple[str, ...]:
    """
    Return all enabled mods blocking ``disable(mod_id)`` via path overrides or ``requires_mods``.

    Sibling ``REQUIRE`` entries never lock each other.
    """
    row = resolve_mod_row(db, mod_id)
    canonical_id = str(row["mod_id"])
    if str(row["status"]) == ModStatus.DISABLED.value:
        return ()

    path_rows = db.connection.execute(
        "SELECT DISTINCT upper.mod_id "
        "FROM stack_entries AS target "
        "JOIN stack_entries AS upper "
        "  ON upper.normalized_key = target.normalized_key "
        " AND upper.depth > target.depth "
        "WHERE target.mod_id = ? "
        "  AND target.operation_type != 'require';",
        (canonical_id,),
    ).fetchall()

    dep_rows = db.connection.execute(
        "SELECT DISTINCT d.mod_id "
        "FROM mod_dependencies AS d "
        "JOIN mods AS u ON u.mod_id = d.mod_id "
        "WHERE d.required_mod_id = ? "
        "  AND u.status != 'disabled';",
        (canonical_id,),
    ).fetchall()

    blockers = {str(r["mod_id"]) for r in path_rows} | {
        str(r["mod_id"]) for r in dep_rows
    }
    blockers.discard(canonical_id)
    return tuple(sorted(blockers, key=str.lower))


def get_disable_order(db: ModStackDB, mod_id: str) -> tuple[str, ...]:
    """Return a deterministic topological disable order (dependents first, ``mod_id`` last)."""
    row = resolve_mod_row(db, mod_id)
    canonical_id = str(row["mod_id"])
    if str(row["status"]) == ModStatus.DISABLED.value:
        return ()

    nodes: set[str] = {canonical_id}
    queue: list[str] = [canonical_id]
    blockers_of: dict[str, set[str]] = {}
    while queue:
        cur = queue.pop()
        cur_blockers = set(get_locks(db, cur))
        blockers_of[cur] = cur_blockers
        for blk in cur_blockers:
            if blk not in nodes:
                nodes.add(blk)
                queue.append(blk)

    order_rows = db.connection.execute(
        "SELECT mod_id, order_index FROM mods WHERE status != 'disabled';"
    ).fetchall()
    order_map = {
        str(r["mod_id"]): int(r["order_index"])
        for r in order_rows
        if r["order_index"] is not None
    }

    in_degree: dict[str, int] = {n: len(blockers_of.get(n, set())) for n in nodes}
    dependents_of: dict[str, list[str]] = {n: [] for n in nodes}
    for blocked, blks in blockers_of.items():
        for blk in blks:
            dependents_of[blk].append(blocked)

    result: list[str] = []
    ready = [n for n, deg in in_degree.items() if deg == 0]
    while ready:
        ready.sort(key=lambda m: (-order_map.get(m, -1), m.lower()))
        chosen = ready.pop(0)
        result.append(chosen)
        for nxt in dependents_of[chosen]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                ready.append(nxt)

    if len(result) != len(nodes):  # pragma: no cover - acyclic by depth/order invariant
        raise ModStackError(
            f"Cyclic dependency detected while computing disable order for {canonical_id!r}."
        )
    return tuple(result)


def build_mod_record(db: ModStackDB, store_dir: Path, row: sqlite3.Row) -> ModRecord:
    """Construct a ``ModRecord`` from a single ``mods`` table row without scanning other mods."""
    mod_id = str(row["mod_id"])
    status = ModStatus(str(row["status"]))
    order_idx = int(row["order_index"]) if row["order_index"] is not None else None
    dep_rows = db.connection.execute(
        "SELECT required_mod_id FROM mod_dependencies "
        "WHERE mod_id = ? ORDER BY required_mod_id COLLATE NOCASE;",
        (mod_id,),
    ).fetchall()
    requires = tuple(str(r["required_mod_id"]) for r in dep_rows)
    locked_by = get_locks(db, mod_id) if status != ModStatus.DISABLED else ()
    if status != ModStatus.DISABLED:
        count_row = db.connection.execute(
            "SELECT COUNT(*) AS cnt FROM stack_entries WHERE mod_id = ?;",
            (mod_id,),
        ).fetchone()
        file_count = int(count_row["cnt"]) if count_row is not None else 0
    else:
        manifest_path = library_dir(store_dir, mod_id) / "manifest.json"
        if get_file_attributes(manifest_path) is not None:
            file_count = len(ModManifest.load(manifest_path).entries)
        else:
            file_count = 0

    return ModRecord(
        mod_id=mod_id,
        status=status,
        order_index=order_idx,
        origin=ModOrigin(str(row["origin"])),
        has_payload=bool(int(row["has_payload"])),
        development_mode=bool(int(row["development_mode"])),
        requires_mods=requires,
        locked_by=locked_by,
        file_count=file_count,
    )


def get_mod_record(db: ModStackDB, store_dir: Path, mod_id: str) -> ModRecord:
    """Fetch and construct the ``ModRecord`` for a single registered mod."""
    return build_mod_record(db, store_dir, resolve_mod_row(db, mod_id))


def list_mods(db: ModStackDB, store_dir: Path) -> tuple[ModRecord, ...]:
    """List all registered mods in deterministic activation / alphabetical order."""
    rows = db.connection.execute(
        "SELECT * FROM mods "
        "ORDER BY CASE WHEN order_index IS NULL THEN 1 ELSE 0 END, "
        "order_index ASC, mod_id COLLATE NOCASE ASC;"
    ).fetchall()
    return tuple(build_mod_record(db, store_dir, row) for row in rows)


__all__ = [
    "active_require_map",
    "archive_dir",
    "archive_to_revisions",
    "assert_no_running_game",
    "build_mod_record",
    "cross_volume_policy",
    "ensure_dir_exists",
    "get_disable_order",
    "get_locks",
    "get_manifest",
    "get_mod_record",
    "library_dir",
    "list_mods",
    "next_order_index",
    "next_path_depth",
    "read_hash_with_optional_cache",
    "remove_tree_safe",
    "require_no_pending_recovery",
    "resolve_mod_row",
    "resolve_transfer_mode",
    "revisions_dir",
    "running_game_check",
    "save_manifest_clearing_ro",
    "scan_root_files",
]
