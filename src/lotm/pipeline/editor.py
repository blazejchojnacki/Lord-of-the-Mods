"""
@file src/lotm/pipeline/editor.py
@brief Zero-copy archive-to-AST session editor and standalone transformation helpers.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import fnmatch
import hashlib
import logging
import os
import warnings
from collections.abc import Buffer, Callable, Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Self, TypeAlias

from lotm import _core
from lotm._core import big as _big
from lotm._io import encode_text_with_fallback, write_atomic_bytes
from lotm.big import pack_to_memory
from lotm.big._paths import _normalize_entry_path, _to_big_path
from lotm.ini import ConstructFile, IniFormatOptions, parse_ini
from lotm.lua import (
    DEFAULT_LUA_VERSION,
    LuaDialectInput,
    LuaDocument,
    LuaFormatOptions,
    LuaScriptWarning,
    parse_lua,
)
from lotm.map import MAX_MAP_UNCOMPRESSED_SIZE, MapFile, MapParseError, open_map
from lotm.map.parser import _validate_max_bytes as _validate_map_max_bytes
from lotm.strings import StrDocument, StrFormatOptions, parse_str

from .stages import (
    EntryStage,
    _format_lua_with_warnings,
    _resolve_lua_format_options,
    _resolve_str_format_options,
)

logger = logging.getLogger("lotm.pipeline.editor")

ArchiveHandle: TypeAlias = _big.BigArchive | _big.BigOverlay
ArchiveInput: TypeAlias = str | os.PathLike[str] | ArchiveHandle


def _digest_bytes(data: bytes) -> bytes:
    """Compute a compact 16-byte BLAKE2b digest for lightweight dirty-state checks."""
    return hashlib.blake2b(data, digest_size=16).digest()


@dataclass
class _OpenedIniEntry:
    """Cached `.ini`/`.inc` AST state with lightweight BLAKE2b dirty-tracking metadata."""

    canon_name: str
    doc: ConstructFile
    format_options: IniFormatOptions | None
    encoding: str
    initial_raw_hash: bytes | None
    initial_print_hash: bytes | None
    from_raw_override: bool = False
    format_options_set: bool = False
    encoding_overridden: bool = False

    def render_text(self, *, warn: bool = True) -> str:
        """Serialize the INI/INC AST with active format options."""
        _ = warn
        if self.format_options is None:
            return self.doc.print()
        return self.doc.print(self.format_options)


@dataclass
class _OpenedStrEntry:
    """Cached `.str` AST state with lightweight BLAKE2b dirty-tracking metadata."""

    canon_name: str
    doc: StrDocument
    format_options: StrFormatOptions | None
    encoding: str
    initial_raw_hash: bytes | None
    initial_print_hash: bytes | None
    from_raw_override: bool = False
    format_options_set: bool = False
    encoding_overridden: bool = False

    def render_text(self, *, warn: bool = True) -> str:
        """Serialize the STR AST with active format options."""
        _ = warn
        if self.format_options is None:
            return self.doc.print()
        return self.doc.print(self.format_options)


@dataclass
class _OpenedLuaEntry:
    """Cached `.lua` document state with lightweight BLAKE2b dirty-tracking metadata."""

    canon_name: str
    doc: LuaDocument
    format_options: LuaFormatOptions | None
    encoding: str
    initial_raw_hash: bytes | None
    initial_print_hash: bytes | None
    from_raw_override: bool = False
    format_options_set: bool = False
    encoding_overridden: bool = False

    def render_text(self, *, warn: bool = True) -> str:
        """Serialise the Lua document with active format options."""
        if self.format_options is None:
            return self.doc.print()
        if not warn:
            return self.doc.print(self.format_options)
        return _format_lua_with_warnings(
            self.canon_name, self.doc.source, self.format_options, stacklevel=5
        )


@dataclass
class _OpenedMapEntry:
    """Cached `.map` container state with BLAKE2b dirty-tracking metadata."""

    canon_name: str
    doc: MapFile
    compressed: bool
    initial_ckmp_hash: bytes | None
    from_raw_override: bool = False
    compression_overridden: bool = False

    def render_bytes(self) -> bytes:
        """Serialise the `MapFile` with its active compression flag."""
        return self.doc.to_bytes(compressed=self.compressed)


@dataclass
class TransformResult:
    """
    Summary of staged entry changes and serialized archive output.

    Attributes
    ----------
    modified_entries : list[str]
        Normalized/canonical entry names modified from the source archive or overlay.
    added_entries : list[str]
        Entry names newly added and not present in the source archive or overlay.
    removed_entries : list[str]
        Entry names removed from the source archive or overlay.
    output_bytes : bytes | None
        Serialized `.big` archive bytes when generated in memory, else `None`.
    output_path : Path | None
        Destination `.big` file path when written to disk, else `None`.
    """

    modified_entries: list[str] = field(default_factory=list)
    added_entries: list[str] = field(default_factory=list)
    removed_entries: list[str] = field(default_factory=list)
    output_bytes: bytes | None = None
    output_path: Path | None = None


def _matches_glob(entry_name: str, pattern: str | None) -> bool:
    """Match an entry path case-insensitively against a glob pattern."""
    if not pattern or pattern == "*":
        return True
    return fnmatch.fnmatchcase(
        _normalize_entry_path(entry_name), _normalize_entry_path(pattern)
    )


def _render_ast_bytes(
    state: _OpenedIniEntry | _OpenedStrEntry | _OpenedLuaEntry,
    *,
    warn: bool = True,
) -> bytes:
    """Serialize an opened AST entry using its active format options and encoding."""
    if not warn:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", LuaScriptWarning)
            rendered = state.render_text(warn=False)
        return _core.encode_text(
            rendered,
            encoding=state.encoding,
            line_ending=state.doc.source_line_ending,
            strict_encoding=False,
            context=state.canon_name,
        ).data
    rendered = state.render_text(warn=True)
    payload, _ = encode_text_with_fallback(
        rendered,
        state.encoding,
        line_ending=state.doc.source_line_ending,
        context=state.canon_name,
        stacklevel=4,
    )
    return payload


class ArchiveEditor:
    """
    Zero-copy archive session bridging `lotm.big` payloads with `lotm.ini`, `lotm.strings`,
    `lotm.lua`, and `lotm.map` documents.

    Supports opening from a `.big` file path (managed automatically via context
    manager or `close()`) or borrowing an existing open `BigArchive` or `BigOverlay`.
    Opening an entry via `open_ini()`, `open_str()`, `open_lua()`, or `open_map()` caches
    the document without marking it modified until it is mutated, explicitly formatted,
    re-encoded, or has its compression overridden. Raises domain `*Error` subclasses
    (including `MapError`) on malformed payloads or security limit violations.

    Parameters
    ----------
    source : str | os.PathLike[str] | BigArchive | BigOverlay
        Source `.big` archive path, open `BigArchive`, or open `BigOverlay`.

    Examples
    --------
    >>> with ArchiveEditor("ini.big") as editor:  # doctest: +SKIP
    ...     doc = editor.open_ini("data/ini/weapon.ini", strict=True)
    ...     editor.save("ini_patched.big")
    """

    def __init__(self, source: ArchiveInput) -> None:
        self._stack = ExitStack()
        self._closed = False
        self._source_handle: ArchiveHandle
        self._base_entries_by_key: dict[str, tuple[str, int]] = {}
        self._ini_asts: dict[str, _OpenedIniEntry] = {}
        self._str_asts: dict[str, _OpenedStrEntry] = {}
        self._lua_asts: dict[str, _OpenedLuaEntry] = {}
        self._map_asts: dict[str, _OpenedMapEntry] = {}
        self._raw_overrides: dict[str, tuple[str, bytes]] = {}
        self._removed_keys: set[str] = set()

        if isinstance(source, (_big.BigArchive, _big.BigOverlay)):
            if source.closed:
                raise _big.BigArchiveError(
                    "Cannot open ArchiveEditor on a closed archive or overlay."
                )
            self._source_handle = source
        else:
            arc_path = Path(source)
            if not arc_path.is_file():
                raise FileNotFoundError(f"Archive not found: {arc_path}")
            opened = self._stack.enter_context(_big.BigArchive(arc_path))
            self._source_handle = opened

        for entry in self._source_handle.get_entries():
            key = _normalize_entry_path(entry.name)
            self._base_entries_by_key[key] = (entry.name, int(entry.size))

    @property
    def closed(self) -> bool:
        """Return True if this editor session has been closed."""
        return self._closed

    def close(self) -> None:
        """Release any owned resources and mark the editor as closed."""
        if not self._closed:
            self._closed = True
            self._stack.close()

    def __enter__(self) -> Self:
        """Enter the context manager and return `self`."""
        if self._closed:
            raise _big.BigArchiveError(
                "Cannot enter context with a closed ArchiveEditor."
            )
        return self

    def __exit__(
        self, exc_type: object = None, exc_val: object = None, exc_tb: object = None
    ) -> None:
        """Exit the context manager and close owned resources."""
        self.close()

    def _ensure_open(self) -> None:
        """Raise `BigArchiveError` if this session or its underlying handle is closed."""
        if self._closed:
            raise _big.BigArchiveError("Cannot operate on a closed ArchiveEditor.")
        if self._source_handle.closed:
            raise _big.BigArchiveError("Underlying archive or overlay has been closed.")

    def _read_source_bytes(
        self, entry_name: str, *, max_bytes: int | None = None
    ) -> tuple[str, bytes]:
        """Resolve and read zero-copy `bytes` from the underlying archive or overlay."""
        self._ensure_open()
        resolved = self._source_handle.resolve(entry_name)
        canonical_name = _to_big_path(resolved.name)
        if max_bytes is not None:
            payload = self._source_handle.read_entry(resolved.name, max_bytes=max_bytes)
        else:
            payload = self._source_handle.read_entry(resolved.name)
        return canonical_name, payload

    def _is_ast_dirty(
        self,
        key: str,
        state: _OpenedIniEntry | _OpenedStrEntry | _OpenedLuaEntry,
    ) -> bool:
        """Return True if an opened AST entry diverges from its source archive payload."""
        if state.from_raw_override or key not in self._base_entries_by_key:
            return True
        if state.format_options_set or state.encoding_overridden:
            encoded = _render_ast_bytes(state, warn=False)
            return _digest_bytes(encoded) != state.initial_raw_hash
        current_print_hash = _digest_bytes(state.doc.print().encode("utf-8"))
        return current_print_hash != state.initial_print_hash

    def _is_map_dirty(self, key: str, state: _OpenedMapEntry) -> bool:
        """Return True if an opened `.map` entry diverges from its source archive payload."""
        if (
            state.from_raw_override
            or state.compression_overridden
            or key not in self._base_entries_by_key
        ):
            return True
        current_ckmp_hash = _digest_bytes(state.doc.serialize_ckmp())
        return current_ckmp_hash != state.initial_ckmp_hash

    @property
    def has_changes(self) -> bool:
        """Return True if any entry has pending edits, additions, or removals."""
        self._ensure_open()
        if self._removed_keys or self._raw_overrides:
            return True
        for key, ini_state in self._ini_asts.items():
            if self._is_ast_dirty(key, ini_state):
                return True
        for key, str_state in self._str_asts.items():
            if self._is_ast_dirty(key, str_state):
                return True
        for key, lua_state in self._lua_asts.items():
            if self._is_ast_dirty(key, lua_state):
                return True
        return any(
            self._is_map_dirty(key, map_state)
            for key, map_state in self._map_asts.items()
        )

    @property
    def staged_entries(self) -> list[str]:
        """Return sorted canonical names of all entries with pending edits, additions, or removals."""
        self._ensure_open()
        staged: set[str] = set()
        for key, ini_state in self._ini_asts.items():
            if self._is_ast_dirty(key, ini_state):
                staged.add(ini_state.canon_name)
        for key, str_state in self._str_asts.items():
            if self._is_ast_dirty(key, str_state):
                staged.add(str_state.canon_name)
        for key, lua_state in self._lua_asts.items():
            if self._is_ast_dirty(key, lua_state):
                staged.add(lua_state.canon_name)
        for key, map_state in self._map_asts.items():
            if self._is_map_dirty(key, map_state):
                staged.add(map_state.canon_name)
        for canon_name, _ in self._raw_overrides.values():
            staged.add(canon_name)
        for key in self._removed_keys:
            if key in self._base_entries_by_key:
                staged.add(_to_big_path(self._base_entries_by_key[key][0]))
        return sorted(staged)

    def is_staged(self, entry_name: str) -> bool:
        """Return True if `entry_name` has pending edits, additions, or a removal marker."""
        self._ensure_open()
        key = _normalize_entry_path(entry_name)
        if key in self._removed_keys or key in self._raw_overrides:
            return True
        if key in self._ini_asts:
            return self._is_ast_dirty(key, self._ini_asts[key])
        if key in self._str_asts:
            return self._is_ast_dirty(key, self._str_asts[key])
        if key in self._lua_asts:
            return self._is_ast_dirty(key, self._lua_asts[key])
        if key in self._map_asts:
            return self._is_map_dirty(key, self._map_asts[key])
        return False

    def discard(self, entry_name: str) -> bool:
        """
        Evict cached AST, staged byte overrides, format options, encoding override, and
        removal marker for `entry_name`.

        Returns
        -------
        bool
            True if any cached or staged state existed for `entry_name`.
        """
        self._ensure_open()
        key = _normalize_entry_path(entry_name)
        existed = (
            key in self._ini_asts
            or key in self._str_asts
            or key in self._lua_asts
            or key in self._map_asts
            or key in self._raw_overrides
            or key in self._removed_keys
        )
        self._ini_asts.pop(key, None)
        self._str_asts.pop(key, None)
        self._lua_asts.pop(key, None)
        self._map_asts.pop(key, None)
        self._raw_overrides.pop(key, None)
        self._removed_keys.discard(key)
        return existed

    def clear_staged(self) -> None:
        """Discard all cached ASTs, staged byte overrides, and removal markers."""
        self._ensure_open()
        self._ini_asts.clear()
        self._str_asts.clear()
        self._lua_asts.clear()
        self._map_asts.clear()
        self._raw_overrides.clear()
        self._removed_keys.clear()

    def set_format_options(
        self,
        entry_name: str,
        options: IniFormatOptions | StrFormatOptions | LuaFormatOptions | None,
    ) -> None:
        """
        Attach or clear serialization options for a `.ini`, `.inc`, `.str`, or `.lua` entry.

        Parameters
        ----------
        entry_name : str
            Virtual path to the configuration, localization, or script entry.
        options : IniFormatOptions | StrFormatOptions | LuaFormatOptions | None
            `IniFormatOptions` for `.ini`/`.inc`, `StrFormatOptions` for `.str`,
            `LuaFormatOptions` for `.lua`, or `None` to clear explicit formatting options.
        """
        self._ensure_open()
        key = _normalize_entry_path(entry_name)
        if key.endswith(".str"):
            if options is not None and not isinstance(options, StrFormatOptions):
                raise TypeError("Expected StrFormatOptions or None for .str entries.")
            if key not in self._str_asts:
                self.open_str(entry_name)
            str_state = self._str_asts[key]
            str_state.format_options = options
            str_state.format_options_set = options is not None
            return
        if key.endswith(".lua"):
            if options is not None and not isinstance(options, LuaFormatOptions):
                raise TypeError("Expected LuaFormatOptions or None for .lua entries.")
            if key not in self._lua_asts:
                self.open_lua(entry_name)
            lua_state = self._lua_asts[key]
            lua_state.format_options = options
            lua_state.format_options_set = options is not None
            return
        if key.endswith((".ini", ".inc")):
            if options is not None and not isinstance(options, IniFormatOptions):
                raise TypeError(
                    "Expected IniFormatOptions or None for .ini/.inc entries."
                )
            if key not in self._ini_asts:
                self.open_ini(entry_name)
            ini_state = self._ini_asts[key]
            ini_state.format_options = options
            ini_state.format_options_set = options is not None
            return
        raise ValueError(
            f"Format options are only supported for .ini, .inc, .str, and .lua entries: {entry_name}"
        )

    def set_encoding(self, entry_name: str, encoding: str) -> None:
        """
        Override the output character encoding for a `.ini`, `.inc`, `.str`, or `.lua` entry.

        Parameters
        ----------
        entry_name : str
            Virtual path to the configuration, localization, or script entry.
        encoding : str
            Python codec name (e.g. ``"utf-8"``, ``"utf-8-sig"``, ``"cp1252"``,
            ``"utf-16-le"``).
        """
        self._ensure_open()
        canonical = _core.encode_text("", encoding=encoding).encoding
        key = _normalize_entry_path(entry_name)
        if key.endswith(".str"):
            if key not in self._str_asts:
                self.open_str(entry_name)
            str_state = self._str_asts[key]
            str_state.encoding = canonical
            str_state.encoding_overridden = canonical != str_state.doc.source_encoding
            return
        if key.endswith(".lua"):
            if key not in self._lua_asts:
                self.open_lua(entry_name)
            lua_state = self._lua_asts[key]
            lua_state.encoding = canonical
            lua_state.encoding_overridden = canonical != lua_state.doc.source_encoding
            return
        if key.endswith((".ini", ".inc")):
            if key not in self._ini_asts:
                self.open_ini(entry_name)
            ini_state = self._ini_asts[key]
            ini_state.encoding = canonical
            ini_state.encoding_overridden = canonical != ini_state.doc.source_encoding
            return
        raise ValueError(
            f"Encoding overrides are only supported for .ini, .inc, .str, and .lua entries: {entry_name}"
        )

    def preview_entry_bytes(self, entry_name: str) -> bytes:
        """
        Render the effective bytes that will be written for `entry_name`.

        Uses active format options and encoding when the entry has pending edits or
        explicit format options, emitting `UserWarning` on UTF-8 encoding fallback and
        `LuaScriptWarning` on malformed Lua formatting fallback.
        """
        self._ensure_open()
        key = _normalize_entry_path(entry_name)
        if key in self._removed_keys:
            raise _big.BigArchiveError(
                f"Entry '{entry_name}' has been marked for removal."
            )
        for ast_cache in (self._ini_asts, self._str_asts, self._lua_asts):
            if key in ast_cache:
                state = ast_cache[key]
                if state.format_options_set or self._is_ast_dirty(key, state):
                    return _render_ast_bytes(state, warn=True)
                return self._read_source_bytes(entry_name)[1]
        if key in self._map_asts:
            map_state = self._map_asts[key]
            if self._is_map_dirty(key, map_state):
                return map_state.render_bytes()
            return self._read_source_bytes(entry_name)[1]
        if key in self._raw_overrides:
            return self._raw_overrides[key][1]
        return self._read_source_bytes(entry_name)[1]

    def _iter_active_entries(self) -> list[tuple[str, str]]:
        """Return `(normalized_key, entry_name)` for non-removed base and staged entries."""
        active: dict[str, str] = {
            key: name
            for key, (name, _) in self._base_entries_by_key.items()
            if key not in self._removed_keys
        }
        staged_names: list[tuple[str, str]] = [
            *((k, v.canon_name) for k, v in self._ini_asts.items()),
            *((k, v.canon_name) for k, v in self._str_asts.items()),
            *((k, v.canon_name) for k, v in self._lua_asts.items()),
            *((k, v.canon_name) for k, v in self._map_asts.items()),
            *((k, v[0]) for k, v in self._raw_overrides.items()),
        ]
        for key, canon_name in staged_names:
            active.setdefault(key, canon_name)
        return list(active.items())

    def _read_current_bytes(self, key: str, entry_name: str) -> tuple[str, bytes]:
        """Return staged bytes from dirty AST caches or raw overrides, else source archive."""
        if key in self._ini_asts:
            ini_state = self._ini_asts[key]
            if self._is_ast_dirty(key, ini_state):
                return ini_state.canon_name, _render_ast_bytes(ini_state, warn=True)
        if key in self._str_asts:
            str_state = self._str_asts[key]
            if self._is_ast_dirty(key, str_state):
                return str_state.canon_name, _render_ast_bytes(str_state, warn=True)
        if key in self._lua_asts:
            lua_state = self._lua_asts[key]
            if self._is_ast_dirty(key, lua_state):
                return lua_state.canon_name, _render_ast_bytes(lua_state, warn=True)
        if key in self._map_asts:
            map_state = self._map_asts[key]
            if self._is_map_dirty(key, map_state):
                return map_state.canon_name, map_state.render_bytes()
        if key in self._raw_overrides:
            return self._raw_overrides[key]
        return self._read_source_bytes(entry_name)

    def open_ini(self, entry_name: str, *, strict: bool = False) -> ConstructFile:
        """
        Parse a `.ini` or `.inc` archive entry zero-copy into a cached `ConstructFile` AST.

        Subsequent calls for the same case-insensitive entry path return the same
        mutable `ConstructFile` instance until committed or discarded. Opening an entry
        does not mark it modified until mutated, formatted, or re-encoded.
        """
        self._ensure_open()
        key = _normalize_entry_path(entry_name)
        if key in self._ini_asts:
            return self._ini_asts[key].doc

        if key in self._raw_overrides:
            canon_name, raw_buf = self._raw_overrides[key]
            doc = parse_ini(canon_name, strict=strict, file_content=raw_buf)
            self._raw_overrides.pop(key, None)
            state = _OpenedIniEntry(
                canon_name=canon_name,
                doc=doc,
                format_options=None,
                encoding=doc.source_encoding,
                initial_raw_hash=None,
                initial_print_hash=None,
                from_raw_override=True,
            )
        else:
            canon_name, raw_buf = self._read_source_bytes(entry_name)
            doc = parse_ini(canon_name, strict=strict, file_content=raw_buf)
            state = _OpenedIniEntry(
                canon_name=canon_name,
                doc=doc,
                format_options=None,
                encoding=doc.source_encoding,
                initial_raw_hash=_digest_bytes(raw_buf),
                initial_print_hash=_digest_bytes(doc.print().encode("utf-8")),
                from_raw_override=False,
            )

        self._ini_asts[key] = state
        self._removed_keys.discard(key)
        return doc

    def open_str(self, entry_name: str, *, strict: bool = False) -> StrDocument:
        """
        Parse a `.str` localization archive entry zero-copy into a cached `StrDocument` AST.

        Subsequent calls for the same case-insensitive entry path return the same
        mutable `StrDocument` instance until committed or discarded. Opening an entry
        does not mark it modified until mutated, formatted, or re-encoded.
        """
        self._ensure_open()
        key = _normalize_entry_path(entry_name)
        if key in self._str_asts:
            return self._str_asts[key].doc

        if key in self._raw_overrides:
            canon_name, raw_buf = self._raw_overrides[key]
            doc = parse_str(canon_name, strict=strict, file_content=raw_buf)
            self._raw_overrides.pop(key, None)
            state = _OpenedStrEntry(
                canon_name=canon_name,
                doc=doc,
                format_options=None,
                encoding=doc.source_encoding,
                initial_raw_hash=None,
                initial_print_hash=None,
                from_raw_override=True,
            )
        else:
            canon_name, raw_buf = self._read_source_bytes(entry_name)
            doc = parse_str(canon_name, strict=strict, file_content=raw_buf)
            state = _OpenedStrEntry(
                canon_name=canon_name,
                doc=doc,
                format_options=None,
                encoding=doc.source_encoding,
                initial_raw_hash=_digest_bytes(raw_buf),
                initial_print_hash=_digest_bytes(doc.print().encode("utf-8")),
                from_raw_override=False,
            )

        self._str_asts[key] = state
        self._removed_keys.discard(key)
        return doc

    def open_lua(
        self,
        entry_name: str,
        *,
        strict: bool = False,
        allow_ini_comments: bool = False,
        dialect: LuaDialectInput = DEFAULT_LUA_VERSION,
    ) -> LuaDocument:
        """
        Parse a `.lua` archive entry zero-copy into a cached `LuaDocument`.

        Subsequent calls for the same case-insensitive entry path return the same
        mutable `LuaDocument` instance until committed or discarded. Opening an entry
        does not mark it modified until mutated, formatted, or re-encoded.
        """
        self._ensure_open()
        key = _normalize_entry_path(entry_name)
        if key in self._lua_asts:
            cached = self._lua_asts[key]
            if strict and cached.doc.has_errors:
                cached.doc.reparse(strict=True)
            return cached.doc

        if key in self._raw_overrides:
            canon_name, raw_buf = self._raw_overrides[key]
            doc = parse_lua(
                canon_name,
                strict=strict,
                file_content=raw_buf,
                allow_ini_comments=allow_ini_comments,
                dialect=dialect,
            )
            self._raw_overrides.pop(key, None)
            state = _OpenedLuaEntry(
                canon_name=canon_name,
                doc=doc,
                format_options=None,
                encoding=doc.source_encoding,
                initial_raw_hash=None,
                initial_print_hash=None,
                from_raw_override=True,
            )
        else:
            canon_name, raw_buf = self._read_source_bytes(entry_name)
            doc = parse_lua(
                canon_name,
                strict=strict,
                file_content=raw_buf,
                allow_ini_comments=allow_ini_comments,
                dialect=dialect,
            )
            state = _OpenedLuaEntry(
                canon_name=canon_name,
                doc=doc,
                format_options=None,
                encoding=doc.source_encoding,
                initial_raw_hash=_digest_bytes(raw_buf),
                initial_print_hash=_digest_bytes(doc.print().encode("utf-8")),
                from_raw_override=False,
            )

        self._lua_asts[key] = state
        self._removed_keys.discard(key)
        return doc

    def edit_ini(
        self,
        entry_name: str,
        mutator: Callable[[ConstructFile], None],
        *,
        strict: bool = False,
        format_options: IniFormatOptions | None = None,
    ) -> ConstructFile:
        """Open a `.ini`/`.inc` entry AST, run `mutator(doc)` in-place, and record format options."""
        doc = self.open_ini(entry_name, strict=strict)
        mutator(doc)
        if format_options is not None:
            state = self._ini_asts[_normalize_entry_path(entry_name)]
            state.format_options = format_options
            state.format_options_set = True
        return doc

    def edit_str(
        self,
        entry_name: str,
        mutator: Callable[[StrDocument], None],
        *,
        strict: bool = False,
        format_options: StrFormatOptions | None = None,
    ) -> StrDocument:
        """Open a `.str` entry AST, run `mutator(doc)` in-place, and record format options."""
        doc = self.open_str(entry_name, strict=strict)
        mutator(doc)
        if format_options is not None:
            state = self._str_asts[_normalize_entry_path(entry_name)]
            state.format_options = format_options
            state.format_options_set = True
        return doc

    def edit_lua(
        self,
        entry_name: str,
        mutator: Callable[[LuaDocument], None],
        *,
        strict: bool = False,
        format_options: LuaFormatOptions | None = None,
        allow_ini_comments: bool = False,
        dialect: LuaDialectInput = DEFAULT_LUA_VERSION,
    ) -> LuaDocument:
        """Open a `.lua` entry document, run `mutator(doc)` in-place, and record format options."""
        doc = self.open_lua(
            entry_name,
            strict=strict,
            allow_ini_comments=allow_ini_comments,
            dialect=dialect,
        )
        mutator(doc)
        if format_options is not None:
            state = self._lua_asts[_normalize_entry_path(entry_name)]
            state.format_options = format_options
            state.format_options_set = True
        return doc

    def open_map(
        self,
        entry_name: str,
        *,
        max_bytes: int | None = None,
    ) -> MapFile:
        """
        Parse a `.map` archive entry zero-copy into a cached handle-free `MapFile`.

        Subsequent calls for the same case-insensitive entry path return the same
        mutable `MapFile` instance until committed or discarded. Opening an entry
        does not mark it modified until mutated or compression is overridden.
        """
        self._ensure_open()
        limit = _validate_map_max_bytes(max_bytes)
        key = _normalize_entry_path(entry_name)
        if not key.endswith(".map"):
            raise MapParseError(f"Expected a '.map' archive entry, got '{entry_name}'.")
        if key in self._map_asts:
            return self._map_asts[key].doc

        if key in self._raw_overrides:
            canon_name, raw_buf = self._raw_overrides[key]
            doc = open_map(raw_buf, max_bytes=limit)
            self._raw_overrides.pop(key, None)
            state = _OpenedMapEntry(
                canon_name=canon_name,
                doc=doc,
                compressed=doc.was_compressed,
                initial_ckmp_hash=None,
                from_raw_override=True,
            )
        else:
            read_limit = (MAX_MAP_UNCOMPRESSED_SIZE if limit is None else limit) + 1
            canon_name, raw_buf = self._read_source_bytes(
                entry_name, max_bytes=read_limit
            )
            doc = open_map(raw_buf, max_bytes=limit)
            state = _OpenedMapEntry(
                canon_name=canon_name,
                doc=doc,
                compressed=doc.was_compressed,
                initial_ckmp_hash=_digest_bytes(doc.serialize_ckmp()),
                from_raw_override=False,
            )

        self._map_asts[key] = state
        self._removed_keys.discard(key)
        return doc

    def edit_map(
        self,
        entry_name: str,
        mutator: Callable[[MapFile], None],
        *,
        compressed: bool | None = None,
        max_bytes: int | None = None,
    ) -> MapFile:
        """Open a `.map` entry, run `mutator(map_file)` in-place, and optionally set compression."""
        doc = self.open_map(entry_name, max_bytes=max_bytes)
        mutator(doc)
        if compressed is not None:
            state = self._map_asts[_normalize_entry_path(entry_name)]
            state.compressed = compressed
            state.compression_overridden = compressed != state.doc.was_compressed
        return doc

    def format_entries(
        self,
        filter_pattern: str = "*",
        *,
        strict: bool = False,
        options: IniFormatOptions | None = None,
        str_options: StrFormatOptions | None = None,
        lua_options: LuaFormatOptions | None = None,
    ) -> list[str]:
        """Load and apply formatting options to all matching `.ini`, `.inc`, `.str`, and `.lua` entries."""
        self._ensure_open()
        ini_opts = options if options is not None else IniFormatOptions()
        effective_str_opts = _resolve_str_format_options(options, str_options)
        effective_lua_opts = _resolve_lua_format_options(options, lua_options)
        formatted_names: list[str] = []

        for key, entry_name in self._iter_active_entries():
            if not _matches_glob(entry_name, filter_pattern):
                continue

            if key.endswith(".str"):
                self.open_str(entry_name, strict=strict)
                str_state = self._str_asts[key]
                str_state.format_options = effective_str_opts
                str_state.format_options_set = True
                formatted_names.append(str_state.canon_name)
            elif key.endswith(".lua"):
                self.open_lua(
                    entry_name,
                    strict=strict,
                    allow_ini_comments=effective_lua_opts.allow_ini_comments,
                    dialect=effective_lua_opts.dialect,
                )
                lua_state = self._lua_asts[key]
                lua_state.format_options = effective_lua_opts
                lua_state.format_options_set = True
                formatted_names.append(lua_state.canon_name)
            elif key.endswith((".ini", ".inc")):
                self.open_ini(entry_name, strict=strict)
                ini_state = self._ini_asts[key]
                ini_state.format_options = ini_opts
                ini_state.format_options_set = True
                formatted_names.append(ini_state.canon_name)

        return formatted_names

    def apply_stage(
        self, stage: EntryStage, *, filter_pattern: str = "*", strict: bool = False
    ) -> list[str]:
        """Apply a pluggable `EntryStage` to matching entries in the archive or overlay."""
        self._ensure_open()
        applied: list[str] = []

        for key, entry_name in self._iter_active_entries():
            if not _matches_glob(entry_name, filter_pattern) or not stage.matches(
                entry_name
            ):
                continue

            canon_name, raw_buf = self._read_current_bytes(key, entry_name)
            transformed = stage.apply(canon_name, raw_buf, strict=strict)
            if transformed != raw_buf:
                self.put_bytes(canon_name, transformed)
            applied.append(canon_name)

        return applied

    def put_bytes(self, entry_name: str, data: Buffer) -> None:
        """Stage a raw binary or text payload for `entry_name` (replacing existing or adding new)."""
        self._ensure_open()
        if not entry_name:
            raise ValueError("Entry path cannot be empty.")
        canon_name = _to_big_path(entry_name)
        key = _normalize_entry_path(canon_name)
        self._ini_asts.pop(key, None)
        self._str_asts.pop(key, None)
        self._lua_asts.pop(key, None)
        self._map_asts.pop(key, None)
        self._removed_keys.discard(key)
        self._raw_overrides[key] = (canon_name, bytes(data))

    def remove(self, entry_name: str) -> bool:
        """Mark `entry_name` as removed from the staged output."""
        self._ensure_open()
        key = _normalize_entry_path(entry_name)
        existed = (
            key in self._base_entries_by_key
            or key in self._ini_asts
            or key in self._str_asts
            or key in self._lua_asts
            or key in self._map_asts
            or key in self._raw_overrides
        ) and key not in self._removed_keys
        self._ini_asts.pop(key, None)
        self._str_asts.pop(key, None)
        self._lua_asts.pop(key, None)
        self._map_asts.pop(key, None)
        self._raw_overrides.pop(key, None)
        if key in self._base_entries_by_key:
            self._removed_keys.add(key)
        return existed

    def _collect_ast_entry(
        self,
        key: str,
        state: _OpenedIniEntry | _OpenedStrEntry | _OpenedLuaEntry,
        staged_by_key: dict[str, tuple[str, bytes]],
        modified: list[str],
        added: list[str],
    ) -> None:
        """Render and record a dirty AST entry while emitting format warnings on explicit options."""
        if state.format_options_set:
            payload = _render_ast_bytes(state, warn=True)
            is_dirty = (
                state.from_raw_override
                or key not in self._base_entries_by_key
                or _digest_bytes(payload) != state.initial_raw_hash
            )
            if not is_dirty:
                return
        else:
            if not self._is_ast_dirty(key, state):
                return
            payload = _render_ast_bytes(state, warn=True)
        staged_by_key[key] = (state.canon_name, payload)
        if key in self._base_entries_by_key:
            modified.append(state.canon_name)
        else:
            added.append(state.canon_name)

    def _collect_staged_payloads(
        self,
    ) -> tuple[list[tuple[str, bytes]], list[str], list[str], list[str]]:
        """Build `(entry_name, encoded_or_raw_bytes)` pairs for dirty entries and classify changes."""
        self._ensure_open()
        staged_by_key: dict[str, tuple[str, bytes]] = {}
        modified: list[str] = []
        added: list[str] = []

        for key, ini_state in self._ini_asts.items():
            self._collect_ast_entry(key, ini_state, staged_by_key, modified, added)

        for key, str_state in self._str_asts.items():
            self._collect_ast_entry(key, str_state, staged_by_key, modified, added)

        for key, lua_state in self._lua_asts.items():
            self._collect_ast_entry(key, lua_state, staged_by_key, modified, added)

        for key, map_state in self._map_asts.items():
            if not self._is_map_dirty(key, map_state):
                continue
            staged_by_key[key] = (map_state.canon_name, map_state.render_bytes())
            if key in self._base_entries_by_key:
                modified.append(map_state.canon_name)
            else:
                added.append(map_state.canon_name)

        for key, (canon_name, buf) in self._raw_overrides.items():
            staged_by_key[key] = (canon_name, buf)
            if key in self._base_entries_by_key:
                modified.append(canon_name)
            else:
                added.append(canon_name)

        removed = [
            _to_big_path(self._base_entries_by_key[k][0])
            for k in sorted(self._removed_keys)
            if k in self._base_entries_by_key
        ]
        return list(staged_by_key.values()), sorted(modified), sorted(added), removed

    def _pack_merged_memory(
        self,
        staged_pairs: list[tuple[str, bytes]],
        progress_callback: Callable[[_big.ProgressReport], bool | None] | None = None,
    ) -> bytes:
        """Merge `staged_pairs` onto untouched source entries and pack into BIG4 bytes."""
        staged_map = {
            _normalize_entry_path(name): (name, buf) for name, buf in staged_pairs
        }

        merged: list[tuple[str, bytes]] = []
        for entry in self._source_handle.get_entries():
            key = _normalize_entry_path(entry.name)
            if key in self._removed_keys:
                continue
            if key in staged_map:
                merged.append(staged_map.pop(key))
            else:
                merged.append(
                    (
                        _to_big_path(entry.name),
                        self._source_handle.read_entry(entry.name),
                    )
                )

        merged.extend(staged_map.values())
        return pack_to_memory(merged, progress_callback=progress_callback)

    def to_patch_memory(
        self,
        progress_callback: Callable[[_big.ProgressReport], bool | None] | None = None,
    ) -> bytes:
        """Serialize only modified and added entries into a standalone BIG4 patch buffer."""
        staged_pairs, _, _, _ = self._collect_staged_payloads()
        return pack_to_memory(staged_pairs, progress_callback=progress_callback)

    def _validate_output_not_source(self, dest: Path) -> None:
        """Raise ValueError if `dest` resolves to an open source or mounted overlay archive."""
        resolved_dest = dest.resolve()
        if isinstance(self._source_handle, _big.BigOverlay):
            source_paths = self._source_handle.mounted_archives
        else:
            source_paths = [self._source_handle.file_path]
        for src_path in source_paths:
            if resolved_dest == src_path.resolve():
                raise ValueError(
                    f"Target output path cannot overwrite an input archive: {dest}"
                )

    def save_patch(
        self,
        output_file: str | os.PathLike[str],
        progress_callback: Callable[[_big.ProgressReport], bool | None] | None = None,
    ) -> TransformResult:
        """Write a standalone BIG4 patch containing modified and added entries atomically to disk."""
        staged_pairs, modified, added, removed = self._collect_staged_payloads()
        dest_candidate = Path(output_file)
        self._validate_output_not_source(dest_candidate)
        patch_bytes = pack_to_memory(staged_pairs, progress_callback=progress_callback)
        dest = write_atomic_bytes(dest_candidate, patch_bytes)
        logger.info(
            "Wrote pipeline delta patch to %s (%d bytes)",
            dest.resolve(),
            len(patch_bytes),
        )
        return TransformResult(
            modified_entries=modified,
            added_entries=added,
            removed_entries=removed,
            output_bytes=None,
            output_path=dest,
        )

    def to_memory(
        self,
        progress_callback: Callable[[_big.ProgressReport], bool | None] | None = None,
    ) -> bytes:
        """Serialize the full merged archive (unchanged base entries + staged edits/additions) into memory."""
        staged_pairs, _, _, _ = self._collect_staged_payloads()
        return self._pack_merged_memory(
            staged_pairs, progress_callback=progress_callback
        )

    def save(
        self,
        output_file: str | os.PathLike[str],
        progress_callback: Callable[[_big.ProgressReport], bool | None] | None = None,
    ) -> TransformResult:
        """Stream untouched source ranges and staged edits atomically into `output_file`."""
        staged_pairs, modified, added, removed = self._collect_staged_payloads()
        dest = Path(output_file)
        if dest.exists() and dest.is_dir():
            raise ValueError(f"Target output path cannot be a directory: {dest}")
        if not dest.parent.is_dir():
            raise FileNotFoundError(
                f"Target output directory '{dest.parent}' does not exist."
            )
        self._validate_output_not_source(dest)

        staged_map = {
            _normalize_entry_path(name): (name, buf) for name, buf in staged_pairs
        }
        sources: list[tuple[str, bytes] | tuple[str, Path, int, int]] = []

        if isinstance(self._source_handle, _big.BigOverlay):
            for overlay_entry in self._source_handle.get_entries():
                key = _normalize_entry_path(overlay_entry.name)
                if key in self._removed_keys:
                    continue
                if key in staged_map:
                    sources.append(staged_map.pop(key))
                else:
                    sources.append(
                        (
                            _to_big_path(overlay_entry.name),
                            overlay_entry.source_archive,
                            int(overlay_entry.offset),
                            int(overlay_entry.size),
                        )
                    )
        else:
            source_path = self._source_handle.file_path
            for entry in self._source_handle.get_entries():
                key = _normalize_entry_path(entry.name)
                if key in self._removed_keys:
                    continue
                if key in staged_map:
                    sources.append(staged_map.pop(key))
                else:
                    sources.append(
                        (
                            _to_big_path(entry.name),
                            source_path,
                            int(entry.offset),
                            int(entry.size),
                        )
                    )

        sources.extend(staged_map.values())
        _big.BigPacker.pack_from_sources(
            sources, dest, progress_callback=progress_callback
        )
        logger.info(
            "Wrote transformed archive to %s (%d entries)",
            dest.resolve(),
            len(sources),
        )
        return TransformResult(
            modified_entries=modified,
            added_entries=added,
            removed_entries=removed,
            output_bytes=None,
            output_path=dest,
        )


def transform_archive(
    source: ArchiveInput,
    output_file: str | os.PathLike[str] | None = None,
    *,
    transforms: Mapping[str, Callable[[ConstructFile], None]] | None = None,
    stages: Sequence[EntryStage] | None = None,
    filter_pattern: str | None = None,
    format_options: IniFormatOptions | None = None,
    str_format_options: StrFormatOptions | None = None,
    lua_format_options: LuaFormatOptions | None = None,
    strict: bool = False,
    patch_only: bool = False,
    progress_callback: Callable[[_big.ProgressReport], bool | None] | None = None,
) -> TransformResult:
    """
    Execute an in-memory archive-to-AST transformation pipeline and return a `TransformResult`.

    Parameters
    ----------
    source : str | os.PathLike[str] | BigArchive | BigOverlay
        Source `.big` file path, open `BigArchive`, or open `BigOverlay`.
    output_file : str | os.PathLike[str] | None, default=None
        Optional output `.big` file path written atomically. When `None`, serialized
        bytes are returned in `TransformResult.output_bytes`.
    transforms : Mapping[str, Callable[[ConstructFile], None]] | None, default=None
        Mapping of `{entry_name: mutator_fn}` applied to matching `.ini`/`.inc` ASTs.
    stages : Sequence[EntryStage] | None, default=None
        Optional ordered sequence of pluggable `EntryStage` transformations.
    filter_pattern : str | None, default=None
        Optional glob pattern for batch formatting or `EntryStage` application.
    format_options : IniFormatOptions | None, default=None
        Optional `IniFormatOptions` applied during INI/INC AST serialization (and projected
        onto `.str` and `.lua` entries when dedicated options are `None`).
    str_format_options : StrFormatOptions | None, default=None
        Optional `StrFormatOptions` applied during `.str` AST serialization.
    lua_format_options : LuaFormatOptions | None, default=None
        Optional `LuaFormatOptions` applied during `.lua` document serialisation.
    strict : bool, default=False
        Whether to enforce strict structural parsing on `.ini`/`.inc`/`.str`/`.lua` entries.
    patch_only : bool, default=False
        If True, serializes only modified and added entries into a delta patch `.big`.
    progress_callback : Callable[[ProgressReport], bool | None] | None, default=None
        Optional progress/cancellation callback forwarded to packing.

    Returns
    -------
    TransformResult
        Summary of modified/added/removed entries and either `output_bytes` or `output_path`.
    """
    with ArchiveEditor(source) as editor:
        if transforms:
            for entry_name, mutator in transforms.items():
                editor.edit_ini(
                    entry_name, mutator, strict=strict, format_options=format_options
                )

        if stages:
            for stage in stages:
                editor.apply_stage(
                    stage, filter_pattern=filter_pattern or "*", strict=strict
                )
        elif filter_pattern is not None:
            editor.format_entries(
                filter_pattern,
                strict=strict,
                options=format_options,
                str_options=str_format_options,
                lua_options=lua_format_options,
            )
        elif (
            format_options is not None
            or str_format_options is not None
            or lua_format_options is not None
        ) and not transforms:
            editor.format_entries(
                "*",
                strict=strict,
                options=format_options,
                str_options=str_format_options,
                lua_options=lua_format_options,
            )

        if output_file is not None:
            if patch_only:
                return editor.save_patch(
                    output_file, progress_callback=progress_callback
                )
            return editor.save(output_file, progress_callback=progress_callback)

        staged_pairs, modified, added, removed = editor._collect_staged_payloads()
        payload = (
            pack_to_memory(staged_pairs, progress_callback=progress_callback)
            if patch_only
            else editor._pack_merged_memory(
                staged_pairs, progress_callback=progress_callback
            )
        )
        return TransformResult(
            modified_entries=modified,
            added_entries=added,
            removed_entries=removed,
            output_bytes=payload,
            output_path=None,
        )
