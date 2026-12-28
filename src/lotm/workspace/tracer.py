"""
@file src/lotm/workspace/tracer.py
@brief Construct and .str localization key usage tracer across SAGE workspaces and overlays.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from lotm.game_ui import GameUiError, extract_apt_str_keys_from_file
from lotm.ini import (
    AstNode,
    ConstructFile,
    ConstructLevel,
    DefineNode,
    ScriptNode,
    StatementNode,
)
from lotm.lua import DEFAULT_LUA_VERSION, LuaDialectInput

from .index import (
    ConstructDefinition,
    StrDefinition,
    StrReference,
    UsageContext,
    WorkspaceIndex,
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
    WorkspaceEntry,
    WorkspaceInput,
    WorkspaceSource,
    _normalize_disk_key,
    _normalize_virtual_key,
    _report_progress,
)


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
    context : Literal["statement", "block_header", "define_value", "script", "map"]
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
        All usage reference sites across indexed ``.ini``/``.inc`` files,
        ``.apt``/``.const`` UI files, and optional binaries.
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
    include_archives: bool = True,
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
        include_archives=include_archives,
    )


def _discover_workspace_binaries(disk_root: Path) -> list[Path]:
    """Discover top-level `game.dat`, `*.exe`, and `*.dll` binaries in `disk_root`."""
    found: list[Path] = []
    for child in disk_root.iterdir():
        if not child.is_file():
            continue
        name_lower = child.name.lower()
        if name_lower == "game.dat" or child.suffix.lower() in (".exe", ".dll"):
            found.append(child.resolve())
    found.sort(key=lambda p: p.name.lower())
    return found


def _collect_binary_str_references(
    index: WorkspaceIndex,
    *,
    scan_binaries: bool,
    binary_paths: Sequence[str | os.PathLike[str]],
) -> list[StrReference]:
    """Scan opt-in unpacked binaries (`game.dat`/`.exe`/`.dll`) for `.str` localization keys."""
    if isinstance(binary_paths, (str, bytes, bytearray, os.PathLike)):
        raise TypeError(
            "binary_paths must be a sequence of path objects, not a single str, bytes, or PathLike."
        )

    targets: list[Path] = []
    seen_disk_keys: set[str] = set()

    def _add_target(path: Path) -> None:
        disk_key = _normalize_disk_key(path)
        if disk_key not in seen_disk_keys:
            seen_disk_keys.add(disk_key)
            targets.append(path)

    if scan_binaries and index.disk_root is not None:
        for discovered in _discover_workspace_binaries(index.disk_root):
            _add_target(discovered)

    for raw_path in binary_paths:
        raw_obj = Path(raw_path)
        if not raw_obj.is_absolute() and index.disk_root is not None:
            rel_candidate = (index.disk_root / raw_obj).resolve()
            candidate = rel_candidate if rel_candidate.is_file() else raw_obj.resolve()
        else:
            candidate = raw_obj.resolve()
        if not candidate.is_file():
            raise FileNotFoundError(f"Binary file not found: {candidate}")
        _add_target(candidate)

    if not targets:
        return []

    known_cats = index.known_str_categories
    results: list[StrReference] = []
    for bin_path in targets:
        if index.disk_root is not None:
            try:
                display_path = bin_path.relative_to(index.disk_root).as_posix()
            except ValueError:
                display_path = bin_path.as_posix()
        else:
            display_path = bin_path.as_posix()
        bin_entry = WorkspaceEntry(
            key=_normalize_virtual_key(display_path),
            path=display_path,
            extension=bin_path.suffix.lower(),
            disk_path=bin_path,
        )
        try:
            apt_refs = extract_apt_str_keys_from_file(bin_path, categories=known_cats)
        except GameUiError:
            continue
        seen_keys: set[str] = set()
        for apt_ref in apt_refs:
            key_lower = apt_ref.key.lower()
            if key_lower in seen_keys:
                continue
            seen_keys.add(key_lower)
            results.append(
                StrReference(
                    key=apt_ref.key,
                    category=apt_ref.category,
                    identifier=apt_ref.identifier,
                    source_entry=bin_entry,
                    context="binary",
                    text=apt_ref.source_text,
                )
            )
    return results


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
    include_ui: bool = True,
    include_maps: bool = True,
    scan_binaries: bool = False,
    binary_paths: Sequence[str | os.PathLike[str]] = (),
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
    include_ui : bool, default=True
        Whether to include ``.apt`` and ``.const`` UI references (``context="ui"``).
    include_maps : bool, default=True
        Whether to include ``.map`` localization key references (``context="map"``).
    scan_binaries : bool, default=False
        If True, also scan unpacked binaries (``game.dat``, ``*.exe``, ``*.dll``) in the
        workspace root for localization keys (``context="binary"``).
    binary_paths : Sequence[str | os.PathLike[str]], default=()
        Explicit binary file paths to scan for localization keys (``context="binary"``).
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

    if include_ui:
        results.extend(index.ui_str_references)

    if include_maps:
        results.extend(index.map_str_references)

    if scan_binaries or binary_paths:
        results.extend(
            _collect_binary_str_references(
                index,
                scan_binaries=scan_binaries,
                binary_paths=binary_paths,
            )
        )

    return results


def trace_construct_usage(
    source_or_index: WorkspaceInput | WorkspaceSource | WorkspaceIndex,
    name: str,
    *,
    block_class: str | None = None,
    case_sensitive: bool = False,
    include_scripts: bool = True,
    include_maps: bool = True,
    virtual_root: str | os.PathLike[str] | None = None,
    strict: bool = False,
    filter_pattern: str = "*",
    progress_callback: ProgressCallback | None = None,
    include_archives: bool = True,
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
    include_maps : bool, default=True
        Whether to include references extracted from ``.map`` files (``context="map"``).
    virtual_root : str | os.PathLike[str] | None, default=None
        Optional ``#include`` virtual root override when building a new index.
    strict : bool, default=False
        Whether to raise ``IniParseError`` on malformed files when building a new index.
    filter_pattern : str, default="*"
        Optional glob pattern restricting indexed files when building a new index.
    progress_callback : Callable[[WorkspaceProgress], bool | None] | None, default=None
        Optional progress/cancellation callback invoked during indexing and tracing.
    include_archives : bool, default=True
        When `source_or_index` is a directory containing ``.big`` archives, automatically mount them.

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
        include_archives=include_archives,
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

    if include_maps:
        target_cmp = trimmed if case_sensitive else trimmed.lower()
        map_entries_by_key = {e.key: e for e in index.map_entries}
        for map_key, map_ref_set in index.map_references.items():
            map_entry = map_entries_by_key[map_key]
            for category, values in (
                ("objects", map_ref_set.objects),
                ("audio_events", map_ref_set.audio_events),
                ("upgrades", map_ref_set.upgrades),
                ("sciences", map_ref_set.sciences),
                ("special_powers", map_ref_set.special_powers),
                ("terrain_textures", map_ref_set.terrain_textures),
            ):
                for val in values:
                    if (val if case_sensitive else val.lower()) == target_cmp:
                        refs.append(
                            ConstructReference(
                                name=val,
                                source_entry=map_entry,
                                context="map",
                                text=f"{category}:{val}",
                                property_key=category,
                                enclosing_construct=None,
                                block_path=(),
                                source_line=0,
                                source_end_line=0,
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
    include_ui: bool = True,
    include_maps: bool = True,
    scan_binaries: bool = False,
    binary_paths: Sequence[str | os.PathLike[str]] = (),
    virtual_root: str | os.PathLike[str] | None = None,
    strict: bool = False,
    filter_pattern: str = "*",
    progress_callback: ProgressCallback | None = None,
    include_archives: bool = True,
) -> StrTraceResult:
    """
    Trace where a ``.str`` localization key (e.g. ``"OBJECT:GondorAragorn"``) or category
    is defined and referenced across ``.ini``, ``.inc``, ``.apt``/``.const`` UI, ``.map`` files, and optional binaries.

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
    include_ui : bool, default=True
        Whether to include ``.apt`` and ``.const`` UI references (``context="ui"``).
    include_maps : bool, default=True
        Whether to include ``.map`` localization key references (``context="map"``).
    scan_binaries : bool, default=False
        If True, also scan workspace root binaries (``game.dat``, ``*.exe``, ``*.dll``).
    binary_paths : Sequence[str | os.PathLike[str]], default=()
        Optional explicit binary paths to scan for ``context="binary"`` references.
    virtual_root : str | os.PathLike[str] | None, default=None
        Optional ``#include`` virtual root override when building a new index.
    strict : bool, default=False
        Whether to raise ``IniParseError`` / ``StrError`` on malformed files when building a new index.
    filter_pattern : str, default="*"
        Optional glob pattern restricting indexed files when building a new index.
    progress_callback : Callable[[WorkspaceProgress], bool | None] | None, default=None
        Optional progress/cancellation callback invoked during indexing and tracing.
    include_archives : bool, default=True
        When `source_or_index` is a directory containing ``.big`` archives, automatically mount them.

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
        include_archives=include_archives,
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
        include_ui=include_ui,
        include_maps=include_maps,
        scan_binaries=scan_binaries,
        binary_paths=binary_paths,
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
