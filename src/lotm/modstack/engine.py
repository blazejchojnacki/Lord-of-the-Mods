"""
@file src/lotm/modstack/engine.py
@brief Transactional ModStack engine (roots, DAG/locks, REQUIRE invariants, verify, plan, enable/disable, recovery).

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
from typing import Literal, Self

from .database import DB_FILENAME, ModStackDB
from .exceptions import (
    DependencyLockError,
    DriftError,
    FileLockError,
    ManifestValidationError,
    ModStackCancelledError,
    ModStackError,
    MutableDriftError,
    RecoveryRequiredError,
    RequirementError,
    TransferPolicyError,
)
from .filesystem import (
    _FILE_ATTRIBUTE_DIRECTORY,
    _FILE_ATTRIBUTE_REPARSE_POINT,
    ERROR_SHARING_VIOLATION,
    StoreLock,
    assert_no_reparse_points,
    create_hardlink,
    detect_running_processes_in_roots,
    ensure_parent_dirs_safe,
    get_file_attributes,
    get_file_identity,
    hash_file_checked,
    is_readonly,
    is_reparse_point,
    make_sibling_temp_path,
    move_file_with_hash,
    prune_empty_dirs,
    set_readonly,
    stream_copy_with_hash,
    unlink_file,
)
from .models import (
    CancelCallback,
    CrossVolumePolicy,
    DriftRecord,
    DriftResolution,
    FileOperationType,
    LibraryRevision,
    ManifestEntry,
    ModManifest,
    ModOrigin,
    ModRecord,
    ModStatus,
    PlannedAction,
    ProgressCallback,
    ProgressEvent,
    ProjectedFile,
    RecoveryReport,
    TransactionPlan,
    TransferMode,
)
from .paths import (
    canonicalize_directory,
    is_path_within,
    normalize_path_key,
    to_display_path,
    to_extended_path,
    validate_root_id,
    validate_roots_no_overlap,
)
from .recovery import (
    recover_stage1_intent,
    recover_store,
    run_disable_rollback_waves,
    run_disable_waves,
)


def _ensure_dir_exists(path: Path) -> None:
    """Create ``path`` (and parents) via Win32 extended paths while rejecting reparse points."""
    attrs = get_file_attributes(path)
    if attrs is not None:
        if (attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0:
            raise ModStackError(f"Reparse point forbidden at store directory: {path}")
        if (attrs & _FILE_ATTRIBUTE_DIRECTORY) == 0:
            raise NotADirectoryError(f"Expected directory, found file: {path}")
        return
    os.makedirs(to_extended_path(path), exist_ok=True)


def _remove_tree_safe(root_dir: Path) -> None:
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
        os.rmdir(to_extended_path(directory))


class ModStack:
    """
    Single-threaded, lock-free transactional mod deployment manager backed by SQLite WAL.

    Read-only inspection methods (``open``, ``list_mods``, ``plan_*``, ``verify``,
    ``projected_files``) never acquire ``.modstack.lock``. Mutating operations acquire
    ``.modstack.lock`` exclusively for the duration of the call.
    """

    def __init__(
        self,
        store_directory: Path,
        db: ModStackDB,
        *,
        check_running_game: bool = True,
    ) -> None:
        self._store_dir = store_directory
        self._db = db
        self._check_running_game = check_running_game

    @classmethod
    def init(
        cls,
        store_directory: str | os.PathLike[str],
        roots: Mapping[str, str | os.PathLike[str]],
        *,
        cross_volume_policy: CrossVolumePolicy = CrossVolumePolicy.ERROR,
        check_running_game: bool = True,
    ) -> Self:
        """
        Initialize a new ModStack store directory (``modstack.db``, ``library/``, ``archive/``, ``revisions/``).

        Parameters
        ----------
        store_directory : str | os.PathLike[str]
            Target store directory path (created if absent).
        roots : Mapping[str, str | os.PathLike[str]]
            Initial mapping of ``root_id -> existing directory path``.
        cross_volume_policy : CrossVolumePolicy, default=CrossVolumePolicy.ERROR
            Fallback policy when a ``hardlink`` deployment crosses volume boundaries.
        check_running_game : bool, default=True
            Whether mutating transactions block if a process is running from a target root.

        Returns
        -------
        ModStack
            Open ``ModStack`` handle bound to the initialized store.
        """
        if not isinstance(cross_volume_policy, CrossVolumePolicy):
            raise TypeError(f"Invalid cross_volume_policy: {cross_volume_policy!r}")

        store_path = to_display_path(store_directory)
        if is_reparse_point(store_path):
            raise ModStackError(
                f"Refusing to initialize store on reparse point: {store_path}"
            )

        roots_as_paths = {k: Path(v) for k, v in roots.items()}
        canonical_roots = validate_roots_no_overlap(
            roots_as_paths, store_directory=store_path
        )

        db_path = store_path / DB_FILENAME
        if get_file_attributes(db_path) is not None:
            raise ModStackError(f"ModStack store already initialized: {db_path}")

        _ensure_dir_exists(store_path)
        canon_store = canonicalize_directory(store_path)
        with StoreLock(canon_store):
            for sub in ("library", "archive", "revisions"):
                _ensure_dir_exists(canon_store / sub)
            db = ModStackDB(canon_store / DB_FILENAME, create=True)
            try:
                with db.transaction():
                    db.set_metadata("cross_volume_policy", cross_volume_policy.value)
                    for root_id, root_path in canonical_roots.items():
                        db.upsert_root(root_id, root_path)
            except BaseException:  # pragma: no cover - init failure cleanup
                db.close()
                raise

        return cls(canon_store, db, check_running_game=check_running_game)

    @classmethod
    def open(
        cls,
        store_directory: str | os.PathLike[str],
        *,
        auto_recover: bool = True,
        check_running_game: bool = True,
    ) -> Self:
        """
        Open an existing ModStack store without acquiring ``.modstack.lock`` on clean stores.

        When an interrupted transaction is present and ``auto_recover=True``, invokes
        ``recover()`` automatically before returning.
        """
        store_path = canonicalize_directory(store_directory)
        db = ModStackDB(store_path / DB_FILENAME, create=False)
        instance = cls(store_path, db, check_running_game=check_running_game)
        try:
            has_pending = (
                db.get_pending_intent() is not None or db.get_inflight_mod() is not None
            )
            if has_pending and auto_recover:
                instance.recover()
        except BaseException:
            instance.close()
            raise
        return instance

    @property
    def store_directory(self) -> Path:
        """Return the canonicalized store directory path."""
        return self._store_dir

    @property
    def closed(self) -> bool:
        """Return True if this ``ModStack`` handle has been closed."""
        return self._db.closed

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        self._db.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        self.close()

    def _require_open(self) -> ModStackDB:
        """Return the open ``ModStackDB`` handle or raise ``ModStackError`` if closed."""
        if self._db.closed:
            raise ModStackError("ModStack handle is closed.")
        return self._db

    def _require_no_pending_recovery(self) -> None:
        """Raise ``RecoveryRequiredError`` if an intent or in-flight mod requires recovery."""
        db = self._require_open()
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

    def _cross_volume_policy(self) -> CrossVolumePolicy:
        """Return the configured ``CrossVolumePolicy`` stored in metadata."""
        raw = self._require_open().get_metadata("cross_volume_policy")
        if raw is None:
            return CrossVolumePolicy.ERROR
        return CrossVolumePolicy(raw)

    def _resolve_mod_row(self, mod_id: str) -> sqlite3.Row:
        """Look up a registered mod row by ``mod_id`` (case-insensitive) or raise ``ModStackError``."""
        row = (
            self._require_open()
            .connection.execute("SELECT * FROM mods WHERE mod_id = ?;", (mod_id,))
            .fetchone()
        )
        if not isinstance(row, sqlite3.Row):
            raise ModStackError(f"Mod {mod_id!r} is not registered.")
        return row

    def _library_dir(self, mod_id: str) -> Path:
        """Return ``store/library/<mod_id>``."""
        return self._store_dir / "library" / mod_id

    def _archive_dir(self, mod_id: str) -> Path:
        """Return ``store/archive/<mod_id>``."""
        return self._store_dir / "archive" / mod_id

    def _revisions_dir(self, mod_id: str) -> Path:
        """Return ``store/revisions/<mod_id>``."""
        return self._store_dir / "revisions" / mod_id

    def _read_hash_with_optional_cache(
        self,
        path: Path,
        normalized_key: str,
        *,
        full_hash: bool = False,
        is_cancelled: CancelCallback | None = None,
    ) -> str:
        """Compute file hash, reading ``file_status_cache`` when ``full_hash=False``."""
        if not full_hash:
            size_b, mtime_ns, ctime_ns, st_dev, st_ino = get_file_identity(path)
            cached = self._require_open().get_cached_hash(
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

    def _resolve_transfer_mode(
        self,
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

        # Check same volume by comparing st_dev of library dir and target root
        lib_dev = os.lstat(to_extended_path(lib_dir)).st_dev
        root_dev = os.lstat(to_extended_path(root_path)).st_dev
        if lib_dev == root_dev:
            return TransferMode.HARDLINK

        policy = self._cross_volume_policy()
        if policy == CrossVolumePolicy.COPY:
            return TransferMode.COPY
        if policy == CrossVolumePolicy.MOVE:
            return TransferMode.MOVE
        raise TransferPolicyError(
            f"Hardlink across different volumes blocked by cross_volume_policy='error' "
            f"for {entry.path_key!r}.",
            root_id=entry.root_id,
            relative_path=entry.relative_path,
            requested_mode=TransferMode.HARDLINK.value,
        )

    def _scan_root_files(self, root_path: Path) -> dict[str, tuple[str, Path]]:
        """
        Walk regular files under ``root_path`` excluding ``self._store_dir`` (Option a).

        Returns ``{normalize_path_key(rel_posix): (rel_posix, display_path)}``.
        """
        files: dict[str, tuple[str, Path]] = {}
        stack: list[tuple[Path, str]] = [(root_path, "")]
        while stack:
            cur_dir, rel_prefix = stack.pop()
            if is_path_within(cur_dir, self._store_dir):
                continue
            attrs = get_file_attributes(cur_dir)
            if attrs is None or (attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0:
                continue
            with os.scandir(to_extended_path(cur_dir)) as it:
                entries = list(it)
            for entry in entries:
                child = cur_dir / entry.name
                if is_path_within(child, self._store_dir):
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

    def _running_game_check(
        self,
        roots_subset: Mapping[str, Path],
    ) -> tuple[tuple[tuple[int, Path, str], ...], tuple[str, ...]]:
        """Detect running executables inside ``roots_subset`` when process checks are enabled."""
        if not self._check_running_game or not roots_subset:
            return ((), ())
        return detect_running_processes_in_roots(roots_subset)

    def _archive_to_revisions(
        self,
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
        rev_dest = self._revisions_dir(mod_id) / rev_rel
        _ensure_dir_exists(self._revisions_dir(mod_id))
        ensure_parent_dirs_safe(self._revisions_dir(mod_id), rev_dest)
        digest = stream_copy_with_hash(source_file, rev_dest, set_dest_readonly=False)
        created_at = datetime.now(UTC).isoformat()
        norm_key = normalize_path_key(f"{root_id}/{relative_path}")
        archive_relpath = rev_rel.as_posix()
        with self._require_open().transaction() as conn:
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

    # ------------------------------------------------------------------
    # Roots & recovery
    # ------------------------------------------------------------------

    def roots(self) -> dict[str, Path]:
        """Return all registered ``root_id -> Path`` mappings."""
        return self._require_open().get_roots()

    def set_root(
        self,
        root_id: str,
        filesystem_path: str | os.PathLike[str],
    ) -> None:
        """
        Add or update a root mapping.

        Raises ``DependencyLockError`` if any active ``stack_entries`` row references ``root_id``.
        """
        self._require_open()
        validate_root_id(root_id)
        with StoreLock(self._store_dir):
            self._require_no_pending_recovery()
            db = self._require_open()
            active_rows = db.connection.execute(
                "SELECT DISTINCT mod_id, root_id || '/' || relative_path AS path_key "
                "FROM stack_entries WHERE root_id = ? ORDER BY mod_id, path_key;",
                (root_id,),
            ).fetchall()
            if active_rows:
                blocking_mods = tuple(
                    dict.fromkeys(str(r["mod_id"]) for r in active_rows)
                )
                blocking_paths = tuple(str(r["path_key"]) for r in active_rows)
                raise DependencyLockError(
                    f"Cannot update root {root_id!r} while mods have active deployments on it.",
                    mod_id=root_id,
                    blocking_mods=blocking_mods,
                    blocking_paths=blocking_paths,
                )

            existing = db.get_roots()
            updated = dict(existing)
            updated[root_id] = Path(filesystem_path)
            canonical = validate_roots_no_overlap(
                updated, store_directory=self._store_dir
            )
            with db.transaction():
                db.upsert_root(root_id, canonical[root_id])
                db.invalidate_cache_for_root(root_id)

    def recover(self) -> RecoveryReport:
        """Acquire ``.modstack.lock`` and run two-stage crash recovery."""
        self._require_open()
        with StoreLock(self._store_dir):
            db = self._require_open()
            return recover_store(db, self._store_dir, db.get_roots())

    # ------------------------------------------------------------------
    # Read-only inspection & planning
    # ------------------------------------------------------------------

    def get_manifest(self, mod_id: str) -> ModManifest:
        """Load and return the Template-1 ``ModManifest`` for a registered mod."""
        row = self._resolve_mod_row(mod_id)
        canonical_id = str(row["mod_id"])
        manifest_path = self._library_dir(canonical_id) / "manifest.json"
        if get_file_attributes(manifest_path) is None:
            raise ModStackError(
                f"Manifest file missing for registered mod {canonical_id!r}: {manifest_path}"
            )
        return ModManifest.load(manifest_path)

    def get_locks(self, mod_id: str) -> tuple[str, ...]:
        """
        Return all enabled mods blocking ``disable(mod_id)`` via path overrides or ``requires_mods``.

        Sibling ``REQUIRE`` entries never lock each other.
        """
        row = self._resolve_mod_row(mod_id)
        canonical_id = str(row["mod_id"])
        if str(row["status"]) == ModStatus.DISABLED.value:
            return ()

        db = self._require_open()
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

    def get_disable_order(self, mod_id: str) -> tuple[str, ...]:
        """
        Return a deterministic topological disable order (dependents first, ``mod_id`` last).

        Returns ``()`` if ``mod_id`` is already disabled.
        """
        row = self._resolve_mod_row(mod_id)
        canonical_id = str(row["mod_id"])
        if str(row["status"]) == ModStatus.DISABLED.value:
            return ()

        # Collect reachable lock graph: edge blocker -> blocked (blocker must disable first)
        nodes: set[str] = {canonical_id}
        queue: list[str] = [canonical_id]
        blockers_of: dict[str, set[str]] = {}
        while queue:
            cur = queue.pop()
            cur_blockers = set(self.get_locks(cur))
            blockers_of[cur] = cur_blockers
            for blk in cur_blockers:
                if blk not in nodes:
                    nodes.add(blk)
                    queue.append(blk)

        # Fetch order_index for deterministic tie-breaking (highest order_index first)
        order_rows = (
            self._require_open()
            .connection.execute(
                "SELECT mod_id, order_index FROM mods WHERE status != 'disabled';"
            )
            .fetchall()
        )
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

        if len(result) != len(
            nodes
        ):  # pragma: no cover - acyclic by depth/order invariant
            raise ModStackError(
                f"Cyclic dependency detected while computing disable order for {canonical_id!r}."
            )
        return tuple(result)

    def _build_mod_record(self, row: sqlite3.Row) -> ModRecord:
        """Construct a ``ModRecord`` from a single ``mods`` table row without scanning other mods."""
        db = self._require_open()
        mod_id = str(row["mod_id"])
        status = ModStatus(str(row["status"]))
        order_idx = int(row["order_index"]) if row["order_index"] is not None else None
        dep_rows = db.connection.execute(
            "SELECT required_mod_id FROM mod_dependencies "
            "WHERE mod_id = ? ORDER BY required_mod_id COLLATE NOCASE;",
            (mod_id,),
        ).fetchall()
        requires = tuple(str(r["required_mod_id"]) for r in dep_rows)
        locked_by = self.get_locks(mod_id) if status != ModStatus.DISABLED else ()
        if status != ModStatus.DISABLED:
            count_row = db.connection.execute(
                "SELECT COUNT(*) AS cnt FROM stack_entries WHERE mod_id = ?;",
                (mod_id,),
            ).fetchone()
            file_count = int(count_row["cnt"]) if count_row is not None else 0
        else:
            manifest_path = self._library_dir(mod_id) / "manifest.json"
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

    def _get_mod_record(self, mod_id: str) -> ModRecord:
        """Fetch and construct the ``ModRecord`` for a single registered mod."""
        return self._build_mod_record(self._resolve_mod_row(mod_id))

    def list_mods(self) -> tuple[ModRecord, ...]:
        """List all registered mods in deterministic activation / alphabetical order."""
        db = self._require_open()
        rows = db.connection.execute(
            "SELECT * FROM mods "
            "ORDER BY CASE WHEN order_index IS NULL THEN 1 ELSE 0 END, "
            "order_index ASC, mod_id COLLATE NOCASE ASC;"
        ).fetchall()
        return tuple(self._build_mod_record(row) for row in rows)

    def list_revisions(self, mod_id: str | None = None) -> tuple[LibraryRevision, ...]:
        """List recorded revisions in ``revisions/``, optionally filtered by ``mod_id``."""
        db = self._require_open()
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
                    self._revisions_dir(str(r["mod_id"]))
                    / Path(str(r["archive_relpath"]))
                ),
            )
            for r in rows
        )

    def projected_files(self, root_id: str = "game") -> tuple[ProjectedFile, ...]:
        """
        Return the effective file view for ``root_id`` (combining tracked stack entries
        and untracked on-disk files without hashing untracked files).
        """
        db = self._require_open()
        all_roots = db.get_roots()
        if root_id not in all_roots:
            raise ModStackError(f"Root {root_id!r} is not registered.")
        root_path = all_roots[root_id]

        # Top mutating stack_entries row per normalized_key for root_id
        rows = db.connection.execute(
            "SELECT * FROM stack_entries "
            "WHERE root_id = ? AND operation_type != 'require' "
            "ORDER BY normalized_key, depth DESC;",
            (root_id,),
        ).fetchall()
        top_by_rel: dict[str, sqlite3.Row] = {}
        for row in rows:
            rel_norm = normalize_path_key(str(row["relative_path"]))
            if rel_norm not in top_by_rel:
                top_by_rel[rel_norm] = row

        disk_files = self._scan_root_files(root_path)
        projected: dict[str, ProjectedFile] = {}

        for rel_norm, (rel_posix, fs_path) in disk_files.items():
            top = top_by_rel.get(rel_norm)
            if top is None:
                projected[rel_norm] = ProjectedFile(
                    root_id=root_id,
                    relative_path=rel_posix,
                    filesystem_path=fs_path,
                    owner_mod_id=None,
                    expected_hash=None,
                )
            elif str(top["operation_type"]) == FileOperationType.DEPLOY.value:
                projected[rel_norm] = ProjectedFile(
                    root_id=root_id,
                    relative_path=str(top["relative_path"]),
                    filesystem_path=fs_path,
                    owner_mod_id=str(top["mod_id"]),
                    expected_hash=str(top["expected_hash"]),
                )
            # If top mutating entry is REMOVE, excluded from projected view

        for rel_norm, top in top_by_rel.items():
            if (
                rel_norm not in projected
                and str(top["operation_type"]) == FileOperationType.DEPLOY.value
            ):
                rel_path = str(top["relative_path"])
                projected[rel_norm] = ProjectedFile(
                    root_id=root_id,
                    relative_path=rel_path,
                    filesystem_path=to_display_path(root_path / Path(rel_path)),
                    owner_mod_id=str(top["mod_id"]),
                    expected_hash=str(top["expected_hash"]),
                )

        return tuple(projected[k] for k in sorted(projected))

    def verify(
        self,
        mod_id: str | None = None,
        *,
        full_hash: bool = False,
        on_progress: ProgressCallback | None = None,
        is_cancelled: CancelCallback | None = None,
    ) -> tuple[DriftRecord, ...]:
        """
        Verify on-disk hashes against top mutating ``stack_entries`` and all active ``REQUIRE`` invariants.
        """
        db = self._require_open()
        canonical_filter: str | None = None
        if mod_id is not None:
            row = self._resolve_mod_row(mod_id)
            canonical_filter = str(row["mod_id"])

        all_roots = db.get_roots()
        all_entries = db.connection.execute(
            "SELECT * FROM stack_entries ORDER BY normalized_key, depth DESC;"
        ).fetchall()

        top_mutating: dict[str, sqlite3.Row] = {}
        require_rows: list[sqlite3.Row] = []
        for entry in all_entries:
            op = str(entry["operation_type"])
            norm_key = str(entry["normalized_key"])
            if op == FileOperationType.REQUIRE.value:
                if canonical_filter is None or str(entry["mod_id"]) == canonical_filter:
                    require_rows.append(entry)
            elif norm_key not in top_mutating:
                top_mutating[norm_key] = entry

        checks_mutating = [
            row
            for row in top_mutating.values()
            if canonical_filter is None or str(row["mod_id"]) == canonical_filter
        ]
        total_files = len(checks_mutating) + len(require_rows)
        completed = 0
        observed_cache: dict[str, str | None] = {}
        drifts: list[DriftRecord] = []

        def _get_actual_hash(root_id: str, rel_path: str, norm_key: str) -> str | None:
            if norm_key in observed_cache:
                return observed_cache[norm_key]
            root_path = all_roots[root_id]
            target = root_path / Path(rel_path)
            assert_no_reparse_points(root_path, target)
            attrs = get_file_attributes(target)
            if attrs is None:
                observed_cache[norm_key] = None
                return None
            if (attrs & _FILE_ATTRIBUTE_DIRECTORY) != 0:
                observed_cache[norm_key] = None
                return None
            digest = self._read_hash_with_optional_cache(
                target, norm_key, full_hash=full_hash, is_cancelled=is_cancelled
            )
            observed_cache[norm_key] = digest
            return digest

        for row in checks_mutating:
            if is_cancelled is not None and is_cancelled():
                raise ModStackCancelledError("Verify cancelled.")
            root_id = str(row["root_id"])
            rel_path = str(row["relative_path"])
            norm_key = str(row["normalized_key"])
            op = str(row["operation_type"])
            owner = str(row["mod_id"])
            is_mut = bool(int(row["is_mutable"]))
            actual = _get_actual_hash(root_id, rel_path, norm_key)
            if op == FileOperationType.DEPLOY.value:
                exp = str(row["expected_hash"])
                if actual != exp:
                    drifts.append(
                        DriftRecord(root_id, rel_path, exp, actual, owner, is_mut)
                    )
            else:
                if actual is not None:
                    drifts.append(
                        DriftRecord(root_id, rel_path, None, actual, owner, False)
                    )
            completed += 1
            if on_progress is not None:
                on_progress(
                    ProgressEvent(
                        mod_id=canonical_filter or "*",
                        action="verify",
                        completed_files=completed,
                        total_files=total_files,
                        completed_bytes=0,
                        total_bytes=0,
                        current_path=f"{root_id}/{rel_path}",
                    )
                )

        for row in require_rows:
            if is_cancelled is not None and is_cancelled():
                raise ModStackCancelledError("Verify cancelled.")
            root_id = str(row["root_id"])
            rel_path = str(row["relative_path"])
            norm_key = str(row["normalized_key"])
            owner = str(row["mod_id"])
            req = row["required_hash"]
            actual = _get_actual_hash(root_id, rel_path, norm_key)
            if req is None:
                if actual is not None:
                    drifts.append(
                        DriftRecord(root_id, rel_path, None, actual, owner, False)
                    )
            elif req == "*":
                if actual is None:
                    drifts.append(
                        DriftRecord(root_id, rel_path, "*", None, owner, False)
                    )
            else:
                req_str = str(req)
                if actual != req_str:
                    drifts.append(
                        DriftRecord(root_id, rel_path, req_str, actual, owner, False)
                    )
            completed += 1
            if on_progress is not None:
                on_progress(
                    ProgressEvent(
                        mod_id=canonical_filter or "*",
                        action="verify",
                        completed_files=completed,
                        total_files=total_files,
                        completed_bytes=0,
                        total_bytes=0,
                        current_path=f"{root_id}/{rel_path}",
                    )
                )

        return tuple(drifts)

    def _plan_enable_internal(
        self,
        mod_id: str,
        *,
        transfer: TransferMode | None = None,
    ) -> tuple[
        TransactionPlan,
        ModManifest,
        dict[str, str | None],
        dict[str, Path],
    ]:
        """Build the validated dry-run enable plan and cached target observations."""
        self._require_no_pending_recovery()
        db = self._require_open()
        mod_row = self._resolve_mod_row(mod_id)
        canonical_id = str(mod_row["mod_id"])
        status = ModStatus(str(mod_row["status"]))
        if status != ModStatus.DISABLED:
            raise ModStackError(
                f"Mod {canonical_id!r} cannot be enabled from status {status.value!r}."
            )

        manifest = self.get_manifest(canonical_id)
        has_payload = bool(int(mod_row["has_payload"]))
        if not has_payload and any(
            e.operation_type == FileOperationType.DEPLOY for e in manifest.entries
        ):
            raise TransferPolicyError(
                f"Snapshot-only mod {canonical_id!r} has no library payloads; materialize payloads first.",
                requested_mode=(transfer or manifest.transfer).value,
            )

        all_roots = db.get_roots()
        lib_dir = self._library_dir(canonical_id)

        # Check requires_mods
        blocking_mods: list[str] = []
        for req_mod in manifest.requires_mods:
            req_row = db.connection.execute(
                "SELECT mod_id, status FROM mods WHERE mod_id = ?;", (req_mod,)
            ).fetchone()
            if req_row is None or str(req_row["status"]) != ModStatus.ENABLED.value:
                blocking_mods.append(req_mod)

        # Check active developer-mode override lock
        dev_row = db.connection.execute(
            "SELECT mod_id FROM mods WHERE development_mode = 1 AND status = 'enabled';"
        ).fetchone()
        if dev_row is not None:
            dev_mod_id = str(dev_row["mod_id"])
            dev_keys_rows = db.connection.execute(
                "SELECT normalized_key, root_id || '/' || relative_path AS path_key "
                "FROM stack_entries WHERE mod_id = ?;",
                (dev_mod_id,),
            ).fetchall()
            dev_keys = {
                str(r["normalized_key"]): str(r["path_key"]) for r in dev_keys_rows
            }
            colliding = [
                entry.path_key
                for entry in manifest.entries
                if entry.normalized_key in dev_keys
            ]
            if colliding:
                raise DependencyLockError(
                    f"Cannot enable {canonical_id!r}: active developer-mode mod "
                    f"{dev_mod_id!r} locks {len(colliding)} overlapping path(s).",
                    mod_id=canonical_id,
                    blocking_mods=(dev_mod_id,),
                    blocking_paths=tuple(colliding),
                )

        # Load active REQUIRE invariants across stack
        req_rows = db.connection.execute(
            "SELECT normalized_key, mod_id, required_hash FROM stack_entries "
            "WHERE operation_type = 'require';"
        ).fetchall()
        active_reqs: dict[str, list[tuple[str, str | None]]] = {}
        for r in req_rows:
            nk = str(r["normalized_key"])
            active_reqs.setdefault(nk, []).append(
                (
                    str(r["mod_id"]),
                    str(r["required_hash"]) if r["required_hash"] is not None else None,
                )
            )

        actions: list[PlannedAction] = []
        requirements: list[ManifestEntry] = []
        observed_hashes: dict[str, str | None] = {}
        touched_roots: dict[str, Path] = {}

        for entry in manifest.entries:
            if entry.root_id not in all_roots:
                raise ModStackError(
                    f"Manifest for {canonical_id!r} references unregistered root {entry.root_id!r}."
                )
            root_path = all_roots[entry.root_id]
            touched_roots[entry.root_id] = root_path
            target = root_path / Path(entry.relative_path)

            if is_path_within(target, self._store_dir):
                raise ManifestValidationError(
                    f"Manifest entry {entry.path_key!r} targets protected ModStack store directory.",
                    mod_id=canonical_id,
                    path_key=entry.path_key,
                )
            assert_no_reparse_points(root_path, target)

            # Active REQUIRE runtime-invariant check
            for req_owner, req_hash in active_reqs.get(entry.normalized_key, ()):
                if entry.operation_type == FileOperationType.REMOVE:
                    raise RequirementError(
                        f"Cannot REMOVE {entry.path_key!r}: active REQUIRE held by {req_owner!r}.",
                        mod_id=canonical_id,
                        root_id=entry.root_id,
                        relative_path=entry.relative_path,
                        required_hash=req_hash,
                        actual_hash=None,
                        blocking_mod_id=req_owner,
                    )
                if entry.operation_type == FileOperationType.DEPLOY and (
                    req_hash is None or (req_hash != "*" and entry.expected != req_hash)
                ):
                    raise RequirementError(
                        f"Cannot DEPLOY {entry.path_key!r}: violates active REQUIRE "
                        f"({req_hash!r}) held by {req_owner!r}.",
                        mod_id=canonical_id,
                        root_id=entry.root_id,
                        relative_path=entry.relative_path,
                        required_hash=req_hash,
                        actual_hash=entry.expected,
                        blocking_mod_id=req_owner,
                    )

            # Inspect current target state on disk
            target_attrs = get_file_attributes(target)
            if (
                target_attrs is not None
                and (target_attrs & _FILE_ATTRIBUTE_DIRECTORY) != 0
            ):
                raise ModStackError(
                    f"Target path is a directory, cannot deploy/validate file: {target}"
                )
            if target_attrs is None:
                actual_hash: str | None = None
            else:
                actual_hash = self._read_hash_with_optional_cache(
                    target, entry.normalized_key, full_hash=False
                )
            observed_hashes[entry.normalized_key] = actual_hash

            # Validate entry's own required precondition once required mods are active
            if not blocking_mods:
                if entry.required is None:
                    if actual_hash is not None:
                        raise RequirementError(
                            f"Entry {entry.path_key!r} requires target to be absent, "
                            f"but found file with hash {actual_hash}.",
                            mod_id=canonical_id,
                            root_id=entry.root_id,
                            relative_path=entry.relative_path,
                            required_hash=None,
                            actual_hash=actual_hash,
                        )
                elif entry.required == "*":
                    if actual_hash is None:
                        raise RequirementError(
                            f"Entry {entry.path_key!r} requires target to exist, but file is absent.",
                            mod_id=canonical_id,
                            root_id=entry.root_id,
                            relative_path=entry.relative_path,
                            required_hash="*",
                            actual_hash=None,
                        )
                elif entry.required != "?" and actual_hash != entry.required:
                    raise RequirementError(
                        f"Entry {entry.path_key!r} requires hash {entry.required}, "
                        f"got {actual_hash!r}.",
                        mod_id=canonical_id,
                        root_id=entry.root_id,
                        relative_path=entry.relative_path,
                        required_hash=entry.required,
                        actual_hash=actual_hash,
                    )

            # Verify library payload integrity for DEPLOY entries (raises DriftError)
            if entry.operation_type == FileOperationType.DEPLOY:
                lib_file = lib_dir / entry.root_id / Path(entry.relative_path)
                assert_no_reparse_points(lib_dir, lib_file)
                lib_attrs = get_file_attributes(lib_file)
                if lib_attrs is None or (lib_attrs & _FILE_ATTRIBUTE_DIRECTORY) != 0:
                    raise DriftError(
                        f"Library payload missing for {canonical_id!r}: {lib_file}",
                        root_id=entry.root_id,
                        relative_path=entry.relative_path,
                        expected_hash=entry.expected,
                        actual_hash=None,
                        owner_mod_id=canonical_id,
                    )
                lib_hash = hash_file_checked(lib_file)
                if lib_hash != entry.expected:
                    raise DriftError(
                        f"Library payload hash mismatch for {canonical_id!r} at {entry.path_key!r}: "
                        f"expected {entry.expected}, got {lib_hash}.",
                        root_id=entry.root_id,
                        relative_path=entry.relative_path,
                        expected_hash=entry.expected,
                        actual_hash=lib_hash,
                        owner_mod_id=canonical_id,
                    )

            t_mode = self._resolve_transfer_mode(
                entry, manifest, transfer, root_path, lib_dir
            )
            archive_needed = (
                entry.operation_type != FileOperationType.REQUIRE
                and actual_hash is not None
            )
            if entry.operation_type == FileOperationType.REQUIRE:
                requirements.append(entry)
            actions.append(
                PlannedAction(
                    operation_type=entry.operation_type,
                    root_id=entry.root_id,
                    relative_path=entry.relative_path,
                    transfer_mode=t_mode,
                    required_hash=entry.required,
                    expected_hash=entry.expected
                    if entry.operation_type == FileOperationType.DEPLOY
                    else None,
                    is_mutable=entry.mutable,
                    archive_needed=archive_needed,
                )
            )

        # Build dry-run projected_files across touched roots
        projected_map: dict[str, ProjectedFile] = {}
        for rid in sorted(touched_roots):
            for pf in self.projected_files(rid):
                projected_map[
                    normalize_path_key(f"{pf.root_id}/{pf.relative_path}")
                ] = pf

        for entry in manifest.entries:
            nk = entry.normalized_key
            if entry.operation_type == FileOperationType.REMOVE:
                projected_map.pop(nk, None)
            elif entry.operation_type == FileOperationType.DEPLOY:
                lib_file = lib_dir / entry.root_id / Path(entry.relative_path)
                projected_map[nk] = ProjectedFile(
                    root_id=entry.root_id,
                    relative_path=entry.relative_path,
                    filesystem_path=to_display_path(lib_file),
                    owner_mod_id=canonical_id,
                    expected_hash=entry.expected,
                )

        proc_matches, proc_warnings = self._running_game_check(touched_roots)
        warnings = list(proc_warnings)
        for pid, exe, rid in proc_matches:
            warnings.append(
                f"Running process (pid={pid}) detected in root {rid!r}: {exe}"
            )

        plan = TransactionPlan(
            action="enable",
            mod_id=canonical_id,
            actions=tuple(actions),
            requirements=tuple(requirements),
            projected_files=tuple(projected_map[k] for k in sorted(projected_map)),
            blocking_mods=tuple(blocking_mods),
            drift_records=(),
            warnings=tuple(warnings),
        )
        return (plan, manifest, observed_hashes, touched_roots)

    def plan_enable(
        self,
        mod_id: str,
        *,
        transfer: TransferMode | None = None,
    ) -> TransactionPlan:
        """Compute a strictly read-only dry-run plan for ``enable(mod_id)``."""
        plan, _manifest, _obs, _roots = self._plan_enable_internal(
            mod_id, transfer=transfer
        )
        return plan

    def _plan_disable_internal(
        self,
        mod_id: str,
    ) -> tuple[
        TransactionPlan,
        list[sqlite3.Row],
        bool,
        dict[str, Path],
    ]:
        """Build the validated dry-run disable plan, active rows, and drift observations."""
        self._require_no_pending_recovery()
        db = self._require_open()
        mod_row = self._resolve_mod_row(mod_id)
        canonical_id = str(mod_row["mod_id"])
        status = ModStatus(str(mod_row["status"]))
        if status != ModStatus.ENABLED:
            raise ModStackError(
                f"Mod {canonical_id!r} cannot be disabled from status {status.value!r}."
            )
        if not bool(int(mod_row["has_payload"])):
            raise TransferPolicyError(
                f"Snapshot-only mod {canonical_id!r} cannot be disabled while has_payload=0; "
                "run materialize_payloads() first.",
                requested_mode="disable",
            )

        dev_mode = bool(int(mod_row["development_mode"]))
        blocking_mods = self.get_locks(canonical_id)
        all_roots = db.get_roots()

        rows = db.connection.execute(
            "SELECT * FROM stack_entries WHERE mod_id = ? ORDER BY normalized_key;",
            (canonical_id,),
        ).fetchall()

        actions: list[PlannedAction] = []
        drifts: list[DriftRecord] = []
        touched_roots: dict[str, Path] = {}

        for row in rows:
            root_id = str(row["root_id"])
            rel_path = str(row["relative_path"])
            norm_key = str(row["normalized_key"])
            op = FileOperationType(str(row["operation_type"]))
            is_mut = bool(int(row["is_mutable"]))
            archived = bool(int(row["archived"]))
            t_used = (
                TransferMode(str(row["transfer_used"]))
                if row["transfer_used"]
                else None
            )
            root_path = all_roots[root_id]
            touched_roots[root_id] = root_path

            target = root_path / Path(rel_path)
            assert_no_reparse_points(root_path, target)

            if op == FileOperationType.DEPLOY:
                exp = str(row["expected_hash"])
                attrs = get_file_attributes(target)
                if attrs is None or (attrs & _FILE_ATTRIBUTE_DIRECTORY) != 0:
                    actual: str | None = None
                else:
                    actual = self._read_hash_with_optional_cache(
                        target, norm_key, full_hash=False
                    )
                if actual != exp:
                    drifts.append(
                        DriftRecord(
                            root_id, rel_path, exp, actual, canonical_id, is_mut
                        )
                    )
            elif op == FileOperationType.REMOVE:
                attrs = get_file_attributes(target)
                if attrs is not None and (attrs & _FILE_ATTRIBUTE_DIRECTORY) == 0:
                    actual_rem = self._read_hash_with_optional_cache(
                        target, norm_key, full_hash=False
                    )
                    drifts.append(
                        DriftRecord(
                            root_id, rel_path, None, actual_rem, canonical_id, False
                        )
                    )

            actions.append(
                PlannedAction(
                    operation_type=op,
                    root_id=root_id,
                    relative_path=rel_path,
                    transfer_mode=t_used,
                    required_hash=str(row["required_hash"])
                    if row["required_hash"] is not None
                    else None,
                    expected_hash=str(row["expected_hash"])
                    if row["expected_hash"] is not None
                    else None,
                    is_mutable=is_mut,
                    archive_needed=archived,
                )
            )

        # Build projected_files after disable across touched roots
        projected_map: dict[str, ProjectedFile] = {}
        for rid in sorted(touched_roots):
            for pf in self.projected_files(rid):
                projected_map[
                    normalize_path_key(f"{pf.root_id}/{pf.relative_path}")
                ] = pf

        for row in rows:
            op = FileOperationType(str(row["operation_type"]))
            if op == FileOperationType.REQUIRE:
                continue
            nk = str(row["normalized_key"])
            depth = int(row["depth"])
            upper_mut = db.connection.execute(
                "SELECT 1 FROM stack_entries "
                "WHERE normalized_key = ? AND depth > ? AND operation_type != 'require' "
                "LIMIT 1;",
                (nk, depth),
            ).fetchone()
            if upper_mut is not None:
                continue
            root_id = str(row["root_id"])
            rel_path = str(row["relative_path"])
            archived = bool(int(row["archived"]))
            if archived:
                lower = db.connection.execute(
                    "SELECT mod_id, operation_type FROM stack_entries "
                    "WHERE normalized_key = ? AND depth < ? AND operation_type != 'require' "
                    "ORDER BY depth DESC LIMIT 1;",
                    (nk, depth),
                ).fetchone()
                owner_id = (
                    str(lower["mod_id"])
                    if lower is not None
                    and str(lower["operation_type"]) == FileOperationType.DEPLOY.value
                    else None
                )
                arc_file = self._archive_dir(canonical_id) / root_id / Path(rel_path)
                projected_map[nk] = ProjectedFile(
                    root_id=root_id,
                    relative_path=rel_path,
                    filesystem_path=to_display_path(arc_file),
                    owner_mod_id=owner_id,
                    expected_hash=str(row["archived_hash"]),
                )
            else:
                projected_map.pop(nk, None)

        proc_matches, proc_warnings = self._running_game_check(touched_roots)
        warnings = list(proc_warnings)
        for pid, exe, rid in proc_matches:
            warnings.append(
                f"Running process (pid={pid}) detected in root {rid!r}: {exe}"
            )

        plan = TransactionPlan(
            action="disable",
            mod_id=canonical_id,
            actions=tuple(actions),
            requirements=(),
            projected_files=tuple(projected_map[k] for k in sorted(projected_map)),
            blocking_mods=blocking_mods,
            drift_records=tuple(drifts),
            warnings=tuple(warnings),
        )
        return (plan, rows, dev_mode, touched_roots)

    def plan_disable(self, mod_id: str) -> TransactionPlan:
        """Compute a strictly read-only dry-run plan for ``disable(mod_id)``."""
        plan, _rows, _dev, _roots = self._plan_disable_internal(mod_id)
        return plan

    # ------------------------------------------------------------------
    # Transactional mutations (enable / disable)
    # ------------------------------------------------------------------

    def enable(
        self,
        mod_id: str,
        *,
        transfer: TransferMode | None = None,
        on_progress: ProgressCallback | None = None,
        is_cancelled: CancelCallback | None = None,
    ) -> ModRecord:
        """Validate preconditions and activate ``mod_id`` via two-wave transactional execution."""
        self._require_open()
        with StoreLock(self._store_dir):
            plan, manifest, observed_hashes, touched_roots = self._plan_enable_internal(
                mod_id, transfer=transfer
            )
            canonical_id = plan.mod_id
            if plan.blocking_mods:
                raise DependencyLockError(
                    f"Cannot enable {canonical_id!r}: required mod(s) not enabled: "
                    f"{', '.join(plan.blocking_mods)}.",
                    mod_id=canonical_id,
                    blocking_mods=plan.blocking_mods,
                )

            proc_matches, _ = self._running_game_check(touched_roots)
            if proc_matches:
                pid, exe, rid = proc_matches[0]
                raise FileLockError(
                    exe,
                    ERROR_SHARING_VIOLATION,
                    message=(
                        f"Running process (pid={pid}) detected in target root {rid!r}: {exe}"
                    ),
                )

            if is_cancelled is not None and is_cancelled():
                raise ModStackCancelledError(
                    "Enable cancelled before transaction start."
                )

            db = self._require_open()
            mod_row = self._resolve_mod_row(canonical_id)
            dev_mode = bool(int(mod_row["development_mode"]))
            all_roots = db.get_roots()
            lib_dir = self._library_dir(canonical_id)
            arc_dir = self._archive_dir(canonical_id)

            max_ord_row = db.connection.execute(
                "SELECT MAX(order_index) AS m FROM mods;"
            ).fetchone()
            next_order = (
                int(max_ord_row["m"]) + 1
                if max_ord_row is not None and max_ord_row["m"] is not None
                else 1
            )

            # Compute per-path depth upfront
            depths: dict[str, int] = {}
            for entry in manifest.entries:
                d_row = db.connection.execute(
                    "SELECT MAX(depth) AS d FROM stack_entries WHERE normalized_key = ?;",
                    (entry.normalized_key,),
                ).fetchone()
                depths[entry.normalized_key] = (
                    int(d_row["d"]) + 1
                    if d_row is not None and d_row["d"] is not None
                    else 1
                )

            with db.transaction() as conn:
                conn.execute(
                    "UPDATE mods SET status = ?, order_index = ? WHERE mod_id = ?;",
                    (ModStatus.ENABLING.value, next_order, canonical_id),
                )

            entry_by_key = {e.normalized_key: e for e in manifest.entries}
            total_files = len(plan.actions)
            completed = 0

            try:
                # Wave 1: evacuate displaced targets to archive/<mod_id>/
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
                    restore_ro = is_readonly(target)
                    _ensure_dir_exists(arc_dir)
                    ensure_parent_dirs_safe(arc_dir, arc_dest)
                    tmp = make_sibling_temp_path(arc_dest)

                    with db.transaction() as conn:
                        conn.execute(
                            "INSERT INTO transaction_intent "
                            "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, "
                            "relative_path, operation_type, primitive, source_path, destination_path, "
                            "surviving_link_path, temp_path, file_hash, is_mutable, set_readonly, restore_readonly) "
                            "VALUES (1, ?, 'enable', 'evacuate', ?, ?, ?, ?, ?, 'move', ?, ?, NULL, ?, ?, ?, 0, ?);",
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
                                obs_hash,
                                int(act.is_mutable),
                                int(restore_ro),
                            ),
                        )

                    move_file_with_hash(
                        target,
                        arc_dest,
                        temp_path=tmp,
                        set_dest_readonly=False,
                        is_cancelled=is_cancelled,
                    )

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

                # Wave 2: place DEPLOY payloads, commit REMOVEs, and insert REQUIREs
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
                            copied_hash = stream_copy_with_hash(
                                lib_file,
                                target,
                                temp_path=place_tmp,
                                set_dest_readonly=set_ro,
                                is_cancelled=is_cancelled,
                            )
                            if copied_hash != entry.expected:
                                raise DriftError(
                                    f"Library payload changed during copy for {entry.path_key!r}: "
                                    f"expected {entry.expected}, got {copied_hash}.",
                                    root_id=act.root_id,
                                    relative_path=act.relative_path,
                                    expected_hash=entry.expected,
                                    actual_hash=copied_hash,
                                    owner_mod_id=canonical_id,
                                )
                        else:
                            move_file_with_hash(
                                lib_file,
                                target,
                                temp_path=place_tmp,
                                set_dest_readonly=False,
                                is_cancelled=is_cancelled,
                            )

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
                    recover_stage1_intent(db, self._store_dir, all_roots)
                    run_disable_waves(
                        db,
                        self._store_dir,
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

            return self._get_mod_record(canonical_id)

    def _resolve_drift_choice(
        self,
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

    def disable(
        self,
        mod_id: str,
        *,
        drift_resolutions: Mapping[str, DriftResolution]
        | DriftResolution
        | None = None,
        on_progress: ProgressCallback | None = None,
        is_cancelled: CancelCallback | None = None,
    ) -> ModRecord:
        """Validate locks/drift and deactivate ``mod_id`` via two-wave transactional execution."""
        self._require_open()
        with StoreLock(self._store_dir):
            plan, rows, dev_mode, touched_roots = self._plan_disable_internal(mod_id)
            canonical_id = plan.mod_id
            if plan.blocking_mods:
                raise DependencyLockError(
                    f"Cannot disable {canonical_id!r}: blocked by {', '.join(plan.blocking_mods)}.",
                    mod_id=canonical_id,
                    blocking_mods=plan.blocking_mods,
                )

            proc_matches, _ = self._running_game_check(touched_roots)
            if proc_matches:
                pid, exe, rid = proc_matches[0]
                raise FileLockError(
                    exe,
                    ERROR_SHARING_VIOLATION,
                    message=(
                        f"Running process (pid={pid}) detected in target root {rid!r}: {exe}"
                    ),
                )

            if is_cancelled is not None and is_cancelled():
                raise ModStackCancelledError(
                    "Disable cancelled before transaction start."
                )

            db = self._require_open()
            all_roots = db.get_roots()
            lib_dir = self._library_dir(canonical_id)
            arc_dir = self._archive_dir(canonical_id)

            # Pre-flight drift validation & durable SAVE / QUARANTINE while status == 'enabled'
            resolved_actions: list[tuple[DriftRecord, DriftResolution]] = []
            unresolved_mutable: list[DriftRecord] = []
            for drift in plan.drift_records:
                choice = self._resolve_drift_choice(drift, drift_resolutions)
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
                        f"Disable aborted due to drift at {drift.root_id}/{drift.relative_path!r}.",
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
                resolved_actions.append((drift, choice))

            if unresolved_mutable:
                raise MutableDriftError(tuple(unresolved_mutable))

            # Apply durable SAVE / QUARANTINE before transitioning to 'disabling'
            saved_manifest_updates: dict[str, str] = {}
            for drift, choice in resolved_actions:
                target = all_roots[drift.root_id] / Path(drift.relative_path)
                nk = normalize_path_key(f"{drift.root_id}/{drift.relative_path}")
                if choice == DriftResolution.SAVE:
                    assert drift.actual_hash is not None
                    lib_file = lib_dir / drift.root_id / Path(drift.relative_path)
                    if get_file_attributes(lib_file) is not None:
                        self._archive_to_revisions(
                            canonical_id,
                            drift.root_id,
                            drift.relative_path,
                            lib_file,
                            reason="mutable_save",
                        )
                    ensure_parent_dirs_safe(lib_dir, lib_file)
                    new_hash = stream_copy_with_hash(
                        target, lib_file, set_dest_readonly=False
                    )
                    saved_manifest_updates[nk] = new_hash
                    size_b, mtime_ns, ctime_ns, st_dev, st_ino = get_file_identity(
                        target
                    )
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
                elif (
                    choice == DriftResolution.QUARANTINE
                    and drift.actual_hash is not None
                ):
                    self._archive_to_revisions(
                        canonical_id,
                        drift.root_id,
                        drift.relative_path,
                        target,
                        reason="quarantine",
                    )

            if saved_manifest_updates:
                old_manifest = self.get_manifest(canonical_id)
                new_entries = tuple(
                    ManifestEntry(
                        root_id=e.root_id,
                        relative_path=e.relative_path,
                        required=e.required,
                        expected=saved_manifest_updates.get(
                            e.normalized_key, e.expected
                        ),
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
                manifest_path = lib_dir / "manifest.json"
                if is_readonly(manifest_path):
                    set_readonly(manifest_path, False)
                updated_manifest.save(manifest_path)

            # Re-read rows after any SAVE updates and enter 'disabling'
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
                # Wave 1: clear deployed entries (retain rows in stage='cleared')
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
                        attrs = get_file_attributes(target)
                        if (
                            attrs is not None
                            and (attrs & _FILE_ATTRIBUTE_DIRECTORY) == 0
                        ):
                            obs_hash = hash_file_checked(
                                target, is_cancelled=is_cancelled
                            )
                            lib_file = lib_dir / root_id / Path(rel_path)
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

                    with db.transaction() as conn:
                        conn.execute(
                            "UPDATE stack_entries SET stage = 'cleared' "
                            "WHERE mod_id = ? AND normalized_key = ?;",
                            (canonical_id, norm_key),
                        )
                        db.invalidate_cache_keys((norm_key,))
                        conn.execute("DELETE FROM transaction_intent WHERE id = 1;")

                # Wave 2: restore archived files from archive/<mod_id>/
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
                        prune_empty_dirs(arc_file.parent, self._store_dir / "archive")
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
                    prune_empty_dirs(arc_dir, self._store_dir / "archive")

            except BaseException:
                try:
                    with db.transaction() as conn:
                        conn.execute(
                            "UPDATE mods SET status = ? WHERE mod_id = ?;",
                            (ModStatus.DISABLING_ROLLBACK.value, canonical_id),
                        )
                    recover_stage1_intent(db, self._store_dir, all_roots)
                    run_disable_rollback_waves(
                        db,
                        self._store_dir,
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

            return self._get_mod_record(canonical_id)

    # ------------------------------------------------------------------
    # Mod ingestion & removal
    # ------------------------------------------------------------------

    def import_mod(
        self,
        source_directory: str | os.PathLike[str],
        *,
        ingest_mode: Literal["copy", "move"] = "copy",
        on_progress: ProgressCallback | None = None,
        is_cancelled: CancelCallback | None = None,
    ) -> ModRecord:
        """
        Validate and ingest an existing Template-1 mod directory into ``library/<mod_id>/``
        as ``status='disabled', origin='managed', has_payload=1``.
        """
        if ingest_mode not in ("copy", "move"):
            raise ValueError(
                f"Invalid ingest_mode {ingest_mode!r}; expected 'copy' or 'move'."
            )
        self._require_open()
        src_dir = canonicalize_directory(source_directory)
        manifest_path = src_dir / "manifest.json"
        if get_file_attributes(manifest_path) is None:
            raise ManifestValidationError(
                f"Source directory missing manifest.json: {src_dir}"
            )
        assert_no_reparse_points(src_dir, manifest_path)
        manifest = ModManifest.load(manifest_path)

        with StoreLock(self._store_dir):
            self._require_no_pending_recovery()
            db = self._require_open()
            existing = db.connection.execute(
                "SELECT mod_id FROM mods WHERE mod_id = ?;", (manifest.mod_id,)
            ).fetchone()
            if existing is not None:
                raise ModStackError(
                    f"Mod {manifest.mod_id!r} is already registered (case-insensitive match: {existing['mod_id']!r})."
                )

            dest_dir = self._library_dir(manifest.mod_id)
            if get_file_attributes(dest_dir) is not None:
                raise ModStackError(
                    f"Library directory already exists for {manifest.mod_id!r}: {dest_dir}"
                )

            # Validate source payloads before mutating library/
            deploy_entries = [
                e
                for e in manifest.entries
                if e.operation_type == FileOperationType.DEPLOY
            ]
            for entry in deploy_entries:
                if is_cancelled is not None and is_cancelled():
                    raise ModStackCancelledError("Import cancelled during validation.")
                src_file = src_dir / entry.root_id / Path(entry.relative_path)
                assert_no_reparse_points(src_dir, src_file)
                attrs = get_file_attributes(src_file)
                if attrs is None or (attrs & _FILE_ATTRIBUTE_DIRECTORY) != 0:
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

            _ensure_dir_exists(dest_dir)
            moved_pairs: list[tuple[Path, Path]] = []
            completed = 0
            total = len(deploy_entries)
            try:
                for entry in deploy_entries:
                    if is_cancelled is not None and is_cancelled():
                        raise ModStackCancelledError(
                            "Import cancelled during transfer."
                        )
                    src_file = src_dir / entry.root_id / Path(entry.relative_path)
                    dst_file = dest_dir / entry.root_id / Path(entry.relative_path)
                    ensure_parent_dirs_safe(dest_dir, dst_file)
                    if ingest_mode == "copy":
                        stream_copy_with_hash(
                            src_file,
                            dst_file,
                            set_dest_readonly=False,
                            is_cancelled=is_cancelled,
                        )
                    else:
                        move_file_with_hash(
                            src_file,
                            dst_file,
                            set_dest_readonly=False,
                            is_cancelled=is_cancelled,
                        )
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
                _remove_tree_safe(dest_dir)
                raise

            return self._get_mod_record(manifest.mod_id)

    def remove_mod(self, mod_id: str, *, delete_revisions: bool = False) -> None:
        """Remove a disabled mod from ``library/<mod_id>/`` and ``modstack.db``."""
        self._require_open()
        with StoreLock(self._store_dir):
            self._require_no_pending_recovery()
            db = self._require_open()
            row = self._resolve_mod_row(mod_id)
            canonical_id = str(row["mod_id"])
            status = ModStatus(str(row["status"]))
            if status != ModStatus.DISABLED:
                raise ModStackError(
                    f"Cannot remove mod {canonical_id!r} while status is {status.value!r}; disable it first."
                )

            _remove_tree_safe(self._library_dir(canonical_id))
            if delete_revisions:
                _remove_tree_safe(self._revisions_dir(canonical_id))

            with db.transaction() as conn:
                conn.execute("DELETE FROM mods WHERE mod_id = ?;", (canonical_id,))
                if delete_revisions:
                    conn.execute(
                        "DELETE FROM revisions WHERE mod_id = ?;", (canonical_id,)
                    )


__all__ = ["ModStack"]
