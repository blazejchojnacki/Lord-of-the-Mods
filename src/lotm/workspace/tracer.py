"""
@file src/lotm/workspace/tracer.py
@brief Construct and .str localization key usage tracer across SAGE workspaces and overlays.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal, TypeAlias

from lotm.ini import (
    AstNode,
    ConstructFile,
    ConstructLevel,
    DefineNode,
    ScriptNode,
    StatementNode,
)
from lotm.lua import DEFAULT_LUA_VERSION, LuaDialectInput

from .index import ConstructDefinition, StrDefinition, WorkspaceIndex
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
    WorkspaceEntry,
    WorkspaceInput,
    WorkspaceSource,
    _report_progress,
)

UsageContext: TypeAlias = Literal["statement", "block_header", "define_value", "script"]


@dataclass(frozen=True)
class ConstructReference:
    """
    A reference site where a SAGE construct symbol is used across ``.ini`` or ``.inc`` files.

    Attributes
    ----------
    name : str
        Matched construct symbol token as written at the reference site.
    source_entry : WorkspaceEntry
        File containing the reference.
    context : Literal["statement", "block_header", "define_value", "script"]
        AST context where the reference occurred.
    text : str
        Statement, block header, ``#define`` line, or script line containing the reference.
    property_key : str | None
        Left-hand property key when ``context == "statement"``, else ``None``.
    enclosing_construct : str | None
        Top-level enclosing construct header (e.g. ``"Object GondorAragorn"``), if any.
    block_path : tuple[str, ...]
        Enclosing ancestor block header labels.
    source_line : int
        1-based source line of the reference site (``0`` if unavailable).
    source_end_line : int
        1-based closing source line of the reference site (``0`` if unavailable).
    node_path : tuple[int, ...]
        0-based child index path from ``ConstructFile.items`` to the containing AST node.
    """

    name: str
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
class StrReference:
    """
    A reference site where a ``CATEGORY:Identifier`` localization key is used.

    Attributes
    ----------
    key : str
        Matched ``CATEGORY:Identifier`` token as written at the reference site.
    category : str
        Category prefix before ``:``.
    identifier : str
        Localization key identifier after ``:``.
    source_entry : WorkspaceEntry
        File containing the reference.
    context : Literal["statement", "block_header", "define_value", "script"]
        AST context where the reference occurred.
    text : str
        Statement, block header, ``#define`` line, or script line containing the reference.
    property_key : str | None
        Left-hand property key when ``context == "statement"``, else ``None``.
    enclosing_construct : str | None
        Top-level enclosing construct header, if any.
    block_path : tuple[str, ...]
        Enclosing ancestor block header labels.
    source_line : int
        1-based source line of the reference site (``0`` if unavailable).
    source_end_line : int
        1-based closing source line of the reference site (``0`` if unavailable).
    node_path : tuple[int, ...]
        0-based child index path from ``ConstructFile.items`` to the containing AST node.
    """

    key: str
    category: str
    identifier: str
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
class ConstructTraceResult:
    """
    Combined definition and cross-reference usage report for a construct symbol.

    Attributes
    ----------
    target : str
        Queried construct symbol name.
    block_class : str | None
        Optional construct class filter used for definition lookup.
    definitions : tuple[ConstructDefinition, ...]
        All matching construct definitions found in the workspace or overlay.
    references : tuple[ConstructReference, ...]
        All usage reference sites across indexed ``.ini`` and ``.inc`` files.
    """

    target: str
    block_class: str | None
    definitions: tuple[ConstructDefinition, ...]
    references: tuple[ConstructReference, ...]


@dataclass(frozen=True)
class StrTraceResult:
    """
    Combined definition and cross-reference usage report for a ``.str`` localization key.

    Attributes
    ----------
    key : str
        Queried localization key or category.
    definitions : tuple[StrDefinition, ...]
        All matching ``.str`` definitions found in the workspace or overlay.
    references : tuple[StrReference, ...]
        All usage reference sites across indexed ``.ini`` and ``.inc`` files.
    """

    key: str
    definitions: tuple[StrDefinition, ...]
    references: tuple[StrReference, ...]


def _split_statement_key_value(text: str) -> tuple[str | None, str]:
    """Split a statement line into `(property_key, rhs_value)` outside quoted strings."""
    in_quote = False
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        if ch == "\\" and in_quote and i + 1 < n and text[i + 1] == '"':
            i += 2
            continue
        if ch == '"':
            in_quote = not in_quote
        elif not in_quote and ch == "=":
            lhs = text[:i].strip()
            rhs = text[i + 1 :].strip()
            return (lhs or None), rhs
        i += 1

    stripped = text.strip()
    if not stripped:
        return None, ""
    parts = stripped.split(None, 1)
    if len(parts) == 2:
        return parts[0], parts[1].strip()
    return parts[0], ""


def _extract_construct_tokens(
    text: str,
    *,
    include_quoted: bool = False,
) -> list[str]:
    """Extract whole ASCII identifier tokens while skipping colon-joined STR keys."""
    tokens: list[str] = []
    in_quote: str | None = None
    n = len(text)
    i = 0

    while i < n:
        ch = text[i]
        if not include_quoted:
            if in_quote is not None:
                if ch == "\\" and i + 1 < n and text[i + 1] == in_quote:
                    i += 2
                    continue
                if ch == in_quote:
                    in_quote = None
                i += 1
                continue
            if ch == '"':
                in_quote = ch
                i += 1
                continue

        if _is_ident_start(ch):
            start = i
            i += 1
            while i < n and _is_ident_char(text[i]):
                i += 1
            preceded_by_colon = start > 0 and text[start - 1] == ":"
            followed_by_colon = i < n and text[i] == ":"
            if not preceded_by_colon and not followed_by_colon:
                tokens.append(text[start:i])
            continue

        i += 1
    return tokens


def _is_str_ident_char(ch: str) -> bool:
    """Return True if `ch` can appear inside a SAGE `.str` key identifier."""
    return ch.isascii() and (ch.isalnum() or ch in ("_", "-", "."))


def _extract_str_keys(
    text: str,
    known_categories: frozenset[str],
) -> list[tuple[str, str, str]]:
    """Extract `(full_key, category, identifier)` matches for known `.str` categories."""
    matches: list[tuple[str, str, str]] = []
    n = len(text)
    i = 0

    while i < n:
        ch = text[i]
        if _is_ident_start(ch):
            start = i
            i += 1
            while i < n and _is_ident_char(text[i]):
                i += 1
            cat = text[start:i]

            if (
                i < n
                and text[i] == ":"
                and (start == 0 or text[start - 1] != ":")
                and cat.lower() in known_categories
            ):
                if text[i : i + 3] == "://":
                    i += 3
                    continue
                ident_start = i + 1
                j = ident_start
                while j < n and _is_str_ident_char(text[j]):
                    j += 1
                while j > ident_start and text[j - 1] in (".", "-"):
                    j -= 1
                if j > ident_start:
                    ident = text[ident_start:j]
                    matches.append((f"{cat}:{ident}", cat, ident))
                    i = j
                    continue
            continue
        i += 1

    return matches


def _ensure_workspace_index(
    source_or_index: WorkspaceInput | WorkspaceSource | WorkspaceIndex,
    *,
    virtual_root: str | os.PathLike[str] | None = None,
    strict: bool = False,
    filter_pattern: str = "*",
    lua_dialect: LuaDialectInput = DEFAULT_LUA_VERSION,
    progress_callback: ProgressCallback | None = None,
) -> WorkspaceIndex:
    """Return an existing `WorkspaceIndex` or build one from `source_or_index`."""
    if isinstance(source_or_index, WorkspaceIndex):
        return source_or_index
    return WorkspaceIndex.from_source(
        source_or_index,
        virtual_root=virtual_root,
        strict=strict,
        filter_pattern=filter_pattern,
        lua_dialect=lua_dialect,
        progress_callback=progress_callback,
    )


def _scan_document_for_construct(
    entry: WorkspaceEntry,
    doc: ConstructFile,
    target_name: str,
    *,
    case_sensitive: bool,
    include_scripts: bool,
) -> list[ConstructReference]:
    """Iteratively walk `doc` collecting construct usage references for `target_name`."""
    target_cmp = target_name if case_sensitive else target_name.lower()
    doc_is_root = doc.start_level == 0
    refs: list[ConstructReference] = []

    def _collect(
        tokens: list[str],
        context: UsageContext,
        text: str,
        property_key: str | None,
        enclosing: str | None,
        block_path: tuple[str, ...],
        source_line: int,
        source_end_line: int,
        node_path: tuple[int, ...],
    ) -> None:
        for tok in tokens:
            if (tok if case_sensitive else tok.lower()) == target_cmp:
                refs.append(
                    ConstructReference(
                        name=tok,
                        source_entry=entry,
                        context=context,
                        text=text,
                        property_key=property_key,
                        enclosing_construct=enclosing,
                        block_path=block_path,
                        source_line=source_line,
                        source_end_line=source_end_line,
                        node_path=node_path,
                    )
                )

    stack: list[tuple[AstNode, tuple[str, ...], tuple[int, ...]]] = [
        (item, (), (idx,)) for idx, item in reversed(list(enumerate(doc.items)))
    ]
    while stack:
        node, block_path, node_path = stack.pop()
        enclosing = block_path[0] if block_path else None

        if isinstance(node, StatementNode):
            prop_key, rhs = _split_statement_key_value(node.text)
            if rhs:
                _collect(
                    _extract_construct_tokens(rhs, include_quoted=False),
                    "statement",
                    node.text,
                    prop_key,
                    enclosing,
                    block_path,
                    node.source_line,
                    node.source_line,
                    node_path,
                )
        elif isinstance(node, DefineNode):
            parsed = _parse_define_text(node.text)
            if parsed is not None and parsed[1]:
                _collect(
                    _extract_construct_tokens(parsed[1], include_quoted=False),
                    "define_value",
                    node.text,
                    None,
                    enclosing,
                    block_path,
                    node.source_line,
                    node.source_line,
                    node_path,
                )
        elif isinstance(node, ScriptNode):
            if include_scripts:
                script_path = (*block_path, node.name)
                for line_idx, raw_line in enumerate(node.content):
                    code_part = _strip_script_comments(raw_line)
                    if not code_part:
                        continue
                    script_line = (
                        node.source_line + line_idx + 1 if node.source_line > 0 else 0
                    )
                    _collect(
                        _extract_construct_tokens(code_part, include_quoted=True),
                        "script",
                        raw_line,
                        None,
                        enclosing,
                        script_path,
                        script_line,
                        script_line,
                        node_path,
                    )
        elif isinstance(node, ConstructLevel):
            label = _format_block_label(node)
            is_top_def = doc_is_root and len(block_path) == 0
            # On top-level definitions, `args[0]` is the declared symbol; `args[1:]`
            # may reference a parent template (e.g. `ChildObject Child Parent`).
            header_scan = (
                " ".join(node.args[1:])
                if is_top_def
                else " ".join(arg for arg in node.args if arg)
            )
            if header_scan:
                _collect(
                    _extract_construct_tokens(header_scan, include_quoted=False),
                    "block_header",
                    label,
                    None,
                    label if is_top_def else enclosing,
                    block_path,
                    node.source_line,
                    node.source_end_line,
                    node_path,
                )
            child_path = (*block_path, label)
            for child_idx, child in reversed(list(enumerate(node.items))):
                stack.append((child, child_path, (*node_path, child_idx)))

    return refs


def collect_all_str_references(
    index: WorkspaceIndex,
    *,
    include_scripts: bool = True,
    progress_callback: ProgressCallback | None = None,
) -> list[StrReference]:
    """
    Collect all ``CATEGORY:Identifier`` localization key references across an indexed workspace.

    Parameters
    ----------
    index : WorkspaceIndex
        Pre-built workspace index.
    include_scripts : bool, default=True
        Whether to also scan ``BeginScript`` lines outside comments.
    progress_callback : Callable[[WorkspaceProgress], bool | None] | None, default=None
        Optional progress/cancellation callback invoked per scanned document.

    Returns
    -------
    list[StrReference]
        All localization key references in deterministic file order.
    """
    if index.documents_released:
        raise WorkspaceDocumentsReleasedError(
            "Cannot collect .str references after documents have been released."
        )
    known_cats = index.known_str_categories
    results: list[StrReference] = []
    total_docs = len(index.ini_documents)

    for doc_idx, (entry_key, doc) in enumerate(index.ini_documents.items(), start=1):
        entry = index.get_entry(entry_key)
        assert entry is not None

        stack: list[tuple[AstNode, tuple[str, ...], tuple[int, ...]]] = [
            (item, (), (item_idx,))
            for item_idx, item in reversed(list(enumerate(doc.items)))
        ]
        while stack:
            node, block_path, node_path = stack.pop()
            enclosing = block_path[0] if block_path else None

            if isinstance(node, StatementNode):
                prop_key, rhs = _split_statement_key_value(node.text)
                if rhs:
                    for full_key, cat, ident in _extract_str_keys(rhs, known_cats):
                        results.append(
                            StrReference(
                                key=full_key,
                                category=cat,
                                identifier=ident,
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
            elif isinstance(node, DefineNode):
                parsed = _parse_define_text(node.text)
                if parsed is not None and parsed[1]:
                    for full_key, cat, ident in _extract_str_keys(
                        parsed[1], known_cats
                    ):
                        results.append(
                            StrReference(
                                key=full_key,
                                category=cat,
                                identifier=ident,
                                source_entry=entry,
                                context="define_value",
                                text=node.text,
                                property_key=None,
                                enclosing_construct=enclosing,
                                block_path=block_path,
                                source_line=node.source_line,
                                source_end_line=node.source_line,
                                node_path=node_path,
                            )
                        )
            elif isinstance(node, ScriptNode):
                if include_scripts:
                    script_path = (*block_path, node.name)
                    for line_idx, raw_line in enumerate(node.content):
                        code_part = _strip_script_comments(raw_line)
                        if not code_part:
                            continue
                        script_line = (
                            node.source_line + line_idx + 1
                            if node.source_line > 0
                            else 0
                        )
                        for full_key, cat, ident in _extract_str_keys(
                            code_part, known_cats
                        ):
                            results.append(
                                StrReference(
                                    key=full_key,
                                    category=cat,
                                    identifier=ident,
                                    source_entry=entry,
                                    context="script",
                                    text=raw_line,
                                    property_key=None,
                                    enclosing_construct=enclosing,
                                    block_path=script_path,
                                    source_line=script_line,
                                    source_end_line=script_line,
                                    node_path=node_path,
                                )
                            )
            elif isinstance(node, ConstructLevel):
                label = _format_block_label(node)
                header_args = " ".join(arg for arg in node.args if arg)
                if header_args:
                    for full_key, cat, ident in _extract_str_keys(
                        header_args, known_cats
                    ):
                        results.append(
                            StrReference(
                                key=full_key,
                                category=cat,
                                identifier=ident,
                                source_entry=entry,
                                context="block_header",
                                text=label,
                                property_key=None,
                                enclosing_construct=enclosing or label,
                                block_path=block_path,
                                source_line=node.source_line,
                                source_end_line=node.source_end_line,
                                node_path=node_path,
                            )
                        )
                child_path = (*block_path, label)
                for child_idx, child in reversed(list(enumerate(node.items))):
                    stack.append((child, child_path, (*node_path, child_idx)))

        _report_progress(
            progress_callback,
            current_file=entry.path,
            files_processed=doc_idx,
            total_files=total_docs,
            phase="tracing",
        )

    return results


def trace_construct_usage(
    source_or_index: WorkspaceInput | WorkspaceSource | WorkspaceIndex,
    name: str,
    *,
    block_class: str | None = None,
    case_sensitive: bool = False,
    include_scripts: bool = True,
    virtual_root: str | os.PathLike[str] | None = None,
    strict: bool = False,
    filter_pattern: str = "*",
    progress_callback: ProgressCallback | None = None,
) -> ConstructTraceResult:
    """
    Trace where a SAGE construct (``Weapon``, ``Armor``, ``FXList``, ``ObjectCreationList``,
    ``Upgrade``, ``CommandSet``, ``Locomotor``, ``Object``, etc.) is defined and referenced.

    Parameters
    ----------
    source_or_index : WorkspaceInput | WorkspaceSource | WorkspaceIndex
        Pre-built ``WorkspaceIndex`` or any source accepted by ``WorkspaceSource``.
    name : str
        Construct symbol name to trace.
    block_class : str | None, default=None
        Optional construct class filter for definition lookup (e.g. ``"Weapon"``).
    case_sensitive : bool, default=False
        Whether symbol matching is case-sensitive.
    include_scripts : bool, default=True
        Whether to include matches inside ``BeginScript`` blocks (including quoted strings).
    virtual_root : str | os.PathLike[str] | None, default=None
        Optional ``#include`` virtual root override when building a new index.
    strict : bool, default=False
        Whether to raise ``IniParseError`` on malformed files when building a new index.
    filter_pattern : str, default="*"
        Optional glob pattern restricting indexed files when building a new index.
    progress_callback : Callable[[WorkspaceProgress], bool | None] | None, default=None
        Optional progress/cancellation callback invoked during indexing and tracing.

    Returns
    -------
    ConstructTraceResult
        Definitions and all cross-reference usage sites for `name`.

    Examples
    --------
    >>> result = trace_construct_usage("mod_workspace", "GondorSword", block_class="Weapon")  # doctest: +SKIP
    """
    trimmed = name.strip()
    if not trimmed:
        return ConstructTraceResult(
            target="",
            block_class=block_class,
            definitions=(),
            references=(),
        )

    index = _ensure_workspace_index(
        source_or_index,
        virtual_root=virtual_root,
        strict=strict,
        filter_pattern=filter_pattern,
        progress_callback=progress_callback,
    )
    if index.documents_released:
        raise WorkspaceDocumentsReleasedError(
            "Cannot trace construct usage after documents have been released."
        )

    defs = tuple(
        index.find_construct_definitions(
            trimmed,
            block_class=block_class,
            top_level_only=True,
            case_sensitive=case_sensitive,
        )
    )

    refs: list[ConstructReference] = []
    total_docs = len(index.ini_documents)
    for doc_idx, (entry_key, doc) in enumerate(index.ini_documents.items(), start=1):
        entry = index.get_entry(entry_key)
        assert entry is not None
        refs.extend(
            _scan_document_for_construct(
                entry,
                doc,
                trimmed,
                case_sensitive=case_sensitive,
                include_scripts=include_scripts,
            )
        )
        _report_progress(
            progress_callback,
            current_file=entry.path,
            files_processed=doc_idx,
            total_files=total_docs,
            phase="tracing",
        )

    if include_scripts:
        target_cmp = trimmed if case_sensitive else trimmed.lower()
        for call in index.script_calls:
            if call.is_embedded:
                continue
            for _, arg_val in call.string_args:
                if (arg_val if case_sensitive else arg_val.lower()) == target_cmp:
                    refs.append(
                        ConstructReference(
                            name=arg_val,
                            source_entry=call.source_entry,
                            context="script",
                            text=f'{call.callee}("{arg_val}")',
                            property_key=None,
                            enclosing_construct=None,
                            block_path=(),
                            source_line=call.line,
                            source_end_line=call.line,
                            node_path=(),
                        )
                    )

    return ConstructTraceResult(
        target=trimmed,
        block_class=block_class,
        definitions=defs,
        references=tuple(refs),
    )


def trace_str_usage(
    source_or_index: WorkspaceInput | WorkspaceSource | WorkspaceIndex,
    key: str,
    identifier: str | None = None,
    *,
    case_sensitive: bool = False,
    include_scripts: bool = True,
    virtual_root: str | os.PathLike[str] | None = None,
    strict: bool = False,
    filter_pattern: str = "*",
    progress_callback: ProgressCallback | None = None,
) -> StrTraceResult:
    """
    Trace where a ``.str`` localization key (e.g. ``"OBJECT:GondorAragorn"``) or category
    is defined and referenced across ``.ini`` and ``.inc`` files.

    Parameters
    ----------
    source_or_index : WorkspaceInput | WorkspaceSource | WorkspaceIndex
        Pre-built ``WorkspaceIndex`` or any source accepted by ``WorkspaceSource``.
    key : str
        Combined ``"CATEGORY:Identifier"`` key or category name.
    identifier : str | None, default=None
        Optional explicit identifier when passing `key` as a category.
    case_sensitive : bool, default=False
        Whether category and identifier matching is case-sensitive.
    include_scripts : bool, default=True
        Whether to include matches inside ``BeginScript`` blocks.
    virtual_root : str | os.PathLike[str] | None, default=None
        Optional ``#include`` virtual root override when building a new index.
    strict : bool, default=False
        Whether to raise ``IniParseError`` / ``StrError`` on malformed files when building a new index.
    filter_pattern : str, default="*"
        Optional glob pattern restricting indexed files when building a new index.
    progress_callback : Callable[[WorkspaceProgress], bool | None] | None, default=None
        Optional progress/cancellation callback invoked during indexing and tracing.

    Returns
    -------
    StrTraceResult
        Matching ``.str`` definitions and all usage reference sites.

    Examples
    --------
    >>> result = trace_str_usage("mod_workspace", "OBJECT:GondorAragorn")  # doctest: +SKIP
    """
    if identifier is not None:
        cat = key.strip()
        ident: str | None = identifier.strip()
    else:
        trimmed = key.strip()
        if ":" in trimmed:
            cat_part, ident_part = trimmed.split(":", 1)
            cat = cat_part.strip()
            ident = ident_part.strip()
        else:
            cat = trimmed
            ident = None

    if not cat:
        return StrTraceResult(key="", definitions=(), references=())

    display_key = f"{cat}:{ident}" if ident else cat
    index = _ensure_workspace_index(
        source_or_index,
        virtual_root=virtual_root,
        strict=strict,
        filter_pattern=filter_pattern,
        progress_callback=progress_callback,
    )
    defs = tuple(
        index.find_str_definitions(
            cat,
            identifier=ident,
            case_sensitive=case_sensitive,
        )
    )

    all_refs = collect_all_str_references(
        index,
        include_scripts=include_scripts,
        progress_callback=progress_callback,
    )
    cat_cmp = cat if case_sensitive else cat.lower()
    ident_cmp = None if ident is None else (ident if case_sensitive else ident.lower())

    matched_refs: list[StrReference] = []
    for ref in all_refs:
        ref_cat = ref.category if case_sensitive else ref.category.lower()
        if ref_cat != cat_cmp:
            continue
        if ident_cmp is not None:
            ref_ident = ref.identifier if case_sensitive else ref.identifier.lower()
            if ref_ident != ident_cmp:
                continue
        matched_refs.append(ref)

    return StrTraceResult(
        key=display_key,
        definitions=defs,
        references=tuple(matched_refs),
    )
