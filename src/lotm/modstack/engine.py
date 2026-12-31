"""
@file src/lotm/modstack/engine.py
@brief Thin ModStack public facade delegating to modular store, planning, transaction, workflow, and recovery modules.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal, Self

from .authoring import (
    capture_installed_mod as _capture_installed_mod,
)
from .authoring import (
    register_mod_from_directory as _register_mod_from_directory,
)
from .database import DB_FILENAME, ModStackDB
from .devmode import (
    set_development_mode as _set_development_mode,
)
from .devmode import (
    sync_mod as _sync_mod,
)
from .exceptions import DependencyLockError, ModStackError
from .filesystem import StoreLock, get_file_attributes, is_reparse_point
from .models import (
    CancelCallback,
    CrossVolumePolicy,
    DriftRecord,
    DriftResolution,
    LibraryRevision,
    LibraryScanResult,
    ModManifest,
    ModRecord,
    ProgressCallback,
    ProjectedFile,
    RecoveryReport,
    ReloadSummary,
    SyncDirection,
    SyncSummary,
    TransactionPlan,
    TransferMode,
)
from .paths import (
    canonicalize_directory,
    to_display_path,
    validate_root_id,
    validate_roots_no_overlap,
)
from .planning import (
    plan_disable_internal,
    plan_enable_internal,
)
from .planning import (
    projected_files as _projected_files,
)
from .planning import (
    verify_stack as _verify_stack,
)
from .recovery import recover_store
from .reload import plan_reload_internal
from .reload import reload_mod as _reload_mod
from .revisions import (
    delete_revision as _delete_revision,
)
from .revisions import (
    list_revisions as _list_revisions,
)
from .revisions import (
    prune_revisions as _prune_revisions,
)
from .revisions import (
    restore_library_revision as _restore_library_revision,
)
from .snapshots import (
    initiate_game as _initiate_game,
)
from .snapshots import (
    list_unregistered_library_mods as _list_unregistered_library_mods,
)
from .snapshots import (
    materialize_payloads as _materialize_payloads,
)
from .snapshots import (
    scan_library as _scan_library,
)
from .store_ops import (
    cross_volume_policy,
    ensure_dir_exists,
    remove_tree_safe,
    require_no_pending_recovery,
    scan_root_files,
)
from .store_ops import (
    get_disable_order as _get_disable_order,
)
from .store_ops import (
    get_locks as _get_locks,
)
from .store_ops import (
    get_manifest as _get_manifest,
)
from .store_ops import (
    list_mods as _list_mods,
)
from .transactions import (
    disable_mod as _disable_mod,
)
from .transactions import (
    enable_mod as _enable_mod,
)
from .transactions import (
    import_mod as _import_mod,
)
from .transactions import (
    remove_mod as _remove_mod,
)


class ModStack:
    """
    Single-threaded, lock-free transactional mod deployment manager backed by SQLite WAL.

    Read-only inspection methods (``open``, ``list_mods``, ``list_unregistered_library_mods``,
    ``plan_*``, ``verify``, ``projected_files``, ``list_revisions``, ``scan_library(register=False)``)
    never acquire ``.modstack.lock``. Mutating operations acquire ``.modstack.lock`` exclusively
    for the duration of the call.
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
        validate_roots_no_overlap(roots_as_paths, store_directory=store_path)

        db_path = store_path / DB_FILENAME
        if get_file_attributes(db_path) is not None:
            raise ModStackError(f"ModStack store already initialized: {db_path}")

        store_existed = get_file_attributes(store_path) is not None
        ensure_dir_exists(store_path)
        try:
            canon_store = canonicalize_directory(store_path)
            canonical_roots = validate_roots_no_overlap(
                roots_as_paths, store_directory=canon_store
            )
            with StoreLock(canon_store):
                for sub in ("library", "archive", "revisions"):
                    ensure_dir_exists(canon_store / sub)
                db = ModStackDB(canon_store / DB_FILENAME, create=True)
                try:
                    with db.transaction():
                        db.set_metadata(
                            "cross_volume_policy", cross_volume_policy.value
                        )
                        for root_id, root_path in canonical_roots.items():
                            db.upsert_root(root_id, root_path)
                except BaseException:  # pragma: no cover - init failure cleanup
                    db.close()
                    raise
        except BaseException:
            if not store_existed and get_file_attributes(store_path) is not None:
                remove_tree_safe(store_path)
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

    def _cross_volume_policy(self) -> CrossVolumePolicy:
        """Return the configured ``CrossVolumePolicy`` stored in metadata."""
        return cross_volume_policy(self._require_open())

    def _scan_root_files(self, root_path: Path) -> dict[str, tuple[str, Path]]:
        """Walk regular files under ``root_path`` excluding ``self._store_dir``."""
        return scan_root_files(self._store_dir, root_path)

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
        """Add or update a root mapping, rejecting updates on roots with active deployments."""
        db = self._require_open()
        validate_root_id(root_id)
        with StoreLock(self._store_dir):
            require_no_pending_recovery(db)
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

            updated = dict(db.get_roots())
            updated[root_id] = Path(filesystem_path)
            canonical = validate_roots_no_overlap(
                updated, store_directory=self._store_dir
            )
            with db.transaction():
                db.upsert_root(root_id, canonical[root_id])
                db.invalidate_cache_for_root(root_id)

    def recover(self) -> RecoveryReport:
        """Acquire ``.modstack.lock`` and run two-stage crash recovery."""
        db = self._require_open()
        with StoreLock(self._store_dir):
            return recover_store(db, self._store_dir, db.get_roots())

    # ------------------------------------------------------------------
    # Inspection & planning (strictly read-only)
    # ------------------------------------------------------------------

    def list_mods(self) -> tuple[ModRecord, ...]:
        """List all registered mods in deterministic activation / alphabetical order."""
        return _list_mods(self._require_open(), self._store_dir)

    def list_unregistered_library_mods(self) -> tuple[str, ...]:
        """Return sorted ``library/<mod_id>/`` folders with ``manifest.json`` not yet registered."""
        return _list_unregistered_library_mods(self._require_open(), self._store_dir)

    def get_manifest(self, mod_id: str) -> ModManifest:
        """Load and return the Template-1 ``ModManifest`` for a registered mod."""
        return _get_manifest(self._require_open(), self._store_dir, mod_id)

    def get_locks(self, mod_id: str) -> tuple[str, ...]:
        """Return all enabled mods blocking ``disable(mod_id)`` via path overrides or ``requires_mods``."""
        return _get_locks(self._require_open(), mod_id)

    def get_disable_order(self, mod_id: str) -> tuple[str, ...]:
        """Return a deterministic topological disable order (dependents first, ``mod_id`` last)."""
        return _get_disable_order(self._require_open(), mod_id)

    def projected_files(self, root_id: str = "game") -> tuple[ProjectedFile, ...]:
        """Return the effective file view for ``root_id``."""
        return _projected_files(self._require_open(), self._store_dir, root_id=root_id)

    def list_revisions(self, mod_id: str | None = None) -> tuple[LibraryRevision, ...]:
        """List recorded revisions in ``revisions/``, optionally filtered by ``mod_id``."""
        return _list_revisions(self._require_open(), self._store_dir, mod_id=mod_id)

    def verify(
        self,
        mod_id: str | None = None,
        *,
        full_hash: bool = False,
        on_progress: ProgressCallback | None = None,
        is_cancelled: CancelCallback | None = None,
    ) -> tuple[DriftRecord, ...]:
        """Verify on-disk hashes against top mutating ``stack_entries`` and active ``REQUIRE`` invariants."""
        return _verify_stack(
            self._require_open(),
            mod_id=mod_id,
            full_hash=full_hash,
            on_progress=on_progress,
            is_cancelled=is_cancelled,
        )

    def plan_enable(
        self,
        mod_id: str,
        *,
        transfer: TransferMode | None = None,
    ) -> TransactionPlan:
        """Compute a strictly read-only dry-run plan for ``enable(mod_id)``."""
        plan, _, _, _ = plan_enable_internal(
            self._require_open(),
            self._store_dir,
            mod_id,
            check_running_game=self._check_running_game,
            transfer=transfer,
        )
        return plan

    def plan_disable(self, mod_id: str) -> TransactionPlan:
        """Compute a strictly read-only dry-run plan for ``disable(mod_id)``."""
        plan, _, _, _ = plan_disable_internal(
            self._require_open(),
            self._store_dir,
            mod_id,
            check_running_game=self._check_running_game,
        )
        return plan

    def plan_reload(
        self,
        mod_id: str,
        *,
        source_directory: str | os.PathLike[str] | None = None,
    ) -> TransactionPlan:
        """Compute a strictly read-only dry-run plan for ``reload(mod_id)``."""
        src = Path(source_directory) if source_directory is not None else None
        plan, *_ = plan_reload_internal(
            self._require_open(),
            self._store_dir,
            mod_id,
            source_directory=src,
            check_running_game=self._check_running_game,
        )
        return plan

    # ------------------------------------------------------------------
    # Transactional mutations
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
        return _enable_mod(
            self._require_open(),
            self._store_dir,
            mod_id,
            check_running_game=self._check_running_game,
            transfer=transfer,
            on_progress=on_progress,
            is_cancelled=is_cancelled,
        )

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
        return _disable_mod(
            self._require_open(),
            self._store_dir,
            mod_id,
            check_running_game=self._check_running_game,
            drift_resolutions=drift_resolutions,
            on_progress=on_progress,
            is_cancelled=is_cancelled,
        )

    def set_development_mode(self, mod_id: str, enabled: bool) -> ModRecord:
        """Enable or disable single global developer mode for ``mod_id``."""
        return _set_development_mode(
            self._require_open(),
            self._store_dir,
            mod_id,
            enabled,
            check_running_game=self._check_running_game,
        )

    def sync(
        self,
        mod_id: str,
        *,
        direction: SyncDirection = SyncDirection.AUTO,
        on_progress: ProgressCallback | None = None,
        is_cancelled: CancelCallback | None = None,
    ) -> SyncSummary:
        """Synchronize developer-mode edits for ``mod_id`` (enabled or disabled)."""
        return _sync_mod(
            self._require_open(),
            self._store_dir,
            mod_id,
            check_running_game=self._check_running_game,
            direction=direction,
            on_progress=on_progress,
            is_cancelled=is_cancelled,
        )

    def reload(
        self,
        mod_id: str,
        *,
        source_directory: str | os.PathLike[str] | None = None,
        drift_resolutions: Mapping[str, DriftResolution]
        | DriftResolution
        | None = None,
        on_progress: ProgressCallback | None = None,
        is_cancelled: CancelCallback | None = None,
    ) -> ReloadSummary:
        """Apply an in-place transactional reload of an active developer-mode mod."""
        src = Path(source_directory) if source_directory is not None else None
        return _reload_mod(
            self._require_open(),
            self._store_dir,
            mod_id,
            source_directory=src,
            check_running_game=self._check_running_game,
            drift_resolutions=drift_resolutions,
            on_progress=on_progress,
            is_cancelled=is_cancelled,
        )

    # ------------------------------------------------------------------
    # Lifecycle, discovery & revisions
    # ------------------------------------------------------------------

    def scan_library(self, *, register: bool = True) -> LibraryScanResult:
        """Inspect ``library/`` for unregistered mods and optionally register valid folders."""
        return _scan_library(
            self._require_open(),
            self._store_dir,
            register=register,
        )

    def import_mod(
        self,
        source_directory: str | os.PathLike[str],
        *,
        ingest_mode: Literal["copy", "move"] = "copy",
        on_progress: ProgressCallback | None = None,
        is_cancelled: CancelCallback | None = None,
    ) -> ModRecord:
        """Validate and ingest an existing Template-1 mod directory into ``library/<mod_id>/``."""
        return _import_mod(
            self._require_open(),
            self._store_dir,
            Path(source_directory),
            ingest_mode=ingest_mode,
            on_progress=on_progress,
            is_cancelled=is_cancelled,
        )

    def remove_mod(self, mod_id: str, *, delete_revisions: bool = False) -> None:
        """Remove a disabled mod from ``library/<mod_id>/`` and ``modstack.db``."""
        _remove_mod(
            self._require_open(),
            self._store_dir,
            mod_id,
            delete_revisions=delete_revisions,
        )

    def materialize_payloads(
        self,
        mod_id: str,
        *,
        on_progress: ProgressCallback | None = None,
        is_cancelled: CancelCallback | None = None,
    ) -> ModRecord:
        """Copy verified original files of a snapshot-only mod into ``library/<mod_id>/``."""
        return _materialize_payloads(
            self._require_open(),
            self._store_dir,
            mod_id,
            check_running_game=self._check_running_game,
            on_progress=on_progress,
            is_cancelled=is_cancelled,
        )

    def restore_library_revision(self, revision_id: str, path_key: str) -> None:
        """Restore a single archived revision file into ``library/<mod_id>/`` (and target in dev mode)."""
        _restore_library_revision(
            self._require_open(),
            self._store_dir,
            revision_id,
            path_key,
            check_running_game=self._check_running_game,
        )

    def delete_revision(
        self,
        revision_id: str,
        path_key: str | None = None,
    ) -> int:
        """Delete a recorded revision (or a single ``path_key`` within it) and return deleted row count."""
        return _delete_revision(
            self._require_open(),
            self._store_dir,
            revision_id,
            path_key=path_key,
        )

    def prune_revisions(
        self,
        *,
        mod_id: str | None = None,
        keep_latest: int | None = None,
        older_than_utc: str | None = None,
    ) -> int:
        """Prune revisions beyond ``keep_latest`` per mod and/or older than ``older_than_utc``."""
        return _prune_revisions(
            self._require_open(),
            self._store_dir,
            mod_id=mod_id,
            keep_latest=keep_latest,
            older_than_utc=older_than_utc,
        )

    # ------------------------------------------------------------------
    # Presets & authoring
    # ------------------------------------------------------------------

    def initiate_game(
        self,
        mod_id: str,
        roots: Sequence[str],
        *,
        copy_payloads: bool = False,
        allow_active_mods: bool = False,
        on_progress: ProgressCallback | None = None,
        is_cancelled: CancelCallback | None = None,
    ) -> ModRecord:
        """Capture an existing game installation across ``roots`` as an active baseline mod."""
        return _initiate_game(
            self._require_open(),
            self._store_dir,
            mod_id,
            roots,
            copy_payloads=copy_payloads,
            allow_active_mods=allow_active_mods,
            check_running_game=self._check_running_game,
            on_progress=on_progress,
            is_cancelled=is_cancelled,
        )

    def register_mod_from_directory(
        self,
        mod_id: str,
        source_directory: str | os.PathLike[str],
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
        """Author a Template-1 manifest from ``source_directory``, ingest payloads, and register ``mod_id``."""
        return _register_mod_from_directory(
            self._require_open(),
            self._store_dir,
            mod_id,
            Path(source_directory),
            transfer=transfer,
            requires_mods=requires_mods,
            baseline=baseline,
            default_required=default_required,
            mutable_globs=mutable_globs,
            ingest_mode=ingest_mode,
            on_progress=on_progress,
            is_cancelled=is_cancelled,
        )

    def capture_installed_mod(
        self,
        mod_id: str,
        *,
        transfer: TransferMode = TransferMode.COPY,
        requires_mods: Sequence[str] = (),
        baseline: ModManifest | None = None,
        selected_paths: Sequence[str] | None = None,
        mutable_globs: Sequence[str] = (),
        ingest_mode: Literal["copy", "move"] = "copy",
        allow_active_mods: bool = False,
        on_progress: ProgressCallback | None = None,
        is_cancelled: CancelCallback | None = None,
    ) -> ModManifest:
        """Capture an already-installed mod from target roots into ``library/<mod_id>/``."""
        return _capture_installed_mod(
            self._require_open(),
            self._store_dir,
            mod_id,
            transfer=transfer,
            requires_mods=requires_mods,
            baseline=baseline,
            selected_paths=selected_paths,
            mutable_globs=mutable_globs,
            ingest_mode=ingest_mode,
            allow_active_mods=allow_active_mods,
            check_running_game=self._check_running_game,
            on_progress=on_progress,
            is_cancelled=is_cancelled,
        )


__all__ = ["ModStack"]
