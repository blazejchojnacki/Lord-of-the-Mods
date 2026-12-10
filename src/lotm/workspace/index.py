"""
@file src/lotm/workspace/index.py
@brief Multi-file and BigOverlay indexer for SAGE INI/INC constructs and STR entries.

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

from lotm.ini import AstNode, ConstructFile, ConstructLevel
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


def _normalize_block_class(raw_class: str) -> str:
    """Strip surrounding whitespace and any trailing `=` from a block class string."""
    cleaned = raw_class.strip()
    if cleaned.endswith("="):
        cleaned = cleaned[:-1].rstrip()
    return cleaned


class WorkspaceIndex:
    """
    Reusable multi-file and ``BigOverlay`` index covering INI constructs, ``#include``/``#define``
    directives, and ``.str`` localization entries.

    Parses each ``.ini``, ``.inc``, and ``.str`` file once via ``WorkspaceSource`` (zero-copy
    memory mapping on disk and Buffer Protocol ingestion on ``.big`` payloads) and retains the
    resulting ASTs handle-free for repeated queries and cross-reference tracing.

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
    ) -> None:
        self._entries = tuple(entries)
        self._scoped_entries = (
            tuple(entries) if scoped_entries is None else tuple(scoped_entries)
        )
        self._entries_by_key = {entry.key: entry for entry in entries}
        self._preprocessor = preprocessor
        self._str_documents = str_documents
        self._constructs = tuple(constructs)
        self._str_definitions = tuple(str_definitions)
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
    ) -> WorkspaceIndex:
        """
        Build a ``WorkspaceIndex`` across all matching ``.ini``, ``.inc``, and ``.str`` files.

        Parameters
        ----------
        source : WorkspaceInput | WorkspaceSource
            Directory path, ``.big`` path, open ``BigArchive``/``BigOverlay``, sequence of
            ``.big`` paths, or an open ``WorkspaceSource``.
        virtual_root : str | os.PathLike[str] | None, default=None
            Optional ``#include`` virtual root override (ignored when `source` is already
            a ``WorkspaceSource``).
        strict : bool, default=False
            If True, raises ``IniParseError`` / ``StrError`` on the first malformed file.
            If False, records diagnostics in ``parse_errors`` and continues indexing.
        filter_pattern : str, default="*"
            Optional glob pattern restricting which entries are indexed.

        Returns
        -------
        WorkspaceIndex
            Populated cross-file workspace index.
        """
        if isinstance(source, WorkspaceSource):
            return cls._build_from_open_source(
                source, strict=strict, filter_pattern=filter_pattern
            )
        with WorkspaceSource(source, virtual_root=virtual_root) as ws:
            return cls._build_from_open_source(
                ws, strict=strict, filter_pattern=filter_pattern
            )

    @classmethod
    def _build_from_open_source(
        cls,
        ws: WorkspaceSource,
        *,
        strict: bool,
        filter_pattern: str,
    ) -> WorkspaceIndex:
        """Index INI/INC constructs and STR entries in a single pass over `ws`."""
        scoped_entries = ws.list_entries(filter_pattern=filter_pattern)
        preprocessor = PreprocessorIndex.from_source(
            ws, strict=strict, filter_pattern=filter_pattern
        )
        entries_by_key = {entry.key: entry for entry in ws.entries}

        constructs: list[ConstructDefinition] = []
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

        str_documents: dict[str, StrDocument] = {}
        str_definitions: list[StrDefinition] = []
        parse_errors: list[FileIndexError] = list(preprocessor.parse_errors)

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

        return cls(
            entries=list(ws.entries),
            scoped_entries=scoped_entries,
            preprocessor=preprocessor,
            str_documents=str_documents,
            constructs=constructs,
            str_definitions=str_definitions,
            parse_errors=parse_errors,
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
    def constructs(self) -> tuple[ConstructDefinition, ...]:
        """Return all indexed INI/INC block definitions."""
        return self._constructs

    @property
    def str_definitions(self) -> tuple[StrDefinition, ...]:
        """Return all indexed ``.str`` localization definitions."""
        return self._str_definitions

    @property
    def parse_errors(self) -> tuple[FileIndexError, ...]:
        """Return all non-fatal parse errors recorded across ``.ini``, ``.inc``, and ``.str`` files."""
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
        If True, raises ``IniParseError`` / ``StrError`` on the first malformed file.
    filter_pattern : str, default="*"
        Optional glob pattern restricting which entries are indexed.

    Returns
    -------
    WorkspaceIndex
        Populated workspace index covering constructs, preprocessor directives, and ``.str`` keys.

    Examples
    --------
    >>> idx = index_workspace("mod_workspace")  # doctest: +SKIP
    """
    return WorkspaceIndex.from_source(
        source,
        virtual_root=virtual_root,
        strict=strict,
        filter_pattern=filter_pattern,
    )
