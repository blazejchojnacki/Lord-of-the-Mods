"""
@file src/lotm/modstack/exceptions.py
@brief Domain exception hierarchy for lotm.modstack transactional mod deployment.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .models import DriftRecord


class ModStackError(RuntimeError):
    """Base exception for all lotm.modstack errors."""


class UnsupportedTemplateError(ModStackError, ValueError):
    """Raised when a manifest declares an unsupported template version."""

    def __init__(
        self,
        template: object,
        supported_templates: tuple[int, ...] = (1,),
        message: str | None = None,
    ) -> None:
        self.template = template
        self.supported_templates = tuple(supported_templates)
        if message is None:
            supported = ", ".join(str(v) for v in self.supported_templates)
            message = (
                f"Unsupported manifest template version {template!r} "
                f"(supported: {supported})."
            )
        super().__init__(message)


class ManifestValidationError(ModStackError, ValueError):
    """Raised when a Template-1 manifest violates schema, naming, or path rules."""

    def __init__(
        self,
        message: str,
        *,
        mod_id: str | None = None,
        path_key: str | None = None,
    ) -> None:
        self.mod_id = mod_id
        self.path_key = path_key
        super().__init__(message)


class StoreLockError(ModStackError):
    """Raised when another process holds the exclusive .modstack.lock write lock."""

    def __init__(
        self,
        message: str,
        *,
        lock_holder: Mapping[str, Any] | None = None,
    ) -> None:
        self.lock_holder: dict[str, Any] | None = (
            dict(lock_holder) if lock_holder is not None else None
        )
        super().__init__(message)


class RecoveryRequiredError(ModStackError):
    """Raised when an interrupted transaction or ambiguous disk state requires recovery."""

    def __init__(
        self,
        message: str,
        *,
        mod_id: str | None = None,
        path_key: str | None = None,
    ) -> None:
        self.mod_id = mod_id
        self.path_key = path_key
        super().__init__(message)


class DependencyLockError(ModStackError):
    """Raised when an operation is blocked by dependent mods, path locks, or dev-mode locks."""

    def __init__(
        self,
        message: str,
        *,
        mod_id: str,
        blocking_mods: tuple[str, ...] = (),
        blocking_paths: tuple[str, ...] = (),
    ) -> None:
        self.mod_id = mod_id
        self.blocking_mods = tuple(blocking_mods)
        self.blocking_paths = tuple(blocking_paths)
        super().__init__(message)


class DevelopmentModeError(ModStackError):
    """Raised when a developer-mode invariant or precondition is violated."""

    def __init__(
        self,
        message: str,
        *,
        mod_id: str,
        active_development_mod_id: str | None = None,
    ) -> None:
        self.mod_id = mod_id
        self.active_development_mod_id = active_development_mod_id
        super().__init__(message)


class RequirementError(ModStackError):
    """Raised when a manifest requirement or active REQUIRE invariant fails."""

    def __init__(
        self,
        message: str,
        *,
        mod_id: str,
        root_id: str,
        relative_path: str,
        required_hash: str | None,
        actual_hash: str | None,
        blocking_mod_id: str | None = None,
    ) -> None:
        self.mod_id = mod_id
        self.root_id = root_id
        self.relative_path = relative_path
        self.required_hash = required_hash
        self.actual_hash = actual_hash
        self.blocking_mod_id = blocking_mod_id
        super().__init__(message)


class DriftError(ModStackError):
    """Raised when an on-disk target or library payload hash disagrees with expected state."""

    def __init__(
        self,
        message: str,
        *,
        root_id: str | None = None,
        relative_path: str | None = None,
        expected_hash: str | None = None,
        actual_hash: str | None = None,
        owner_mod_id: str | None = None,
    ) -> None:
        self.root_id = root_id
        self.relative_path = relative_path
        self.expected_hash = expected_hash
        self.actual_hash = actual_hash
        self.owner_mod_id = owner_mod_id
        super().__init__(message)


class MutableDriftError(DriftError):
    """Raised when mutable or developer-mode files drifted and require explicit resolution."""

    def __init__(
        self,
        records: tuple[DriftRecord, ...],
        message: str | None = None,
    ) -> None:
        self.records = tuple(records)
        first = self.records[0] if self.records else None
        if message is None:
            paths = ", ".join(f"{r.root_id}/{r.relative_path}" for r in self.records)
            message = (
                f"Mutable or developer-mode drift requires explicit resolution: {paths}"
            )
        super().__init__(
            message,
            root_id=first.root_id if first is not None else None,
            relative_path=first.relative_path if first is not None else None,
            expected_hash=first.expected_hash if first is not None else None,
            actual_hash=first.actual_hash if first is not None else None,
            owner_mod_id=first.owner_mod_id if first is not None else None,
        )


class TransferPolicyError(ModStackError):
    """Raised when a transfer mode, cross-volume policy, or payload policy blocks an operation."""

    def __init__(
        self,
        message: str,
        *,
        root_id: str | None = None,
        relative_path: str | None = None,
        requested_mode: str | None = None,
    ) -> None:
        self.root_id = root_id
        self.relative_path = relative_path
        self.requested_mode = requested_mode
        super().__init__(message)


class FileLockError(ModStackError):
    """Raised when a Windows sharing or byte-range lock blocks a filesystem operation."""

    def __init__(
        self,
        filesystem_path: Path | str,
        windows_error_code: int,
        message: str | None = None,
    ) -> None:
        self.filesystem_path = Path(filesystem_path)
        self.windows_error_code = int(windows_error_code)
        if message is None:
            message = (
                f"File is locked by another process (Win32 error {self.windows_error_code}): "
                f"{self.filesystem_path}"
            )
        super().__init__(message)


class ModStackCancelledError(ModStackError):
    """Raised when a ModStack operation is cooperatively cancelled via is_cancelled."""


__all__ = [
    "DependencyLockError",
    "DevelopmentModeError",
    "DriftError",
    "FileLockError",
    "ManifestValidationError",
    "ModStackCancelledError",
    "ModStackError",
    "MutableDriftError",
    "RecoveryRequiredError",
    "RequirementError",
    "StoreLockError",
    "TransferPolicyError",
    "UnsupportedTemplateError",
]
