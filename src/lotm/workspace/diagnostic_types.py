"""
@file src/lotm/workspace/diagnostic_types.py
@brief Diagnostic role classification, constants, and frozen report dataclasses for lotm.workspace.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Literal, TypeAlias

from lotm.ini import DelimiterGroup

from .index import (
    ConstructDefinition,
    StrDefinition,
    StrReference,
    UsageContext,
    _normalize_block_class,
)
from .preprocessor import DefineDefinition, FileIndexError, IncludeReference
from .sources import WorkspaceEntry

ConstructRole: TypeAlias = Literal[
    "referenceable",
    "external_entrypoint",
    "engine_root",
]
ScriptReferenceKind: TypeAlias = Literal[
    "TransitionState",
    "AnimationState",
    "Upgrade",
    "AudioEvent",
]

OBJECT_TEMPLATE_CLASSES: frozenset[str] = frozenset(
    {
        "Object",
        "ChildObject",
        "ObjectReskin",
    }
)
_OBJECT_TEMPLATE_CLASSES_LOWER: frozenset[str] = frozenset(
    cls.lower() for cls in OBJECT_TEMPLATE_CLASSES
)
_INHERITING_OBJECT_CLASSES_LOWER: frozenset[str] = frozenset(
    {
        "childobject",
        "objectreskin",
    }
)

REFERENCEABLE_CONSTRUCT_CLASSES: frozenset[str] = frozenset(
    {
        "Armor",
        "CommandButton",
        "CommandSet",
        "CrowdResponse",
        "DamageFX",
        "EmotionNugget",
        "FXList",
        "FXParticleSystem",
        "Locomotor",
        "ModifierList",
        "ObjectCreationList",
        "ParticleSystem",
        "Science",
        "SpecialPower",
        "Upgrade",
        "Weapon",
    }
)
_REFERENCEABLE_CLASSES_LOWER: frozenset[str] = frozenset(
    cls.lower() for cls in REFERENCEABLE_CONSTRUCT_CLASSES
)

EXTERNAL_ENTRYPOINT_CLASSES: frozenset[str] = frozenset(
    {
        "AmbientStream",
        "Animation",
        "AudioEvent",
        "ChildObject",
        "CrateData",
        "DialogEvent",
        "MappedImage",
        "Multisound",
        "MusicTrack",
        "Object",
        "ObjectReskin",
        "StanceTemplate",
        "StreamedSound",
        "Video",
    }
)
_EXTERNAL_ENTRYPOINT_CLASSES_LOWER: frozenset[str] = frozenset(
    cls.lower() for cls in EXTERNAL_ENTRYPOINT_CLASSES
)

CONSTRUCT_REFERENCE_PROPERTIES: Mapping[str, str] = MappingProxyType(
    {
        "CommandSet": "CommandSet",
        "CrowdResponse": "CrowdResponse",
        "DamageFX": "DamageFX",
        "FireFX": "FXList",
        "GrantScience": "Science",
        "ModifierList": "ModifierList",
        "ProjectileTemplate": "Object",
        "RequiredScience": "Science",
        "SpecialPower": "SpecialPower",
        "SpecialPowerTemplate": "SpecialPower",
    }
)


def _compute_engine_root_classes() -> frozenset[str]:
    """Compute built-in L0 classes treated as engine-loaded singletons or registries."""
    classified = _REFERENCEABLE_CLASSES_LOWER | _EXTERNAL_ENTRYPOINT_CLASSES_LOWER
    roots: set[str] = set()
    for idx in range(DelimiterGroup.builtin_count()):
        group = DelimiterGroup.from_builtin(idx)
        for rule in group[0]:
            norm = _normalize_block_class(rule)
            if norm.lower() not in classified:
                roots.add(norm)
    return frozenset(roots)


ENGINE_ROOT_CLASSES: frozenset[str] = _compute_engine_root_classes()

# Curated engine-reserved .str categories/prefixes referenced directly by game.dat / engine DLLs
# (strictly narrower than _STANDARD_STR_CATEGORIES so user/object/gui/tooltip orphans stay reported).
ENGINE_RESERVED_STR_CATEGORIES: frozenset[str] = frozenset(
    {
        "network",
        "fesl",
        "wol",
        "chat",
        "error",
        "version",
        "number",
        "time",
        "side",
    }
)
ENGINE_RESERVED_STR_PREFIXES: tuple[str, ...] = ("rank",)


def _is_engine_reserved_str_key(category: str, key: str) -> bool:
    """Return True if a `.str` definition belongs to the static engine-reserved allowlist."""
    if category.lower() in ENGINE_RESERVED_STR_CATEGORIES:
        return True
    return key.lower().startswith(ENGINE_RESERVED_STR_PREFIXES)


def classify_construct_role(block_class: str) -> ConstructRole:
    """
    Classify a top-level SAGE INI construct class into its operational diagnostic role.

    Parameters
    ----------
    block_class : str
        Top-level construct class keyword (case-insensitive; trailing ``=`` optional).

    Returns
    -------
    Literal["referenceable", "external_entrypoint", "engine_root"]
        Operational role governing default orphan diagnostics.

    Examples
    --------
    >>> classify_construct_role("Weapon")
    'referenceable'
    >>> classify_construct_role("Object")
    'external_entrypoint'
    >>> classify_construct_role("GameData")
    'engine_root'
    """
    norm_lower = _normalize_block_class(block_class).lower()
    if norm_lower in _REFERENCEABLE_CLASSES_LOWER:
        return "referenceable"
    if norm_lower in _EXTERNAL_ENTRYPOINT_CLASSES_LOWER:
        return "external_entrypoint"
    return "engine_root"


@dataclass(frozen=True)
class PropertyOverride:
    """
    A property key overwritten by a subsequent declaration during SAGE construct patching.

    Attributes
    ----------
    key : str
        Property key name as written in the overriding declaration.
    previous_value : str
        Effective value prior to this patch declaration.
    previous_source : WorkspaceEntry
        File that previously supplied ``previous_value``.
    new_value : str
        New value written by the later declaration.
    new_source : WorkspaceEntry
        File supplying the overriding declaration.
    """

    key: str
    previous_value: str
    previous_source: WorkspaceEntry
    new_value: str
    new_source: WorkspaceEntry


@dataclass(frozen=True)
class PatchedProperty:
    """
    A new property introduced by a subsequent patch declaration of an existing construct.

    Attributes
    ----------
    key : str
        Newly added property key name.
    value : str
        Property value introduced by the patch.
    source_entry : WorkspaceEntry
        File containing the patch declaration.
    """

    key: str
    value: str
    source_entry: WorkspaceEntry


@dataclass(frozen=True)
class PatchedChildBlock:
    """
    A nested child block contributed by a subsequent patch declaration of a construct.

    Attributes
    ----------
    label : str
        Formatted block header label (e.g. ``"ReplaceModule ModuleTag_Body"``).
    source_entry : WorkspaceEntry
        File containing the patch declaration.
    """

    label: str
    source_entry: WorkspaceEntry


@dataclass(frozen=True)
class DuplicateConstructDiagnostic:
    """
    Patch-aware diagnostic for a construct declared multiple times in the same namespace.

    SAGE reads declarations in file load order (``data/ini/default/`` first, then
    alphabetical path order) and incrementally patches the first declaration with
    subsequent ones rather than discarding earlier properties.

    Attributes
    ----------
    namespace : str
        Canonical construct registry namespace (``"Object"`` for ``Object``,
        ``ChildObject``, and ``ObjectReskin``; otherwise the normalized block class).
    name : str
        Construct symbol name shared by the declarations.
    declarations : tuple[ConstructDefinition, ...]
        All matching top-level declarations ordered in SAGE read sequence.
    same_file : bool
        True if two or more declarations appear in the same file.
    cross_file : bool
        True if declarations span multiple distinct files.
    effective_properties : tuple[tuple[str, str], ...]
        Resulting merged ``(key, value)`` direct properties after applying all patches.
    overridden_properties : tuple[PropertyOverride, ...]
        Direct properties overwritten by later declarations in read order.
    added_properties : tuple[PatchedProperty, ...]
        Direct properties introduced only by subsequent patch declarations.
    patched_child_blocks : tuple[PatchedChildBlock, ...]
        Nested child blocks contributed by subsequent patch declarations.
    """

    namespace: str
    name: str
    declarations: tuple[ConstructDefinition, ...]
    same_file: bool
    cross_file: bool
    effective_properties: tuple[tuple[str, str], ...]
    overridden_properties: tuple[PropertyOverride, ...]
    added_properties: tuple[PatchedProperty, ...]
    patched_child_blocks: tuple[PatchedChildBlock, ...]


@dataclass(frozen=True)
class DuplicateDefineDiagnostic:
    """
    Diagnostic for a ``#define`` macro declared multiple times (SAGE last-wins semantics).

    Attributes
    ----------
    name : str
        Canonical macro symbol name.
    definitions : tuple[DefineDefinition, ...]
        All matching ``#define`` declarations ordered in SAGE read sequence.
    effective_value : str
        Winning macro expansion text from the final declaration.
    value_changed : bool
        True if the declarations specify more than one distinct value.
    same_file : bool
        True if two or more declarations appear in the same file.
    cross_file : bool
        True if declarations span multiple distinct files.
    """

    name: str
    definitions: tuple[DefineDefinition, ...]
    effective_value: str
    value_changed: bool
    same_file: bool
    cross_file: bool


@dataclass(frozen=True)
class DuplicateStrDiagnostic:
    """
    Diagnostic for a ``.str`` localization key declared multiple times (last-wins).

    Attributes
    ----------
    key : str
        Canonical localization key (``"CATEGORY:Identifier"`` or bare ``"CATEGORY"``).
    definitions : tuple[StrDefinition, ...]
        All matching ``.str`` declarations in deterministic file order.
    effective_text : str | None
        Winning unquoted localized text from the final declaration.
    text_changed : bool
        True if the declarations specify more than one distinct localized text.
    same_file : bool
        True if two or more declarations appear in the same file.
    cross_file : bool
        True if declarations span multiple distinct files.
    """

    key: str
    definitions: tuple[StrDefinition, ...]
    effective_text: str | None
    text_changed: bool
    same_file: bool
    cross_file: bool


@dataclass(frozen=True)
class MissingConstructReference:
    """
    A reference to an expected top-level construct or parent template not found in the index.

    Attributes
    ----------
    expected_class : str
        Expected construct class or namespace (e.g. ``"Object"``, ``"CommandSet"``,
        ``"FXList"``).
    target_name : str
        Referenced symbol token that has no matching definition.
    source_entry : WorkspaceEntry
        File containing the dangling reference.
    context : Literal["statement", "block_header", "define_value", "script"]
        AST context where the reference appeared.
    text : str
        Statement or block header text containing the reference.
    property_key : str | None
        Left-hand property key when ``context == "statement"``, else ``None``.
    enclosing_construct : str | None
        Top-level enclosing construct header label, if any.
    block_path : tuple[str, ...]
        Enclosing ancestor block header labels.
    source_line : int
        1-based source line of the dangling reference (``0`` if unavailable).
    source_end_line : int
        1-based closing source line of the dangling reference (``0`` if unavailable).
    node_path : tuple[int, ...]
        0-based child index path from ``ConstructFile.items`` to the containing AST node.
    """

    expected_class: str
    target_name: str
    source_entry: WorkspaceEntry
    context: UsageContext
    text: str
    property_key: str | None = None
    enclosing_construct: str | None = None
    block_path: tuple[str, ...] = ()
    source_line: int = 0
    source_end_line: int = 0
    node_path: tuple[int, ...] = ()


@dataclass(frozen=True)
class OverlayShadowDiagnostic:
    """
    A ``BigOverlay`` entry that shadows one or more earlier archive layers.

    Attributes
    ----------
    entry : WorkspaceEntry
        Winning entry descriptor from the overlay.
    winning_archive : Path | None
        Archive path supplying the winning payload, or ``None`` when a loose disk file
        overrides mounted ``.big`` archive layers in a composite workspace.
    override_count : int
        Number of earlier archive layers overridden by ``winning_archive``.
    """

    entry: WorkspaceEntry
    winning_archive: Path | None
    override_count: int


@dataclass(frozen=True)
class MissingScriptReference:
    """
    A SAGE Lua hook or animation-state check referencing an INI state, upgrade, or sound
    that has no matching definition in the indexed workspace.

    Attributes
    ----------
    expected_kind : Literal["TransitionState", "AnimationState", "Upgrade", "AudioEvent"]
        Category of INI construct or state expected by the Lua hook.
    target_name : str
        Referenced state, upgrade, or audio event name missing from the workspace.
    callee : str
        SAGE engine Lua hook name (e.g. ``"CurDrawableSetTransitionAnimState"``).
    source_entry : WorkspaceEntry
        Workspace or archive entry containing the dangling script reference.
    line : int
        1-based line number in ``source_entry``.
    column : int
        1-based column number in ``source_entry``.
    enclosing_construct : str | None
        Top-level enclosing INI construct header label, or ``None`` for standalone ``.lua``.
    block_path : tuple[str, ...]
        Enclosing ancestor INI block header labels.
    """

    expected_kind: ScriptReferenceKind
    target_name: str
    callee: str
    source_entry: WorkspaceEntry
    line: int
    column: int = 1
    enclosing_construct: str | None = None
    block_path: tuple[str, ...] = ()


@dataclass(frozen=True)
class ScriptDiagnostic:
    """
    A lexical, structural, dialect-compatibility, or SAGE API lint diagnostic originating
    from a standalone ``.lua`` file or embedded INI ``BeginScript`` block.

    Attributes
    ----------
    source_entry : WorkspaceEntry
        Workspace or archive entry containing the script diagnostic.
    code : str
        Machine-readable diagnostic code (e.g. ``"compat-hex-literal"``, ``"sage-api-arity"``).
    severity : Literal["error", "warning"]
        Diagnostic severity level.
    message : str
        Human-readable diagnostic description.
    line : int
        1-based line number in ``source_entry``.
    column : int
        1-based column number in ``source_entry``.
    enclosing_construct : str | None
        Top-level enclosing INI construct header label, or ``None`` for standalone ``.lua``.
    block_path : tuple[str, ...]
        Enclosing ancestor INI block header labels.
    is_embedded : bool
        True when originating inside an INI ``BeginScript`` block, False for standalone ``.lua``.
    """

    source_entry: WorkspaceEntry
    code: str
    severity: Literal["error", "warning"]
    message: str
    line: int
    column: int = 1
    enclosing_construct: str | None = None
    block_path: tuple[str, ...] = ()
    is_embedded: bool = False


@dataclass(frozen=True)
class WorkspaceDiagnosticReport:
    """
    Aggregated cross-file diagnostic report produced by ``analyze_workspace``.

    Attributes
    ----------
    parse_errors : tuple[FileIndexError, ...]
        Non-fatal parse errors captured during workspace indexing.
    unresolved_includes : tuple[IncludeReference, ...]
        Missing or virtual-root-escaping ``#include`` directives.
    orphan_includes : tuple[WorkspaceEntry, ...]
        ``.inc`` files never targeted by any resolved ``#include`` directive.
    orphan_constructs : tuple[ConstructDefinition, ...]
        Top-level constructs in checked classes with zero cross-file references.
    orphan_str_definitions : tuple[StrDefinition, ...]
        ``.str`` localization definitions never referenced in indexed INI/INC, Lua, UI, or ``.map`` files.
    missing_construct_references : tuple[MissingConstructReference, ...]
        Dangling ``ChildObject``/``ObjectReskin`` parents and typed property targets.
    missing_str_references : tuple[StrReference, ...]
        ``CATEGORY:Identifier`` references absent from indexed ``.str`` files.
    duplicate_constructs : tuple[DuplicateConstructDiagnostic, ...]
        Patch-aware diagnostics for redeclared top-level constructs.
    duplicate_defines : tuple[DuplicateDefineDiagnostic, ...]
        Duplicate ``#define`` declarations with last-wins resolution summary.
    duplicate_str_definitions : tuple[DuplicateStrDiagnostic, ...]
        Duplicate ``.str`` localization key declarations with last-wins summary.
    shadowed_entries : tuple[OverlayShadowDiagnostic, ...]
        Overlay entries overriding earlier ``.big`` archive layers.
    missing_script_references : tuple[MissingScriptReference, ...]
        Lua script references to undefined ``TransitionState``, ``AnimationState``/``StateName``,
        ``Upgrade``, or ``AudioEvent``/``Multisound`` INI targets.
    script_diagnostics : tuple[ScriptDiagnostic, ...]
        Lexical, dialect-compatibility, and SAGE API lint diagnostics from standalone ``.lua``
        files and embedded ``BeginScript`` blocks.
    """

    parse_errors: tuple[FileIndexError, ...]
    unresolved_includes: tuple[IncludeReference, ...]
    orphan_includes: tuple[WorkspaceEntry, ...]
    orphan_constructs: tuple[ConstructDefinition, ...]
    orphan_str_definitions: tuple[StrDefinition, ...]
    missing_construct_references: tuple[MissingConstructReference, ...]
    missing_str_references: tuple[StrReference, ...]
    duplicate_constructs: tuple[DuplicateConstructDiagnostic, ...]
    duplicate_defines: tuple[DuplicateDefineDiagnostic, ...]
    duplicate_str_definitions: tuple[DuplicateStrDiagnostic, ...]
    shadowed_entries: tuple[OverlayShadowDiagnostic, ...]
    missing_script_references: tuple[MissingScriptReference, ...] = ()
    script_diagnostics: tuple[ScriptDiagnostic, ...] = ()

    @property
    def has_errors(self) -> bool:
        """Return True if parse, include, missing-reference, or script errors are present."""
        return bool(
            self.parse_errors
            or self.unresolved_includes
            or self.missing_construct_references
            or self.missing_str_references
            or self.missing_script_references
            or any(d.severity == "error" for d in self.script_diagnostics)
        )

    @property
    def has_issues(self) -> bool:
        """Return True if any diagnostic category is non-empty."""
        return self.total_issues > 0

    @property
    def total_issues(self) -> int:
        """Return the total count of diagnostics across all categories."""
        return (
            len(self.parse_errors)
            + len(self.unresolved_includes)
            + len(self.orphan_includes)
            + len(self.orphan_constructs)
            + len(self.orphan_str_definitions)
            + len(self.missing_construct_references)
            + len(self.missing_str_references)
            + len(self.duplicate_constructs)
            + len(self.duplicate_defines)
            + len(self.duplicate_str_definitions)
            + len(self.shadowed_entries)
            + len(self.missing_script_references)
            + len(self.script_diagnostics)
        )


def _construct_namespace(block_class: str) -> str:
    """Return the canonical SAGE registry namespace for `block_class`."""
    norm = _normalize_block_class(block_class)
    if norm.lower() in _OBJECT_TEMPLATE_CLASSES_LOWER:
        return "Object"
    return norm


def _sage_read_order_key(entry_key: str) -> tuple[int, str]:
    """Return a SAGE INI read-order sort key placing default/ files first."""
    is_default = entry_key.startswith(("data/ini/default/", "default/"))
    return (0 if is_default else 1, entry_key)
