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
from types import MappingProxyType
from typing import Literal

from lotm.ini import AstNode, ConstructFile, ConstructLevel, ScriptNode
from lotm.lua import (
    DEFAULT_LUA_VERSION,
    LuaDialect,
    LuaDialectInput,
    LuaDocument,
    LuaError,
    SageApiParamKind,
    find_sage_api_function,
    parse_lua_script,
    resolve_dialect,
)
from lotm.strings import StrDocument, StrEntry, StrError

from .preprocessor import (
    FileIndexError,
    PreprocessorIndex,
    _format_block_label,
)
from .sources import (
    WorkspaceEntry,
    WorkspaceInput,
    WorkspaceSource,
    _normalize_virtual_key,
)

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

    Attributes
    ----------
    block_class : str
        Normalized block class keyword with any trailing ``=`` stripped
        (e.g. ``"Object"``, ``"Weapon"``, ``"FXList"``, ``"Draw"``).
    name : str
        Primary block name (e.g. ``"GondorAragorn"``), or ``""`` for singleton blocks.
    identifier : str
        Secondary block identifier (e.g. parent object in ``ChildObject`` / ``ObjectReskin``,
        or module tag).
    source_entry : WorkspaceEntry
        Workspace or archive entry where this block is defined.
    block_path : tuple[str, ...]
        Enclosing ancestor block headers (empty tuple for top-level blocks).
    is_top_level : bool
        True when defined at file root in a ``start_level == 0`` document.
    """

    block_class: str
    name: str
    identifier: str
    source_entry: WorkspaceEntry
    block_path: tuple[str, ...] = ()
    is_top_level: bool = True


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
    """

    key: str
    category: str
    identifier: str
    text: str | None
    source_entry: WorkspaceEntry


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


class WorkspaceIndex:
    """
    Reusable multi-file and ``BigOverlay`` index covering INI constructs, ``#include``/``#define``
    directives, ``.str`` localization entries, and standalone or embedded Lua scripts.

    Parses each ``.ini``, ``.inc``, ``.str``, and ``.lua`` file once via ``WorkspaceSource``
    (zero-copy memory mapping on disk and Buffer Protocol ingestion on ``.big`` payloads) and
    retains the resulting ASTs handle-free for repeated queries and cross-reference tracing.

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
    ) -> None:
        self._entries = tuple(entries)
        self._scoped_entries = (
            tuple(entries) if scoped_entries is None else tuple(scoped_entries)
        )
        self._entries_by_key = {entry.key: entry for entry in entries}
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
        self._parse_errors = tuple(parse_errors)

        by_name: dict[str, list[ConstructDefinition]] = defaultdict(list)
        by_class: dict[str, list[ConstructDefinition]] = defaultdict(list)
        for defn in constructs:
            if defn.name:
                by_name[defn.name.lower()].append(defn)
            if defn.block_class:
                by_class[defn.block_class.lower()].append(defn)
        self._constructs_by_name = dict(by_name)
        self._constructs_by_class = dict(by_class)

        str_by_key: dict[str, list[StrDefinition]] = defaultdict(list)
        str_by_cat: dict[str, list[StrDefinition]] = defaultdict(list)
        extra_cats: set[str] = set()
        for str_def in str_definitions:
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
    ) -> WorkspaceIndex:
        """
        Build a ``WorkspaceIndex`` across all matching ``.ini``, ``.inc``, ``.str``, and ``.lua`` files.

        Parameters
        ----------
        source : WorkspaceInput | WorkspaceSource
            Directory path, ``.big`` path, open ``BigArchive``/``BigOverlay``, sequence of
            ``.big`` paths, or an open ``WorkspaceSource``.
        virtual_root : str | os.PathLike[str] | None, default=None
            Optional ``#include`` virtual root override (ignored when `source` is already
            a ``WorkspaceSource``).
        strict : bool, default=False
            If True, raises ``IniParseError`` / ``StrError`` / ``LuaError`` on the first malformed file.
            If False, records diagnostics in ``parse_errors`` and continues indexing.
        filter_pattern : str, default="*"
            Optional glob pattern restricting which entries are indexed.
        lua_dialect : LuaDialect | str, default="4.0"
            Target Lua version profile used for standalone ``.lua`` files and embedded ``BeginScript`` blocks.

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
            )
        with WorkspaceSource(source, virtual_root=virtual_root) as ws:
            return cls._build_from_open_source(
                ws,
                strict=strict,
                filter_pattern=filter_pattern,
                lua_dialect=resolved_dialect,
            )

    @classmethod
    def _build_from_open_source(
        cls,
        ws: WorkspaceSource,
        *,
        strict: bool,
        filter_pattern: str,
        lua_dialect: LuaDialect,
    ) -> WorkspaceIndex:
        """Index INI/INC constructs, STR entries, and Lua scripts in a single pass over `ws`."""
        scoped_entries = ws.list_entries(filter_pattern=filter_pattern)
        preprocessor = PreprocessorIndex.from_source(
            ws, strict=strict, filter_pattern=filter_pattern
        )
        entries_by_key = {entry.key: entry for entry in ws.entries}

        constructs: list[ConstructDefinition] = []
        script_calls: list[ScriptCallSite] = []
        subobject_references: list[SubObjectReference] = []
        parse_errors: list[FileIndexError] = list(preprocessor.parse_errors)

        for entry_key, doc in preprocessor.documents.items():
            entry = entries_by_key[entry_key]
            doc_is_root = doc.start_level == 0
            stack: list[tuple[AstNode, tuple[str, ...]]] = [
                (item, ()) for item in reversed(doc.items)
            ]
            while stack:
                node, block_path = stack.pop()
                if isinstance(node, ConstructLevel):
                    norm_class = _normalize_block_class(node.delimiter)
                    block_name = node.args[0].strip() if node.args else ""
                    block_ident = (
                        " ".join(node.args[1:]).strip() if len(node.args) > 1 else ""
                    )
                    constructs.append(
                        ConstructDefinition(
                            block_class=norm_class,
                            name=block_name,
                            identifier=block_ident,
                            source_entry=entry,
                            block_path=block_path,
                            is_top_level=doc_is_root and len(block_path) == 0,
                        )
                    )
                    child_path = (*block_path, _format_block_label(node))
                    for child in reversed(node.items):
                        stack.append((child, child_path))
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
                        parse_errors.append(
                            FileIndexError(entry=entry, message=str(exc))
                        )
                        continue
                    _extract_script_calls_and_subobjects(
                        script_doc,
                        entry,
                        base_line=node.source_line,
                        enclosing_construct=enclosing,
                        block_path=block_path,
                        is_embedded=True,
                        calls_out=script_calls,
                        subobjects_out=subobject_references,
                    )

        str_documents: dict[str, StrDocument] = {}
        str_definitions: list[StrDefinition] = []

        for str_entry_meta in ws.list_entries(
            extensions=(".str",), filter_pattern=filter_pattern
        ):
            try:
                str_doc = ws.parse_str(str_entry_meta, strict=strict)
            except StrError as exc:
                if strict:
                    raise
                parse_errors.append(
                    FileIndexError(entry=str_entry_meta, message=str(exc))
                )
                continue

            str_documents[str_entry_meta.key] = str_doc
            for err in str_doc.errors:
                parse_errors.append(FileIndexError(entry=str_entry_meta, message=err))

            for item in str_doc.entries:
                if isinstance(item, StrEntry):
                    cat = item.category.strip()
                    ident = item.identifier.strip()
                    full_key = f"{cat}:{ident}" if ident else cat
                    str_definitions.append(
                        StrDefinition(
                            key=full_key,
                            category=cat,
                            identifier=ident,
                            text=item.get_text(),
                            source_entry=str_entry_meta,
                        )
                    )

        lua_documents: dict[str, LuaDocument] = {}
        for lua_entry_meta in ws.list_entries(
            extensions=(".lua",), filter_pattern=filter_pattern
        ):
            try:
                lua_doc = ws.parse_lua(
                    lua_entry_meta, strict=strict, dialect=lua_dialect
                )
            except LuaError as exc:
                if strict:
                    raise
                parse_errors.append(
                    FileIndexError(entry=lua_entry_meta, message=str(exc))
                )
                continue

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
        )

    @property
    def entries(self) -> tuple[WorkspaceEntry, ...]:
        """Return all discovered workspace entries in deterministic sorted order."""
        return self._entries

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
        """Return all non-fatal parse errors recorded across ``.ini``, ``.inc``, ``.str``, and ``.lua`` files."""
        return self._parse_errors

    @property
    def known_str_categories(self) -> frozenset[str]:
        """Return lowercase standard SAGE and workspace-defined ``.str`` category names."""
        return self._known_str_categories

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
            if case_sensitive and defn.name != trimmed:
                continue
            if norm_cls is not None and defn.block_class.lower() != norm_cls:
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
        If True, raises ``IniParseError`` / ``StrError`` / ``LuaError`` on the first malformed file.
    filter_pattern : str, default="*"
        Optional glob pattern restricting which entries are indexed.
    lua_dialect : LuaDialect | str, default="4.0"
        Target Lua version profile used for standalone ``.lua`` files and embedded ``BeginScript`` blocks.

    Returns
    -------
    WorkspaceIndex
        Populated workspace index covering constructs, preprocessor directives, ``.str`` keys,
        and Lua script documents/call sites.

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
    )
