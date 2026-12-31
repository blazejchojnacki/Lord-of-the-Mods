"""
@file src/lotm/modstack/__init__.py
@brief Transactional mod deployment, manifest, authoring, and store API for lotm.modstack.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from .authoring import (
    diff_mod_manifests,
    diff_snapshots,
)
from .engine import ModStack
from .exceptions import (
    DependencyLockError,
    DevelopmentModeError,
    DriftError,
    FileLockError,
    ManifestValidationError,
    ModStackCancelledError,
    ModStackError,
    MutableDriftError,
    RecoveryRequiredError,
    RequirementError,
    StoreLockError,
    TransferPolicyError,
    UnsupportedTemplateError,
)
from .models import (
    MANIFEST_TEMPLATE_VERSION,
    SUPPORTED_MANIFEST_TEMPLATES,
    CancelCallback,
    CrossVolumePolicy,
    DriftRecord,
    DriftResolution,
    FileOperationType,
    LibraryRevision,
    LibraryScanResult,
    ManifestDiffResult,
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
    ReloadSummary,
    SyncDirection,
    SyncSummary,
    TransactionPlan,
    TransferMode,
)

__all__ = [
    "MANIFEST_TEMPLATE_VERSION",
    "SUPPORTED_MANIFEST_TEMPLATES",
    "CancelCallback",
    "CrossVolumePolicy",
    "DependencyLockError",
    "DevelopmentModeError",
    "DriftError",
    "DriftRecord",
    "DriftResolution",
    "FileLockError",
    "FileOperationType",
    "LibraryRevision",
    "LibraryScanResult",
    "ManifestDiffResult",
    "ManifestEntry",
    "ManifestValidationError",
    "ModManifest",
    "ModOrigin",
    "ModRecord",
    "ModStack",
    "ModStackCancelledError",
    "ModStackError",
    "ModStatus",
    "MutableDriftError",
    "PlannedAction",
    "ProgressCallback",
    "ProgressEvent",
    "ProjectedFile",
    "RecoveryReport",
    "RecoveryRequiredError",
    "ReloadSummary",
    "RequirementError",
    "StoreLockError",
    "SyncDirection",
    "SyncSummary",
    "TransactionPlan",
    "TransferMode",
    "TransferPolicyError",
    "UnsupportedTemplateError",
    "diff_mod_manifests",
    "diff_snapshots",
]
