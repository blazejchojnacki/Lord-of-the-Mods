"""
@file src/lotm/workspace/preprocessor.py
@brief Reusable #include and #define preprocessor indexer and reference finder for SAGE workspaces.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
from collections import defaultdict, deque
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Literal, TypeAlias

from lotm.ini import (
    AstNode,
    ConstructFile,
    ConstructLevel,
    DefineNode,
    IncludeNode,
    IniError,
    ScriptNode,
    StatementNode,
)

from .sources import (
    IncludeStatus,
    WorkspaceEntry,
    WorkspaceInput,
    WorkspaceSource,
    _normalize_virtual_key,
)

DefineRefContext: TypeAlias = Literal[
    "statement", "block_header", "define_value", "script"
]


@dataclass(frozen=True)
class IncludeReference:
    """
    A single ``#include`` directive edge discovered inside an ``.ini`` or ``.inc`` file.

    Attributes
    ----------
    source_entry : WorkspaceEntry
        File containing the ``#include`` directive.
    raw_path : str
        Original raw path token from ``IncludeNode.raw_path``.
    clean_path : str
        Normalized path from ``IncludeNode.clean_path``.
    resolved_entry : WorkspaceEntry | None
        Target ``WorkspaceEntry`` when resolution succeeded, else ``None``.
    status : Literal["resolved", "missing", "security_violation"]
        Resolution outcome under virtual-root sandboxing.
    error : str | None
        Diagnostic text when ``status != "resolved"``, else ``None``.
    block_path : tuple[str, ...]
        Enclosing AST block header labels (empty tuple at file root).
    """

    source_entry: WorkspaceEntry
    raw_path: str
    clean_path: str
    resolved_entry: WorkspaceEntry | None
    status: IncludeStatus
    error: str | None = None
    block_path: tuple[str, ...] = ()


@dataclass(frozen=True)
class DefineDefinition:
    """
    A single ``#define`` macro declaration discovered in an ``.ini`` or ``.inc`` file.

    Attributes
    ----------
    name : str
        Macro symbol name (e.g. ``"HERO_HEALTH"``).
    value : str
        Macro expansion text following the symbol name (empty string for bare flags).
    raw_text : str
        Original ``DefineNode.text`` line.
    source_entry : WorkspaceEntry
        File containing the ``#define`` directive.
    block_path : tuple[str, ...]
        Enclosing AST block header labels.
    """

    name: str
    value: str
    raw_text: str
    source_entry: WorkspaceEntry
    block_path: tuple[str, ...] = ()


@dataclass(frozen=True)
class DefineReference:
    """
    A whole-token reference to a ``#define`` macro symbol outside comments and string literals.

    Attributes
    ----------
    symbol : str
        Matched symbol token as written at the reference site.
    source_entry : WorkspaceEntry
        File containing the reference.
    context : Literal["statement", "block_header", "define_value", "script"]
        AST context where the reference occurred.
    text : str
        Statement, header, define RHS, or script line text containing the reference.
    block_path : tuple[str, ...]
        Enclosing AST block header labels.
    """

    symbol: str
    source_entry: WorkspaceEntry
    context: DefineRefContext
    text: str
    block_path: tuple[str, ...] = ()


@dataclass(frozen=True)
class FileIndexError:
    """
    Non-fatal parse error recorded while indexing a workspace or archive set.

    Attributes
    ----------
    entry : WorkspaceEntry
        File where the error occurred.
    message : str
        Diagnostic message emitted during parsing.
    """

    entry: WorkspaceEntry
    message: str


def _is_ident_start(ch: str) -> bool:
    """Return True if `ch` is a valid ASCII identifier leading character."""
    return ch.isascii() and (ch.isalpha() or ch == "_")


def _is_ident_char(ch: str) -> bool:
    """Return True if `ch` is a valid ASCII identifier continuation character."""
    return ch.isascii() and (ch.isalnum() or ch == "_")


def _parse_define_text(raw_text: str) -> tuple[str, str] | None:
    """Extract `(symbol_name, rhs_value)` from a `DefineNode.text` string."""
    trimmed = raw_text.strip()
    if not trimmed:
        return None
    if trimmed.lower().startswith("#define"):
        rest = trimmed[7:].lstrip()
    else:
        rest = trimmed
    if not rest:
        return None

    parts = rest.split(None, 1)
    name = parts[0]
    value = parts[1].strip() if len(parts) > 1 else ""
    return name, value


def _format_block_label(level: ConstructLevel) -> str:
    """Build a concise header label for a `ConstructLevel` node."""
    parts: list[str] = []
    if level.property:
        sep = " = " if level.has_equals else " "
        if level.delimiter:
            parts.append(f"{level.property}{sep}{level.delimiter}")
        else:
            parts.append(f"{level.property} =" if level.has_equals else level.property)
    elif level.delimiter:
        parts.append(f"{level.delimiter} =" if level.has_equals else level.delimiter)
    parts.extend(arg for arg in level.args if arg)
    return " ".join(parts) if parts else "<AnonymousBlock>"


def _strip_script_comments(line: str) -> str:
    """Strip Lua (`--`) and SAGE INI (`;`, `//`) comments outside quoted strings."""
    in_quote: str | None = None
    n = len(line)
    i = 0
    while i < n:
        ch = line[i]
        if in_quote is not None:
            if ch == "\\" and i + 1 < n and line[i + 1] == in_quote:
                i += 2
                continue
            if ch == in_quote:
                in_quote = None
            i += 1
            continue

        if ch in ('"', "'"):
            in_quote = ch
            i += 1
            continue
        if ch == ";":
            return line[:i]
        if ch == "-" and i + 1 < n and line[i + 1] == "-":
            return line[:i]
        if (
            ch == "/"
            and i + 1 < n
            and line[i + 1] == "/"
            and (i == 0 or line[i - 1] != ":")
        ):
            return line[:i]
        i += 1
    return line


def _extract_identifier_tokens(
    text: str, *, single_quoted_strings: bool = False
) -> list[str]:
    """Extract whole ASCII identifier tokens outside string literals."""
    tokens: list[str] = []
    in_quote: str | None = None
    n = len(text)
    i = 0

    while i < n:
        ch = text[i]
        if in_quote is not None:
            if ch == "\\" and i + 1 < n and text[i + 1] == in_quote:
                i += 2
                continue
            if ch == in_quote:
                in_quote = None
            i += 1
            continue

        if ch == '"' or (single_quoted_strings and ch == "'"):
            in_quote = ch
            i += 1
            continue

        if _is_ident_start(ch):
            start = i
            i += 1
            while i < n and _is_ident_char(text[i]):
                i += 1
            tokens.append(text[start:i])
            continue

        i += 1
    return tokens


def _scan_document_for_symbol(
    entry: WorkspaceEntry,
    doc: ConstructFile,
    symbol: str,
    *,
    case_sensitive: bool,
    include_scripts: bool,
) -> list[DefineReference]:
    """Iteratively walk `doc` collecting whole-token references to `symbol`."""
    target = symbol if case_sensitive else symbol.lower()
    refs: list[DefineReference] = []

    def _match_tokens(
        tokens: list[str],
        context: DefineRefContext,
        text: str,
        block_path: tuple[str, ...],
    ) -> None:
        for tok in tokens:
            if (tok if case_sensitive else tok.lower()) == target:
                refs.append(
                    DefineReference(
                        symbol=tok,
                        source_entry=entry,
                        context=context,
                        text=text,
                        block_path=block_path,
                    )
                )

    stack: list[tuple[AstNode, tuple[str, ...]]] = [
        (item, ()) for item in reversed(doc.items)
    ]
    while stack:
        node, block_path = stack.pop()
        if isinstance(node, StatementNode):
            _match_tokens(
                _extract_identifier_tokens(node.text),
                "statement",
                node.text,
                block_path,
            )
        elif isinstance(node, DefineNode):
            parsed = _parse_define_text(node.text)
            if parsed is not None and parsed[1]:
                _match_tokens(
                    _extract_identifier_tokens(parsed[1]),
                    "define_value",
                    node.text,
                    block_path,
                )
        elif isinstance(node, ScriptNode):
            if include_scripts:
                script_path = (*block_path, node.name)
                for raw_line in node.content:
                    code_part = _strip_script_comments(raw_line)
                    if not code_part:
                        continue
                    _match_tokens(
                        _extract_identifier_tokens(
                            code_part, single_quoted_strings=True
                        ),
                        "script",
                        raw_line,
                        script_path,
                    )
        elif isinstance(node, ConstructLevel):
            label = _format_block_label(node)
            header_args = " ".join(arg for arg in node.args if arg)
            if header_args:
                _match_tokens(
                    _extract_identifier_tokens(header_args),
                    "block_header",
                    label,
                    block_path,
                )
            child_path = (*block_path, label)
            for child in reversed(node.items):
                stack.append((child, child_path))

    return refs


class PreprocessorIndex:
    """
    Reusable workspace/archive index for ``#include`` dependency graphs and ``#define`` references.

    Parsed ``ConstructFile`` ASTs are retained in memory (handle-free) so subsequent
    include and macro queries execute without re-reading disk or ``.big`` archives.

    Examples
    --------
    >>> idx = PreprocessorIndex.from_source("mod_workspace")  # doctest: +SKIP
    >>> refs = idx.find_include_references("includes/macros.inc")  # doctest: +SKIP
    """

    def __init__(
        self,
        *,
        entries: list[WorkspaceEntry],
        documents: dict[str, ConstructFile],
        includes: list[IncludeReference],
        defines: list[DefineDefinition],
        parse_errors: list[FileIndexError],
        virtual_root_key: str,
        disk_root: Path | None,
        disk_virtual_root: Path | None,
    ) -> None:
        self._entries = tuple(entries)
        self._entries_by_key = {entry.key: entry for entry in entries}
        self._entries_by_disk = {
            os.path.normcase(str(entry.disk_path.resolve())): entry
            for entry in entries
            if entry.disk_path is not None
        }
        self._documents = documents
        self._includes = tuple(includes)
        self._defines = tuple(defines)
        self._parse_errors = tuple(parse_errors)
        self._virtual_root_key = virtual_root_key
        self._disk_root = disk_root
        self._disk_virtual_root = disk_virtual_root

        by_source: dict[str, list[IncludeReference]] = defaultdict(list)
        by_target: dict[str, list[IncludeReference]] = defaultdict(list)
        for ref in includes:
            by_source[ref.source_entry.key].append(ref)
            if ref.resolved_entry is not None:
                by_target[ref.resolved_entry.key].append(ref)
        self._includes_by_source = dict(by_source)
        self._includes_by_target = dict(by_target)

        defines_ci: dict[str, list[DefineDefinition]] = defaultdict(list)
        for defn in defines:
            defines_ci[defn.name.lower()].append(defn)
        self._defines_by_lower = dict(defines_ci)

    @classmethod
    def from_source(
        cls,
        source: WorkspaceInput | WorkspaceSource,
        *,
        virtual_root: str | os.PathLike[str] | None = None,
        strict: bool = False,
        filter_pattern: str = "*",
    ) -> PreprocessorIndex:
        """
        Build a ``PreprocessorIndex`` across all matching ``.ini`` and ``.inc`` files in `source`.

        Parameters
        ----------
        source : WorkspaceInput | WorkspaceSource
            Directory path, ``.big`` path, open ``BigArchive``/``BigOverlay``, sequence of
            ``.big`` paths, or an open ``WorkspaceSource``.
        virtual_root : str | os.PathLike[str] | None, default=None
            Optional ``#include`` virtual root override (ignored when `source` is already
            a ``WorkspaceSource``).
        strict : bool, default=False
            If True, re-raises ``IniParseError`` on the first malformed file. If False,
            records diagnostics in ``parse_errors`` and continues indexing.
        filter_pattern : str, default="*"
            Optional glob pattern restricting which ``.ini``/``.inc`` files are indexed.

        Returns
        -------
        PreprocessorIndex
            Populated preprocessor and ``#include`` graph index.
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
    ) -> PreprocessorIndex:
        """Walk an open `WorkspaceSource` once to parse ASTs and extract preprocessor directives."""
        target_entries = ws.list_entries(
            extensions=(".ini", ".inc"), filter_pattern=filter_pattern
        )
        documents: dict[str, ConstructFile] = {}
        includes: list[IncludeReference] = []
        defines: list[DefineDefinition] = []
        parse_errors: list[FileIndexError] = []

        for entry in target_entries:
            try:
                doc = ws.parse_ini(entry, strict=strict)
            except IniError as exc:
                if strict:
                    raise
                parse_errors.append(FileIndexError(entry=entry, message=str(exc)))
                continue

            documents[entry.key] = doc
            for err in doc.errors:
                parse_errors.append(FileIndexError(entry=entry, message=err))

            stack: list[tuple[AstNode, tuple[str, ...]]] = [
                (item, ()) for item in reversed(doc.items)
            ]
            while stack:
                node, block_path = stack.pop()
                if isinstance(node, IncludeNode):
                    resolved, status, err_msg = ws.resolve_include(node, entry)
                    includes.append(
                        IncludeReference(
                            source_entry=entry,
                            raw_path=node.raw_path,
                            clean_path=node.clean_path,
                            resolved_entry=resolved,
                            status=status,
                            error=err_msg,
                            block_path=block_path,
                        )
                    )
                elif isinstance(node, DefineNode):
                    parsed = _parse_define_text(node.text)
                    if parsed is not None:
                        defines.append(
                            DefineDefinition(
                                name=parsed[0],
                                value=parsed[1],
                                raw_text=node.text,
                                source_entry=entry,
                                block_path=block_path,
                            )
                        )
                elif isinstance(node, ConstructLevel):
                    child_path = (*block_path, _format_block_label(node))
                    for child in reversed(node.items):
                        stack.append((child, child_path))

        vroot_key = (
            ws.virtual_root
            if isinstance(ws.virtual_root, str)
            else ws._virtual_root_key
        )
        return cls(
            entries=list(ws.entries),
            documents=documents,
            includes=includes,
            defines=defines,
            parse_errors=parse_errors,
            virtual_root_key=vroot_key,
            disk_root=ws._disk_root,
            disk_virtual_root=ws._disk_virtual_root,
        )

    @property
    def entries(self) -> tuple[WorkspaceEntry, ...]:
        """Return all discovered workspace entries."""
        return self._entries

    @property
    def documents(self) -> Mapping[str, ConstructFile]:
        """Return a read-only mapping of normalized entry keys to parsed ``ConstructFile`` ASTs."""
        return MappingProxyType(self._documents)

    @property
    def includes(self) -> tuple[IncludeReference, ...]:
        """Return all ``#include`` directives discovered across indexed files."""
        return self._includes

    @property
    def defines(self) -> tuple[DefineDefinition, ...]:
        """Return all ``#define`` declarations discovered across indexed files."""
        return self._defines

    @property
    def parse_errors(self) -> tuple[FileIndexError, ...]:
        """Return non-fatal parse errors recorded during indexing."""
        return self._parse_errors

    def _resolve_target_key(self, target: str | os.PathLike[str]) -> str | None:
        """Resolve a user-provided file path into its normalized entry key."""
        raw = os.fspath(target)
        norm_key = _normalize_virtual_key(raw)
        if norm_key in self._entries_by_key or norm_key in self._includes_by_target:
            return norm_key

        if self._virtual_root_key:
            vroot_prefixed = f"{self._virtual_root_key}/{norm_key}"
            if (
                vroot_prefixed in self._entries_by_key
                or vroot_prefixed in self._includes_by_target
            ):
                return vroot_prefixed

        if self._disk_root is not None:
            candidate = Path(raw)
            probes: list[Path] = []
            if candidate.is_absolute():
                probes.append(candidate)
            else:
                probes.append(self._disk_root / candidate)
                if self._disk_virtual_root is not None:
                    probes.append(self._disk_virtual_root / candidate)
            for probe in probes:
                disk_key = os.path.normcase(str(probe.resolve()))
                matched = self._entries_by_disk.get(disk_key)
                if matched is not None:
                    return matched.key

        return None

    def find_include_references(
        self,
        target_inc: str | os.PathLike[str],
        *,
        transitive: bool = False,
    ) -> list[IncludeReference]:
        """
        Return all ``#include`` directives that resolve to `target_inc`.

        Parameters
        ----------
        target_inc : str | os.PathLike[str]
            Target ``.inc`` (or ``.ini``) path relative to the workspace root, relative to
            ``virtual_root``, or absolute on disk.
        transitive : bool, default=False
            If True, performs a cycle-safe reverse traversal to also include upstream files
            that transitively include `target_inc` via intermediate ``.inc`` files.

        Returns
        -------
        list[IncludeReference]
            Matching include edges in deterministic traversal order.
        """
        target_key = self._resolve_target_key(target_inc)
        if target_key is None:
            return []

        if not transitive:
            return list(self._includes_by_target.get(target_key, ()))

        results: list[IncludeReference] = []
        visited_targets: set[str] = {target_key}
        queue: deque[str] = deque([target_key])

        while queue:
            current = queue.popleft()
            for ref in self._includes_by_target.get(current, ()):
                results.append(ref)
                src_key = ref.source_entry.key
                if src_key not in visited_targets:
                    visited_targets.add(src_key)
                    queue.append(src_key)

        return results

    def get_includes_for(
        self,
        source_file: str | os.PathLike[str],
        *,
        transitive: bool = False,
    ) -> list[IncludeReference]:
        """
        Return all ``#include`` directives emitted by `source_file`.

        Parameters
        ----------
        source_file : str | os.PathLike[str]
            Source file path relative to workspace root, relative to ``virtual_root``, or absolute.
        transitive : bool, default=False
            If True, performs a cycle-safe forward traversal through resolved child includes.

        Returns
        -------
        list[IncludeReference]
            Outgoing include edges in deterministic traversal order.
        """
        source_key = self._resolve_target_key(source_file)
        if source_key is None:
            return []

        if not transitive:
            return list(self._includes_by_source.get(source_key, ()))

        results: list[IncludeReference] = []
        visited_sources: set[str] = {source_key}
        queue: deque[str] = deque([source_key])

        while queue:
            current = queue.popleft()
            for ref in self._includes_by_source.get(current, ()):
                results.append(ref)
                if ref.resolved_entry is not None:
                    child_key = ref.resolved_entry.key
                    if child_key not in visited_sources:
                        visited_sources.add(child_key)
                        queue.append(child_key)

        return results

    def get_unresolved_includes(self) -> list[IncludeReference]:
        """
        Return all ``#include`` directives that failed resolution or were blocked by chroot rules.

        Returns
        -------
        list[IncludeReference]
            Include references with status ``"missing"`` or ``"security_violation"``.
        """
        return [ref for ref in self._includes if ref.status != "resolved"]

    def find_define_definitions(
        self,
        symbol: str,
        *,
        case_sensitive: bool = False,
    ) -> list[DefineDefinition]:
        """
        Return all ``#define`` declarations defining `symbol`.

        Parameters
        ----------
        symbol : str
            Macro symbol name to search for.
        case_sensitive : bool, default=False
            Whether symbol comparison is case-sensitive.

        Returns
        -------
        list[DefineDefinition]
            Matching macro definitions in file order.
        """
        trimmed = symbol.strip()
        if not trimmed:
            return []
        candidates = self._defines_by_lower.get(trimmed.lower(), ())
        if not case_sensitive:
            return list(candidates)
        return [defn for defn in candidates if defn.name == trimmed]

    def find_define_references(
        self,
        symbol: str,
        *,
        case_sensitive: bool = False,
        include_scripts: bool = True,
    ) -> list[DefineReference]:
        """
        Find all whole-token references to `symbol` across indexed ``.ini`` and ``.inc`` files.

        Matches statements, block headers, ``#define`` RHS values, and (optionally)
        ``BeginScript`` lines while ignoring comments and quoted string literals. Works for
        both workspace-defined macros and external/undefined macro symbols.

        Parameters
        ----------
        symbol : str
            Macro symbol name to locate.
        case_sensitive : bool, default=False
            Whether token matching is case-sensitive.
        include_scripts : bool, default=True
            Whether to also scan opaque ``BeginScript`` lines outside comments and quotes.

        Returns
        -------
        list[DefineReference]
            All matching macro reference sites in deterministic file order.
        """
        trimmed = symbol.strip()
        if not trimmed:
            return []

        results: list[DefineReference] = []
        for key, doc in self._documents.items():
            entry = self._entries_by_key[key]
            results.extend(
                _scan_document_for_symbol(
                    entry,
                    doc,
                    trimmed,
                    case_sensitive=case_sensitive,
                    include_scripts=include_scripts,
                )
            )
        return results


def index_preprocessor(
    source: WorkspaceInput | WorkspaceSource,
    *,
    virtual_root: str | os.PathLike[str] | None = None,
    strict: bool = False,
    filter_pattern: str = "*",
) -> PreprocessorIndex:
    """
    Build a reusable ``PreprocessorIndex`` over a disk workspace, archive, or overlay.

    Parameters
    ----------
    source : WorkspaceInput | WorkspaceSource
        Directory path, ``.big`` path, open ``BigArchive``/``BigOverlay``, sequence of
        ``.big`` paths, or an open ``WorkspaceSource``.
    virtual_root : str | os.PathLike[str] | None, default=None
        Optional ``#include`` virtual root directory or virtual archive prefix.
    strict : bool, default=False
        If True, raises ``IniParseError`` on the first malformed file.
    filter_pattern : str, default="*"
        Optional glob pattern restricting which ``.ini``/``.inc`` files are indexed.

    Returns
    -------
    PreprocessorIndex
        Populated preprocessor index.

    Examples
    --------
    >>> idx = index_preprocessor("mod_workspace")  # doctest: +SKIP
    """
    return PreprocessorIndex.from_source(
        source,
        virtual_root=virtual_root,
        strict=strict,
        filter_pattern=filter_pattern,
    )


def find_include_references(
    source: WorkspaceInput | WorkspaceSource,
    target_inc: str | os.PathLike[str],
    *,
    virtual_root: str | os.PathLike[str] | None = None,
    transitive: bool = False,
    strict: bool = False,
    filter_pattern: str = "*",
) -> list[IncludeReference]:
    """
    Query which files in a workspace or archive set ``#include`` a given ``.inc`` file.

    Parameters
    ----------
    source : WorkspaceInput | WorkspaceSource
        Directory path, ``.big`` path, open ``BigArchive``/``BigOverlay``, sequence of
        ``.big`` paths, or an open ``WorkspaceSource``.
    target_inc : str | os.PathLike[str]
        Target ``.inc`` path relative to workspace root, ``virtual_root``, or absolute.
    virtual_root : str | os.PathLike[str] | None, default=None
        Optional ``#include`` virtual root directory or virtual archive prefix.
    transitive : bool, default=False
        If True, also returns upstream files transitively including `target_inc`.
    strict : bool, default=False
        If True, raises ``IniParseError`` on malformed configuration files.
    filter_pattern : str, default="*"
        Optional glob pattern restricting indexed files.

    Returns
    -------
    list[IncludeReference]
        Matching ``#include`` directive references.

    Examples
    --------
    >>> refs = find_include_references("mod_workspace", "includes/armor.inc")  # doctest: +SKIP
    """
    index = PreprocessorIndex.from_source(
        source,
        virtual_root=virtual_root,
        strict=strict,
        filter_pattern=filter_pattern,
    )
    return index.find_include_references(target_inc, transitive=transitive)


def find_define_references(
    source: WorkspaceInput | WorkspaceSource,
    symbol: str,
    *,
    virtual_root: str | os.PathLike[str] | None = None,
    case_sensitive: bool = False,
    include_scripts: bool = True,
    strict: bool = False,
    filter_pattern: str = "*",
) -> list[DefineReference]:
    """
    Query all whole-token references to a ``#define`` macro across a workspace or archive set.

    Parameters
    ----------
    source : WorkspaceInput | WorkspaceSource
        Directory path, ``.big`` path, open ``BigArchive``/``BigOverlay``, sequence of
        ``.big`` paths, or an open ``WorkspaceSource``.
    symbol : str
        Macro symbol name to search for.
    virtual_root : str | os.PathLike[str] | None, default=None
        Optional ``#include`` virtual root directory or virtual archive prefix.
    case_sensitive : bool, default=False
        Whether symbol matching is case-sensitive.
    include_scripts : bool, default=True
        Whether to include matches inside ``BeginScript`` blocks.
    strict : bool, default=False
        If True, raises ``IniParseError`` on malformed configuration files.
    filter_pattern : str, default="*"
        Optional glob pattern restricting indexed files.

    Returns
    -------
    list[DefineReference]
        All matching macro reference sites across indexed files.

    Examples
    --------
    >>> refs = find_define_references("mod_workspace", "HERO_HEALTH")  # doctest: +SKIP
    """
    index = PreprocessorIndex.from_source(
        source,
        virtual_root=virtual_root,
        strict=strict,
        filter_pattern=filter_pattern,
    )
    return index.find_define_references(
        symbol,
        case_sensitive=case_sensitive,
        include_scripts=include_scripts,
    )
