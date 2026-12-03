"""
@file src/lotm/workspace/diagnostics.py
@brief Orphan, missing reference, patch-aware duplicate, and overlay diagnostics.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
from collections import defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Literal, TypeAlias

from lotm.ini import (
    ConstructLevel,
    DefineNode,
    DelimiterGroup,
    RootItem,
    ScriptNode,
    StatementNode,
)

from .index import (
    ConstructDefinition,
    StrDefinition,
    WorkspaceIndex,
    _normalize_block_class,
)
from .preprocessor import (
    DefineDefinition,
    FileIndexError,
    IncludeReference,
    _format_block_label,
    _is_ident_char,
    _is_ident_start,
    _parse_define_text,
    _strip_script_comments,
)
from .sources import WorkspaceEntry, WorkspaceInput, WorkspaceSource
from .tracer import (
    StrReference,
    UsageContext,
    _ensure_workspace_index,
    _extract_construct_tokens,
    _split_statement_key_value,
    collect_all_str_references,
)

ConstructRole: TypeAlias = Literal[
    "referenceable",
    "external_entrypoint",
    "engine_root",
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

_NULL_REFERENCE_SENTINELS: frozenset[str] = frozenset({"none", "null", "default"})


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
    """

    expected_class: str
    target_name: str
    source_entry: WorkspaceEntry
    context: UsageContext
    text: str
    property_key: str | None = None
    enclosing_construct: str | None = None
    block_path: tuple[str, ...] = ()


@dataclass(frozen=True)
class OverlayShadowDiagnostic:
    """
    A ``BigOverlay`` entry that shadows one or more earlier archive layers.

    Attributes
    ----------
    entry : WorkspaceEntry
        Winning entry descriptor from the overlay.
    winning_archive : Path | None
        Archive path supplying the winning payload.
    override_count : int
        Number of earlier archive layers overridden by ``winning_archive``.
    """

    entry: WorkspaceEntry
    winning_archive: Path | None
    override_count: int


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
        ``.str`` localization definitions never referenced in indexed INI/INC files.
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

    @property
    def has_errors(self) -> bool:
        """Return True if parse, include, or missing-reference errors are present."""
        return bool(
            self.parse_errors
            or self.unresolved_includes
            or self.missing_construct_references
            or self.missing_str_references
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


def _extract_single_identifier(rhs: str) -> str | None:
    """Return the sole ASCII identifier token in `rhs`, or None otherwise."""
    trimmed = rhs.strip()
    if not trimmed or not _is_ident_start(trimmed[0]):
        return None
    for ch in trimmed[1:]:
        if not _is_ident_char(ch):
            return None
    return trimmed


def _compute_scope_flags(entry_keys: list[str]) -> tuple[bool, bool]:
    """Return `(same_file, cross_file)` flags for an ordered list of entry keys."""
    unique_count = len(set(entry_keys))
    same_file = unique_count < len(entry_keys)
    cross_file = unique_count > 1
    return same_file, cross_file


def _collect_referenced_construct_tokens(
    index: WorkspaceIndex,
    *,
    include_scripts: bool,
) -> set[str]:
    """Collect all lowercase construct-referencing tokens across indexed INI/INC ASTs."""
    referenced: set[str] = set()

    for doc in index.ini_documents.values():
        doc_is_root = doc.start_level == 0
        stack: list[tuple[RootItem, int]] = [(item, 0) for item in reversed(doc.items)]
        while stack:
            node, depth = stack.pop()
            if isinstance(node, StatementNode):
                _, rhs = _split_statement_key_value(node.text)
                if rhs:
                    for tok in _extract_construct_tokens(rhs, include_quoted=False):
                        referenced.add(tok.lower())
            elif isinstance(node, DefineNode):
                parsed = _parse_define_text(node.text)
                if parsed is not None and parsed[1]:
                    for tok in _extract_construct_tokens(
                        parsed[1], include_quoted=False
                    ):
                        referenced.add(tok.lower())
            elif isinstance(node, ScriptNode):
                if include_scripts:
                    for raw_line in node.content:
                        code_part = _strip_script_comments(raw_line)
                        if not code_part:
                            continue
                        for tok in _extract_construct_tokens(
                            code_part, include_quoted=True
                        ):
                            referenced.add(tok.lower())
            elif isinstance(node, ConstructLevel):
                is_top_def = doc_is_root and depth == 0
                header_scan = (
                    node.identifier
                    if is_top_def
                    else " ".join(p for p in (node.name, node.identifier) if p)
                )
                if header_scan:
                    for tok in _extract_construct_tokens(
                        header_scan, include_quoted=False
                    ):
                        referenced.add(tok.lower())
                for child in reversed(node.items):
                    stack.append((child, depth + 1))

    return referenced


def _simulate_construct_merge(
    namespace: str,
    name: str,
    ordered_pairs: list[tuple[ConstructDefinition, ConstructLevel]],
) -> DuplicateConstructDiagnostic:
    """Simulate SAGE incremental patching across read-ordered construct declarations."""
    effective_props: dict[str, tuple[str, str, WorkspaceEntry]] = {}
    overridden_props: list[PropertyOverride] = []
    added_props: list[PatchedProperty] = []
    patched_child_blocks: list[PatchedChildBlock] = []

    for idx, (defn, level) in enumerate(ordered_pairs):
        entry = defn.source_entry
        if idx == 0:
            for child in level.items:
                if isinstance(child, StatementNode):
                    prop_key, rhs = _split_statement_key_value(child.text)
                    if prop_key is not None:
                        effective_props[prop_key.lower()] = (prop_key, rhs, entry)
            continue

        for child in level.items:
            if isinstance(child, StatementNode):
                prop_key, rhs = _split_statement_key_value(child.text)
                if prop_key is None:
                    continue
                k_lower = prop_key.lower()
                if k_lower in effective_props:
                    _, prev_val, prev_src = effective_props[k_lower]
                    overridden_props.append(
                        PropertyOverride(
                            key=prop_key,
                            previous_value=prev_val,
                            previous_source=prev_src,
                            new_value=rhs,
                            new_source=entry,
                        )
                    )
                else:
                    added_props.append(
                        PatchedProperty(
                            key=prop_key,
                            value=rhs,
                            source_entry=entry,
                        )
                    )
                effective_props[k_lower] = (prop_key, rhs, entry)
            elif isinstance(child, ConstructLevel):
                patched_child_blocks.append(
                    PatchedChildBlock(
                        label=_format_block_label(child),
                        source_entry=entry,
                    )
                )

    entry_keys = [defn.source_entry.key for defn, _ in ordered_pairs]
    same_file, cross_file = _compute_scope_flags(entry_keys)

    return DuplicateConstructDiagnostic(
        namespace=namespace,
        name=name,
        declarations=tuple(defn for defn, _ in ordered_pairs),
        same_file=same_file,
        cross_file=cross_file,
        effective_properties=tuple(
            (key, val) for key, val, _ in effective_props.values()
        ),
        overridden_properties=tuple(overridden_props),
        added_properties=tuple(added_props),
        patched_child_blocks=tuple(patched_child_blocks),
    )


def _collect_duplicate_constructs(
    index: WorkspaceIndex,
) -> tuple[DuplicateConstructDiagnostic, ...]:
    """Find redeclared top-level constructs and simulate SAGE incremental patching."""
    grouped: dict[tuple[str, str], list[tuple[ConstructDefinition, ConstructLevel]]] = (
        defaultdict(list)
    )
    canonical_labels: dict[tuple[str, str], tuple[str, str]] = {}

    sorted_keys = sorted(index.ini_documents.keys(), key=_sage_read_order_key)
    for entry_key in sorted_keys:
        doc = index.ini_documents[entry_key]
        if doc.start_level != 0:
            continue
        entry = index.get_entry(entry_key)
        assert entry is not None

        for item in doc.items:
            if not isinstance(item, ConstructLevel):
                continue
            name = item.name.strip()
            if not name:
                continue
            norm_cls = _normalize_block_class(item._class)
            namespace = _construct_namespace(norm_cls)
            group_key = (namespace.lower(), name.lower())
            if group_key not in canonical_labels:
                canonical_labels[group_key] = (namespace, name)
            defn = ConstructDefinition(
                block_class=norm_cls,
                name=name,
                identifier=item.identifier.strip(),
                source_entry=entry,
                block_path=(),
                is_top_level=True,
            )
            grouped[group_key].append((defn, item))

    diagnostics: list[DuplicateConstructDiagnostic] = []
    for group_key in sorted(grouped.keys()):
        pairs = grouped[group_key]
        if len(pairs) > 1:
            ns_label, name_label = canonical_labels[group_key]
            diagnostics.append(_simulate_construct_merge(ns_label, name_label, pairs))
    return tuple(diagnostics)


def _collect_duplicate_defines(
    index: WorkspaceIndex,
) -> tuple[DuplicateDefineDiagnostic, ...]:
    """Find duplicate `#define` declarations ordered in SAGE read sequence."""
    grouped: dict[str, list[tuple[tuple[int, str], int, DefineDefinition]]] = (
        defaultdict(list)
    )
    for order_idx, defn in enumerate(index.preprocessor.defines):
        grouped[defn.name.lower()].append(
            (_sage_read_order_key(defn.source_entry.key), order_idx, defn)
        )

    diagnostics: list[DuplicateDefineDiagnostic] = []
    for sym_key in sorted(grouped.keys()):
        items = grouped[sym_key]
        if len(items) <= 1:
            continue
        ordered_defs = [
            defn for _, _, defn in sorted(items, key=lambda t: (t[0], t[1]))
        ]
        same_file, cross_file = _compute_scope_flags(
            [d.source_entry.key for d in ordered_defs]
        )
        diagnostics.append(
            DuplicateDefineDiagnostic(
                name=ordered_defs[0].name,
                definitions=tuple(ordered_defs),
                effective_value=ordered_defs[-1].value,
                value_changed=len({d.value for d in ordered_defs}) > 1,
                same_file=same_file,
                cross_file=cross_file,
            )
        )
    return tuple(diagnostics)


def _collect_duplicate_str_definitions(
    index: WorkspaceIndex,
) -> tuple[DuplicateStrDiagnostic, ...]:
    """Find duplicate `.str` localization key declarations with last-wins resolution."""
    grouped: dict[str, list[StrDefinition]] = defaultdict(list)
    for str_def in index.str_definitions:
        grouped[str_def.key.lower()].append(str_def)

    diagnostics: list[DuplicateStrDiagnostic] = []
    for key_lower in sorted(grouped.keys()):
        defs = grouped[key_lower]
        if len(defs) <= 1:
            continue
        same_file, cross_file = _compute_scope_flags([d.source_entry.key for d in defs])
        diagnostics.append(
            DuplicateStrDiagnostic(
                key=defs[0].key,
                definitions=tuple(defs),
                effective_text=defs[-1].text,
                text_changed=len({d.text for d in defs}) > 1,
                same_file=same_file,
                cross_file=cross_file,
            )
        )
    return tuple(diagnostics)


def _collect_missing_construct_references(
    index: WorkspaceIndex,
    *,
    reference_properties: Mapping[str, str],
) -> tuple[MissingConstructReference, ...]:
    """Detect missing ChildObject/ObjectReskin parents and typed property targets."""
    defined_construct_keys: set[tuple[str, str]] = {
        (_construct_namespace(d.block_class).lower(), d.name.lower())
        for d in index.constructs
        if d.is_top_level and d.name
    }
    defined_define_names: set[str] = {
        d.name.lower() for d in index.preprocessor.defines
    }
    ref_props_lower: dict[str, str] = {
        prop.strip().lower(): _normalize_block_class(cls_name)
        for prop, cls_name in reference_properties.items()
        if prop.strip()
    }

    missing: list[MissingConstructReference] = []
    for entry_key, doc in index.ini_documents.items():
        entry = index.get_entry(entry_key)
        assert entry is not None
        doc_is_root = doc.start_level == 0
        stack: list[tuple[RootItem, tuple[str, ...]]] = [
            (item, ()) for item in reversed(doc.items)
        ]

        while stack:
            node, block_path = stack.pop()
            enclosing = block_path[0] if block_path else None

            if isinstance(node, StatementNode):
                prop_key, rhs = _split_statement_key_value(node.text)
                if prop_key is not None:
                    expected_cls = ref_props_lower.get(prop_key.lower())
                    if expected_cls is not None:
                        target_tok = _extract_single_identifier(rhs)
                        if target_tok is not None:
                            target_lower = target_tok.lower()
                            expected_ns = _construct_namespace(expected_cls).lower()
                            if (
                                target_lower not in _NULL_REFERENCE_SENTINELS
                                and target_lower not in defined_define_names
                                and (expected_ns, target_lower)
                                not in defined_construct_keys
                            ):
                                missing.append(
                                    MissingConstructReference(
                                        expected_class=expected_cls,
                                        target_name=target_tok,
                                        source_entry=entry,
                                        context="statement",
                                        text=node.text,
                                        property_key=prop_key,
                                        enclosing_construct=enclosing,
                                        block_path=block_path,
                                    )
                                )
            elif isinstance(node, ConstructLevel):
                label = _format_block_label(node)
                is_top_def = doc_is_root and len(block_path) == 0
                norm_cls_lower = _normalize_block_class(node._class).lower()
                if is_top_def and norm_cls_lower in _INHERITING_OBJECT_CLASSES_LOWER:
                    parent_tok = _extract_single_identifier(node.identifier)
                    if parent_tok is not None:
                        parent_lower = parent_tok.lower()
                        if (
                            parent_lower not in _NULL_REFERENCE_SENTINELS
                            and parent_lower not in defined_define_names
                            and ("object", parent_lower) not in defined_construct_keys
                        ):
                            missing.append(
                                MissingConstructReference(
                                    expected_class="Object",
                                    target_name=parent_tok,
                                    source_entry=entry,
                                    context="block_header",
                                    text=label,
                                    property_key=None,
                                    enclosing_construct=label,
                                    block_path=block_path,
                                )
                            )
                child_path = (*block_path, label)
                for child in reversed(node.items):
                    stack.append((child, child_path))

    return tuple(missing)


def analyze_workspace(
    source_or_index: WorkspaceInput | WorkspaceSource | WorkspaceIndex,
    *,
    orphan_construct_classes: Collection[str] | None = None,
    exclude_construct_classes: Collection[str] = (),
    reference_properties: Mapping[str, str] | None = None,
    include_scripts: bool = True,
    virtual_root: str | os.PathLike[str] | None = None,
    strict: bool = False,
    filter_pattern: str = "*",
) -> WorkspaceDiagnosticReport:
    """
    Run orphan, missing-reference, patch-aware duplicate, and overlay diagnostics.

    Parameters
    ----------
    source_or_index : WorkspaceInput | WorkspaceSource | WorkspaceIndex
        Pre-built ``WorkspaceIndex`` or any source accepted by ``WorkspaceSource``.
    orphan_construct_classes : Collection[str] | None, default=None
        Construct classes eligible for orphan checks. Defaults to
        ``REFERENCEABLE_CONSTRUCT_CLASSES`` (excluding map/script entry points such as
        ``Object`` and engine-loaded singletons such as ``GameData``).
    exclude_construct_classes : Collection[str], default=()
        Optional construct classes to exclude from orphan checks.
    reference_properties : Mapping[str, str] | None, default=None
        Optional mapping of single-target INI property keys to expected construct
        classes for missing-reference detection. Defaults to
        ``CONSTRUCT_REFERENCE_PROPERTIES``.
    include_scripts : bool, default=True
        Whether to scan ``BeginScript`` blocks when collecting construct and ``.str``
        references.
    virtual_root : str | os.PathLike[str] | None, default=None
        Optional ``#include`` virtual root override when building a new index.
    strict : bool, default=False
        Whether to raise ``IniParseError`` on malformed files when building a new index.
    filter_pattern : str, default="*"
        Optional glob pattern restricting indexed files when building a new index.

    Returns
    -------
    WorkspaceDiagnosticReport
        Structured diagnostic findings across the workspace or archive overlay.

    Examples
    --------
    >>> report = analyze_workspace("mod_workspace")  # doctest: +SKIP
    >>> report.duplicate_constructs  # doctest: +SKIP
    """
    index = _ensure_workspace_index(
        source_or_index,
        virtual_root=virtual_root,
        strict=strict,
        filter_pattern=filter_pattern,
    )

    # Unresolved and orphan .inc files
    unresolved_includes = tuple(index.preprocessor.get_unresolved_includes())
    included_target_keys = {
        ref.resolved_entry.key
        for ref in index.preprocessor.includes
        if ref.resolved_entry is not None
    }
    orphan_includes = tuple(
        entry
        for entry in index.scoped_entries
        if entry.extension == ".inc" and entry.key not in included_target_keys
    )

    # Orphan constructs restricted to active referenceable classes
    base_classes = (
        REFERENCEABLE_CONSTRUCT_CLASSES
        if orphan_construct_classes is None
        else orphan_construct_classes
    )
    active_orphan_classes = {
        _normalize_block_class(c).lower() for c in base_classes
    } - {_normalize_block_class(c).lower() for c in exclude_construct_classes}

    referenced_tokens = _collect_referenced_construct_tokens(
        index, include_scripts=include_scripts
    )
    orphan_constructs = tuple(
        defn
        for defn in index.constructs
        if defn.is_top_level
        and defn.name
        and defn.block_class.lower() in active_orphan_classes
        and defn.name.lower() not in referenced_tokens
    )

    # Orphan and missing .str localization references
    all_str_refs = collect_all_str_references(index, include_scripts=include_scripts)
    referenced_str_keys = {ref.key.lower() for ref in all_str_refs}
    defined_str_keys = {str_def.key.lower() for str_def in index.str_definitions}

    orphan_str_definitions = tuple(
        str_def
        for str_def in index.str_definitions
        if str_def.key.lower() not in referenced_str_keys
    )
    missing_str_references = tuple(
        ref for ref in all_str_refs if ref.key.lower() not in defined_str_keys
    )

    # Missing construct references
    effective_ref_props = (
        CONSTRUCT_REFERENCE_PROPERTIES
        if reference_properties is None
        else reference_properties
    )
    missing_construct_references = _collect_missing_construct_references(
        index, reference_properties=effective_ref_props
    )

    # Patch-aware duplicate constructs, duplicate #defines, and duplicate .str keys
    duplicate_constructs = _collect_duplicate_constructs(index)
    duplicate_defines = _collect_duplicate_defines(index)
    duplicate_str_definitions = _collect_duplicate_str_definitions(index)

    # Overlay load-order shadowing summary
    shadowed_entries = tuple(
        OverlayShadowDiagnostic(
            entry=entry,
            winning_archive=entry.source_archive,
            override_count=entry.override_count,
        )
        for entry in index.scoped_entries
        if entry.override_count > 0
    )

    return WorkspaceDiagnosticReport(
        parse_errors=index.parse_errors,
        unresolved_includes=unresolved_includes,
        orphan_includes=orphan_includes,
        orphan_constructs=orphan_constructs,
        orphan_str_definitions=orphan_str_definitions,
        missing_construct_references=missing_construct_references,
        missing_str_references=missing_str_references,
        duplicate_constructs=duplicate_constructs,
        duplicate_defines=duplicate_defines,
        duplicate_str_definitions=duplicate_str_definitions,
        shadowed_entries=shadowed_entries,
    )
