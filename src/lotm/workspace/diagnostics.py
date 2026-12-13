"""
@file src/lotm/workspace/diagnostics.py
@brief Orphan, missing reference, patch-aware duplicate, and overlay diagnostics.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
import re
from collections.abc import Collection, Mapping

from lotm.ini import (
    AstNode,
    ConstructLevel,
    DefineNode,
    ScriptNode,
    StatementNode,
)
from lotm.lua import (
    DEFAULT_LUA_VERSION,
    LuaDialectInput,
    LuaLintOptions,
    SageApiParamKind,
    find_sage_api_function,
    lint_lua,
)

from .diagnostic_types import (
    _INHERITING_OBJECT_CLASSES_LOWER,
    CONSTRUCT_REFERENCE_PROPERTIES,
    ENGINE_ROOT_CLASSES,
    EXTERNAL_ENTRYPOINT_CLASSES,
    OBJECT_TEMPLATE_CLASSES,
    REFERENCEABLE_CONSTRUCT_CLASSES,
    ConstructRole,
    DuplicateConstructDiagnostic,
    DuplicateDefineDiagnostic,
    DuplicateStrDiagnostic,
    MissingConstructReference,
    MissingScriptReference,
    OverlayShadowDiagnostic,
    PatchedChildBlock,
    PatchedProperty,
    PropertyOverride,
    ScriptDiagnostic,
    ScriptReferenceKind,
    WorkspaceDiagnosticReport,
    _construct_namespace,
    classify_construct_role,
)
from .duplicates import (
    _collect_duplicate_constructs,
    _collect_duplicate_defines,
    _collect_duplicate_str_definitions,
)
from .index import (
    WorkspaceIndex,
    _normalize_block_class,
)
from .preprocessor import (
    _format_block_label,
    _is_ident_char,
    _is_ident_start,
    _parse_define_text,
    _strip_script_comments,
)
from .sources import WorkspaceInput, WorkspaceSource
from .tracer import (
    _ensure_workspace_index,
    _extract_construct_tokens,
    _split_statement_key_value,
    collect_all_str_references,
)

__all__ = [
    "CONSTRUCT_REFERENCE_PROPERTIES",
    "ENGINE_ROOT_CLASSES",
    "EXTERNAL_ENTRYPOINT_CLASSES",
    "OBJECT_TEMPLATE_CLASSES",
    "REFERENCEABLE_CONSTRUCT_CLASSES",
    "ConstructRole",
    "DuplicateConstructDiagnostic",
    "DuplicateDefineDiagnostic",
    "DuplicateStrDiagnostic",
    "MissingConstructReference",
    "MissingScriptReference",
    "OverlayShadowDiagnostic",
    "PatchedChildBlock",
    "PatchedProperty",
    "PropertyOverride",
    "ScriptDiagnostic",
    "ScriptReferenceKind",
    "WorkspaceDiagnosticReport",
    "analyze_workspace",
    "classify_construct_role",
]

_NULL_REFERENCE_SENTINELS: frozenset[str] = frozenset({"none", "null", "default"})
_AUDIO_CONSTRUCT_CLASSES_LOWER: frozenset[str] = frozenset(
    {
        "audioevent",
        "multisound",
        "dialogevent",
        "streamedsound",
        "ambientstream",
        "musictrack",
    }
)
_PREV_ASSIGN_RE = re.compile(
    r"\b(?:local\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*"
    r"(CurDrawablePrevAnimationState|CurDrawablePrevAnimationStateName)\s*\(\s*\)"
)
_DIRECT_ANIM_CMP_RE = re.compile(
    r"(?:(CurDrawablePrevAnimationState|CurDrawablePrevAnimationStateName)\s*\(\s*\)\s*"
    r"(?:==|~=)\s*(['\"])([^'\"]+)\2"
    r"|(['\"])([^'\"]+)\4\s*(?:==|~=)\s*"
    r"(CurDrawablePrevAnimationState|CurDrawablePrevAnimationStateName)\s*\(\s*\))"
)


def _extract_single_identifier(rhs: str) -> str | None:
    """Return the sole ASCII identifier token in `rhs`, or None otherwise."""
    trimmed = rhs.strip()
    if not trimmed or not _is_ident_start(trimmed[0]):
        return None
    for ch in trimmed[1:]:
        if not _is_ident_char(ch):
            return None
    return trimmed


def _collect_referenced_construct_tokens(
    index: WorkspaceIndex,
    *,
    include_scripts: bool,
) -> set[str]:
    """Collect all lowercase construct-referencing tokens across indexed INI/INC ASTs."""
    referenced: set[str] = set()

    for doc in index.ini_documents.values():
        doc_is_root = doc.start_level == 0
        stack: list[tuple[AstNode, int]] = [(item, 0) for item in reversed(doc.items)]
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
                    " ".join(node.args[1:])
                    if is_top_def
                    else " ".join(arg for arg in node.args if arg)
                )
                if header_scan:
                    for tok in _extract_construct_tokens(
                        header_scan, include_quoted=False
                    ):
                        referenced.add(tok.lower())
                for child in reversed(node.items):
                    stack.append((child, depth + 1))

    if include_scripts:
        for call in index.script_calls:
            for _, arg_val in call.string_args:
                if arg_val:
                    referenced.add(arg_val.lower())

    return referenced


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
        stack: list[tuple[AstNode, tuple[str, ...]]] = [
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
                norm_cls_lower = _normalize_block_class(node.delimiter).lower()
                if is_top_def and norm_cls_lower in _INHERITING_OBJECT_CLASSES_LOWER:
                    parent_raw = " ".join(node.args[1:]) if len(node.args) > 1 else ""
                    parent_tok = _extract_single_identifier(parent_raw)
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


def _strip_lua_comments(line: str, *, allow_ini_comments: bool) -> str:
    """Strip `--`, and optionally `;`/`//`, line comments outside quoted strings."""
    in_quote: str | None = None
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if in_quote is not None:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == in_quote:
                in_quote = None
            i += 1
            continue
        if ch in ("'", '"'):
            in_quote = ch
            i += 1
            continue
        if ch == "-" and i + 1 < n and line[i + 1] == "-":
            return line[:i]
        if allow_ini_comments and (
            ch == ";" or (ch == "/" and i + 1 < n and line[i + 1] == "/")
        ):
            return line[:i]
        i += 1
    return line


def _extract_anim_state_comparisons(
    source: str,
    *,
    allow_ini_comments: bool,
) -> list[tuple[str, str, int, int]]:
    """Extract `(callee, state_name, line_1based, col_1based)` animation-state comparisons."""
    results: list[tuple[str, str, int, int]] = []
    tracked_vars: dict[str, str] = {}

    for line_no, raw_line in enumerate(source.splitlines(), start=1):
        code = _strip_lua_comments(raw_line, allow_ini_comments=allow_ini_comments)
        if not code.strip():
            continue

        for m in _PREV_ASSIGN_RE.finditer(code):
            tracked_vars[m.group(1)] = m.group(2)

        for m in _DIRECT_ANIM_CMP_RE.finditer(code):
            if m.group(1) is not None:
                results.append((m.group(1), m.group(3), line_no, m.start(3) + 1))
            else:
                results.append((m.group(6), m.group(5), line_no, m.start(5) + 1))

        if tracked_vars:
            var_alt = "|".join(re.escape(v) for v in tracked_vars)
            var_cmp_re = re.compile(
                rf"(?:\b({var_alt})\b\s*(?:==|~=)\s*(['\"])([^'\"]+)\2"
                rf"|(['\"])([^'\"]+)\4\s*(?:==|~=)\s*\b({var_alt})\b)"
            )
            for m in var_cmp_re.finditer(code):
                if m.group(1) is not None:
                    results.append(
                        (tracked_vars[m.group(1)], m.group(3), line_no, m.start(3) + 1)
                    )
                else:
                    results.append(
                        (tracked_vars[m.group(6)], m.group(5), line_no, m.start(5) + 1)
                    )

    return results


def _collect_ini_script_targets(
    index: WorkspaceIndex,
) -> tuple[set[str], set[str], set[str], set[str]]:
    """Collect lowercase `(transition_states, anim_states, upgrades, audio_events)` defined in INI/INC."""
    transition_states: set[str] = set()
    anim_states: set[str] = set()
    upgrades: set[str] = set()
    audio_events: set[str] = set()

    for defn in index.constructs:
        if not defn.name:
            continue
        cls_lower = defn.block_class.lower()
        name_lower = defn.name.lower()
        if defn.is_top_level:
            if cls_lower == "upgrade":
                upgrades.add(name_lower)
            elif cls_lower in _AUDIO_CONSTRUCT_CLASSES_LOWER:
                audio_events.add(name_lower)
        if cls_lower == "transitionstate":
            transition_states.add(name_lower)
            anim_states.add(name_lower)
        elif cls_lower in ("animationstate", "idleanimationstate"):
            anim_states.add(name_lower)

    for doc in index.ini_documents.values():
        stack: list[tuple[AstNode, str]] = [(item, "") for item in reversed(doc.items)]
        while stack:
            node, parent_cls_lower = stack.pop()
            if isinstance(node, StatementNode):
                prop_key, rhs = _split_statement_key_value(node.text)
                if prop_key is not None and prop_key.lower() == "statename":
                    state_tok = rhs.strip().split()[0] if rhs.strip() else ""
                    if state_tok:
                        state_lower = state_tok.lower()
                        anim_states.add(state_lower)
                        if parent_cls_lower == "transitionstate":
                            transition_states.add(state_lower)
            elif isinstance(node, ConstructLevel):
                cls_lower = _normalize_block_class(node.delimiter).lower()
                for child in reversed(node.items):
                    stack.append((child, cls_lower))

    return transition_states, anim_states, upgrades, audio_events


def _collect_missing_script_references(
    index: WorkspaceIndex,
) -> tuple[MissingScriptReference, ...]:
    """Cross-check Lua SAGE API calls and animation-state comparisons against INI definitions."""
    transition_states, anim_states, upgrades, audio_events = (
        _collect_ini_script_targets(index)
    )
    missing: list[MissingScriptReference] = []

    for call in index.script_calls:
        spec = find_sage_api_function(call.callee)
        if spec is None:
            continue
        if spec.primary_param_kind == SageApiParamKind.TransitionState:
            expected_kind: ScriptReferenceKind = "TransitionState"
            defined_set = transition_states
        elif spec.primary_param_kind == SageApiParamKind.Upgrade:
            expected_kind = "Upgrade"
            defined_set = upgrades
        elif spec.primary_param_kind == SageApiParamKind.AudioEvent:
            expected_kind = "AudioEvent"
            defined_set = audio_events
        else:
            continue

        arg_val = next(
            (val for idx, val in call.string_args if idx == spec.primary_param_index),
            None,
        )
        if not arg_val:
            continue
        if arg_val.lower() in _NULL_REFERENCE_SENTINELS:
            continue
        if arg_val.lower() not in defined_set:
            missing.append(
                MissingScriptReference(
                    expected_kind=expected_kind,
                    target_name=arg_val,
                    callee=call.callee,
                    source_entry=call.source_entry,
                    line=call.line,
                    column=call.column,
                    enclosing_construct=call.enclosing_construct,
                    block_path=call.block_path,
                )
            )

    for entry_key, lua_doc in index.lua_documents.items():
        entry = index.get_entry(entry_key)
        assert entry is not None
        for callee, state_name, rel_line, col in _extract_anim_state_comparisons(
            lua_doc.source, allow_ini_comments=False
        ):
            if state_name.lower() in _NULL_REFERENCE_SENTINELS:
                continue
            if state_name.lower() not in anim_states:
                missing.append(
                    MissingScriptReference(
                        expected_kind="AnimationState",
                        target_name=state_name,
                        callee=callee,
                        source_entry=entry,
                        line=rel_line,
                        column=col,
                    )
                )

    for entry_key, doc in index.ini_documents.items():
        entry = index.get_entry(entry_key)
        assert entry is not None
        stack: list[tuple[AstNode, tuple[str, ...]]] = [
            (item, ()) for item in reversed(doc.items)
        ]
        while stack:
            node, block_path = stack.pop()
            if isinstance(node, ScriptNode):
                body = "\n".join(node.content)
                enclosing = block_path[0] if block_path else None
                for (
                    callee,
                    state_name,
                    rel_line,
                    col,
                ) in _extract_anim_state_comparisons(body, allow_ini_comments=True):
                    if state_name.lower() in _NULL_REFERENCE_SENTINELS:
                        continue
                    if state_name.lower() not in anim_states:
                        missing.append(
                            MissingScriptReference(
                                expected_kind="AnimationState",
                                target_name=state_name,
                                callee=callee,
                                source_entry=entry,
                                line=node.source_line + rel_line,
                                column=col,
                                enclosing_construct=enclosing,
                                block_path=block_path,
                            )
                        )
            elif isinstance(node, ConstructLevel):
                child_path = (*block_path, _format_block_label(node))
                for child in reversed(node.items):
                    stack.append((child, child_path))

    return tuple(missing)


def _collect_script_diagnostics(
    index: WorkspaceIndex,
) -> tuple[ScriptDiagnostic, ...]:
    """Run dialect-aware Lua linting across standalone `.lua` files and INI `BeginScript` blocks."""
    results: list[ScriptDiagnostic] = []
    standalone_opts = LuaLintOptions(
        allow_ini_comments=False,
        dialect=index.lua_dialect,
    )
    embedded_opts = LuaLintOptions(
        allow_ini_comments=True,
        dialect=index.lua_dialect,
    )

    for entry_key, lua_doc in index.lua_documents.items():
        entry = index.get_entry(entry_key)
        assert entry is not None
        for diag in lint_lua(lua_doc.source, options=standalone_opts):
            results.append(
                ScriptDiagnostic(
                    source_entry=entry,
                    code=diag.code,
                    severity=diag.severity,
                    message=diag.message,
                    line=diag.line,
                    column=diag.column,
                    is_embedded=False,
                )
            )

    for entry_key, doc in index.ini_documents.items():
        entry = index.get_entry(entry_key)
        assert entry is not None
        stack: list[tuple[AstNode, tuple[str, ...]]] = [
            (item, ()) for item in reversed(doc.items)
        ]
        while stack:
            node, block_path = stack.pop()
            if isinstance(node, ScriptNode):
                body = "\n".join(node.content)
                if not body.strip():
                    continue
                enclosing = block_path[0] if block_path else None
                for diag in lint_lua(body, options=embedded_opts):
                    results.append(
                        ScriptDiagnostic(
                            source_entry=entry,
                            code=diag.code,
                            severity=diag.severity,
                            message=diag.message,
                            line=node.source_line + diag.line,
                            column=diag.column,
                            enclosing_construct=enclosing,
                            block_path=block_path,
                            is_embedded=True,
                        )
                    )
            elif isinstance(node, ConstructLevel):
                child_path = (*block_path, _format_block_label(node))
                for child in reversed(node.items):
                    stack.append((child, child_path))

    return tuple(results)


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
    lua_dialect: LuaDialectInput = DEFAULT_LUA_VERSION,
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
    lua_dialect : LuaDialect | str, default="4.0"
        Target Lua version profile used when building a new index.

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
        lua_dialect=lua_dialect,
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

    # Lua script cross-references and dialect/SAGE API diagnostics
    missing_script_references = (
        _collect_missing_script_references(index) if include_scripts else ()
    )
    script_diagnostics = _collect_script_diagnostics(index) if include_scripts else ()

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
        missing_script_references=missing_script_references,
        script_diagnostics=script_diagnostics,
    )
