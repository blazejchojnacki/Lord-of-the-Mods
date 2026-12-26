"""
@file src/lotm/workspace/diagnostics.py
@brief Orphan, missing reference, patch-aware duplicate, and overlay diagnostics.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
from collections.abc import Collection, Mapping, Sequence

from lotm.ini import (
    AstNode,
    ConstructLevel,
    DefineNode,
    IncludeNode,
    ScriptNode,
    StatementNode,
)
from lotm.lua import (
    DEFAULT_LUA_VERSION,
    LuaDialectInput,
    LuaError,
    LuaLintOptions,
    SageApiParamKind,
    find_sage_api_function,
    lint_lua,
)

from .diagnostic_types import (
    _INHERITING_OBJECT_CLASSES_LOWER,
    CONSTRUCT_REFERENCE_PROPERTIES,
    ENGINE_RESERVED_STR_CATEGORIES,
    ENGINE_RESERVED_STR_PREFIXES,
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
    _is_engine_reserved_str_key,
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
    _primary_construct_name,
)
from .preprocessor import (
    _format_block_label,
    _is_ident_char,
    _is_ident_start,
    _parse_define_text,
    _strip_script_comments,
)
from .sources import (
    ProgressCallback,
    WorkspaceDocumentsReleasedError,
    WorkspaceInput,
    WorkspaceSource,
    _matches_glob,
    _report_progress,
)
from .tracer import (
    _ensure_workspace_index,
    _extract_construct_tokens,
    _split_statement_key_value,
    collect_all_str_references,
)

__all__ = [
    "CONSTRUCT_REFERENCE_PROPERTIES",
    "ENGINE_RESERVED_STR_CATEGORIES",
    "ENGINE_RESERVED_STR_PREFIXES",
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
_PREV_ANIM_CALLEES: frozenset[str] = frozenset(
    {
        "CurDrawablePrevAnimationState",
        "CurDrawablePrevAnimationStateName",
    }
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
    include_maps: bool = True,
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

    if include_maps:
        for map_ref_set in index.map_references.values():
            for values in (
                map_ref_set.objects,
                map_ref_set.audio_events,
                map_ref_set.upgrades,
                map_ref_set.sciences,
                map_ref_set.special_powers,
                map_ref_set.terrain_textures,
            ):
                for val in values:
                    if val:
                        referenced.add(val.lower())

    return referenced


def _collect_missing_construct_references(
    index: WorkspaceIndex,
    *,
    reference_properties: Mapping[str, str],
) -> tuple[MissingConstructReference, ...]:
    """Detect missing ChildObject/ObjectReskin parents and typed property targets."""
    defined_construct_keys: set[tuple[str, str]] = {
        (
            _construct_namespace(d.delimiter).lower(),
            _primary_construct_name(d).lower(),
        )
        for d in index.constructs
        if d.is_top_level and _primary_construct_name(d)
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
        stack: list[tuple[AstNode, tuple[str, ...], tuple[int, ...]]] = [
            (item, (), (item_idx,))
            for item_idx, item in reversed(list(enumerate(doc.items)))
        ]

        while stack:
            node, block_path, node_path = stack.pop()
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
                                        source_line=node.source_line,
                                        source_end_line=node.source_line,
                                        node_path=node_path,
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
                                    source_line=node.source_line,
                                    source_end_line=node.source_end_line,
                                    node_path=node_path,
                                )
                            )
                child_path = (*block_path, label)
                for child_idx, child in reversed(list(enumerate(node.items))):
                    stack.append((child, child_path, (*node_path, child_idx)))

    return tuple(missing)


def _scan_lua_tokens(
    source: str,
    *,
    allow_ini_comments: bool,
) -> list[tuple[str, str, int, int]]:
    """Tokenise Lua source into `(kind, value, line, col)` tuples respecting strings, `[[...]]`, and comments."""
    tokens: list[tuple[str, str, int, int]] = []
    i = 0
    line = 1
    col = 1
    n = len(source)

    while i < n:
        ch = source[i]
        if ch == "\n":
            line += 1
            col = 1
            i += 1
            continue
        if ch in " \t\r\f\v":
            i += 1
            col += 1
            continue

        is_lua_comment = ch == "-" and i + 1 < n and source[i + 1] == "-"
        is_ini_comment = allow_ini_comments and (
            ch == ";"
            or (
                ch == "/"
                and i + 1 < n
                and source[i + 1] == "/"
                and (i == 0 or source[i - 1] != ":")
            )
        )
        if is_lua_comment or is_ini_comment:
            while i < n and source[i] != "\n":
                i += 1
                col += 1
            continue

        if ch in ("'", '"'):
            quote = ch
            start_line, start_col = line, col
            i += 1
            col += 1
            buf: list[str] = []
            while i < n and source[i] != quote and source[i] != "\n":
                if source[i] == "\\" and i + 1 < n:
                    buf.append(source[i + 1])
                    i += 2
                    col += 2
                    continue
                buf.append(source[i])
                i += 1
                col += 1
            if i < n and source[i] == quote:
                i += 1
                col += 1
            tokens.append(("string", "".join(buf), start_line, start_col))
            continue

        if ch == "[" and i + 1 < n and source[i + 1] == "[":
            start_line, start_col = line, col
            i += 2
            col += 2
            depth = 1
            buf = []
            while i < n and depth > 0:
                if source[i] == "[" and i + 1 < n and source[i + 1] == "[":
                    depth += 1
                    buf.append("[[")
                    i += 2
                    col += 2
                elif source[i] == "]" and i + 1 < n and source[i + 1] == "]":
                    depth -= 1
                    if depth > 0:
                        buf.append("]]")
                    i += 2
                    col += 2
                elif source[i] == "\n":
                    buf.append("\n")
                    line += 1
                    col = 1
                    i += 1
                else:
                    buf.append(source[i])
                    i += 1
                    col += 1
            tokens.append(("string", "".join(buf), start_line, start_col))
            continue

        if ch in ("=", "~") and i + 1 < n and source[i + 1] == "=":
            tokens.append(("op", source[i : i + 2], line, col))
            i += 2
            col += 2
            continue
        if ch == "=":
            tokens.append(("op", "=", line, col))
            i += 1
            col += 1
            continue
        if ch in ("(", ")", ".", ":"):
            tokens.append(("punct", ch, line, col))
            i += 1
            col += 1
            continue
        if _is_ident_start(ch):
            start_col = col
            start = i
            while i < n and _is_ident_char(source[i]):
                i += 1
                col += 1
            tokens.append(("ident", source[start:i], line, start_col))
            continue

        tokens.append(("other", ch, line, col))
        i += 1
        col += 1

    return tokens


def _extract_anim_state_comparisons(
    source: str,
    *,
    allow_ini_comments: bool,
) -> list[tuple[str, str, int, int]]:
    """Extract `(callee, state_name, line_1based, col_1based)` animation-state comparisons."""
    tokens = _scan_lua_tokens(source, allow_ini_comments=allow_ini_comments)
    results: list[tuple[str, str, int, int]] = []
    scopes: list[dict[str, str]] = [{}]
    block_stack: list[bool] = []
    m = len(tokens)

    def _is_member(pos: int) -> bool:
        return (
            pos > 0
            and tokens[pos - 1][0] == "punct"
            and tokens[pos - 1][1] in (".", ":")
        )

    def _lookup_var(name: str) -> str | None:
        for frame in reversed(scopes):
            if name in frame:
                return frame[name]
        return None

    for idx, (kind, val, _, _) in enumerate(tokens):
        if kind == "ident" and not _is_member(idx):
            if val == "function":
                block_stack.append(True)
                scopes.append({})
                continue
            if val in ("if", "do"):
                block_stack.append(False)
                continue
            if val == "end":
                if block_stack and block_stack.pop() and len(scopes) > 1:
                    scopes.pop()
                continue
            if idx + 1 < m and tokens[idx + 1][:2] == ("op", "="):
                if (
                    idx + 4 < m
                    and tokens[idx + 2][0] == "ident"
                    and tokens[idx + 2][1] in _PREV_ANIM_CALLEES
                    and tokens[idx + 3][:2] == ("punct", "(")
                    and tokens[idx + 4][:2] == ("punct", ")")
                ):
                    scopes[-1][val] = tokens[idx + 2][1]
                else:
                    scopes[-1].pop(val, None)
                continue

        if kind != "op" or val not in ("==", "~="):
            continue

        lhs_callee: str | None = None
        if (
            idx >= 3
            and tokens[idx - 1][:2] == ("punct", ")")
            and tokens[idx - 2][:2] == ("punct", "(")
            and tokens[idx - 3][0] == "ident"
            and tokens[idx - 3][1] in _PREV_ANIM_CALLEES
            and not _is_member(idx - 3)
        ):
            lhs_callee = tokens[idx - 3][1]
        elif idx >= 1 and tokens[idx - 1][0] == "ident" and not _is_member(idx - 1):
            lhs_callee = _lookup_var(tokens[idx - 1][1])

        if lhs_callee is not None and idx + 1 < m and tokens[idx + 1][0] == "string":
            _, state_val, s_line, s_col = tokens[idx + 1]
            results.append((lhs_callee, state_val, s_line, s_col))
            continue

        if idx >= 1 and tokens[idx - 1][0] == "string":
            rhs_callee: str | None = None
            if (
                idx + 3 < m
                and tokens[idx + 1][0] == "ident"
                and tokens[idx + 1][1] in _PREV_ANIM_CALLEES
                and tokens[idx + 2][:2] == ("punct", "(")
                and tokens[idx + 3][:2] == ("punct", ")")
            ):
                rhs_callee = tokens[idx + 1][1]
            elif idx + 1 < m and tokens[idx + 1][0] == "ident":
                rhs_callee = _lookup_var(tokens[idx + 1][1])
            if rhs_callee is not None:
                _, state_val, s_line, s_col = tokens[idx - 1]
                results.append((rhs_callee, state_val, s_line, s_col))

    return results


def _collect_ini_script_targets(
    index: WorkspaceIndex,
    *,
    patched_object_names: set[str],
) -> tuple[
    set[str],
    set[str],
    set[str],
    set[str],
    dict[tuple[str, tuple[str, ...]], tuple[set[str], set[str], bool]],
]:
    """Collect global and per-`Draw` INI targets for Lua cross-reference checks."""
    transition_states: set[str] = set()
    anim_states: set[str] = set()
    upgrades: set[str] = set()
    audio_events: set[str] = set()
    draw_scopes: dict[tuple[str, tuple[str, ...]], tuple[set[str], set[str], bool]] = {}

    for defn in index.constructs:
        primary_name = _primary_construct_name(defn)
        if not primary_name:
            continue
        cls_lower = defn.delimiter.lower()
        name_lower = primary_name.lower()
        if defn.is_top_level:
            if cls_lower == "upgrade":
                upgrades.add(name_lower)
            elif cls_lower in _AUDIO_CONSTRUCT_CLASSES_LOWER:
                audio_events.add(name_lower)

    for entry_key, doc in index.ini_documents.items():
        doc_is_root = doc.start_level == 0
        stack: list[
            tuple[
                AstNode,
                tuple[str, ...],
                str,
                tuple[str, tuple[str, ...]] | None,
                bool,
            ]
        ] = [(item, (), "", None, False) for item in reversed(doc.items)]

        while stack:
            node, block_path, parent_cls_lower, draw_key, obj_fallback = stack.pop()
            if isinstance(node, IncludeNode):
                if draw_key is not None:
                    local_trans, local_anims, _ = draw_scopes[draw_key]
                    draw_scopes[draw_key] = (local_trans, local_anims, True)
            elif isinstance(node, StatementNode):
                prop_key, rhs = _split_statement_key_value(node.text)
                if prop_key is not None and prop_key.lower() == "statename":
                    state_tok = rhs.strip().split()[0] if rhs.strip() else ""
                    if state_tok:
                        state_lower = state_tok.lower()
                        anim_states.add(state_lower)
                        if parent_cls_lower == "transitionstate":
                            transition_states.add(state_lower)
                        if draw_key is not None:
                            local_trans, local_anims, _ = draw_scopes[draw_key]
                            local_anims.add(state_lower)
                            if parent_cls_lower == "transitionstate":
                                local_trans.add(state_lower)
            elif isinstance(node, ConstructLevel):
                cls_lower = _normalize_block_class(node.delimiter).lower()
                label = _format_block_label(node)
                child_path = (*block_path, label)
                next_obj_fallback = obj_fallback
                if doc_is_root and len(block_path) == 0:
                    top_name_lower = node.args[0].strip().lower() if node.args else ""
                    next_obj_fallback = (
                        cls_lower in _INHERITING_OBJECT_CLASSES_LOWER
                        or top_name_lower in patched_object_names
                    )

                next_draw_key = draw_key
                if cls_lower == "draw":
                    next_draw_key = (entry_key, child_path)
                    draw_scopes.setdefault(
                        next_draw_key, (set(), set(), next_obj_fallback)
                    )

                name_lower = node.args[0].strip().lower() if node.args else ""
                if name_lower:
                    if cls_lower == "transitionstate":
                        transition_states.add(name_lower)
                        anim_states.add(name_lower)
                        if next_draw_key is not None:
                            local_trans, local_anims, _ = draw_scopes[next_draw_key]
                            local_trans.add(name_lower)
                            local_anims.add(name_lower)
                    elif cls_lower in ("animationstate", "idleanimationstate"):
                        anim_states.add(name_lower)
                        if next_draw_key is not None:
                            _, local_anims, _ = draw_scopes[next_draw_key]
                            local_anims.add(name_lower)

                for child in reversed(node.items):
                    stack.append(
                        (child, child_path, cls_lower, next_draw_key, next_obj_fallback)
                    )

    return transition_states, anim_states, upgrades, audio_events, draw_scopes


def _resolve_state_sets(
    entry_key: str,
    block_path: tuple[str, ...],
    draw_scopes: dict[tuple[str, tuple[str, ...]], tuple[set[str], set[str], bool]],
    global_transitions: set[str],
    global_anims: set[str],
) -> tuple[set[str], set[str]]:
    """Return enclosing `Draw` state sets when self-contained, else workspace-global sets."""
    for depth in range(len(block_path), 0, -1):
        scope = draw_scopes.get((entry_key, block_path[:depth]))
        if scope is not None:
            local_trans, local_anims, use_global_fallback = scope
            if not use_global_fallback:
                return local_trans, local_anims
            break
    return global_transitions, global_anims


def _collect_missing_script_references(
    index: WorkspaceIndex,
    *,
    patched_object_names: set[str],
) -> tuple[MissingScriptReference, ...]:
    """Cross-check Lua SAGE API calls and animation-state comparisons against INI definitions."""
    transition_states, anim_states, upgrades, audio_events, draw_scopes = (
        _collect_ini_script_targets(index, patched_object_names=patched_object_names)
    )
    missing: list[MissingScriptReference] = []

    for call in index.script_calls:
        spec = find_sage_api_function(call.callee)
        if spec is None:
            continue
        if spec.primary_param_kind == SageApiParamKind.TransitionState:
            expected_kind: ScriptReferenceKind = "TransitionState"
            scoped_trans, _ = _resolve_state_sets(
                call.source_entry.key,
                call.block_path,
                draw_scopes,
                transition_states,
                anim_states,
            )
            defined_set = scoped_trans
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
                _, scoped_anims = _resolve_state_sets(
                    entry_key,
                    block_path,
                    draw_scopes,
                    transition_states,
                    anim_states,
                )
                for (
                    callee,
                    state_name,
                    rel_line,
                    col,
                ) in _extract_anim_state_comparisons(body, allow_ini_comments=True):
                    if state_name.lower() in _NULL_REFERENCE_SENTINELS:
                        continue
                    if state_name.lower() not in scoped_anims:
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
                try:
                    diags = lint_lua(body, options=embedded_opts)
                except LuaError:
                    continue
                for diag in diags:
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
    include_ui: bool = True,
    include_maps: bool = True,
    exclude_engine_str_keys: bool = True,
    scan_binaries: bool = False,
    binary_paths: Sequence[str | os.PathLike[str]] = (),
    virtual_root: str | os.PathLike[str] | None = None,
    strict: bool = False,
    filter_pattern: str = "*",
    report_filter: str = "*",
    report_orphans: bool | None = None,
    lua_dialect: LuaDialectInput = DEFAULT_LUA_VERSION,
    progress_callback: ProgressCallback | None = None,
    include_archives: bool = True,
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
        Whether to scan standalone ``.lua`` files and ``BeginScript`` blocks for construct/``.str``
        references, cross-reference checks (``missing_script_references``), and Lua dialect/API
        diagnostics (``script_diagnostics``).
    include_ui : bool, default=True
        Whether to include ``.apt`` / ``.const`` UI references (``context="ui"``) when checking
        ``.str`` localization usage and orphans.
    include_maps : bool, default=True
        Whether to include ``.map`` asset and localization references (``context="map"``) when
        checking construct/``.str`` orphans and missing ``.str`` references.
    exclude_engine_str_keys : bool, default=True
        Whether to exempt engine-reserved ``.str`` categories and prefixes
        (``ENGINE_RESERVED_STR_CATEGORIES``, ``ENGINE_RESERVED_STR_PREFIXES``) from
        ``orphan_str_definitions``.
    scan_binaries : bool, default=False
        If True, also scan unpacked binaries (``game.dat``, ``*.exe``, ``*.dll``) in the
        workspace root so binary-referenced ``.str`` keys are excluded from orphans.
    binary_paths : Sequence[str | os.PathLike[str]], default=()
        Optional explicit binary paths to scan for ``context="binary"`` ``.str`` references.
    virtual_root : str | os.PathLike[str] | None, default=None
        Optional ``#include`` virtual root override when building a new index.
    strict : bool, default=False
        Whether to raise ``IniParseError`` / ``StrError`` / ``LuaError`` on malformed files when building a new index.
    filter_pattern : str, default="*"
        Optional glob pattern restricting indexed files when building a new index.
    report_filter : str, default="*"
        Optional glob pattern restricting which files' diagnostics are emitted after full-workspace
        analysis, avoiding false-positive cross-file orphans during single-file linting.
    report_orphans : bool | None, default=None
        Explicit override for cross-file orphan diagnostics (``orphan_includes``,
        ``orphan_constructs``, ``orphan_str_definitions``). When ``None``, orphans are automatically
        suppressed if ``index.filter_pattern`` was narrowed (not ``"*"``).
    lua_dialect : LuaDialect | str, default="4.0"
        Target Lua version profile used when building a new index.
    progress_callback : Callable[[WorkspaceProgress], bool | None] | None, default=None
        Optional progress/cancellation callback invoked during indexing and analysis.
    include_archives : bool, default=True
        When `source_or_index` is a directory containing ``.big`` archives, automatically mount them.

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
        progress_callback=progress_callback,
        include_archives=include_archives,
    )
    if index.documents_released:
        raise WorkspaceDocumentsReleasedError(
            "Cannot analyze workspace after documents have been released."
        )

    emit_orphans = (
        index.filter_pattern in ("", "*") if report_orphans is None else report_orphans
    )
    total_steps = 5

    # Unresolved and orphan .inc files
    unresolved_includes = tuple(index.preprocessor.get_unresolved_includes())
    included_target_keys = {
        ref.resolved_entry.key
        for ref in index.preprocessor.includes
        if ref.resolved_entry is not None
    }
    orphan_includes = (
        tuple(
            entry
            for entry in index.scoped_entries
            if entry.extension == ".inc" and entry.key not in included_target_keys
        )
        if emit_orphans
        else ()
    )
    _report_progress(
        progress_callback,
        current_file="includes",
        files_processed=1,
        total_files=total_steps,
        phase="analyzing",
    )

    # Orphan constructs restricted to active referenceable classes
    if emit_orphans:
        base_classes = (
            REFERENCEABLE_CONSTRUCT_CLASSES
            if orphan_construct_classes is None
            else orphan_construct_classes
        )
        active_orphan_classes = {
            _normalize_block_class(c).lower() for c in base_classes
        } - {_normalize_block_class(c).lower() for c in exclude_construct_classes}

        referenced_tokens = _collect_referenced_construct_tokens(
            index, include_scripts=include_scripts, include_maps=include_maps
        )
        orphan_constructs = tuple(
            defn
            for defn in index.constructs
            if defn.is_top_level
            and _primary_construct_name(defn)
            and defn.delimiter.lower() in active_orphan_classes
            and _primary_construct_name(defn).lower() not in referenced_tokens
        )
    else:
        orphan_constructs = ()
    _report_progress(
        progress_callback,
        current_file="constructs",
        files_processed=2,
        total_files=total_steps,
        phase="analyzing",
    )

    # Orphan and missing .str localization references
    all_str_refs = collect_all_str_references(
        index,
        include_scripts=include_scripts,
        include_ui=include_ui,
        include_maps=include_maps,
        scan_binaries=scan_binaries,
        binary_paths=binary_paths,
    )
    referenced_str_keys = {ref.key.lower() for ref in all_str_refs}
    defined_str_keys = {str_def.key.lower() for str_def in index.str_definitions}

    orphan_str_definitions = (
        tuple(
            str_def
            for str_def in index.str_definitions
            if str_def.key.lower() not in referenced_str_keys
            and not (
                exclude_engine_str_keys
                and _is_engine_reserved_str_key(str_def.category, str_def.key)
            )
        )
        if emit_orphans
        else ()
    )
    missing_str_references = tuple(
        ref
        for ref in all_str_refs
        if ref.context != "binary" and ref.key.lower() not in defined_str_keys
    )
    _report_progress(
        progress_callback,
        current_file="strings",
        files_processed=3,
        total_files=total_steps,
        phase="analyzing",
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
    _report_progress(
        progress_callback,
        current_file="duplicates",
        files_processed=4,
        total_files=total_steps,
        phase="analyzing",
    )

    # Lua script cross-references and dialect/SAGE API diagnostics
    patched_object_names = {
        d.name.lower() for d in duplicate_constructs if d.namespace.lower() == "object"
    }
    missing_script_references = (
        _collect_missing_script_references(
            index, patched_object_names=patched_object_names
        )
        if include_scripts
        else ()
    )
    script_diagnostics = _collect_script_diagnostics(index) if include_scripts else ()
    _report_progress(
        progress_callback,
        current_file="scripts",
        files_processed=5,
        total_files=total_steps,
        phase="analyzing",
    )

    parse_errors = index.parse_errors
    if report_filter and report_filter != "*":
        parse_errors = tuple(
            e for e in parse_errors if _matches_glob(e.entry.path, report_filter)
        )
        unresolved_includes = tuple(
            r
            for r in unresolved_includes
            if _matches_glob(r.source_entry.path, report_filter)
        )
        orphan_includes = tuple(
            e for e in orphan_includes if _matches_glob(e.path, report_filter)
        )
        orphan_constructs = tuple(
            d
            for d in orphan_constructs
            if _matches_glob(d.source_entry.path, report_filter)
        )
        orphan_str_definitions = tuple(
            s
            for s in orphan_str_definitions
            if _matches_glob(s.source_entry.path, report_filter)
        )
        missing_construct_references = tuple(
            m
            for m in missing_construct_references
            if _matches_glob(m.source_entry.path, report_filter)
        )
        missing_str_references = tuple(
            r
            for r in missing_str_references
            if _matches_glob(r.source_entry.path, report_filter)
        )
        duplicate_constructs = tuple(
            dup
            for dup in duplicate_constructs
            if any(
                _matches_glob(d.source_entry.path, report_filter)
                for d in dup.declarations
            )
        )
        duplicate_defines = tuple(
            dup
            for dup in duplicate_defines
            if any(
                _matches_glob(d.source_entry.path, report_filter)
                for d in dup.definitions
            )
        )
        duplicate_str_definitions = tuple(
            dup
            for dup in duplicate_str_definitions
            if any(
                _matches_glob(d.source_entry.path, report_filter)
                for d in dup.definitions
            )
        )
        shadowed_entries = tuple(
            s for s in shadowed_entries if _matches_glob(s.entry.path, report_filter)
        )
        missing_script_references = tuple(
            m
            for m in missing_script_references
            if _matches_glob(m.source_entry.path, report_filter)
        )
        script_diagnostics = tuple(
            s
            for s in script_diagnostics
            if _matches_glob(s.source_entry.path, report_filter)
        )

    return WorkspaceDiagnosticReport(
        parse_errors=parse_errors,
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
