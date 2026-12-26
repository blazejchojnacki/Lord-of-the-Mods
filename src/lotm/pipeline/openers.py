"""
@file src/lotm/pipeline/openers.py
@brief Direct zero-copy AST openers bridging lotm.big archives with lotm.ini, lotm.strings, lotm.lua, and lotm.map.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path

from lotm._core import big as _big
from lotm.big._paths import _normalize_entry_path, _to_big_path
from lotm.ini import MAX_INI_FILE_SIZE, ConstructFile, parse_ini
from lotm.lua import (
    DEFAULT_LUA_VERSION,
    MAX_LUA_SCRIPT_SIZE,
    LuaDialectInput,
    LuaDocument,
    parse_lua,
)
from lotm.map import MAX_MAP_UNCOMPRESSED_SIZE, MapFile, MapParseError, open_map
from lotm.map.parser import _validate_max_bytes as _validate_map_max_bytes
from lotm.strings import MAX_STR_FILE_SIZE, StrDocument, parse_str

from .editor import ArchiveInput


def _read_entry_from_big(
    archive: ArchiveInput,
    entry_name: str,
    *,
    max_bytes: int | None,
    domain_max: int,
) -> tuple[str, bytes]:
    """Resolve and read bounded bytes for `entry_name` from a BIG archive, overlay, or path."""
    if max_bytes is not None:
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
            raise TypeError(
                f"max_bytes must be an integer or None, not {type(max_bytes).__name__}."
            )
        if max_bytes < 0 or max_bytes > domain_max:
            raise ValueError(f"max_bytes must be between 0 and {domain_max}.")
    read_limit = (domain_max if max_bytes is None else max_bytes) + 1
    if isinstance(archive, (_big.BigArchive, _big.BigOverlay)):
        resolved = archive.resolve(entry_name)
        canon_name = _to_big_path(resolved.name)
        return canon_name, archive.read_entry(resolved.name, max_bytes=read_limit)
    arc_path = Path(archive)
    if not arc_path.is_file():
        raise FileNotFoundError(f"Archive not found: {arc_path}")
    with _big.BigArchive(arc_path) as handle:
        resolved = handle.resolve(entry_name)
        canon_name = _to_big_path(resolved.name)
        return canon_name, handle.read_entry(resolved.name, max_bytes=read_limit)


def open_ini_from_big(
    archive: ArchiveInput,
    entry_name: str,
    *,
    strict: bool = False,
    max_bytes: int | None = None,
) -> ConstructFile:
    """
    Parse a `.ini` or `.inc` entry directly from a BIG archive or overlay into a `ConstructFile`.

    Parameters
    ----------
    archive : str | os.PathLike[str] | BigArchive | BigOverlay
        Source `.big` file path, open `BigArchive`, or open `BigOverlay`.
    entry_name : str
        Case-insensitive virtual path inside the archive (forward or back slashes).
    strict : bool, default=False
        If True, raises `IniParseError` on structural syntax errors.
    max_bytes : int | None, default=None
        Optional byte ceiling enforced before parsing (raises `IniSecurityError` if exceeded).

    Returns
    -------
    ConstructFile
        Parsed INI/INC AST preserving detected source encoding and line endings.

    Raises
    ------
    FileNotFoundError
        If `archive` is a filesystem path that does not point to a file.
    BigEntryNotFoundError
        If `entry_name` does not exist in `archive`.
    BigArchiveError
        If `archive` is closed or cannot be read.
    BigFormatError
        If the archive header or entry bounds are corrupt.
    ValueError
        If `max_bytes` is negative or exceeds `MAX_INI_FILE_SIZE`.
    IniSecurityError
        If the entry payload exceeds `max_bytes` or `MAX_INI_FILE_SIZE`.
    IniParseError
        If `entry_name` has an unsupported extension or `strict=True` encounters syntax errors.
    """
    canon_name, raw = _read_entry_from_big(
        archive, entry_name, max_bytes=max_bytes, domain_max=MAX_INI_FILE_SIZE
    )
    return parse_ini(canon_name, strict=strict, file_content=raw, max_bytes=max_bytes)


def open_str_from_big(
    archive: ArchiveInput,
    entry_name: str,
    *,
    strict: bool = False,
    max_bytes: int | None = None,
) -> StrDocument:
    """
    Parse a `.str` localization entry directly from a BIG archive or overlay into a `StrDocument`.

    Parameters
    ----------
    archive : str | os.PathLike[str] | BigArchive | BigOverlay
        Source `.big` file path, open `BigArchive`, or open `BigOverlay`.
    entry_name : str
        Case-insensitive virtual path inside the archive (forward or back slashes).
    strict : bool, default=False
        If True, raises `StrParseError` on malformed `.str` entries.
    max_bytes : int | None, default=None
        Optional byte ceiling enforced before parsing (raises `StrSecurityError` if exceeded).

    Returns
    -------
    StrDocument
        Parsed STR AST preserving detected source encoding and line endings.

    Raises
    ------
    FileNotFoundError
        If `archive` is a filesystem path that does not point to a file.
    BigEntryNotFoundError
        If `entry_name` does not exist in `archive`.
    BigArchiveError
        If `archive` is closed or cannot be read.
    BigFormatError
        If the archive header or entry bounds are corrupt.
    ValueError
        If `max_bytes` is negative or exceeds `MAX_STR_FILE_SIZE`.
    StrSecurityError
        If the entry payload exceeds `max_bytes` or `MAX_STR_FILE_SIZE`.
    StrParseError
        If `entry_name` has an unsupported extension or `strict=True` encounters syntax errors.
    """
    canon_name, raw = _read_entry_from_big(
        archive, entry_name, max_bytes=max_bytes, domain_max=MAX_STR_FILE_SIZE
    )
    return parse_str(canon_name, strict=strict, file_content=raw, max_bytes=max_bytes)


def open_lua_from_big(
    archive: ArchiveInput,
    entry_name: str,
    *,
    strict: bool = False,
    allow_ini_comments: bool = False,
    dialect: LuaDialectInput = DEFAULT_LUA_VERSION,
    max_bytes: int | None = None,
) -> LuaDocument:
    """
    Parse a `.lua` script entry directly from a BIG archive or overlay into a `LuaDocument`.

    Parameters
    ----------
    archive : str | os.PathLike[str] | BigArchive | BigOverlay
        Source `.big` file path, open `BigArchive`, or open `BigOverlay`.
    entry_name : str
        Case-insensitive virtual path inside the archive (forward or back slashes).
    strict : bool, default=False
        If True, raises `LuaParseError` on syntax errors.
    allow_ini_comments : bool, default=False
        If True, accepts SAGE INI-style semicolon comments inside Lua scripts.
    dialect : LuaDialect | str, default="4.0"
        Target Lua dialect version for parsing.
    max_bytes : int | None, default=None
        Optional byte ceiling enforced before parsing (raises `LuaSecurityError` if exceeded).

    Returns
    -------
    LuaDocument
        Parsed Lua document preserving detected source encoding and line endings.

    Raises
    ------
    FileNotFoundError
        If `archive` is a filesystem path that does not point to a file.
    BigEntryNotFoundError
        If `entry_name` does not exist in `archive`.
    BigArchiveError
        If `archive` is closed or cannot be read.
    BigFormatError
        If the archive header or entry bounds are corrupt.
    ValueError
        If `max_bytes` is negative or exceeds `MAX_LUA_SCRIPT_SIZE`, or `dialect` is unknown.
    LuaSecurityError
        If the entry payload exceeds `max_bytes` or `MAX_LUA_SCRIPT_SIZE`.
    LuaParseError
        If `entry_name` has an unsupported extension or `strict=True` encounters syntax errors.
    """
    canon_name, raw = _read_entry_from_big(
        archive, entry_name, max_bytes=max_bytes, domain_max=MAX_LUA_SCRIPT_SIZE
    )
    return parse_lua(
        canon_name,
        strict=strict,
        file_content=raw,
        allow_ini_comments=allow_ini_comments,
        dialect=dialect,
        max_bytes=max_bytes,
    )


def open_map_from_big(
    archive: ArchiveInput,
    entry_name: str,
    *,
    max_bytes: int | None = None,
) -> MapFile:
    """
    Parse a `.map` entry directly from a BIG archive or overlay into a handle-free `MapFile`.

    Parameters
    ----------
    archive : str | os.PathLike[str] | BigArchive | BigOverlay
        Source `.big` file path, open `BigArchive`, or open `BigOverlay`.
    entry_name : str
        Case-insensitive virtual path inside the archive (forward or back slashes).
    max_bytes : int | None, default=None
        Optional byte ceiling enforced on both raw input and uncompressed `CkMp` size
        (`1..MAX_MAP_UNCOMPRESSED_SIZE`; booleans rejected with `TypeError`).

    Returns
    -------
    MapFile
        Handle-free parsed map container.

    Raises
    ------
    FileNotFoundError
        If `archive` is a filesystem path that does not point to a file.
    BigEntryNotFoundError
        If `entry_name` does not exist in `archive`.
    BigArchiveError
        If `archive` is closed or cannot be read.
    TypeError
        If `max_bytes` is not an integer or `None`.
    ValueError
        If `max_bytes` is outside `1..MAX_MAP_UNCOMPRESSED_SIZE`.
    MapParseError
        If `entry_name` does not have a `.map` extension or payload is malformed.
    MapSecurityError
        If the entry payload exceeds `max_bytes` or map security limits.
    """
    limit = _validate_map_max_bytes(max_bytes)
    if not _normalize_entry_path(entry_name).endswith(".map"):
        raise MapParseError(f"Expected a '.map' archive entry, got '{entry_name}'.")
    canon_name, raw = _read_entry_from_big(
        archive, entry_name, max_bytes=limit, domain_max=MAX_MAP_UNCOMPRESSED_SIZE
    )
    _ = canon_name
    return open_map(raw, max_bytes=limit)
