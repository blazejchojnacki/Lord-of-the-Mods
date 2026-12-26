"""
@file src/lotm/workspace/index.py
@brief Multi-file and BigOverlay indexer for SAGE INI/INC constructs, STR entries, and Lua scripts.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Literal, TypeAlias

from lotm._core import big as _big
from lotm.game_ui import GameUiError, extract_apt_str_keys
from lotm.ini import (
    SUPPORTED_EXTENSIONS as INI_EXTENSIONS,
)
from lotm.ini import (
    AstNode,
    ConstructFile,
    ConstructLevel,
    IniError,
    ScriptNode,
    parse_ini,
)
from lotm.lua import (
    DEFAULT_LUA_VERSION,
    LuaDialect,
    LuaDialectInput,
    LuaDocument,
    LuaError,
    SageApiParamKind,
    find_sage_api_function,
    parse_lua,
    parse_lua_script,
    resolve_dialect,
)
from lotm.lua import (
    SUPPORTED_EXTENSIONS as LUA_EXTENSIONS,
)
from lotm.map import MapError, MapReferenceSet
from lotm.map import extract_map_references as _extract_map_references
from lotm.strings import (
    SUPPORTED_EXTENSIONS as STR_EXTENSIONS,
)
from lotm.strings import (
    StrDocument,
    StrEntry,
    StrError,
    parse_str,
)

from .preprocessor import (
    FileIndexError,
    PreprocessorIndex,
    _format_block_label,
    _make_file_index_error,
)
from .sources import (
    MAP_EXTENSIONS,
    UI_EXTENSIONS,
    ProgressCallback,
    WorkspaceDocumentsReleasedError,
    WorkspaceEntry,
    WorkspaceInput,
    WorkspaceSource,
    _matches_glob,
    _normalize_virtual_key,
    _report_progress,
)

UsageContext: TypeAlias = Literal[
    "statement", "block_header", "define_value", "script", "ui", "map", "binary"
]

# Standard retail SAGE .str category prefixes used alongside workspace-defined categories
# so missing-reference tracing recognizes standard keys even when no .str file defines them yet.
_STANDARD_STR_CATEGORIES: frozenset[str] = frozenset(
    {
        "appdata",
        "apt",
        "audio",
        "award",
        "bannerui",
        "bonusround",
        "buddy",
        "cah",
        "campaign",
        "campaignname",
        "chat",
        "clan",
        "color",
        "controlbar",
        "cp",
        "createahero",
        "credits",
        "dialogevent",
        "dozer",
        "error",
        "fesl",
        "ftp",
        "ftperror",
        "gui",
        "hud",
        "ini",
        "keyboard",
        "label",
        "lan",
        "letter",
        "lw",
        "lwa",
        "lwscenario",
        "map",
        "maptransfer",
        "message",
        "motd",
        "mouse",
        "msg",
        "network",
        "number",
        "object",
        "qm",
        "radar",
        "rule",
        "science",
        "script",
        "side",
        "stat",
        "strategichud",
        "subtitle",
        "team",
        "thingtemplate",
        "time",
        "tooltip",
        "upgrade",
        "url",
        "value",
        "version",
        "wizard",
        "wol",
        "wotr",
        "wotrscript",
        "wotrtutorial",
    }
)


@dataclass(frozen=True)
class ConstructDefinition:
    """
    A parsed INI/INC block definition indexed across a workspace or archive overlay.

    Fields mirror ``lotm.ini.ConstructLevel`` (``property``, ``delimiter``, ``args``)
    paired with workspace provenance and exact source coordinates.

    Attributes
    ----------
    property : str
        Optional left-hand property prefix for structured value blocks (e.g. ``"Health"``),
        or ``""`` for standard blocks.
    delimiter : str
        Normalized block delimiter keyword with any trailing ``=`` stripped
        (e.g. ``"Object"``, ``"Weapon"``, ``"FXList"``, ``"Draw"``).
    args : tuple[str, ...]
        Header argument tokens (e.g. ``("GondorAragorn",)`` or
        ``("GondorBoromir", "GondorAragorn")``).
    source_entry : WorkspaceEntry
        Workspace or archive entry where this block is defined.
    block_path : tuple[str, ...]
        Enclosing ancestor block headers (empty tuple for top-level blocks).
    is_top_level : bool
        True when defined at file root in a ``start_level == 0`` document.
    source_line : int
        1-based opening line number of the block header (``0`` if unavailable).
    source_end_line : int
        1-based closing ``End`` line number of the block (``0`` if unavailable).
    node_path : tuple[int, ...]
        0-based child index path from ``ConstructFile.items`` to the ``ConstructLevel``.
    """

    property: str
    delimiter: str
    args: tuple[str, ...]
    source_entry: WorkspaceEntry
    block_path: tuple[str, ...] = ()
    is_top_level: bool = True
    source_line: int = 0
    source_end_line: int = 0
    node_path: tuple[int, ...] = ()


@dataclass(frozen=True)
class StrDefinition:
    """
    A localized ``.str`` entry definition indexed across a workspace or archive overlay.

    Attributes
    ----------
    key : str
        Canonical localization key (``"CATEGORY:Identifier"`` or bare ``"CATEGORY"``).
    category : str
        Localization category prefix (e.g. ``"OBJECT"``, ``"GUI"``, ``"TOOLTIP"``).
    identifier : str
        Localization identifier following ``:`` (empty string for bare categories).
    text : str | None
        Unquoted localized string value, or ``None`` if the entry has no text statement.
    source_entry : WorkspaceEntry
        Workspace or archive entry where this localization key is defined.
    source_line : int
        1-based opening line number of the ``.str`` entry (``0`` if unavailable).
    source_end_line : int
        1-based closing ``End`` line number of the ``.str`` entry (``0`` if unavailable).
    entry_index : int
        0-based index of the ``StrEntry`` inside ``StrDocument.entries`` (``-1`` if unavailable).
    """

    key: str
    category: str
    identifier: str
    text: str | None
    source_entry: WorkspaceEntry
    source_line: int = 0
    source_end_line: int = 0
    entry_index: int = -1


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
    context : Literal["statement", "block_header", "define_value", "script", "ui", "map", "binary"]
        Source context where the reference occurred.
    text : str
        Statement, block header, ``#define`` line, script line, UI string, or binary string.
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
class ScriptCallSite:
    """
    A Lua function call extracted from a standalone ``.lua`` file or INI ``BeginScript`` block.

    Attributes
    ----------
    callee : str
        Function identifier called (e.g. ``"CurDrawableSetTransitionAnimState"``).
    arg_count : int
        Number of positional arguments passed at the call site.
    string_args : tuple[tuple[int, str], ...]
        Ordered ``(arg_index, decoded_value)`` pairs for string literal arguments.
    source_entry : WorkspaceEntry
        Workspace or archive entry containing the call site.
    line : int
        1-based line number in ``source_entry``.
    column : int
        1-based column number of the call site.
    enclosing_construct : str | None
        Top-level enclosing INI construct header label, or ``None`` for standalone ``.lua``.
    block_path : tuple[str, ...]
        Enclosing ancestor INI block header labels (empty tuple for standalone ``.lua``).
    is_embedded : bool
        True when extracted from an INI ``BeginScript`` block, False for standalone ``.lua``.
    """

    callee: str
    arg_count: int
    string_args: tuple[tuple[int, str], ...]
    source_entry: WorkspaceEntry
    line: int
    column: int = 1
    enclosing_construct: str | None = None
    block_path: tuple[str, ...] = ()
    is_embedded: bool = False


@dataclass(frozen=True)
class SubObjectReference:
    """
    A SAGE W3D sub-object toggle extracted from Lua ``CurDrawable*SubObject*`` or
    ``Object*SubObject*`` calls for downstream ``.w3d`` hierarchy verification.

    Attributes
    ----------
    subobject_name : str
        Target W3D sub-object mesh or bone identifier (e.g. ``"FORGED_BLADE"``).
    callee : str
        SAGE engine Lua hook name (e.g. ``"CurDrawableShowSubObject"``).
    action : Literal["show", "hide"]
        Static direction inferred from the hook name (note: ``ObjectHideSubObjectPermanently``
        toggles visibility via its boolean 3rd argument at runtime).
    source_entry : WorkspaceEntry
        Workspace or archive entry containing the script call.
    line : int
        1-based line number in ``source_entry``.
    enclosing_construct : str | None
        Top-level enclosing INI construct header label, or ``None`` for standalone ``.lua``.
    block_path : tuple[str, ...]
        Enclosing ancestor INI block header labels.
    """

    subobject_name: str
    callee: str
    action: Literal["show", "hide"]
    source_entry: WorkspaceEntry
    line: int
    enclosing_construct: str | None = None
    block_path: tuple[str, ...] = ()


def _extract_script_calls_and_subobjects(
    lua_doc: LuaDocument,
    entry: WorkspaceEntry,
    *,
    base_line: int,
    enclosing_construct: str | None,
    block_path: tuple[str, ...],
    is_embedded: bool,
    calls_out: list[ScriptCallSite],
    subobjects_out: list[SubObjectReference],
) -> None:
    """Append `ScriptCallSite` and `SubObjectReference` records extracted from `lua_doc`."""
    for call in lua_doc.calls:
        str_args = tuple((sa.arg_index, sa.value) for sa in call.string_args)
        call_line = base_line + call.line
        calls_out.append(
            ScriptCallSite(
                callee=call.callee,
                arg_count=call.arg_count,
                string_args=str_args,
                source_entry=entry,
                line=call_line,
                column=call.column,
                enclosing_construct=enclosing_construct,
                block_path=block_path,
                is_embedded=is_embedded,
            )
        )
        spec = find_sage_api_function(call.callee)
        if spec is not None and spec.primary_param_kind == SageApiParamKind.SubObject:
            arg_val = next(
                (val for idx, val in str_args if idx == spec.primary_param_index),
                None,
            )
            if arg_val:
                action: Literal["show", "hide"] = (
                    "hide" if "hide" in call.callee.lower() else "show"
                )
                subobjects_out.append(
                    SubObjectReference(
                        subobject_name=arg_val,
                        callee=call.callee,
                        action=action,
                        source_entry=entry,
                        line=call_line,
                        enclosing_construct=enclosing_construct,
                        block_path=block_path,
                    )
                )


def _normalize_block_class(raw_class: str) -> str:
    """Strip surrounding whitespace and any trailing `=` from a block class string."""
    cleaned = raw_class.strip()
    if cleaned.endswith("="):
        cleaned = cleaned[:-1].rstrip()
    return cleaned


def _primary_construct_name(defn: ConstructDefinition) -> str:
    """Return the stripped primary argument (`args[0]`) for `defn`, or `""`."""
    return defn.args[0].strip() if defn.args else ""


def _extract_ini_constructs_and_scripts(
    doc: ConstructFile,
    entry: WorkspaceEntry,
    *,
    strict: bool,
    lua_dialect: LuaDialect,
    constructs_out: list[ConstructDefinition],
    calls_out: list[ScriptCallSite],
    subobjects_out: list[SubObjectReference],
    errors_out: list[FileIndexError],
) -> None:
    """Iteratively walk `doc` to populate construct definitions and embedded Lua calls."""
    doc_is_root = doc.start_level == 0
    stack: list[tuple[AstNode, tuple[str, ...], tuple[int, ...]]] = [
        (item, (), (idx,)) for idx, item in reversed(list(enumerate(doc.items)))
    ]
    while stack:
        node, block_path, node_path = stack.pop()
        if isinstance(node, ConstructLevel):
            norm_delimiter = _normalize_block_class(node.delimiter)
            constructs_out.append(
                ConstructDefinition(
                    property=node.property,
                    delimiter=norm_delimiter,
                    args=tuple(node.args),
                    source_entry=entry,
                    block_path=block_path,
                    is_top_level=doc_is_root and len(block_path) == 0,
                    source_line=node.source_line,
                    source_end_line=node.source_end_line,
                    node_path=node_path,
                )
            )
            child_path = (*block_path, _format_block_label(node))
            for child_idx, child in reversed(list(enumerate(node.items))):
                stack.append((child, child_path, (*node_path, child_idx)))
        elif isinstance(node, ScriptNode):
            body = "\n".join(node.content)
            if not body.strip():
                continue
            enclosing = block_path[0] if block_path else None
            try:
                script_doc = parse_lua_script(
                    body,
                    source_name=entry.path,
                    strict=strict,
                    allow_ini_comments=True,
                    dialect=lua_dialect,
                )
            except LuaError as exc:
                if strict:
                    raise
                errors_out.append(_make_file_index_error(entry, str(exc)))
                continue
            _extract_script_calls_and_subobjects(
                script_doc,
                entry,
                base_line=node.source_line,
                enclosing_construct=enclosing,
                block_path=block_path,
                is_embedded=True,
                calls_out=calls_out,
                subobjects_out=subobjects_out,
            )


def _extract_str_definitions(
    str_doc: StrDocument,
    entry: WorkspaceEntry,
    defs_out: list[StrDefinition],
) -> None:
    """Append `StrDefinition` records with exact line/index coordinates from `str_doc`."""
    for entry_idx, item in enumerate(str_doc.entries):
        if isinstance(item, StrEntry):
            cat = item.category.strip()
            ident = item.identifier.strip()
            full_key = f"{cat}:{ident}" if ident else cat
            defs_out.append(
                StrDefinition(
                    key=full_key,
                    category=cat,
                    identifier=ident,
                    text=item.get_text(),
                    source_entry=entry,
                    source_line=item.source_line,
                    source_end_line=item.source_end_line,
                    entry_index=entry_idx,
                )
            )


def _map_str_refs_from_set(
    entry: WorkspaceEntry,
    refs: MapReferenceSet,
) -> list[StrReference]:
    """Convert ``CATEGORY:Identifier`` keys from a ``MapReferenceSet`` to ``StrReference`` items."""
    out: list[StrReference] = []
    for raw_key in refs.string_keys:
        cat, sep, ident = raw_key.partition(":")
        if sep and cat and ident:
            out.append(
                StrReference(
                    key=raw_key,
                    category=cat,
                    identifier=ident,
                    source_entry=entry,
                    context="map",
                    text=raw_key,
                )
            )
    return out


class WorkspaceIndex:
    """
    Reusable multi-file and ``BigOverlay`` index covering INI constructs, ``#include``/``#define``
    directives, ``.str`` localization entries, standalone or embedded Lua scripts, UI files,
    and ``.map`` asset/localization references.

    Parses each ``.ini``, ``.inc``, ``.str``, ``.lua``, ``.apt``/``.const``, and ``.map`` file
    once via ``WorkspaceSource`` (zero-copy memory mapping on disk and Buffer Protocol ingestion
    on ``.big`` payloads) and retains the resulting ASTs/reference sets handle-free for repeated
    queries and cross-reference tracing.

    Examples
    --------
    >>> idx = WorkspaceIndex.from_source("mod_workspace")  # doctest: +SKIP
    >>> weapons = idx.find_constructs_by_class("Weapon")  # doctest: +SKIP
    """

    def __init__(
        self,
        *,
        entries: list[WorkspaceEntry],
        scoped_entries: list[WorkspaceEntry] | None = None,
        preprocessor: PreprocessorIndex,
        str_documents: dict[str, StrDocument],
        constructs: list[ConstructDefinition],
        str_definitions: list[StrDefinition],
        parse_errors: list[FileIndexError],
        lua_documents: dict[str, LuaDocument] | None = None,
        script_calls: list[ScriptCallSite] | None = None,
        subobject_references: list[SubObjectReference] | None = None,
        lua_dialect: LuaDialect = LuaDialect.Lua40,
        filter_pattern: str = "*",
        strict: bool = False,
        retain_documents: bool = True,
        disk_root: Path | None = None,
        ui_entries: list[WorkspaceEntry] | None = None,
        ui_str_references: list[StrReference] | None = None,
        map_entries: list[WorkspaceEntry] | None = None,
        map_references: dict[str, MapReferenceSet] | None = None,
        map_str_references: list[StrReference] | None = None,
    ) -> None:
        self._entries = tuple(entries)
        self._scoped_entries = (
            tuple(entries) if scoped_entries is None else tuple(scoped_entries)
        )
        self._entries_by_key = {entry.key: entry for entry in entries}
        self._ui_entries = () if ui_entries is None else tuple(ui_entries)
        self._ui_entries_by_key = {entry.key: entry for entry in self._ui_entries}
        self._ui_str_references = (
            () if ui_str_references is None else tuple(ui_str_references)
        )
        self._map_entries = () if map_entries is None else tuple(map_entries)
        self._map_entries_by_key = {entry.key: entry for entry in self._map_entries}
        self._map_references: dict[str, MapReferenceSet] = (
            {} if map_references is None else dict(map_references)
        )
        self._map_str_references = (
            () if map_str_references is None else tuple(map_str_references)
        )
        self._disk_root = disk_root
        self._preprocessor = preprocessor
        self._str_documents = str_documents
        self._lua_documents = {} if lua_documents is None else lua_documents
        self._constructs = tuple(constructs)
        self._str_definitions = tuple(str_definitions)
        self._script_calls = () if script_calls is None else tuple(script_calls)
        self._subobject_references = (
            () if subobject_references is None else tuple(subobject_references)
        )
        self._lua_dialect = lua_dialect
        self._filter_pattern = filter_pattern
        self._strict = strict
        self._documents_released = False
        self._parse_errors = tuple(parse_errors)
        self._rebuild_construct_maps()
        self._rebuild_str_maps()

        if not retain_documents:
            self.release_documents()

    def _rebuild_construct_maps(self) -> None:
        """Rebuild construct lookup maps from `_constructs`."""
        by_name: dict[str, list[ConstructDefinition]] = defaultdict(list)
        by_class: dict[str, list[ConstructDefinition]] = defaultdict(list)
        for defn in self._constructs:
            primary = _primary_construct_name(defn)
            if primary:
                by_name[primary.lower()].append(defn)
            if defn.delimiter:
                by_class[defn.delimiter.lower()].append(defn)
        self._constructs_by_name = dict(by_name)
        self._constructs_by_class = dict(by_class)

    def _rebuild_str_maps(self) -> None:
        """Rebuild `.str` lookup maps and known category set from `_str_definitions`."""
        str_by_key: dict[str, list[StrDefinition]] = defaultdict(list)
        str_by_cat: dict[str, list[StrDefinition]] = defaultdict(list)
        extra_cats: set[str] = set()
        for str_def in self._str_definitions:
            str_by_key[str_def.key.lower()].append(str_def)
            cat_lower = str_def.category.lower()
            str_by_cat[cat_lower].append(str_def)
            if cat_lower:
                extra_cats.add(cat_lower)
        self._str_by_key = dict(str_by_key)
        self._str_by_category = dict(str_by_cat)
        self._known_str_categories = _STANDARD_STR_CATEGORIES | frozenset(extra_cats)

    @classmethod
    def from_source(
        cls,
        source: WorkspaceInput | WorkspaceSource,
        *,
        virtual_root: str | os.PathLike[str] | None = None,
        strict: bool = False,
        filter_pattern: str = "*",
        lua_dialect: LuaDialectInput = DEFAULT_LUA_VERSION,
        progress_callback: ProgressCallback | None = None,
        retain_documents: bool = True,
        include_archives: bool = True,
    ) -> WorkspaceIndex:
        """
        Build a ``WorkspaceIndex`` across all matching ``.ini``, ``.inc``, ``.str``, ``.lua``, and UI files.

        Parameters
        ----------
        source : WorkspaceInput | WorkspaceSource
            Directory path, ``.big`` path, open ``BigArchive``/``BigOverlay``, sequence of
            ``.big`` paths, or an open ``WorkspaceSource``.
        virtual_root : str | os.PathLike[str] | None, default=None
            Optional ``#include`` virtual root override (ignored when `source` is already
            a ``WorkspaceSource``).
        strict : bool, default=False
            If True, raises ``IniParseError`` / ``StrError`` / ``LuaError`` / ``GameUiError`` / ``MapError``
            on the first malformed file. If False, records diagnostics in ``parse_errors`` and
            continues indexing.
        filter_pattern : str, default="*"
            Optional glob pattern restricting which entries are indexed.
        lua_dialect : LuaDialect | str, default="4.0"
            Target Lua version profile used for standalone ``.lua`` files and embedded ``BeginScript`` blocks.
        progress_callback : Callable[[WorkspaceProgress], bool | None] | None, default=None
            Optional progress/cancellation callback invoked per indexed file.
        retain_documents : bool, default=True
            If False, releases parsed AST documents after indexing while retaining lookup tables.
        include_archives : bool, default=True
            When `source` is a directory containing ``.big`` archives, automatically mount them.

        Returns
        -------
        WorkspaceIndex
            Populated cross-file workspace index.
        """
        resolved_dialect = resolve_dialect(lua_dialect)
        if isinstance(source, WorkspaceSource):
            return cls._build_from_open_source(
                source,
                strict=strict,
                filter_pattern=filter_pattern,
                lua_dialect=resolved_dialect,
                progress_callback=progress_callback,
                retain_documents=retain_documents,
            )
        with WorkspaceSource(
            source,
            virtual_root=virtual_root,
            include_archives=include_archives,
        ) as ws:
            return cls._build_from_open_source(
                ws,
                strict=strict,
                filter_pattern=filter_pattern,
                lua_dialect=resolved_dialect,
                progress_callback=progress_callback,
                retain_documents=retain_documents,
            )

    @classmethod
    def _build_from_open_source(
        cls,
        ws: WorkspaceSource,
        *,
        strict: bool,
        filter_pattern: str,
        lua_dialect: LuaDialect,
        progress_callback: ProgressCallback | None = None,
        retain_documents: bool = True,
    ) -> WorkspaceIndex:
        """Index INI/INC constructs, STR entries, Lua scripts, and UI `.apt`/`.const` keys in one pass."""
        scoped_entries = ws.list_entries(filter_pattern=filter_pattern)
        ini_entries = ws.list_entries(
            extensions=INI_EXTENSIONS, filter_pattern=filter_pattern
        )
        str_entries = ws.list_entries(
            extensions=STR_EXTENSIONS, filter_pattern=filter_pattern
        )
        lua_entries = ws.list_entries(
            extensions=LUA_EXTENSIONS, filter_pattern=filter_pattern
        )
        ui_entries = ws.list_ui_entries(filter_pattern=filter_pattern)
        map_entries = ws.list_map_entries(filter_pattern=filter_pattern)
        total_files = (
            len(ini_entries)
            + len(str_entries)
            + len(lua_entries)
            + len(ui_entries)
            + len(map_entries)
        )

        preprocessor = PreprocessorIndex._build_from_open_source(
            ws,
            strict=strict,
            filter_pattern=filter_pattern,
            progress_callback=progress_callback,
            progress_total=total_files,
            progress_offset=0,
        )
        entries_by_key = {entry.key: entry for entry in ws.entries}

        constructs: list[ConstructDefinition] = []
        script_calls: list[ScriptCallSite] = []
        subobject_references: list[SubObjectReference] = []
        parse_errors: list[FileIndexError] = list(preprocessor.parse_errors)

        for entry_key, doc in preprocessor.documents.items():
            entry = entries_by_key[entry_key]
            _extract_ini_constructs_and_scripts(
                doc,
                entry,
                strict=strict,
                lua_dialect=lua_dialect,
                constructs_out=constructs,
                calls_out=script_calls,
                subobjects_out=subobject_references,
                errors_out=parse_errors,
            )

        if not retain_documents:
            preprocessor._release_documents()

        processed = len(ini_entries)
        str_documents: dict[str, StrDocument] = {}
        str_definitions: list[StrDefinition] = []

        for str_entry_meta in str_entries:
            processed += 1
            try:
                str_doc = ws.parse_str(str_entry_meta, strict=strict)
            except StrError as exc:
                if strict:
                    raise
                parse_errors.append(_make_file_index_error(str_entry_meta, str(exc)))
                _report_progress(
                    progress_callback,
                    current_file=str_entry_meta.path,
                    files_processed=processed,
                    total_files=total_files,
                    phase="indexing",
                )
                continue

            if retain_documents:
                str_documents[str_entry_meta.key] = str_doc
            for err in str_doc.errors:
                parse_errors.append(_make_file_index_error(str_entry_meta, err))
            _extract_str_definitions(str_doc, str_entry_meta, str_definitions)
            _report_progress(
                progress_callback,
                current_file=str_entry_meta.path,
                files_processed=processed,
                total_files=total_files,
                phase="indexing",
            )

        lua_documents: dict[str, LuaDocument] = {}
        for lua_entry_meta in lua_entries:
            processed += 1
            try:
                lua_doc = ws.parse_lua(
                    lua_entry_meta, strict=strict, dialect=lua_dialect
                )
            except LuaError as exc:
                if strict:
                    raise
                parse_errors.append(_make_file_index_error(lua_entry_meta, str(exc)))
                _report_progress(
                    progress_callback,
                    current_file=lua_entry_meta.path,
                    files_processed=processed,
                    total_files=total_files,
                    phase="indexing",
                )
                continue

            if retain_documents:
                lua_documents[lua_entry_meta.key] = lua_doc
            _extract_script_calls_and_subobjects(
                lua_doc,
                lua_entry_meta,
                base_line=0,
                enclosing_construct=None,
                block_path=(),
                is_embedded=False,
                calls_out=script_calls,
                subobjects_out=subobject_references,
            )
            _report_progress(
                progress_callback,
                current_file=lua_entry_meta.path,
                files_processed=processed,
                total_files=total_files,
                phase="indexing",
            )

        known_cats = _STANDARD_STR_CATEGORIES | frozenset(
            d.category.lower() for d in str_definitions if d.category
        )
        ui_str_references: list[StrReference] = []
        for ui_entry_meta in ui_entries:
            processed += 1
            try:
                apt_refs = ws.extract_ui_str_keys(ui_entry_meta, categories=known_cats)
            except (GameUiError, _big.BigArchiveError, OSError) as exc:
                if strict:
                    raise
                parse_errors.append(_make_file_index_error(ui_entry_meta, str(exc)))
                _report_progress(
                    progress_callback,
                    current_file=ui_entry_meta.path,
                    files_processed=processed,
                    total_files=total_files,
                    phase="indexing",
                )
                continue

            for apt_ref in apt_refs:
                ui_str_references.append(
                    StrReference(
                        key=apt_ref.key,
                        category=apt_ref.category,
                        identifier=apt_ref.identifier,
                        source_entry=ui_entry_meta,
                        context="ui",
                        text=apt_ref.source_text,
                    )
                )
            _report_progress(
                progress_callback,
                current_file=ui_entry_meta.path,
                files_processed=processed,
                total_files=total_files,
                phase="indexing",
            )

        map_references: dict[str, MapReferenceSet] = {}
        map_str_references: list[StrReference] = []
        for map_entry_meta in map_entries:
            processed += 1
            try:
                refs = ws.extract_map_references(map_entry_meta)
            except (MapError, _big.BigArchiveError, OSError) as exc:
                if strict:
                    raise
                parse_errors.append(_make_file_index_error(map_entry_meta, str(exc)))
                _report_progress(
                    progress_callback,
                    current_file=map_entry_meta.path,
                    files_processed=processed,
                    total_files=total_files,
                    phase="indexing",
                )
                continue

            map_references[map_entry_meta.key] = refs
            map_str_references.extend(_map_str_refs_from_set(map_entry_meta, refs))
            _report_progress(
                progress_callback,
                current_file=map_entry_meta.path,
                files_processed=processed,
                total_files=total_files,
                phase="indexing",
            )

        return cls(
            entries=list(ws.entries),
            scoped_entries=scoped_entries,
            preprocessor=preprocessor,
            str_documents=str_documents,
            constructs=constructs,
            str_definitions=str_definitions,
            parse_errors=parse_errors,
            lua_documents=lua_documents,
            script_calls=script_calls,
            subobject_references=subobject_references,
            lua_dialect=lua_dialect,
            filter_pattern=filter_pattern,
            strict=strict,
            retain_documents=retain_documents,
            disk_root=ws._disk_root,
            ui_entries=list(ws.ui_entries),
            ui_str_references=ui_str_references,
            map_entries=list(ws.map_entries),
            map_references=map_references,
            map_str_references=map_str_references,
        )

    @property
    def entries(self) -> tuple[WorkspaceEntry, ...]:
        """Return all discovered workspace entries in deterministic sorted order."""
        return self._entries

    @property
    def ui_entries(self) -> tuple[WorkspaceEntry, ...]:
        """Return all discovered ``.apt`` and ``.const`` UI entries in deterministic order."""
        return self._ui_entries

    @property
    def ui_str_references(self) -> tuple[StrReference, ...]:
        """Return all ``CATEGORY:Identifier`` references extracted from ``.apt`` / ``.const`` UI files."""
        return self._ui_str_references

    @property
    def map_entries(self) -> tuple[WorkspaceEntry, ...]:
        """Return all discovered ``.map`` entries in deterministic sorted order."""
        return self._map_entries

    @property
    def map_references(self) -> Mapping[str, MapReferenceSet]:
        """Return a read-only mapping of normalized ``.map`` entry keys to extracted references."""
        return MappingProxyType(self._map_references)

    @property
    def map_str_references(self) -> tuple[StrReference, ...]:
        """Return all ``CATEGORY:Identifier`` references extracted from ``.map`` scripts."""
        return self._map_str_references

    @property
    def disk_root(self) -> Path | None:
        """Return the resolved backing disk workspace directory, or ``None`` for archive-only sources."""
        return self._disk_root

    @property
    def scoped_entries(self) -> tuple[WorkspaceEntry, ...]:
        """Return workspace entries matching the active ``filter_pattern`` in deterministic order."""
        return self._scoped_entries

    @property
    def preprocessor(self) -> PreprocessorIndex:
        """Return the underlying ``PreprocessorIndex`` for ``#include`` and ``#define`` queries."""
        return self._preprocessor

    @property
    def ini_documents(self) -> Mapping[str, ConstructFile]:
        """Return a read-only mapping of normalized entry keys to parsed ``ConstructFile`` ASTs."""
        return self._preprocessor.documents

    @property
    def str_documents(self) -> Mapping[str, StrDocument]:
        """Return a read-only mapping of normalized entry keys to parsed ``StrDocument`` ASTs."""
        return MappingProxyType(self._str_documents)

    @property
    def lua_documents(self) -> Mapping[str, LuaDocument]:
        """Return a read-only mapping of normalized entry keys to parsed ``LuaDocument`` instances."""
        return MappingProxyType(self._lua_documents)

    @property
    def constructs(self) -> tuple[ConstructDefinition, ...]:
        """Return all indexed INI/INC block definitions."""
        return self._constructs

    @property
    def str_definitions(self) -> tuple[StrDefinition, ...]:
        """Return all indexed ``.str`` localization definitions."""
        return self._str_definitions

    @property
    def script_calls(self) -> tuple[ScriptCallSite, ...]:
        """Return all extracted Lua call sites across standalone ``.lua`` files and ``BeginScript`` blocks."""
        return self._script_calls

    @property
    def subobject_references(self) -> tuple[SubObjectReference, ...]:
        """Return all extracted SAGE W3D sub-object show/hide targets from Lua scripts."""
        return self._subobject_references

    @property
    def lua_dialect(self) -> LuaDialect:
        """Return the resolved Lua dialect profile used when indexing scripts."""
        return self._lua_dialect

    @property
    def parse_errors(self) -> tuple[FileIndexError, ...]:
        """Return all non-fatal parse errors recorded across ``.ini``, ``.inc``, ``.str``, ``.lua``, ``.apt``, ``.const``, and ``.map`` files."""
        return self._parse_errors

    @property
    def known_str_categories(self) -> frozenset[str]:
        """Return lowercase standard SAGE and workspace-defined ``.str`` category names."""
        return self._known_str_categories

    @property
    def filter_pattern(self) -> str:
        """Return the glob pattern used when constructing this index."""
        return self._filter_pattern

    @property
    def documents_released(self) -> bool:
        """Return True if parsed AST documents have been released to reclaim memory."""
        return self._documents_released

    def release_documents(self) -> None:
        """
        Release retained ``ConstructFile``, ``StrDocument``, and ``LuaDocument`` ASTs to free memory.

        Lookup tables (``constructs``, ``str_definitions``, ``script_calls``,
        ``subobject_references``, ``preprocessor.includes``, and ``preprocessor.defines``)
        remain queryable after release, while incremental edits (``update_entry()``) and
        AST-scanning operations raise ``WorkspaceDocumentsReleasedError``.
        """
        self._preprocessor._release_documents()
        self._str_documents.clear()
        self._lua_documents.clear()
        self._documents_released = True

    def update_entry(self, key: str, raw_bytes: bytes) -> None:
        """
        Incrementally re-parse and update a single entry in place without re-indexing the workspace.

        Parameters
        ----------
        key : str
            Virtual or workspace-relative path of the entry to update or insert.
        raw_bytes : bytes
            New raw file payload for `key`.

        Raises
        ------
        WorkspaceDocumentsReleasedError
            If AST documents were released via ``release_documents()`` or ``retain_documents=False``.
        ValueError
            If `key` is empty or does not have a supported workspace extension.
        """
        if self._documents_released:
            raise WorkspaceDocumentsReleasedError(
                "Cannot update entry after documents have been released."
            )

        norm_key = _normalize_virtual_key(key)
        if not norm_key:
            raise ValueError("Entry key cannot be empty.")

        display_path = key.replace("\\", "/").lstrip("/")
        ext = Path(display_path).suffix.lower()
        if ext in UI_EXTENSIONS:
            existing_ui = self._ui_entries_by_key.get(norm_key)
            ui_entry = (
                existing_ui
                if existing_ui is not None
                else WorkspaceEntry(key=norm_key, path=display_path, extension=ext)
            )
            ui_errors: list[FileIndexError] = []
            extracted_ui_refs: list[StrReference] = []
            try:
                apt_refs = extract_apt_str_keys(
                    raw_bytes, categories=self._known_str_categories
                )
            except GameUiError as exc:
                if self._strict:
                    raise
                ui_errors.append(_make_file_index_error(ui_entry, str(exc)))
            else:
                for apt_ref in apt_refs:
                    extracted_ui_refs.append(
                        StrReference(
                            key=apt_ref.key,
                            category=apt_ref.category,
                            identifier=apt_ref.identifier,
                            source_entry=ui_entry,
                            context="ui",
                            text=apt_ref.source_text,
                        )
                    )

            if existing_ui is None:
                self._ui_entries_by_key[norm_key] = ui_entry
                self._ui_entries = tuple(
                    sorted((*self._ui_entries, ui_entry), key=lambda e: e.key)
                )
            remaining_errors = [
                err for err in self._parse_errors if err.entry.key != norm_key
            ]
            remaining_errors.extend(ui_errors)
            new_ui_refs = [
                r for r in self._ui_str_references if r.source_entry.key != norm_key
            ]
            new_ui_refs.extend(extracted_ui_refs)
            self._ui_str_references = tuple(
                sorted(new_ui_refs, key=lambda r: r.source_entry.key)
            )
            self._parse_errors = tuple(
                sorted(remaining_errors, key=lambda e: e.entry.key)
            )
            return

        if ext in MAP_EXTENSIONS:
            existing_map = self._map_entries_by_key.get(norm_key)
            map_entry = (
                existing_map
                if existing_map is not None
                else WorkspaceEntry(key=norm_key, path=display_path, extension=ext)
            )
            map_errors: list[FileIndexError] = []
            extracted_map_refs: list[StrReference] = []
            try:
                refs = _extract_map_references(raw_bytes)
            except MapError as exc:
                if self._strict:
                    raise
                map_errors.append(_make_file_index_error(map_entry, str(exc)))
                self._map_references.pop(norm_key, None)
            else:
                self._map_references[norm_key] = refs
                extracted_map_refs = _map_str_refs_from_set(map_entry, refs)

            if existing_map is None:
                self._map_entries_by_key[norm_key] = map_entry
                self._map_entries = tuple(
                    sorted((*self._map_entries, map_entry), key=lambda e: e.key)
                )
            remaining_errors = [
                err for err in self._parse_errors if err.entry.key != norm_key
            ]
            remaining_errors.extend(map_errors)
            new_map_refs = [
                r for r in self._map_str_references if r.source_entry.key != norm_key
            ]
            new_map_refs.extend(extracted_map_refs)
            self._map_str_references = tuple(
                sorted(new_map_refs, key=lambda r: r.source_entry.key)
            )
            self._parse_errors = tuple(
                sorted(remaining_errors, key=lambda e: e.entry.key)
            )
            return

        existing = self._entries_by_key.get(norm_key)
        if existing is not None:
            entry = existing
        else:
            entry = WorkspaceEntry(key=norm_key, path=display_path, extension=ext)

        if entry.extension not in (*INI_EXTENSIONS, *STR_EXTENSIONS, *LUA_EXTENSIONS):
            raise ValueError(
                f"Unsupported workspace entry extension for '{key}': {entry.extension or '<none>'}"
            )

        def _commit_new_entry() -> None:
            if existing is None:
                self._entries_by_key[norm_key] = entry
                self._entries = tuple(
                    sorted((*self._entries, entry), key=lambda e: e.key)
                )
                if _matches_glob(entry.path, self._filter_pattern):
                    self._scoped_entries = tuple(
                        sorted((*self._scoped_entries, entry), key=lambda e: e.key)
                    )
                self._preprocessor._register_entry(entry)

        remaining_errors = [
            err for err in self._parse_errors if err.entry.key != norm_key
        ]

        if entry.extension in INI_EXTENSIONS:
            entry_errors: list[FileIndexError] = []
            ini_doc: ConstructFile | None = None
            try:
                ini_doc = parse_ini(
                    entry.path, strict=self._strict, file_content=raw_bytes
                )
            except IniError as exc:
                if self._strict:
                    raise
                entry_errors.append(_make_file_index_error(entry, str(exc)))

            extracted_constructs: list[ConstructDefinition] = []
            extracted_calls: list[ScriptCallSite] = []
            extracted_subobjects: list[SubObjectReference] = []
            script_errors: list[FileIndexError] = []
            if ini_doc is not None:
                for err in ini_doc.errors:
                    entry_errors.append(_make_file_index_error(entry, err))
                _extract_ini_constructs_and_scripts(
                    ini_doc,
                    entry,
                    strict=self._strict,
                    lua_dialect=self._lua_dialect,
                    constructs_out=extracted_constructs,
                    calls_out=extracted_calls,
                    subobjects_out=extracted_subobjects,
                    errors_out=script_errors,
                )

            # Commit only after parsing and embedded script extraction complete cleanly.
            _commit_new_entry()
            self._preprocessor._update_ini_document(entry, ini_doc, entry_errors)

            new_constructs = [
                c for c in self._constructs if c.source_entry.key != norm_key
            ]
            new_constructs.extend(extracted_constructs)
            new_calls = [
                c for c in self._script_calls if c.source_entry.key != norm_key
            ]
            new_calls.extend(extracted_calls)
            new_subobjects = [
                s for s in self._subobject_references if s.source_entry.key != norm_key
            ]
            new_subobjects.extend(extracted_subobjects)
            remaining_errors.extend(entry_errors)
            remaining_errors.extend(script_errors)

            self._constructs = tuple(
                sorted(new_constructs, key=lambda c: c.source_entry.key)
            )
            self._script_calls = tuple(
                sorted(new_calls, key=lambda c: c.source_entry.key)
            )
            self._subobject_references = tuple(
                sorted(new_subobjects, key=lambda s: s.source_entry.key)
            )
            self._parse_errors = tuple(
                sorted(remaining_errors, key=lambda e: e.entry.key)
            )
            self._rebuild_construct_maps()
            return

        if entry.extension in STR_EXTENSIONS:
            entry_errors = []
            str_doc: StrDocument | None = None
            try:
                str_doc = parse_str(
                    entry.path, strict=self._strict, file_content=raw_bytes
                )
            except StrError as exc:
                if self._strict:
                    raise
                entry_errors.append(_make_file_index_error(entry, str(exc)))

            extracted_str_defs: list[StrDefinition] = []
            if str_doc is not None:
                for err in str_doc.errors:
                    entry_errors.append(_make_file_index_error(entry, err))
                _extract_str_definitions(str_doc, entry, extracted_str_defs)

            _commit_new_entry()
            if str_doc is not None:
                is_new_str = norm_key not in self._str_documents
                self._str_documents[norm_key] = str_doc
                if is_new_str:
                    self._str_documents = dict(sorted(self._str_documents.items()))
            else:
                self._str_documents.pop(norm_key, None)

            new_str_defs = [
                d for d in self._str_definitions if d.source_entry.key != norm_key
            ]
            new_str_defs.extend(extracted_str_defs)
            remaining_errors.extend(entry_errors)

            self._str_definitions = tuple(
                sorted(new_str_defs, key=lambda d: d.source_entry.key)
            )
            self._parse_errors = tuple(
                sorted(remaining_errors, key=lambda e: e.entry.key)
            )
            self._rebuild_str_maps()
            return

        entry_errors = []
        lua_doc: LuaDocument | None = None
        try:
            lua_doc = parse_lua(
                entry.path,
                strict=self._strict,
                file_content=raw_bytes,
                dialect=self._lua_dialect,
            )
        except LuaError as exc:
            if self._strict:
                raise
            entry_errors.append(_make_file_index_error(entry, str(exc)))

        extracted_calls = []
        extracted_subobjects = []
        if lua_doc is not None:
            _extract_script_calls_and_subobjects(
                lua_doc,
                entry,
                base_line=0,
                enclosing_construct=None,
                block_path=(),
                is_embedded=False,
                calls_out=extracted_calls,
                subobjects_out=extracted_subobjects,
            )

        _commit_new_entry()
        if lua_doc is not None:
            is_new_lua = norm_key not in self._lua_documents
            self._lua_documents[norm_key] = lua_doc
            if is_new_lua:
                self._lua_documents = dict(sorted(self._lua_documents.items()))
        else:
            self._lua_documents.pop(norm_key, None)

        new_calls = [c for c in self._script_calls if c.source_entry.key != norm_key]
        new_calls.extend(extracted_calls)
        new_subobjects = [
            s for s in self._subobject_references if s.source_entry.key != norm_key
        ]
        new_subobjects.extend(extracted_subobjects)
        remaining_errors.extend(entry_errors)

        self._script_calls = tuple(sorted(new_calls, key=lambda c: c.source_entry.key))
        self._subobject_references = tuple(
            sorted(new_subobjects, key=lambda s: s.source_entry.key)
        )
        self._parse_errors = tuple(sorted(remaining_errors, key=lambda e: e.entry.key))

    def get_entry(self, key: str) -> WorkspaceEntry | None:
        """Return the ``WorkspaceEntry`` for normalized `key`, or ``None`` if absent."""
        return self._entries_by_key.get(_normalize_virtual_key(key))

    def find_construct_definitions(
        self,
        name: str,
        *,
        block_class: str | None = None,
        top_level_only: bool = True,
        case_sensitive: bool = False,
    ) -> list[ConstructDefinition]:
        """
        Return all indexed construct definitions matching `name` and optional `block_class`.

        Parameters
        ----------
        name : str
            Construct symbol name to search for (e.g. ``"GondorSword"`` or ``"FX_Explosion"``).
        block_class : str | None, default=None
            Optional construct class filter (e.g. ``"Weapon"``, ``"Object"``, ``"FXList"``).
        top_level_only : bool, default=True
            If True, returns only top-level file definitions (``is_top_level=True``).
        case_sensitive : bool, default=False
            Whether `name` matching is case-sensitive.

        Returns
        -------
        list[ConstructDefinition]
            Matching construct definitions in deterministic file order.
        """
        trimmed = name.strip()
        if not trimmed:
            return []

        norm_cls = (
            _normalize_block_class(block_class).lower()
            if block_class is not None
            else None
        )
        results: list[ConstructDefinition] = []
        for defn in self._constructs_by_name.get(trimmed.lower(), ()):
            if top_level_only and not defn.is_top_level:
                continue
            if case_sensitive and _primary_construct_name(defn) != trimmed:
                continue
            if norm_cls is not None and defn.delimiter.lower() != norm_cls:
                continue
            results.append(defn)
        return results

    def find_constructs_by_class(
        self,
        block_class: str,
        *,
        top_level_only: bool = True,
    ) -> list[ConstructDefinition]:
        """
        Return all indexed construct definitions belonging to `block_class`.

        Parameters
        ----------
        block_class : str
            Block class keyword (case-insensitive; trailing ``=`` optional).
        top_level_only : bool, default=True
            If True, returns only top-level definitions.

        Returns
        -------
        list[ConstructDefinition]
            Matching construct definitions in deterministic file order.
        """
        norm_cls = _normalize_block_class(block_class).lower()
        if not norm_cls:
            return []
        candidates = self._constructs_by_class.get(norm_cls, ())
        if not top_level_only:
            return list(candidates)
        return [defn for defn in candidates if defn.is_top_level]

    def find_str_definitions(
        self,
        category_or_key: str,
        identifier: str | None = None,
        *,
        case_sensitive: bool = False,
    ) -> list[StrDefinition]:
        """
        Return all ``.str`` definitions matching a ``"CATEGORY:Identifier"`` key or category.

        Parameters
        ----------
        category_or_key : str
            Either a combined ``"CATEGORY:Identifier"`` key or a category name.
        identifier : str | None, default=None
            Optional explicit identifier when passing `category_or_key` as a category.
        case_sensitive : bool, default=False
            Whether category and identifier matching is case-sensitive.

        Returns
        -------
        list[StrDefinition]
            Matching localization definitions in deterministic file order.
        """
        if identifier is not None:
            cat = category_or_key.strip()
            ident = identifier.strip()
            if not cat:
                return []
            target_key = f"{cat}:{ident}" if ident else cat
            candidates = self._str_by_key.get(target_key.lower(), ())
            if not case_sensitive:
                return list(candidates)
            return [
                d for d in candidates if d.category == cat and d.identifier == ident
            ]

        trimmed = category_or_key.strip()
        if not trimmed:
            return []

        if ":" in trimmed:
            cat_part, ident_part = trimmed.split(":", 1)
            cat = cat_part.strip()
            ident = ident_part.strip()
            if not cat:
                return []
            target_key = f"{cat}:{ident}" if ident else cat
            candidates = self._str_by_key.get(target_key.lower(), ())
            if not case_sensitive:
                return list(candidates)
            return [
                d for d in candidates if d.category == cat and d.identifier == ident
            ]

        candidates = self._str_by_category.get(trimmed.lower(), ())
        if not case_sensitive:
            return list(candidates)
        return [d for d in candidates if d.category == trimmed]


def index_workspace(
    source: WorkspaceInput | WorkspaceSource,
    *,
    virtual_root: str | os.PathLike[str] | None = None,
    strict: bool = False,
    filter_pattern: str = "*",
    lua_dialect: LuaDialectInput = DEFAULT_LUA_VERSION,
    progress_callback: ProgressCallback | None = None,
    retain_documents: bool = True,
    include_archives: bool = True,
) -> WorkspaceIndex:
    """
    Build a reusable ``WorkspaceIndex`` over a disk workspace, archive, or overlay.

    Parameters
    ----------
    source : WorkspaceInput | WorkspaceSource
        Directory path, ``.big`` path, open ``BigArchive``/``BigOverlay``, sequence of
        ``.big`` paths, or an open ``WorkspaceSource``.
    virtual_root : str | os.PathLike[str] | None, default=None
        Optional ``#include`` virtual root directory or virtual archive prefix.
    strict : bool, default=False
        If True, raises ``IniParseError`` / ``StrError`` / ``LuaError`` / ``GameUiError`` / ``MapError`` on the first malformed file.
    filter_pattern : str, default="*"
        Optional glob pattern restricting which entries are indexed.
    lua_dialect : LuaDialect | str, default="4.0"
        Target Lua version profile used for standalone ``.lua`` files and embedded ``BeginScript`` blocks.
    progress_callback : Callable[[WorkspaceProgress], bool | None] | None, default=None
        Optional progress/cancellation callback invoked per indexed file.
    retain_documents : bool, default=True
        If False, releases parsed AST documents after indexing while retaining lookup tables.
    include_archives : bool, default=True
        When `source` is a directory containing ``.big`` archives, automatically mount them.

    Returns
    -------
    WorkspaceIndex
        Populated workspace index covering constructs, preprocessor directives, ``.str`` keys,
        UI ``.apt``/``.const`` references, and Lua script documents/call sites.

    Examples
    --------
    >>> idx = index_workspace("mod_workspace")  # doctest: +SKIP
    """
    return WorkspaceIndex.from_source(
        source,
        virtual_root=virtual_root,
        strict=strict,
        filter_pattern=filter_pattern,
        lua_dialect=lua_dialect,
        progress_callback=progress_callback,
        retain_documents=retain_documents,
        include_archives=include_archives,
    )
