"""
@file src/lotm/workspace/duplicates.py
@brief Patch-aware duplicate construct, #define, and .str diagnostic collectors for lotm.workspace.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from collections import defaultdict

from lotm.ini import ConstructLevel, StatementNode

from .diagnostic_types import (
    DuplicateConstructDiagnostic,
    DuplicateDefineDiagnostic,
    DuplicateStrDiagnostic,
    PatchedChildBlock,
    PatchedProperty,
    PropertyOverride,
    _construct_namespace,
    _sage_read_order_key,
)
from .index import (
    ConstructDefinition,
    StrDefinition,
    WorkspaceIndex,
    _normalize_block_class,
)
from .preprocessor import DefineDefinition, _format_block_label
from .sources import WorkspaceEntry
from .tracer import _split_statement_key_value


def _compute_scope_flags(entry_keys: list[str]) -> tuple[bool, bool]:
    """Return `(same_file, cross_file)` flags for an ordered list of entry keys."""
    unique_count = len(set(entry_keys))
    same_file = unique_count < len(entry_keys)
    cross_file = unique_count > 1
    return same_file, cross_file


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

        for item_idx, item in enumerate(doc.items):
            if not isinstance(item, ConstructLevel):
                continue
            name = item.args[0].strip() if item.args else ""
            if not name:
                continue
            norm_cls = _normalize_block_class(item.delimiter)
            namespace = _construct_namespace(norm_cls)
            group_key = (namespace.lower(), name.lower())
            if group_key not in canonical_labels:
                canonical_labels[group_key] = (namespace, name)
            defn = ConstructDefinition(
                property=item.property,
                delimiter=norm_cls,
                args=tuple(item.args),
                source_entry=entry,
                block_path=(),
                is_top_level=True,
                source_line=item.source_line,
                source_end_line=item.source_end_line,
                node_path=(item_idx,),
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
