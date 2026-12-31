"""
@file src/lotm/_core/__init__.pyi
@brief Package stub hub for the private C++ native extension core.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from typing import Literal, TypeAlias

from . import big, hash, ini, lua, map, strings

LineEndingLiteral: TypeAlias = Literal["\r\n", "\n"]

class EncodingError(ValueError): ...

class EncodeResult:
    @property
    def data(self) -> bytes: ...
    @property
    def encoding(self) -> str: ...
    @property
    def fell_back_to_utf8(self) -> bool: ...
    @property
    def warning(self) -> str | None: ...
    def __eq__(self, other: object) -> bool: ...

def encode_text(
    text: str,
    *,
    encoding: str = "utf-8",
    line_ending: LineEndingLiteral | None = None,
    strict_encoding: bool = True,
    context: str = "",
) -> EncodeResult: ...
def is_unsafe_ntfs_component(name: str) -> bool: ...

# Windows separator contract: both helpers match preferred_separator ('\\') only.
def has_win32_namespace_prefix(path: str) -> bool: ...
def is_drive_relative_path(path: str) -> bool: ...

__all__ = [
    "EncodeResult",
    "EncodingError",
    "LineEndingLiteral",
    "big",
    "encode_text",
    "has_win32_namespace_prefix",
    "hash",
    "ini",
    "is_drive_relative_path",
    "is_unsafe_ntfs_component",
    "lua",
    "map",
    "strings",
]
