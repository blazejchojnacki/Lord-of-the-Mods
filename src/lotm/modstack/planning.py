"""
@file src/lotm/modstack/planning.py
@brief Read-only projection, verification, and dry-run enable/disable planners for lotm.modstack.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from .database import ModStackDB
from .exceptions import (
    DependencyLockError,
    DriftError,
    ManifestValidationError,
    ModStackCancelledError,
    ModStackError,
    RequirementError,
    TransferPolicyError,
)
from .filesystem import (
    _FILE_ATTRIBUTE_DIRECTORY,
    assert_no_reparse_points,
    get_file_attributes,
    hash_file_checked,
)
from .models import (
    CancelCallback,
    DriftRecord,
    FileOperationType,
    ManifestEntry,
    ModManifest,
    ModStatus,
    PlannedAction,
    ProgressCallback,
    ProgressEvent,
    ProjectedFile,
    TransactionPlan,
    TransferMode,
)
from .paths import is_path_within, normalize_path_key, to_display_path
from .store_ops import (
    active_require_map,
    archive_dir,
    get_locks,
    get_manifest,
    library_dir,
    read_hash_with_optional_cache,
    require_no_pending_recovery,
    resolve_mod_row,
    resolve_transfer_mode,
    running_game_check,
    scan_root_files,
)


def projected_files(
    db: ModStackDB,
    store_dir: Path,
    root_id: str = "game",
) -> tuple[ProjectedFile, ...]:
    """
    Return the effective file view for ``root_id`` combining tracked stack entries
    and untracked on-disk files without hashing untracked files.
    """
    all_roots = db.get_roots()
    if root_id not in all_roots:
        raise ModStackError(f"Root {root_id!r} is not registered.")
    root_path = all_roots[root_id]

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

    disk_files = scan_root_files(store_dir, root_path)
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


def verify_stack(
    db: ModStackDB,
    mod_id: str | None = None,
    *,
    full_hash: bool = False,
    on_progress: ProgressCallback | None = None,
    is_cancelled: CancelCallback | None = None,
) -> tuple[DriftRecord, ...]:
    """Verify on-disk hashes against top mutating ``stack_entries`` and active ``REQUIRE`` invariants."""
    canonical_filter: str | None = None
    if mod_id is not None:
        row = resolve_mod_row(db, mod_id)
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
        if attrs is None or (attrs & _FILE_ATTRIBUTE_DIRECTORY) != 0:
            observed_cache[norm_key] = None
            return None
        digest = read_hash_with_optional_cache(
            db, target, norm_key, full_hash=full_hash, is_cancelled=is_cancelled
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
        elif actual is not None:
            drifts.append(DriftRecord(root_id, rel_path, None, actual, owner, False))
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
                drifts.append(DriftRecord(root_id, rel_path, "*", None, owner, False))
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


def plan_enable_internal(
    db: ModStackDB,
    store_dir: Path,
    mod_id: str,
    *,
    check_running_game: bool,
    transfer: TransferMode | None = None,
) -> tuple[
    TransactionPlan,
    ModManifest,
    dict[str, str | None],
    dict[str, Path],
]:
    """Build the validated dry-run enable plan and cached target observations."""
    require_no_pending_recovery(db)
    mod_row = resolve_mod_row(db, mod_id)
    canonical_id = str(mod_row["mod_id"])
    status = ModStatus(str(mod_row["status"]))
    if status != ModStatus.DISABLED:
        raise ModStackError(
            f"Mod {canonical_id!r} cannot be enabled from status {status.value!r}."
        )

    manifest = get_manifest(db, store_dir, canonical_id)
    has_payload = bool(int(mod_row["has_payload"]))
    if not has_payload and any(
        e.operation_type == FileOperationType.DEPLOY for e in manifest.entries
    ):
        raise TransferPolicyError(
            f"Snapshot-only mod {canonical_id!r} has no library payloads; materialize payloads first.",
            requested_mode=(transfer or manifest.transfer).value,
        )

    all_roots = db.get_roots()
    lib_dir = library_dir(store_dir, canonical_id)

    blocking_mods: list[str] = []
    for req_mod in manifest.requires_mods:
        req_row = db.connection.execute(
            "SELECT mod_id, status FROM mods WHERE mod_id = ?;", (req_mod,)
        ).fetchone()
        if req_row is None or str(req_row["status"]) != ModStatus.ENABLED.value:
            blocking_mods.append(req_mod)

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
        dev_keys = {str(r["normalized_key"]): str(r["path_key"]) for r in dev_keys_rows}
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

    active_reqs = active_require_map(db)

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

        if is_path_within(target, store_dir):
            raise ManifestValidationError(
                f"Manifest entry {entry.path_key!r} targets protected ModStack store directory.",
                mod_id=canonical_id,
                path_key=entry.path_key,
            )
        assert_no_reparse_points(root_path, target)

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

        target_attrs = get_file_attributes(target)
        if target_attrs is not None and (target_attrs & _FILE_ATTRIBUTE_DIRECTORY) != 0:
            raise ModStackError(
                f"Target path is a directory, cannot deploy/validate file: {target}"
            )
        if target_attrs is None:
            actual_hash: str | None = None
        else:
            actual_hash = read_hash_with_optional_cache(
                db, target, entry.normalized_key, full_hash=False
            )
        observed_hashes[entry.normalized_key] = actual_hash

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

        t_mode = resolve_transfer_mode(
            db, entry, manifest, transfer, root_path, lib_dir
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

    projected_map: dict[str, ProjectedFile] = {}
    for rid in sorted(touched_roots):
        for pf in projected_files(db, store_dir, rid):
            projected_map[normalize_path_key(f"{pf.root_id}/{pf.relative_path}")] = pf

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

    proc_matches, proc_warnings = running_game_check(
        touched_roots, enabled=check_running_game
    )
    warnings = list(proc_warnings)
    for pid, exe, rid in proc_matches:
        warnings.append(f"Running process (pid={pid}) detected in root {rid!r}: {exe}")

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


def plan_disable_internal(
    db: ModStackDB,
    store_dir: Path,
    mod_id: str,
    *,
    check_running_game: bool,
) -> tuple[
    TransactionPlan,
    list[sqlite3.Row],
    bool,
    dict[str, Path],
]:
    """Build the validated dry-run disable plan, active rows, and drift observations."""
    require_no_pending_recovery(db)
    mod_row = resolve_mod_row(db, mod_id)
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
    blocking_mods = get_locks(db, canonical_id)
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
            TransferMode(str(row["transfer_used"])) if row["transfer_used"] else None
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
                actual = read_hash_with_optional_cache(
                    db, target, norm_key, full_hash=False
                )
            if actual != exp:
                drifts.append(
                    DriftRecord(root_id, rel_path, exp, actual, canonical_id, is_mut)
                )
        elif op == FileOperationType.REMOVE:
            attrs = get_file_attributes(target)
            if attrs is not None and (attrs & _FILE_ATTRIBUTE_DIRECTORY) == 0:
                actual_rem = read_hash_with_optional_cache(
                    db, target, norm_key, full_hash=False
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

    projected_map: dict[str, ProjectedFile] = {}
    for rid in sorted(touched_roots):
        for pf in projected_files(db, store_dir, rid):
            projected_map[normalize_path_key(f"{pf.root_id}/{pf.relative_path}")] = pf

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
            arc_file = archive_dir(store_dir, canonical_id) / root_id / Path(rel_path)
            projected_map[nk] = ProjectedFile(
                root_id=root_id,
                relative_path=rel_path,
                filesystem_path=to_display_path(arc_file),
                owner_mod_id=owner_id,
                expected_hash=str(row["archived_hash"]),
            )
        else:
            projected_map.pop(nk, None)

    proc_matches, proc_warnings = running_game_check(
        touched_roots, enabled=check_running_game
    )
    warnings = list(proc_warnings)
    for pid, exe, rid in proc_matches:
        warnings.append(f"Running process (pid={pid}) detected in root {rid!r}: {exe}")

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


__all__ = [
    "plan_disable_internal",
    "plan_enable_internal",
    "projected_files",
    "verify_stack",
]
