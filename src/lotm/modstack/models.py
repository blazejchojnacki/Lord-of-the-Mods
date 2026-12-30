"""
@file src/lotm/modstack/models.py
@brief Enums, frozen dataclasses, and strict Template-1 manifest serialization for lotm.modstack.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import codecs
import json
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Final, TypeAlias

from lotm._io import write_atomic_bytes

from .exceptions import ManifestValidationError, UnsupportedTemplateError
from .paths import (
    is_hex_digest,
    normalize_path_key,
    split_and_validate_path_key,
    to_display_path,
    to_extended_path,
    validate_mod_id,
    validate_root_id,
)

MANIFEST_TEMPLATE_VERSION: Final[int] = 1
SUPPORTED_MANIFEST_TEMPLATES: Final[tuple[int, ...]] = (1,)

_ALLOWED_TOP_LEVEL_KEYS: Final[frozenset[str]] = frozenset(
    {"template", "mod_id", "transfer", "requires_mods", "files"}
)
_ALLOWED_ENTRY_KEYS: Final[frozenset[str]] = frozenset(
    {"required", "expected", "mutable"}
)


class FileOperationType(StrEnum):
    """Classification of a Template-1 manifest file entry."""

    DEPLOY = "deploy"
    REMOVE = "remove"
    REQUIRE = "require"


class TransferMode(StrEnum):
    """Filesystem deployment transfer mode for immutable DEPLOY payloads."""

    HARDLINK = "hardlink"
    COPY = "copy"
    MOVE = "move"


class CrossVolumePolicy(StrEnum):
    """Fallback policy when HARDLINK crosses volume boundaries or non-NTFS filesystems."""

    COPY = "copy"
    MOVE = "move"
    ERROR = "error"


class ModStatus(StrEnum):
    """Lifecycle status of a registered mod in modstack.db."""

    DISABLED = "disabled"
    ENABLING = "enabling"
    ENABLED = "enabled"
    DISABLING = "disabling"
    DISABLING_ROLLBACK = "disabling_rollback"
    RELOADING = "reloading"


class ModOrigin(StrEnum):
    """Registration provenance of a mod."""

    MANAGED = "managed"
    DISCOVERED = "discovered"


class DriftResolution(StrEnum):
    """Caller-specified resolution for drifted files during disable or reload."""

    SAVE = "save"
    QUARANTINE = "quarantine"
    DISCARD = "discard"
    ABORT = "abort"


class SyncDirection(StrEnum):
    """Conflict resolution direction when syncing a developer-mode copy entry."""

    AUTO = "auto"
    FROM_TARGET = "from_target"
    FROM_LIBRARY = "from_library"


def _classify_and_validate_entry(
    required: object,
    expected: object,
    mutable: object,
    *,
    mod_id: str | None = None,
    path_key: str | None = None,
) -> FileOperationType:
    """Validate Template-1 (required, expected, mutable) combination and return its FileOperationType."""
    if type(mutable) is not bool:
        raise ManifestValidationError(
            f"Field 'mutable' must be a boolean for {path_key!r}.",
            mod_id=mod_id,
            path_key=path_key,
        )

    valid_required = (
        required is None or required in ("*", "?") or is_hex_digest(required)
    )
    if not valid_required:
        raise ManifestValidationError(
            f"Invalid 'required' value {required!r} for {path_key!r}: "
            "expected null, '*', '?', or 16-char lowercase hex.",
            mod_id=mod_id,
            path_key=path_key,
        )

    if expected == "=":
        if required == "?":
            raise ManifestValidationError(
                f"Invalid REQUIRE entry for {path_key!r}: required='?' cannot be paired with expected='='.",
                mod_id=mod_id,
                path_key=path_key,
            )
        if mutable:
            raise ManifestValidationError(
                f"Field 'mutable' is forbidden on REQUIRE entry {path_key!r}.",
                mod_id=mod_id,
                path_key=path_key,
            )
        return FileOperationType.REQUIRE

    if expected is None:
        if required is None or required == "?":
            raise ManifestValidationError(
                f"Invalid REMOVE entry for {path_key!r}: required={required!r} cannot be paired with expected=null.",
                mod_id=mod_id,
                path_key=path_key,
            )
        if mutable:
            raise ManifestValidationError(
                f"Field 'mutable' is forbidden on REMOVE entry {path_key!r}.",
                mod_id=mod_id,
                path_key=path_key,
            )
        return FileOperationType.REMOVE

    if is_hex_digest(expected):
        return FileOperationType.DEPLOY

    raise ManifestValidationError(
        f"Invalid 'expected' value {expected!r} for {path_key!r}: "
        "expected null, '=', or 16-char lowercase hex.",
        mod_id=mod_id,
        path_key=path_key,
    )


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """JSON object_pairs_hook rejecting duplicate keys at any nesting level."""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ManifestValidationError(
                f"Duplicate JSON key {key!r} in manifest.json."
            )
        result[key] = value
    return result


@dataclass(frozen=True, slots=True)
class ManifestEntry:
    """Single validated file entry inside a Template-1 ModManifest."""

    root_id: str
    relative_path: str
    required: str | None
    expected: str | None
    mutable: bool = False

    def __post_init__(self) -> None:
        validate_root_id(self.root_id)
        if not isinstance(self.relative_path, str):
            raise ManifestValidationError("Manifest 'relative_path' must be a string.")
        key = f"{self.root_id}/{self.relative_path}"
        split_and_validate_path_key(key)
        _classify_and_validate_entry(
            self.required,
            self.expected,
            self.mutable,
            path_key=key,
        )

    @property
    def path_key(self) -> str:
        """Return canonical forward-slash ``<root_id>/<relative_path>`` key."""
        return f"{self.root_id}/{self.relative_path}"

    @property
    def normalized_key(self) -> str:
        """Return NTFS-folded normalized lookup key."""
        return normalize_path_key(self.path_key)

    @property
    def operation_type(self) -> FileOperationType:
        """Return the operation classification derived from ``expected``."""
        if self.expected == "=":
            return FileOperationType.REQUIRE
        if self.expected is None:
            return FileOperationType.REMOVE
        return FileOperationType.DEPLOY

    def to_dict(self) -> dict[str, Any]:
        """Serialize this entry to its Template-1 JSON dictionary representation."""
        data: dict[str, Any] = {
            "required": self.required,
            "expected": self.expected,
        }
        if self.operation_type == FileOperationType.DEPLOY and self.mutable:
            data["mutable"] = True
        return data


@dataclass(frozen=True, slots=True)
class ModManifest:
    """Validated Template-1 mod manifest."""

    template: int
    mod_id: str
    transfer: TransferMode
    requires_mods: tuple[str, ...]
    entries: tuple[ManifestEntry, ...]

    def __post_init__(self) -> None:
        if type(self.template) is not int:
            raise ManifestValidationError(
                f"Manifest 'template' must be an integer, got {type(self.template).__name__}."
            )
        if self.template not in SUPPORTED_MANIFEST_TEMPLATES:
            raise UnsupportedTemplateError(self.template, SUPPORTED_MANIFEST_TEMPLATES)

        validate_mod_id(self.mod_id)

        if not isinstance(self.transfer, TransferMode):
            raise ManifestValidationError(
                f"Invalid transfer mode {self.transfer!r}.",
                mod_id=self.mod_id,
            )

        mod_id_lower = self.mod_id.lower()
        seen_reqs: set[str] = set()
        for req in self.requires_mods:
            validate_mod_id(req)
            req_lower = req.lower()
            if req_lower == mod_id_lower:
                raise ManifestValidationError(
                    f"Mod {self.mod_id!r} cannot require itself in 'requires_mods'.",
                    mod_id=self.mod_id,
                )
            if req_lower in seen_reqs:
                raise ManifestValidationError(
                    f"Duplicate dependency {req!r} in 'requires_mods' for {self.mod_id!r}.",
                    mod_id=self.mod_id,
                )
            seen_reqs.add(req_lower)

        if not self.entries and not self.requires_mods:
            raise ManifestValidationError(
                f"Manifest for {self.mod_id!r} must declare at least one file or required mod.",
                mod_id=self.mod_id,
            )

        seen_paths: set[str] = set()
        for entry in self.entries:
            norm = entry.normalized_key
            if norm in seen_paths:
                raise ManifestValidationError(
                    f"Case-insensitive duplicate path key {entry.path_key!r} in manifest for {self.mod_id!r}.",
                    mod_id=self.mod_id,
                    path_key=entry.path_key,
                )
            seen_paths.add(norm)

    def to_dict(self) -> dict[str, Any]:
        """
        Serialize the manifest to a JSON-compatible Template-1 dictionary.

        Returns
        -------
        dict[str, Any]
            Dictionary matching the Template-1 ``manifest.json`` schema.
        """
        return {
            "template": self.template,
            "mod_id": self.mod_id,
            "transfer": self.transfer.value,
            "requires_mods": list(self.requires_mods),
            "files": {entry.path_key: entry.to_dict() for entry in self.entries},
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ModManifest:
        """
        Strictly validate and parse a Template-1 manifest dictionary.

        Parameters
        ----------
        data : Mapping[str, Any]
            Decoded JSON object representing a Template-1 manifest.

        Returns
        -------
        ModManifest
            Validated immutable manifest instance.

        Raises
        ------
        UnsupportedTemplateError
            If ``template`` is an integer other than ``1``.
        ManifestValidationError
            If any field, key, hash, path, dependency, or operation combination is invalid.
        """
        if not isinstance(data, Mapping):
            raise ManifestValidationError("Manifest root must be a JSON object.")

        if "template" not in data:
            raise ManifestValidationError("Missing required manifest field 'template'.")
        raw_template = data["template"]
        if type(raw_template) is not int:
            raise ManifestValidationError(
                f"Manifest 'template' must be an integer, got {type(raw_template).__name__}."
            )
        if raw_template not in SUPPORTED_MANIFEST_TEMPLATES:
            raise UnsupportedTemplateError(raw_template, SUPPORTED_MANIFEST_TEMPLATES)

        unknown_top = sorted(set(data.keys()) - _ALLOWED_TOP_LEVEL_KEYS)
        if unknown_top:
            raise ManifestValidationError(
                f"Unknown top-level manifest keys: {', '.join(unknown_top)}."
            )

        if "mod_id" not in data or not isinstance(data["mod_id"], str):
            raise ManifestValidationError(
                "Missing or non-string required field 'mod_id'."
            )
        mod_id = validate_mod_id(data["mod_id"])

        raw_transfer = data.get("transfer", TransferMode.HARDLINK.value)
        if not isinstance(raw_transfer, str):
            raise ManifestValidationError(
                f"Field 'transfer' must be a string for {mod_id!r}.",
                mod_id=mod_id,
            )
        try:
            transfer = TransferMode(raw_transfer)
        except ValueError as exc:
            raise ManifestValidationError(
                f"Invalid transfer mode {raw_transfer!r} for {mod_id!r} "
                "(expected 'hardlink', 'copy', or 'move').",
                mod_id=mod_id,
            ) from exc

        raw_requires = data.get("requires_mods", [])
        if not isinstance(raw_requires, list) or not all(
            isinstance(item, str) for item in raw_requires
        ):
            raise ManifestValidationError(
                f"Field 'requires_mods' must be a list of strings for {mod_id!r}.",
                mod_id=mod_id,
            )
        requires_mods = tuple(raw_requires)

        if "files" not in data or not isinstance(data["files"], Mapping):
            raise ManifestValidationError(
                f"Missing or non-object required field 'files' for {mod_id!r}.",
                mod_id=mod_id,
            )
        raw_files: Mapping[Any, Any] = data["files"]

        entries: list[ManifestEntry] = []
        for raw_key, raw_entry in raw_files.items():
            if not isinstance(raw_key, str):
                raise ManifestValidationError(
                    f"Manifest file key must be a string for {mod_id!r}.",
                    mod_id=mod_id,
                )
            root_id, relative_path = split_and_validate_path_key(raw_key, mod_id=mod_id)
            if not isinstance(raw_entry, Mapping):
                raise ManifestValidationError(
                    f"Manifest entry for {raw_key!r} must be a JSON object.",
                    mod_id=mod_id,
                    path_key=raw_key,
                )
            unknown_entry = sorted(set(raw_entry.keys()) - _ALLOWED_ENTRY_KEYS)
            if unknown_entry:
                raise ManifestValidationError(
                    f"Unknown keys in entry {raw_key!r}: {', '.join(unknown_entry)}.",
                    mod_id=mod_id,
                    path_key=raw_key,
                )
            if "required" not in raw_entry or "expected" not in raw_entry:
                raise ManifestValidationError(
                    f"Entry {raw_key!r} must define both 'required' and 'expected'.",
                    mod_id=mod_id,
                    path_key=raw_key,
                )

            req_val = raw_entry["required"]
            exp_val = raw_entry["expected"]
            has_mutable_key = "mutable" in raw_entry
            mutable_val = raw_entry.get("mutable", False)

            op_type = _classify_and_validate_entry(
                req_val,
                exp_val,
                mutable_val,
                mod_id=mod_id,
                path_key=raw_key,
            )
            if has_mutable_key and op_type != FileOperationType.DEPLOY:
                raise ManifestValidationError(
                    f"Field 'mutable' is forbidden on {op_type.value.upper()} entry {raw_key!r}.",
                    mod_id=mod_id,
                    path_key=raw_key,
                )

            entries.append(
                ManifestEntry(
                    root_id=root_id,
                    relative_path=relative_path,
                    required=req_val,
                    expected=exp_val,
                    mutable=bool(mutable_val),
                )
            )

        return cls(
            template=raw_template,
            mod_id=mod_id,
            transfer=transfer,
            requires_mods=requires_mods,
            entries=tuple(entries),
        )

    @classmethod
    def load(cls, path: str | os.PathLike[str]) -> ModManifest:
        """
        Load and strictly validate a UTF-8 (no BOM) ``manifest.json`` file from disk.

        Uses Win32 extended-length path normalization so paths exceeding ``MAX_PATH`` load safely.

        Parameters
        ----------
        path : str | os.PathLike[str]
            Path to the ``manifest.json`` file.

        Returns
        -------
        ModManifest
            Validated immutable manifest instance.

        Raises
        ------
        UnsupportedTemplateError
            If ``template`` is an integer other than ``1``.
        ManifestValidationError
            If the file carries a UTF-8 BOM, invalid UTF-8, invalid JSON, duplicate JSON keys, or fails schema validation.
        """
        raw_bytes = Path(to_extended_path(path)).read_bytes()
        if raw_bytes.startswith(codecs.BOM_UTF8):
            raise ManifestValidationError(
                f"Manifest file {path!r} must be UTF-8 without BOM."
            )
        try:
            text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ManifestValidationError(
                f"Manifest file {path!r} is not valid UTF-8: {exc}"
            ) from exc
        try:
            parsed = json.loads(text, object_pairs_hook=_reject_duplicate_json_keys)
        except ManifestValidationError:
            raise
        except json.JSONDecodeError as exc:
            raise ManifestValidationError(
                f"Invalid JSON in manifest file {path!r}: {exc}"
            ) from exc
        return cls.from_dict(parsed)

    def save(self, path: str | os.PathLike[str]) -> Path:
        """
        Atomically write this manifest as UTF-8 (no BOM) JSON to ``path``.

        Writes via a sibling ``.lotm_tmp`` file and extended-length Win32 path normalization.

        Parameters
        ----------
        path : str | os.PathLike[str]
            Destination ``manifest.json`` path.

        Returns
        -------
        Path
            Display path for the written manifest file.
        """
        payload = (
            json.dumps(self.to_dict(), indent=2, ensure_ascii=False) + "\n"
        ).encode("utf-8")
        write_atomic_bytes(to_extended_path(path), payload, create_parents=True)
        return to_display_path(path)


@dataclass(frozen=True, slots=True)
class PlannedAction:
    """Single planned filesystem or invariant action inside a TransactionPlan."""

    operation_type: FileOperationType
    root_id: str
    relative_path: str
    transfer_mode: TransferMode | None
    required_hash: str | None
    expected_hash: str | None
    is_mutable: bool
    archive_needed: bool


@dataclass(frozen=True, slots=True)
class ProjectedFile:
    """Effective file view in a target root (for BigOverlay or dry-run planning)."""

    root_id: str
    relative_path: str
    filesystem_path: Path
    owner_mod_id: str | None
    expected_hash: str | None


@dataclass(frozen=True, slots=True)
class DriftRecord:
    """Observed on-disk hash discrepancy relative to modstack.db or manifest.json."""

    root_id: str
    relative_path: str
    expected_hash: str | None
    actual_hash: str | None
    owner_mod_id: str | None
    is_mutable: bool


@dataclass(frozen=True, slots=True)
class TransactionPlan:
    """Dry-run execution plan returned by plan_enable, plan_disable, and plan_reload."""

    action: str
    mod_id: str
    actions: tuple[PlannedAction, ...]
    requirements: tuple[ManifestEntry, ...]
    projected_files: tuple[ProjectedFile, ...]
    blocking_mods: tuple[str, ...]
    drift_records: tuple[DriftRecord, ...]
    warnings: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ModRecord:
    """Summary metadata for a registered mod in modstack.db."""

    mod_id: str
    status: ModStatus
    order_index: int | None
    origin: ModOrigin
    has_payload: bool
    development_mode: bool
    requires_mods: tuple[str, ...]
    locked_by: tuple[str, ...]
    file_count: int


@dataclass(frozen=True, slots=True)
class LibraryScanResult:
    """Summary returned by scan_library()."""

    registered: tuple[str, ...]
    unregistered: tuple[str, ...]
    invalid: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class LibraryRevision:
    """Recorded historical payload or quarantined file stored under revisions/."""

    revision_id: str
    mod_id: str
    root_id: str
    relative_path: str
    reason: str
    hash_value: str
    created_at_utc: str
    archive_path: Path


@dataclass(frozen=True, slots=True)
class SyncSummary:
    """Summary returned by sync()."""

    mod_id: str
    updated_hashes: tuple[str, ...]
    copied_to_library: tuple[str, ...]
    archived_revisions: tuple[str, ...]
    unchanged_count: int


@dataclass(frozen=True, slots=True)
class ReloadSummary:
    """Summary returned by reload()."""

    mod_id: str
    updated: tuple[str, ...]
    added: tuple[str, ...]
    removed: tuple[str, ...]
    unchanged_count: int
    archived_revisions: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RecoveryReport:
    """Summary returned by recover()."""

    had_pending_transaction: bool
    action_taken: str
    mod_id: str | None
    path_key: str | None


@dataclass(frozen=True, slots=True)
class ManifestDiffResult:
    """Result returned by diff_mod_manifests()."""

    manifest: ModManifest
    required_payloads_from_target: tuple[str, ...]
    required_payloads_from_baseline: tuple[str, ...]
    unresolved_wildcards: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ProgressEvent:
    """Progress telemetry emitted during multi-file ModStack operations."""

    mod_id: str
    action: str
    completed_files: int
    total_files: int
    completed_bytes: int
    total_bytes: int
    current_path: str | None


ProgressCallback: TypeAlias = Callable[[ProgressEvent], None]
CancelCallback: TypeAlias = Callable[[], bool]

__all__ = [
    "MANIFEST_TEMPLATE_VERSION",
    "SUPPORTED_MANIFEST_TEMPLATES",
    "CancelCallback",
    "CrossVolumePolicy",
    "DriftRecord",
    "DriftResolution",
    "FileOperationType",
    "LibraryRevision",
    "LibraryScanResult",
    "ManifestDiffResult",
    "ManifestEntry",
    "ModManifest",
    "ModOrigin",
    "ModRecord",
    "ModStatus",
    "PlannedAction",
    "ProgressCallback",
    "ProgressEvent",
    "ProjectedFile",
    "RecoveryReport",
    "ReloadSummary",
    "SyncDirection",
    "SyncSummary",
    "TransactionPlan",
    "TransferMode",
]
