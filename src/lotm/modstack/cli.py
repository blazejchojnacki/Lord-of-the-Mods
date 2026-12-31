"""
@file src/lotm/modstack/cli.py
@brief Command-line interface for lotm.modstack transactional mod deployment workflows.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Literal

from .authoring import diff_mod_manifests, diff_snapshots
from .database import DB_FILENAME
from .engine import ModStack
from .exceptions import (
    DependencyLockError,
    DevelopmentModeError,
    DriftError,
    FileLockError,
    ManifestValidationError,
    MutableDriftError,
    RecoveryRequiredError,
    RequirementError,
    StoreLockError,
    TransferPolicyError,
    UnsupportedTemplateError,
)
from .filesystem import get_file_attributes
from .models import (
    CrossVolumePolicy,
    DriftRecord,
    DriftResolution,
    LibraryRevision,
    LibraryScanResult,
    ManifestDiffResult,
    ModManifest,
    ModRecord,
    ModStatus,
    PlannedAction,
    ProjectedFile,
    RecoveryReport,
    ReloadSummary,
    SyncDirection,
    SyncSummary,
    TransactionPlan,
    TransferMode,
)
from .paths import canonicalize_directory, is_path_within, validate_mod_id

EXIT_SUCCESS = 0
EXIT_ERROR = 1

_DEFAULT_STORE_ENV = "LOTM_MODSTACK_STORE"
_DEFAULT_STORE_PATH = "./.lotm-modstack"

_SYNC_DIRECTION_MAP: dict[str, SyncDirection] = {
    "auto": SyncDirection.AUTO,
    "from-target": SyncDirection.FROM_TARGET,
    "from-library": SyncDirection.FROM_LIBRARY,
}

_DRIFT_RESOLUTION_MAP: dict[str, DriftResolution] = {
    "save": DriftResolution.SAVE,
    "quarantine": DriftResolution.QUARANTINE,
    "discard": DriftResolution.DISCARD,
    "abort": DriftResolution.ABORT,
}

_PROMPT_CHOICES: dict[str, DriftResolution] = {
    "s": DriftResolution.SAVE,
    "save": DriftResolution.SAVE,
    "q": DriftResolution.QUARANTINE,
    "quarantine": DriftResolution.QUARANTINE,
    "d": DriftResolution.DISCARD,
    "discard": DriftResolution.DISCARD,
    "a": DriftResolution.ABORT,
    "abort": DriftResolution.ABORT,
}


def _parse_path_arg(raw: str, label: str) -> Path:
    """Validate that a CLI path argument is non-empty/non-whitespace without stripping leading NTFS spaces."""
    if not raw or not raw.strip():
        raise ValueError(f"{label} must be a non-empty path.")
    return Path(raw)


def _resolve_store_dir(args: argparse.Namespace) -> Path:
    """Resolve the ModStack store path from ``--store``, ``LOTM_MODSTACK_STORE``, or default."""
    cli_store: str | None = getattr(args, "store", None)
    if cli_store is not None:
        return _parse_path_arg(cli_store, "--store")
    env_store = os.environ.get(_DEFAULT_STORE_ENV)
    if env_store is not None:
        return _parse_path_arg(env_store, _DEFAULT_STORE_ENV)
    return Path(_DEFAULT_STORE_PATH)


def _use_json(args: argparse.Namespace) -> bool:
    """Return True when structured JSON output mode was requested via ``--json``."""
    return bool(getattr(args, "json", False))


def _parse_root_assignments(raw_roots: Sequence[str]) -> dict[str, Path]:
    """Parse repeatable ``ID=PATH`` root assignment strings into a validated dictionary."""
    roots: dict[str, Path] = {}
    for item in raw_roots:
        if "=" not in item:
            raise ValueError(
                f"Invalid --root value {item!r}; expected format 'ROOT_ID=PATH'."
            )
        root_id, raw_path = item.split("=", 1)
        root_id = root_id.strip()
        if not root_id or not raw_path.strip():
            raise ValueError(
                f"Invalid --root value {item!r}; both ROOT_ID and PATH must be non-empty."
            )
        if root_id in roots:
            raise ValueError(f"Duplicate --root assignment for {root_id!r}.")
        roots[root_id] = Path(raw_path)
    return roots


def _serialize_mod_record(rec: ModRecord) -> dict[str, Any]:
    """Convert a ``ModRecord`` dataclass to a JSON-serializable dictionary."""
    return {
        "mod_id": rec.mod_id,
        "status": rec.status.value,
        "order_index": rec.order_index,
        "origin": rec.origin.value,
        "has_payload": rec.has_payload,
        "development_mode": rec.development_mode,
        "requires_mods": list(rec.requires_mods),
        "locked_by": list(rec.locked_by),
        "file_count": rec.file_count,
    }


def _serialize_drift(drift: DriftRecord) -> dict[str, Any]:
    """Convert a ``DriftRecord`` dataclass to a JSON-serializable dictionary."""
    return {
        "root_id": drift.root_id,
        "relative_path": drift.relative_path,
        "path_key": f"{drift.root_id}/{drift.relative_path}",
        "expected_hash": drift.expected_hash,
        "actual_hash": drift.actual_hash,
        "owner_mod_id": drift.owner_mod_id,
        "is_mutable": drift.is_mutable,
    }


def _serialize_action(action: PlannedAction) -> dict[str, Any]:
    """Convert a ``PlannedAction`` dataclass to a JSON-serializable dictionary."""
    return {
        "operation_type": action.operation_type.value,
        "root_id": action.root_id,
        "relative_path": action.relative_path,
        "path_key": f"{action.root_id}/{action.relative_path}",
        "transfer_mode": action.transfer_mode.value
        if action.transfer_mode is not None
        else None,
        "required_hash": action.required_hash,
        "expected_hash": action.expected_hash,
        "is_mutable": action.is_mutable,
        "archive_needed": action.archive_needed,
    }


def _serialize_projected(pf: ProjectedFile) -> dict[str, Any]:
    """Convert a ``ProjectedFile`` dataclass to a JSON-serializable dictionary."""
    return {
        "root_id": pf.root_id,
        "relative_path": pf.relative_path,
        "filesystem_path": str(pf.filesystem_path),
        "owner_mod_id": pf.owner_mod_id,
        "expected_hash": pf.expected_hash,
    }


def _serialize_plan(plan: TransactionPlan) -> dict[str, Any]:
    """Convert a ``TransactionPlan`` dataclass to a JSON-serializable dictionary."""
    return {
        "action": plan.action,
        "mod_id": plan.mod_id,
        "actions": [_serialize_action(a) for a in plan.actions],
        "requirements": [
            {
                "path_key": req.path_key,
                "required": req.required,
                "expected": req.expected,
            }
            for req in plan.requirements
        ],
        "projected_files": [_serialize_projected(p) for p in plan.projected_files],
        "blocking_mods": list(plan.blocking_mods),
        "drift_records": [_serialize_drift(d) for d in plan.drift_records],
        "warnings": list(plan.warnings),
    }


def _serialize_revision(rev: LibraryRevision) -> dict[str, Any]:
    """Convert a ``LibraryRevision`` dataclass to a JSON-serializable dictionary."""
    return {
        "revision_id": rev.revision_id,
        "mod_id": rev.mod_id,
        "root_id": rev.root_id,
        "relative_path": rev.relative_path,
        "path_key": f"{rev.root_id}/{rev.relative_path}",
        "reason": rev.reason,
        "hash_value": rev.hash_value,
        "created_at_utc": rev.created_at_utc,
        "archive_path": str(rev.archive_path),
    }


def _serialize_scan_result(res: LibraryScanResult) -> dict[str, Any]:
    """Convert a ``LibraryScanResult`` dataclass to a JSON-serializable dictionary."""
    return {
        "registered": list(res.registered),
        "unregistered": list(res.unregistered),
        "invalid": [{"folder": name, "reason": reason} for name, reason in res.invalid],
    }


def _serialize_sync_summary(summary: SyncSummary) -> dict[str, Any]:
    """Convert a ``SyncSummary`` dataclass to a JSON-serializable dictionary."""
    return {
        "mod_id": summary.mod_id,
        "updated_hashes": list(summary.updated_hashes),
        "copied_to_library": list(summary.copied_to_library),
        "archived_revisions": list(summary.archived_revisions),
        "unchanged_count": summary.unchanged_count,
    }


def _serialize_reload_summary(summary: ReloadSummary) -> dict[str, Any]:
    """Convert a ``ReloadSummary`` dataclass to a JSON-serializable dictionary."""
    return {
        "mod_id": summary.mod_id,
        "updated": list(summary.updated),
        "added": list(summary.added),
        "removed": list(summary.removed),
        "unchanged_count": summary.unchanged_count,
        "archived_revisions": list(summary.archived_revisions),
    }


def _serialize_recovery_report(report: RecoveryReport) -> dict[str, Any]:
    """Convert a ``RecoveryReport`` dataclass to a JSON-serializable dictionary."""
    return {
        "had_pending_transaction": report.had_pending_transaction,
        "action_taken": report.action_taken,
        "mod_id": report.mod_id,
        "path_key": report.path_key,
    }


def _serialize_diff_result(res: ManifestDiffResult) -> dict[str, Any]:
    """Convert a ``ManifestDiffResult`` dataclass to a JSON-serializable dictionary."""
    return {
        "manifest": res.manifest.to_dict(),
        "required_payloads_from_target": list(res.required_payloads_from_target),
        "required_payloads_from_baseline": list(res.required_payloads_from_baseline),
        "unresolved_wildcards": list(res.unresolved_wildcards),
    }


def _serialize_error(exc: Exception) -> dict[str, Any]:
    """Serialize a ModStack or OS exception into a structured JSON error payload."""
    payload: dict[str, Any] = {
        "type": type(exc).__name__,
        "message": str(exc),
    }
    if isinstance(exc, UnsupportedTemplateError):
        payload["template"] = exc.template
        payload["supported_templates"] = list(exc.supported_templates)
    elif isinstance(exc, ManifestValidationError):
        payload["mod_id"] = exc.mod_id
        payload["path_key"] = exc.path_key
    elif isinstance(exc, StoreLockError):
        payload["lock_holder"] = exc.lock_holder
    elif isinstance(exc, RecoveryRequiredError):
        payload["mod_id"] = exc.mod_id
        payload["path_key"] = exc.path_key
    elif isinstance(exc, DependencyLockError):
        payload["mod_id"] = exc.mod_id
        payload["blocking_mods"] = list(exc.blocking_mods)
        payload["blocking_paths"] = list(exc.blocking_paths)
    elif isinstance(exc, DevelopmentModeError):
        payload["mod_id"] = exc.mod_id
        payload["active_development_mod_id"] = exc.active_development_mod_id
    elif isinstance(exc, RequirementError):
        payload["mod_id"] = exc.mod_id
        payload["root_id"] = exc.root_id
        payload["relative_path"] = exc.relative_path
        payload["required_hash"] = exc.required_hash
        payload["actual_hash"] = exc.actual_hash
        payload["blocking_mod_id"] = exc.blocking_mod_id
    elif isinstance(exc, MutableDriftError):
        payload["records"] = [_serialize_drift(r) for r in exc.records]
    elif isinstance(exc, DriftError):
        payload["root_id"] = exc.root_id
        payload["relative_path"] = exc.relative_path
        payload["expected_hash"] = exc.expected_hash
        payload["actual_hash"] = exc.actual_hash
        payload["owner_mod_id"] = exc.owner_mod_id
    elif isinstance(exc, TransferPolicyError):
        payload["root_id"] = exc.root_id
        payload["relative_path"] = exc.relative_path
        payload["requested_mode"] = exc.requested_mode
    elif isinstance(exc, FileLockError):
        payload["filesystem_path"] = str(exc.filesystem_path)
        payload["windows_error_code"] = exc.windows_error_code
    return payload


def _emit_json(data: dict[str, Any]) -> None:
    """Print structured JSON output to ``sys.stdout``."""
    print(json.dumps(data, indent=2, ensure_ascii=False))


def _prompt_drift_resolutions(
    drifts: Sequence[DriftRecord],
    *,
    dev_mode: bool = False,
) -> dict[str, DriftResolution]:
    """Interactively prompt the user for a ``DriftResolution`` on each drifted path."""
    resolutions: dict[str, DriftResolution] = {}
    for drift in drifts:
        path_key = f"{drift.root_id}/{drift.relative_path}"
        can_save = (
            (drift.is_mutable or dev_mode)
            and drift.expected_hash is not None
            and drift.actual_hash is not None
        )
        options_label = (
            "[s]ave/[q]uarantine/[d]iscard/[a]bort"
            if can_save
            else "[q]uarantine/[d]iscard/[a]bort"
        )
        valid_msg = (
            "save, quarantine, discard, or abort"
            if can_save
            else "quarantine, discard, or abort"
        )
        while True:
            try:
                raw = (
                    input(
                        f"Drift detected at {path_key} "
                        f"(expected={drift.expected_hash}, actual={drift.actual_hash}). "
                        f"Choose {options_label}: "
                    )
                    .strip()
                    .lower()
                )
            except EOFError:
                resolutions[path_key] = DriftResolution.ABORT
                return resolutions
            choice = _PROMPT_CHOICES.get(raw)
            if choice is not None and (can_save or choice != DriftResolution.SAVE):
                resolutions[path_key] = choice
                if choice == DriftResolution.ABORT:
                    return resolutions
                break
            print(
                f"Invalid choice {raw!r}; enter {valid_msg}.",
                file=sys.stderr,
            )
    return resolutions


def _resolve_cli_drift(
    on_drift: str | None,
    *,
    use_json: bool,
    dev_mode: bool = False,
    plan_fn: Callable[[], TransactionPlan],
) -> dict[str, DriftResolution] | DriftResolution | None:
    """Resolve ``--on-drift`` into a concrete resolution map or enum."""
    if on_drift is None:
        return None
    if on_drift == "ask":
        if use_json:
            raise ValueError("Cannot use --on-drift ask together with --json.")
        plan = plan_fn()
        if plan.blocking_mods or not plan.drift_records:
            return None
        return _prompt_drift_resolutions(plan.drift_records, dev_mode=dev_mode)
    return _DRIFT_RESOLUTION_MAP[on_drift]


def _print_plan(plan: TransactionPlan) -> None:
    """Print a human-readable ``TransactionPlan`` summary to ``sys.stdout``."""
    print(f"Plan ({plan.action}) for {plan.mod_id}: {len(plan.actions)} action(s)")
    for act in plan.actions:
        mode = f" [{act.transfer_mode.value}]" if act.transfer_mode is not None else ""
        arc = " (archive)" if act.archive_needed else ""
        print(
            f"  {act.operation_type.value.upper():7s} {act.root_id}/{act.relative_path}{mode}{arc}"
        )
    if plan.blocking_mods:
        print(f"Blocking mods: {', '.join(plan.blocking_mods)}")
    if plan.drift_records:
        print(f"Drift detected ({len(plan.drift_records)}):")
        for drift in plan.drift_records:
            print(
                f"  {drift.root_id}/{drift.relative_path}: "
                f"expected={drift.expected_hash} actual={drift.actual_hash}"
            )
    for warning in plan.warnings:
        print(f"Warning: {warning}")


def _run_command(
    args: argparse.Namespace,
    fn: Callable[[argparse.Namespace], int],
) -> int:
    """Run a CLI subcommand handler with uniform JSON/text error reporting."""
    try:
        return fn(args)
    except Exception as exc:  # noqa: BLE001 - uniform CLI error serialization
        if _use_json(args):
            _emit_json({"ok": False, "error": _serialize_error(exc)})
        else:
            print(f"Error ({type(exc).__name__}): {exc}", file=sys.stderr)
        return EXIT_ERROR


# ----------------------------------------------------------------------
# Subcommand handlers
# ----------------------------------------------------------------------


def _cmd_init(args: argparse.Namespace) -> int:
    """Handle ``lotm modstack init``."""
    store_dir = _resolve_store_dir(args)
    roots = _parse_root_assignments(args.root or ())
    policy = CrossVolumePolicy(args.cross_volume)
    with ModStack.init(
        store_dir,
        roots,
        cross_volume_policy=policy,
        check_running_game=True,
    ) as ms:
        registered_roots = {k: str(v) for k, v in ms.roots().items()}
        store_str = str(ms.store_directory)
    if _use_json(args):
        _emit_json(
            {
                "ok": True,
                "store_directory": store_str,
                "cross_volume_policy": policy.value,
                "roots": registered_roots,
            }
        )
    else:
        print(f"Initialized ModStack store: {store_str}")
        for rid, rpath in registered_roots.items():
            print(f"  root {rid} = {rpath}")
    return EXIT_SUCCESS


def _cmd_initiate(args: argparse.Namespace) -> int:
    """Handle ``lotm modstack initiate`` preset."""
    validate_mod_id(args.mod_id)
    store_dir = _resolve_store_dir(args)
    roots = _parse_root_assignments(args.root or ())
    if args.game is not None:
        if "game" in roots:
            raise ValueError("Specify either --game or --root game=PATH, not both.")
        roots["game"] = _parse_path_arg(args.game, "--game")

    check_game = not bool(args.no_game_check)
    store_exists = get_file_attributes(store_dir / DB_FILENAME) is not None

    if not store_exists:
        if not roots:
            raise ValueError(
                "Store is not initialized; provide --game PATH or at least one --root ID=PATH."
            )
        ms = ModStack.init(store_dir, roots, check_running_game=check_game)
    else:
        ms = ModStack.open(store_dir, check_running_game=check_game)

    with ms:
        if store_exists and roots:
            existing = ms.roots()
            for rid, rpath in roots.items():
                canon = canonicalize_directory(rpath)
                if rid not in existing or not (
                    is_path_within(canon, existing[rid])
                    and is_path_within(existing[rid], canon)
                ):
                    ms.set_root(rid, rpath)
        selected_roots = list(roots.keys()) if roots else sorted(ms.roots().keys())
        rec = ms.initiate_game(
            args.mod_id,
            selected_roots,
            copy_payloads=bool(args.copy_payloads),
            allow_active_mods=bool(args.allow_active_mods),
        )
        store_str = str(ms.store_directory)

    if _use_json(args):
        _emit_json(
            {
                "ok": True,
                "store_directory": store_str,
                "mod": _serialize_mod_record(rec),
            }
        )
    else:
        mode = "payloads copied" if rec.has_payload else "snapshot-only"
        print(
            f"Initiated baseline mod {rec.mod_id!r} ({mode}, {rec.file_count} files) in {store_str}"
        )
    return EXIT_SUCCESS


def _cmd_root_set(args: argparse.Namespace) -> int:
    """Handle ``lotm modstack root set``."""
    store_dir = _resolve_store_dir(args)
    root_path = _parse_path_arg(args.path, "PATH")
    with ModStack.open(store_dir, check_running_game=True) as ms:
        ms.set_root(args.root_id, root_path)
        resolved = str(ms.roots()[args.root_id])
    if _use_json(args):
        _emit_json({"ok": True, "root_id": args.root_id, "filesystem_path": resolved})
    else:
        print(f"Set root {args.root_id!r} = {resolved}")
    return EXIT_SUCCESS


def _cmd_list(args: argparse.Namespace) -> int:
    """Handle ``lotm modstack list``."""
    store_dir = _resolve_store_dir(args)
    with ModStack.open(store_dir, auto_recover=False, check_running_game=False) as ms:
        mods = ms.list_mods()
        if args.active_only:
            mods = tuple(m for m in mods if m.status != ModStatus.DISABLED)
        unregistered = ms.list_unregistered_library_mods()

    if _use_json(args):
        _emit_json(
            {
                "ok": True,
                "mods": [_serialize_mod_record(m) for m in mods],
                "unregistered_library_mods": list(unregistered),
            }
        )
    else:
        if not mods:
            print("No registered mods.")
        for m in mods:
            flags: list[str] = [m.origin.value]
            if not m.has_payload:
                flags.append("snapshot-only")
            if m.development_mode:
                flags.append("dev")
            if m.locked_by:
                flags.append(f"locked-by={','.join(m.locked_by)}")
            ord_str = f"#{m.order_index}" if m.order_index is not None else "-"
            print(
                f"{ord_str:>3s}  {m.mod_id}  [{m.status.value}]  "
                f"files={m.file_count}  ({', '.join(flags)})"
            )
        if unregistered:
            print(f"Unregistered library folders: {', '.join(unregistered)}")
    return EXIT_SUCCESS


def _cmd_scan(args: argparse.Namespace) -> int:
    """Handle ``lotm modstack scan``."""
    store_dir = _resolve_store_dir(args)
    dry_run = bool(args.dry_run)
    with ModStack.open(
        store_dir, auto_recover=not dry_run, check_running_game=False
    ) as ms:
        result = ms.scan_library(register=not dry_run)
    if _use_json(args):
        _emit_json(
            {
                "ok": True,
                "dry_run": bool(args.dry_run),
                **_serialize_scan_result(result),
            }
        )
    else:
        print(
            f"Registered ({len(result.registered)}): {', '.join(result.registered) or 'none'}"
        )
        print(
            f"Unregistered valid ({len(result.unregistered)}): "
            f"{', '.join(result.unregistered) or 'none'}"
        )
        if result.invalid:
            print(f"Invalid ({len(result.invalid)}):")
            for folder, reason in result.invalid:
                print(f"  {folder}: {reason}")
    return EXIT_SUCCESS


def _cmd_import(args: argparse.Namespace) -> int:
    """Handle ``lotm modstack import``."""
    store_dir = _resolve_store_dir(args)
    src_dir = _parse_path_arg(args.directory, "DIRECTORY")
    ingest_mode: Literal["copy", "move"] = "move" if args.move else "copy"
    with ModStack.open(store_dir, check_running_game=False) as ms:
        rec = ms.import_mod(src_dir, ingest_mode=ingest_mode)
    if _use_json(args):
        _emit_json({"ok": True, "mod": _serialize_mod_record(rec)})
    else:
        print(
            f"Imported mod {rec.mod_id!r} ({rec.file_count} entries, ingest={ingest_mode})."
        )
    return EXIT_SUCCESS


def _cmd_remove(args: argparse.Namespace) -> int:
    """Handle ``lotm modstack remove``."""
    store_dir = _resolve_store_dir(args)
    with ModStack.open(store_dir, check_running_game=False) as ms:
        ms.remove_mod(args.mod_id, delete_revisions=bool(args.delete_revisions))
    if _use_json(args):
        _emit_json(
            {
                "ok": True,
                "mod_id": args.mod_id,
                "delete_revisions": bool(args.delete_revisions),
            }
        )
    else:
        print(f"Removed mod {args.mod_id!r}.")
    return EXIT_SUCCESS


def _cmd_backup(args: argparse.Namespace) -> int:
    """Handle ``lotm modstack backup``."""
    store_dir = _resolve_store_dir(args)
    with ModStack.open(
        store_dir, check_running_game=not bool(args.no_game_check)
    ) as ms:
        rec = ms.materialize_payloads(args.mod_id)
    if _use_json(args):
        _emit_json({"ok": True, "mod": _serialize_mod_record(rec)})
    else:
        print(f"Materialized payloads for {rec.mod_id!r} ({rec.file_count} files).")
    return EXIT_SUCCESS


def _cmd_plan(args: argparse.Namespace) -> int:
    """Handle ``lotm modstack plan``."""
    store_dir = _resolve_store_dir(args)
    action: str = args.action
    if args.transfer is not None and action != "enable":
        raise ValueError("--transfer is only valid with 'plan enable'.")
    if args.source is not None and action != "reload":
        raise ValueError("--source is only valid with 'plan reload'.")

    with ModStack.open(
        store_dir, auto_recover=False, check_running_game=not bool(args.no_game_check)
    ) as ms:
        if action == "enable":
            t_mode = TransferMode(args.transfer) if args.transfer is not None else None
            plan = ms.plan_enable(args.mod_id, transfer=t_mode)
        elif action == "disable":
            plan = ms.plan_disable(args.mod_id)
        else:
            src = (
                _parse_path_arg(args.source, "--source")
                if args.source is not None
                else None
            )
            plan = ms.plan_reload(args.mod_id, source_directory=src)

    if _use_json(args):
        _emit_json({"ok": True, "plan": _serialize_plan(plan)})
    else:
        _print_plan(plan)
    return EXIT_SUCCESS


def _cmd_enable(args: argparse.Namespace) -> int:
    """Handle ``lotm modstack enable``."""
    store_dir = _resolve_store_dir(args)
    t_mode = TransferMode(args.transfer) if args.transfer is not None else None
    with ModStack.open(
        store_dir, check_running_game=not bool(args.no_game_check)
    ) as ms:
        rec = ms.enable(args.mod_id, transfer=t_mode)
    if _use_json(args):
        _emit_json({"ok": True, "mod": _serialize_mod_record(rec)})
    else:
        print(f"Enabled mod {rec.mod_id!r} (order #{rec.order_index}).")
    return EXIT_SUCCESS


def _cmd_disable(args: argparse.Namespace) -> int:
    """Handle ``lotm modstack disable``."""
    store_dir = _resolve_store_dir(args)
    use_json = _use_json(args)
    if args.on_drift == "ask" and use_json:
        raise ValueError("Cannot use --on-drift ask together with --json.")
    with ModStack.open(
        store_dir, check_running_game=not bool(args.no_game_check)
    ) as ms:
        mod_dev_mode = False
        if args.on_drift == "ask":
            mod_match = next(
                (m for m in ms.list_mods() if m.mod_id.lower() == args.mod_id.lower()),
                None,
            )
            mod_dev_mode = (
                mod_match.development_mode if mod_match is not None else False
            )
        drift_res = _resolve_cli_drift(
            args.on_drift,
            use_json=use_json,
            dev_mode=mod_dev_mode,
            plan_fn=lambda: ms.plan_disable(args.mod_id),
        )
        rec = ms.disable(args.mod_id, drift_resolutions=drift_res)
    if use_json:
        _emit_json({"ok": True, "mod": _serialize_mod_record(rec)})
    else:
        print(f"Disabled mod {rec.mod_id!r}.")
    return EXIT_SUCCESS


def _cmd_dev(args: argparse.Namespace) -> int:
    """Handle ``lotm modstack dev``."""
    store_dir = _resolve_store_dir(args)
    enabled = args.state == "on"
    with ModStack.open(
        store_dir, check_running_game=not bool(args.no_game_check)
    ) as ms:
        rec = ms.set_development_mode(args.mod_id, enabled)
    if _use_json(args):
        _emit_json({"ok": True, "mod": _serialize_mod_record(rec)})
    else:
        state_lbl = "enabled" if rec.development_mode else "disabled"
        print(f"Developer mode {state_lbl} for {rec.mod_id!r}.")
    return EXIT_SUCCESS


def _cmd_sync(args: argparse.Namespace) -> int:
    """Handle ``lotm modstack sync``."""
    store_dir = _resolve_store_dir(args)
    direction = _SYNC_DIRECTION_MAP[args.direction]
    with ModStack.open(
        store_dir, check_running_game=not bool(args.no_game_check)
    ) as ms:
        summary = ms.sync(args.mod_id, direction=direction)
    if _use_json(args):
        _emit_json({"ok": True, "sync": _serialize_sync_summary(summary)})
    else:
        print(
            f"Synced {summary.mod_id!r}: updated={len(summary.updated_hashes)}, "
            f"copied_to_library={len(summary.copied_to_library)}, "
            f"unchanged={summary.unchanged_count}"
        )
    return EXIT_SUCCESS


def _cmd_reload(args: argparse.Namespace) -> int:
    """Handle ``lotm modstack reload`` (preview-and-cancel by default; ``--update`` applies)."""
    store_dir = _resolve_store_dir(args)
    src = _parse_path_arg(args.source, "--source") if args.source is not None else None
    apply_update = bool(args.update)
    use_json = _use_json(args)
    if apply_update and args.on_drift == "ask" and use_json:
        raise ValueError("Cannot use --on-drift ask together with --json.")
    with ModStack.open(
        store_dir,
        auto_recover=apply_update,
        check_running_game=not bool(args.no_game_check),
    ) as ms:
        if not apply_update:
            plan = ms.plan_reload(args.mod_id, source_directory=src)
            if use_json:
                _emit_json(
                    {
                        "ok": True,
                        "applied": False,
                        "plan": _serialize_plan(plan),
                    }
                )
            else:
                _print_plan(plan)
                print("Preview only (cancelled). Pass --update to apply reload.")
            return EXIT_SUCCESS

        drift_res = _resolve_cli_drift(
            args.on_drift,
            use_json=use_json,
            dev_mode=True,
            plan_fn=lambda: ms.plan_reload(args.mod_id, source_directory=src),
        )
        summary = ms.reload(
            args.mod_id,
            source_directory=src,
            drift_resolutions=drift_res,
        )

    if use_json:
        _emit_json(
            {
                "ok": True,
                "applied": True,
                "reload": _serialize_reload_summary(summary),
            }
        )
    else:
        print(
            f"Reloaded {summary.mod_id!r}: added={len(summary.added)}, "
            f"updated={len(summary.updated)}, removed={len(summary.removed)}, "
            f"unchanged={summary.unchanged_count}"
        )
    return EXIT_SUCCESS


def _cmd_verify(args: argparse.Namespace) -> int:
    """Handle ``lotm modstack verify``."""
    store_dir = _resolve_store_dir(args)
    with ModStack.open(store_dir, auto_recover=False, check_running_game=False) as ms:
        drifts = ms.verify(args.mod_id, full_hash=bool(args.full_hash))
    clean = len(drifts) == 0
    if _use_json(args):
        _emit_json(
            {
                "ok": clean,
                "clean": clean,
                "drift_records": [_serialize_drift(d) for d in drifts],
            }
        )
    elif clean:
        scope = args.mod_id if args.mod_id is not None else "all active mods"
        print(f"Verify clean for {scope}.")
    else:
        print(f"Verify detected {len(drifts)} drift record(s):")
        for d in drifts:
            print(
                f"  {d.root_id}/{d.relative_path} (owner={d.owner_mod_id}): "
                f"expected={d.expected_hash} actual={d.actual_hash}"
            )
    return EXIT_SUCCESS if clean else EXIT_ERROR


def _cmd_recover(args: argparse.Namespace) -> int:
    """Handle ``lotm modstack recover``."""
    store_dir = _resolve_store_dir(args)
    with ModStack.open(store_dir, auto_recover=False, check_running_game=False) as ms:
        report = ms.recover()
    if _use_json(args):
        _emit_json({"ok": True, "recovery": _serialize_recovery_report(report)})
    else:
        path_suffix = f", path={report.path_key}" if report.path_key is not None else ""
        print(
            f"Recovery complete: had_pending={report.had_pending_transaction}, "
            f"action={report.action_taken}, mod={report.mod_id}{path_suffix}"
        )
    return EXIT_SUCCESS


def _cmd_revisions(args: argparse.Namespace) -> int:
    """Handle ``lotm modstack revisions`` (list, restore, delete, prune)."""
    action_count = sum(
        1
        for flag in (args.restore is not None, args.delete is not None, args.prune)
        if flag
    )
    if action_count > 1:
        raise ValueError("Specify at most one of --restore, --delete, or --prune.")
    if args.path_key is not None and args.delete is None:
        raise ValueError("--path-key is only valid together with --delete.")
    if (args.keep_latest is not None or args.older_than is not None) and not args.prune:
        raise ValueError("--keep-latest and --older-than require --prune.")
    if args.mod_id is not None and (
        args.restore is not None or args.delete is not None
    ):
        raise ValueError(
            "MOD_ID positional filter cannot be combined with --restore or --delete."
        )

    is_mutating = bool(
        args.restore is not None or args.delete is not None or args.prune
    )
    store_dir = _resolve_store_dir(args)
    with ModStack.open(
        store_dir,
        auto_recover=is_mutating,
        check_running_game=not bool(args.no_game_check),
    ) as ms:
        if args.restore is not None:
            rev_id, path_key = args.restore
            ms.restore_library_revision(rev_id, path_key)
            if _use_json(args):
                _emit_json(
                    {
                        "ok": True,
                        "action": "restore",
                        "revision_id": rev_id,
                        "path_key": path_key,
                    }
                )
            else:
                print(f"Restored revision {rev_id!r} for {path_key!r}.")
            return EXIT_SUCCESS

        if args.delete is not None:
            deleted = ms.delete_revision(args.delete, path_key=args.path_key)
            if _use_json(args):
                _emit_json(
                    {
                        "ok": True,
                        "action": "delete",
                        "revision_id": args.delete,
                        "path_key": args.path_key,
                        "deleted_rows": deleted,
                    }
                )
            else:
                print(f"Deleted {deleted} revision row(s) for {args.delete!r}.")
            return EXIT_SUCCESS

        if args.prune:
            pruned = ms.prune_revisions(
                mod_id=args.mod_id,
                keep_latest=args.keep_latest,
                older_than_utc=args.older_than,
            )
            if _use_json(args):
                _emit_json(
                    {
                        "ok": True,
                        "action": "prune",
                        "mod_id": args.mod_id,
                        "deleted_rows": pruned,
                    }
                )
            else:
                print(f"Pruned {pruned} revision row(s).")
            return EXIT_SUCCESS

        revs = ms.list_revisions(mod_id=args.mod_id)

    if _use_json(args):
        _emit_json(
            {
                "ok": True,
                "action": "list",
                "revisions": [_serialize_revision(r) for r in revs],
            }
        )
    else:
        if not revs:
            print("No revisions recorded.")
        for r in revs:
            print(
                f"{r.revision_id}  {r.mod_id}  {r.root_id}/{r.relative_path}  "
                f"[{r.reason}]  {r.hash_value}  {r.created_at_utc}"
            )
    return EXIT_SUCCESS


def _cmd_capture(args: argparse.Namespace) -> int:
    """Handle ``lotm modstack capture``."""
    store_dir = _resolve_store_dir(args)
    requires_mods = tuple(args.requires or ())
    mutable_globs = tuple(args.mutable or ())
    ingest_mode: Literal["copy", "move"] = "move" if args.move else "copy"

    if args.from_dir is not None:
        if args.select:
            raise ValueError("--select cannot be used with --from-dir.")
        if args.allow_active_mods:
            raise ValueError("--allow-active-mods cannot be used with --from-dir.")
        from_dir = _parse_path_arg(args.from_dir, "--from-dir")
        baseline = (
            ModManifest.load(_parse_path_arg(args.baseline, "--baseline"))
            if args.baseline is not None
            else None
        )
        t_mode = (
            TransferMode(args.transfer)
            if args.transfer is not None
            else TransferMode.HARDLINK
        )
        default_req: Literal["?", "null", "*"] = (
            args.default_required if args.default_required is not None else "?"
        )
        with ModStack.open(store_dir, check_running_game=False) as ms:
            manifest = ms.register_mod_from_directory(
                args.mod_id,
                from_dir,
                transfer=t_mode,
                requires_mods=requires_mods,
                baseline=baseline,
                default_required=default_req,
                mutable_globs=mutable_globs,
                ingest_mode=ingest_mode,
            )
    else:
        if args.default_required is not None:
            raise ValueError("--default-required is only valid with --from-dir.")
        baseline = (
            ModManifest.load(_parse_path_arg(args.baseline, "--baseline"))
            if args.baseline is not None
            else None
        )
        t_mode = (
            TransferMode(args.transfer)
            if args.transfer is not None
            else TransferMode.COPY
        )
        selected = tuple(args.select) if args.select else None
        with ModStack.open(
            store_dir, check_running_game=not bool(args.no_game_check)
        ) as ms:
            manifest = ms.capture_installed_mod(
                args.mod_id,
                transfer=t_mode,
                requires_mods=requires_mods,
                baseline=baseline,
                selected_paths=selected,
                mutable_globs=mutable_globs,
                ingest_mode=ingest_mode,
                allow_active_mods=bool(args.allow_active_mods),
            )

    if _use_json(args):
        _emit_json({"ok": True, "manifest": manifest.to_dict()})
    else:
        print(
            f"Captured mod {manifest.mod_id!r} ({len(manifest.entries)} entries, "
            f"transfer={manifest.transfer.value})."
        )
    return EXIT_SUCCESS


def _cmd_diff(args: argparse.Namespace) -> int:
    """Handle ``lotm modstack diff``."""
    base_manifest = ModManifest.load(_parse_path_arg(args.base, "BASE"))
    target_manifest = ModManifest.load(_parse_path_arg(args.target, "TARGET"))
    transfer = TransferMode(args.transfer)
    requires_mods = tuple(args.requires or ())
    mode: str = args.mode

    if mode == "snapshot":
        if args.baseline is not None:
            raise ValueError("--baseline is only valid with --mode manifest.")
        roots_filter = tuple(args.root) if args.root else None
        delta = diff_snapshots(
            base_manifest,
            target_manifest,
            new_mod_id=args.mod_id,
            transfer=transfer,
            requires_mods=requires_mods,
            roots=roots_filter,
        )
        saved_path: str | None = None
        if args.out is not None:
            saved_path = str(delta.save(_parse_path_arg(args.out, "--out")))
        if _use_json(args):
            _emit_json(
                {
                    "ok": True,
                    "mode": "snapshot",
                    "out": saved_path,
                    "manifest": delta.to_dict(),
                }
            )
        else:
            print(
                f"Snapshot diff {delta.mod_id!r}: {len(delta.entries)} entry(s)"
                + (f" -> {saved_path}" if saved_path else "")
            )
        return EXIT_SUCCESS

    if args.root:
        raise ValueError("--root is only valid with --mode snapshot.")
    baseline = (
        ModManifest.load(_parse_path_arg(args.baseline, "--baseline"))
        if args.baseline is not None
        else None
    )
    diff_res = diff_mod_manifests(
        base_manifest,
        target_manifest,
        new_mod_id=args.mod_id,
        baseline=baseline,
        transfer=transfer,
        requires_mods=requires_mods,
    )
    saved_path = None
    if args.out is not None:
        saved_path = str(diff_res.manifest.save(_parse_path_arg(args.out, "--out")))
    if _use_json(args):
        _emit_json(
            {
                "ok": True,
                "mode": "manifest",
                "out": saved_path,
                **_serialize_diff_result(diff_res),
            }
        )
    else:
        print(
            f"Manifest diff {diff_res.manifest.mod_id!r}: "
            f"{len(diff_res.manifest.entries)} entry(s), "
            f"from_target={len(diff_res.required_payloads_from_target)}, "
            f"from_baseline={len(diff_res.required_payloads_from_baseline)}, "
            f"unresolved={len(diff_res.unresolved_wildcards)}"
            + (f" -> {saved_path}" if saved_path else "")
        )
    return EXIT_SUCCESS


# ----------------------------------------------------------------------
# Parser registration & entry point
# ----------------------------------------------------------------------


def _add_common_flags(
    parser: argparse.ArgumentParser,
    *,
    is_root: bool = False,
) -> None:
    """Attach ``--store`` and ``--json`` flags to a parser without clobbering parent values."""
    if is_root:
        parser.add_argument(
            "--store",
            default=None,
            metavar="PATH",
            help=(
                "ModStack store directory "
                f"(fallback: ${_DEFAULT_STORE_ENV}, then {_DEFAULT_STORE_PATH})."
            ),
        )
        parser.add_argument(
            "--json",
            action="store_true",
            default=False,
            help="Emit structured JSON output on stdout.",
        )
    else:
        parser.add_argument(
            "--store",
            default=argparse.SUPPRESS,
            metavar="PATH",
            help=(
                "ModStack store directory "
                f"(fallback: ${_DEFAULT_STORE_ENV}, then {_DEFAULT_STORE_PATH})."
            ),
        )
        parser.add_argument(
            "--json",
            action="store_true",
            default=argparse.SUPPRESS,
            help="Emit structured JSON output on stdout.",
        )


def _bind_handler(
    parser: argparse.ArgumentParser,
    fn: Callable[[argparse.Namespace], int],
) -> None:
    """Attach a wrapped handler to ``parser``."""
    parser.set_defaults(handler=lambda ns: _run_command(ns, fn))


def _configure_modstack_parser(parser: argparse.ArgumentParser) -> None:
    """Register all ``lotm modstack`` subcommands onto ``parser``."""
    _add_common_flags(parser, is_root=True)
    sub = parser.add_subparsers(dest="command", required=True)

    # init
    p_init = sub.add_parser("init", help="Initialize a new ModStack store.")
    _add_common_flags(p_init)
    p_init.add_argument(
        "--root",
        action="append",
        metavar="ID=PATH",
        help="Register a root mapping (repeatable, e.g. --root game=C:/Games/BFME2).",
    )
    p_init.add_argument(
        "--cross-volume",
        choices=("copy", "move", "error"),
        default="error",
        help="Fallback policy when hardlink crosses volumes (default: error).",
    )
    _bind_handler(p_init, _cmd_init)

    # initiate
    p_initiate = sub.add_parser(
        "initiate",
        help="Preset: configure roots and capture a snapshot-only vanilla baseline mod.",
    )
    _add_common_flags(p_initiate)
    p_initiate.add_argument(
        "--game",
        default=None,
        metavar="PATH",
        help="Game installation directory mapped to root 'game'.",
    )
    p_initiate.add_argument(
        "--mod-id",
        default="Vanilla",
        metavar="ID",
        help="Mod ID for the baseline snapshot (default: Vanilla).",
    )
    p_initiate.add_argument(
        "--root",
        action="append",
        metavar="ID=PATH",
        help="Additional root mapping to register and snapshot (repeatable).",
    )
    p_initiate.add_argument(
        "--copy-payloads",
        action="store_true",
        help="Copy baseline files into library/ (default: snapshot-only has_payload=0).",
    )
    p_initiate.add_argument(
        "--allow-active-mods",
        action="store_true",
        help="Permit creating a baseline while other mods are enabled.",
    )
    p_initiate.add_argument(
        "--no-game-check",
        action="store_true",
        help="Skip running-game process check.",
    )
    _bind_handler(p_initiate, _cmd_initiate)

    # root set
    p_root = sub.add_parser("root", help="Manage registered root directory mappings.")
    _add_common_flags(p_root)
    root_sub = p_root.add_subparsers(dest="root_command", required=True)
    p_root_set = root_sub.add_parser("set", help="Add or update a root mapping.")
    _add_common_flags(p_root_set)
    p_root_set.add_argument("root_id", metavar="ID", help="Root identifier.")
    p_root_set.add_argument("path", metavar="PATH", help="Target directory path.")
    _bind_handler(p_root_set, _cmd_root_set)

    # list
    p_list = sub.add_parser(
        "list", help="List registered mods and unregistered library folders."
    )
    _add_common_flags(p_list)
    p_list.add_argument(
        "--active-only",
        action="store_true",
        help="Show only active (non-disabled) mods.",
    )
    _bind_handler(p_list, _cmd_list)

    # scan
    p_scan = sub.add_parser(
        "scan", help="Inspect or register folders dropped into library/."
    )
    _add_common_flags(p_scan)
    p_scan.add_argument(
        "--dry-run",
        action="store_true",
        help="Inspect library/ without registering discovered mods.",
    )
    _bind_handler(p_scan, _cmd_scan)

    # import
    p_import = sub.add_parser(
        "import", help="Validate and ingest a Template-1 mod directory."
    )
    _add_common_flags(p_import)
    p_import.add_argument("directory", metavar="DIR", help="Staging mod directory.")
    p_import.add_argument(
        "--move",
        action="store_true",
        help="Move payloads instead of copying into library/.",
    )
    _bind_handler(p_import, _cmd_import)

    # remove
    p_remove = sub.add_parser(
        "remove", help="Remove a disabled mod from DB and library/."
    )
    _add_common_flags(p_remove)
    p_remove.add_argument("mod_id", metavar="MOD_ID", help="Registered mod ID.")
    p_remove.add_argument(
        "--delete-revisions",
        action="store_true",
        help="Also delete archived revisions for this mod.",
    )
    _bind_handler(p_remove, _cmd_remove)

    # backup
    p_backup = sub.add_parser(
        "backup",
        help="Materialize verified payloads into library/ for a snapshot-only mod.",
    )
    _add_common_flags(p_backup)
    p_backup.add_argument(
        "mod_id", metavar="MOD_ID", help="Registered snapshot mod ID."
    )
    p_backup.add_argument(
        "--no-game-check",
        action="store_true",
        help="Skip running-game process check.",
    )
    _bind_handler(p_backup, _cmd_backup)

    # plan
    p_plan = sub.add_parser("plan", help="Dry-run enable, disable, or reload.")
    _add_common_flags(p_plan)
    p_plan.add_argument(
        "action",
        choices=("enable", "disable", "reload"),
        metavar="ACTION",
        help="Transaction action to plan (enable, disable, reload).",
    )
    p_plan.add_argument("mod_id", metavar="MOD_ID", help="Registered mod ID.")
    p_plan.add_argument(
        "--transfer",
        choices=("hardlink", "copy", "move"),
        default=None,
        help="Transfer mode override for 'plan enable'.",
    )
    p_plan.add_argument(
        "--source",
        default=None,
        metavar="DIR",
        help="External source directory for 'plan reload'.",
    )
    p_plan.add_argument(
        "--no-game-check",
        action="store_true",
        help="Skip running-game process check.",
    )
    _bind_handler(p_plan, _cmd_plan)

    # enable
    p_enable = sub.add_parser(
        "enable", help="Validate preconditions and activate a mod."
    )
    _add_common_flags(p_enable)
    p_enable.add_argument("mod_id", metavar="MOD_ID", help="Registered mod ID.")
    p_enable.add_argument(
        "--transfer",
        choices=("hardlink", "copy", "move"),
        default=None,
        help="Transfer mode override.",
    )
    p_enable.add_argument(
        "--no-game-check",
        action="store_true",
        help="Skip running-game process check.",
    )
    _bind_handler(p_enable, _cmd_enable)

    # disable
    p_disable = sub.add_parser(
        "disable", help="Check locks/drift and deactivate a mod."
    )
    _add_common_flags(p_disable)
    p_disable.add_argument("mod_id", metavar="MOD_ID", help="Registered mod ID.")
    p_disable.add_argument(
        "--on-drift",
        choices=("ask", "save", "quarantine", "discard", "abort"),
        default=None,
        help="Resolution policy for drifted files.",
    )
    p_disable.add_argument(
        "--no-game-check",
        action="store_true",
        help="Skip running-game process check.",
    )
    _bind_handler(p_disable, _cmd_disable)

    # dev
    p_dev = sub.add_parser("dev", help="Toggle single global developer mode.")
    _add_common_flags(p_dev)
    p_dev.add_argument("mod_id", metavar="MOD_ID", help="Registered mod ID.")
    p_dev.add_argument("state", choices=("on", "off"), help="Developer mode state.")
    p_dev.add_argument(
        "--no-game-check",
        action="store_true",
        help="Skip running-game process check.",
    )
    _bind_handler(p_dev, _cmd_dev)

    # sync
    p_sync = sub.add_parser(
        "sync", help="Synchronize modified files/hashes for the dev-mode mod."
    )
    _add_common_flags(p_sync)
    p_sync.add_argument("mod_id", metavar="MOD_ID", help="Registered mod ID.")
    p_sync.add_argument(
        "--direction",
        choices=("auto", "from-target", "from-library"),
        default="auto",
        help="Sync direction for copy entries (default: auto).",
    )
    p_sync.add_argument(
        "--no-game-check",
        action="store_true",
        help="Skip running-game process check.",
    )
    _bind_handler(p_sync, _cmd_sync)

    # reload
    p_reload = sub.add_parser(
        "reload",
        help="Dev-mode reload: preview-and-cancel by default; --update applies changes.",
    )
    _add_common_flags(p_reload)
    p_reload.add_argument(
        "mod_id", metavar="MOD_ID", help="Registered dev-mode mod ID."
    )
    p_reload.add_argument(
        "--update",
        action="store_true",
        help="Apply changes and rewrite manifest.json (omitting previews and cancels).",
    )
    p_reload.add_argument(
        "--source",
        default=None,
        metavar="DIR",
        help="External source directory to reload from.",
    )
    p_reload.add_argument(
        "--on-drift",
        choices=("ask", "save", "quarantine", "discard", "abort"),
        default=None,
        help="Resolution policy for drifted files.",
    )
    p_reload.add_argument(
        "--no-game-check",
        action="store_true",
        help="Skip running-game process check.",
    )
    _bind_handler(p_reload, _cmd_reload)

    # verify
    p_verify = sub.add_parser(
        "verify",
        help="Verify on-disk hashes and active REQUIRE invariants against modstack.db.",
    )
    _add_common_flags(p_verify)
    p_verify.add_argument(
        "mod_id",
        nargs="?",
        default=None,
        metavar="MOD_ID",
        help="Optional mod ID to verify (default: all active mods).",
    )
    p_verify.add_argument(
        "--full-hash",
        action="store_true",
        help="Bypass file_status_cache and re-hash every file on disk.",
    )
    _bind_handler(p_verify, _cmd_verify)

    # recover
    p_recover = sub.add_parser(
        "recover",
        help="Reconcile interrupted transaction_intent or in-flight mod status.",
    )
    _add_common_flags(p_recover)
    _bind_handler(p_recover, _cmd_recover)

    # revisions
    p_revs = sub.add_parser(
        "revisions", help="List, restore, delete, or prune revisions/."
    )
    _add_common_flags(p_revs)
    p_revs.add_argument(
        "mod_id",
        nargs="?",
        default=None,
        metavar="MOD_ID",
        help="Optional mod ID filter for listing or pruning.",
    )
    p_revs.add_argument(
        "--restore",
        nargs=2,
        metavar=("REV_ID", "PATH_KEY"),
        default=None,
        help="Restore a single archived revision file into library/.",
    )
    p_revs.add_argument(
        "--delete",
        default=None,
        metavar="REV_ID",
        help="Delete a revision (optionally scoped by --path-key).",
    )
    p_revs.add_argument(
        "--path-key",
        default=None,
        metavar="PATH_KEY",
        help="Optional path key filter for --delete.",
    )
    p_revs.add_argument(
        "--prune",
        action="store_true",
        help="Prune old revisions using --keep-latest and/or --older-than.",
    )
    p_revs.add_argument(
        "--keep-latest",
        type=int,
        default=None,
        metavar="N",
        help="Keep at most N latest revision snapshots per mod when pruning.",
    )
    p_revs.add_argument(
        "--older-than",
        default=None,
        metavar="ISO",
        help="Prune revisions older than ISO-8601 UTC timestamp.",
    )
    p_revs.add_argument(
        "--no-game-check",
        action="store_true",
        help="Skip running-game process check.",
    )
    _bind_handler(p_revs, _cmd_revisions)

    # capture
    p_cap = sub.add_parser(
        "capture",
        help="Create a managed mod from a staging directory or installed game.",
    )
    _add_common_flags(p_cap)
    p_cap.add_argument("mod_id", metavar="MOD_ID", help="Target mod ID.")
    p_cap.add_argument(
        "--from-dir",
        default=None,
        metavar="DIR",
        help="Register mod from a staging directory instead of installed roots.",
    )
    p_cap.add_argument(
        "--baseline",
        default=None,
        metavar="FILE",
        help="Path to a baseline manifest.json file.",
    )
    p_cap.add_argument(
        "--requires",
        action="append",
        metavar="MOD_ID",
        help="Prerequisite mod ID (repeatable).",
    )
    p_cap.add_argument(
        "--select",
        action="append",
        metavar="PATH",
        help="Specific <root_id>/<relative_path> to capture from installed roots (repeatable).",
    )
    p_cap.add_argument(
        "--transfer",
        choices=("hardlink", "copy", "move"),
        default=None,
        help="Default transfer mode recorded in manifest.json.",
    )
    p_cap.add_argument(
        "--default-required",
        choices=("?", "null", "*"),
        default=None,
        help="Default required mode for --from-dir without --baseline.",
    )
    p_cap.add_argument(
        "--mutable",
        action="append",
        metavar="GLOB",
        help="Glob pattern marking matching DEPLOY entries as mutable (repeatable).",
    )
    p_cap.add_argument(
        "--move",
        action="store_true",
        help="Move source payloads instead of copying into library/.",
    )
    p_cap.add_argument(
        "--allow-active-mods",
        action="store_true",
        help="Permit capturing installed files while other mods are enabled.",
    )
    p_cap.add_argument(
        "--no-game-check",
        action="store_true",
        help="Skip running-game process check.",
    )
    _bind_handler(p_cap, _cmd_capture)

    # diff
    p_diff = sub.add_parser(
        "diff",
        help="Diff two snapshot manifests or two mod manifests.",
    )
    _add_common_flags(p_diff)
    p_diff.add_argument("base", metavar="BASE", help="Base manifest.json path.")
    p_diff.add_argument("target", metavar="TARGET", help="Target manifest.json path.")
    p_diff.add_argument(
        "--mode",
        choices=("snapshot", "manifest"),
        default="manifest",
        help="Diff mode: snapshot or manifest (default: manifest).",
    )
    p_diff.add_argument(
        "--baseline",
        default=None,
        metavar="FILE",
        help="Optional baseline manifest.json for wildcard resolution in manifest mode.",
    )
    p_diff.add_argument(
        "--mod-id",
        default="DiffMod",
        metavar="ID",
        help="Identifier for the generated delta manifest (default: DiffMod).",
    )
    p_diff.add_argument(
        "--transfer",
        choices=("hardlink", "copy", "move"),
        default="hardlink",
        help="Default transfer mode for the generated manifest (default: hardlink).",
    )
    p_diff.add_argument(
        "--requires",
        action="append",
        metavar="MOD_ID",
        help="Prerequisite mod ID (repeatable).",
    )
    p_diff.add_argument(
        "--root",
        action="append",
        metavar="ROOT_ID",
        help="Root ID subset to compare in snapshot mode (repeatable).",
    )
    p_diff.add_argument(
        "--out",
        default=None,
        metavar="FILE",
        help="Optional output path to write the generated delta manifest.json.",
    )
    _bind_handler(p_diff, _cmd_diff)


def register_subparser(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> argparse.ArgumentParser:
    """
    Register the ``modstack`` domain subparser on the umbrella ``lotm`` CLI parser.

    Parameters
    ----------
    subparsers : argparse._SubParsersAction[argparse.ArgumentParser]
        Subparser container from ``lotm.cli.build_parser()``.

    Returns
    -------
    argparse.ArgumentParser
        Configured ``modstack`` subparser.

    Examples
    --------
    >>> import argparse
    >>> root = argparse.ArgumentParser(prog="lotm")
    >>> sp = root.add_subparsers(dest="domain", required=True)
    >>> p = register_subparser(sp)
    >>> p.prog
    'lotm modstack'
    """
    parser = subparsers.add_parser(
        "modstack",
        help="Transactional mod deployment, snapshots, developer mode, sync, and reload.",
        description="Transactional SQLite WAL-backed mod deployment manager for Windows NTFS.",
    )
    _configure_modstack_parser(parser)
    return parser


def build_parser() -> argparse.ArgumentParser:
    """
    Construct a standalone ``ArgumentParser`` for ``lotm modstack``.

    Returns
    -------
    argparse.ArgumentParser
        Configured standalone parser.

    Examples
    --------
    >>> build_parser().prog
    'lotm modstack'
    """
    parser = argparse.ArgumentParser(
        prog="lotm modstack",
        description="Transactional SQLite WAL-backed mod deployment manager for Windows NTFS.",
    )
    _configure_modstack_parser(parser)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """
    Execute the standalone ``lotm modstack`` CLI entry point.

    Parameters
    ----------
    argv : Sequence[str] | None, default=None
        Argument list (defaults to ``sys.argv[1:]`` when ``None``).

    Returns
    -------
    int
        Process exit code (``0`` on success, ``1`` on runtime/domain error).

    Examples
    --------
    >>> main(["list", "--store", "nonexistent_modstack_store_dir"])
    1
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    handler: Callable[[argparse.Namespace], int] = args.handler
    return handler(args)


__all__ = [
    "EXIT_ERROR",
    "EXIT_SUCCESS",
    "build_parser",
    "main",
    "register_subparser",
]
