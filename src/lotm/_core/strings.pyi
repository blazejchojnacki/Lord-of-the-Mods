"""
@file src/lotm/_core/strings.pyi
@brief Type stubs for the native lotm._core.strings C++ submodule.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

import os
from collections.abc import Buffer, Iterator, Sequence
from typing import TypeAlias, overload

LEVEL_INDENT: str
DEFAULT_END: str
MAX_STR_FILE_SIZE: int
SAGE_MAX_BLOCK_NAME_LEN: int
SAGE_MAX_IDENTIFIER_LEN: int

class StrError(ValueError): ...
class StrParseError(StrError): ...
class StrIoError(StrError): ...
class StrSecurityError(StrError): ...
class StrAmbiguousMatchError(StrError): ...

class StrFormatOptions:
    indent: str
    normalize_end_tokens: bool
    normalize_header_spacing: bool
    normalize_comments: bool
    coalesce_blank_lines: bool
    def __init__(
        self,
        indent: str = "    ",
        normalize_end_tokens: bool = False,
        normalize_header_spacing: bool = False,
        normalize_comments: bool = False,
        coalesce_blank_lines: bool = False,
    ) -> None: ...
    def __eq__(self, other: object) -> bool: ...

class CommentNode:
    text: str
    def __init__(self, text: str = "") -> None: ...
    def __eq__(self, other: object) -> bool: ...

class StatementNode:
    text: str
    comment: str
    def __init__(self, text: str = "", comment: str = "") -> None: ...
    def __eq__(self, other: object) -> bool: ...

StrChildNode: TypeAlias = CommentNode | StatementNode

class StrEntry:
    category: str
    identifier: str
    comment: str
    header_comment: str
    end_token: str
    end_comment: str
    items: list[StrChildNode]
    def __init__(
        self,
        category: str,
        identifier: str,
        comment: str = "",
        header_comment: str = "",
        end_token: str = "End",
        end_comment: str = "",
        items: Sequence[StrChildNode] = (),
    ) -> None: ...
    def append(self, item: StrChildNode) -> None: ...
    def __len__(self) -> int: ...
    def __getitem__(self, index: int) -> StrChildNode: ...
    def __setitem__(self, index: int, item: StrChildNode) -> None: ...
    def __iter__(self) -> Iterator[StrChildNode]: ...
    def get_text(self, default: str | None = None) -> str | None: ...
    def set_text(self, text: str) -> None: ...
    def print(self, options: StrFormatOptions | None = None) -> str: ...
    def __eq__(self, other: object) -> bool: ...

StrDocEntry: TypeAlias = StrEntry | CommentNode | StatementNode

class StrDocument:
    name: str
    entries: list[StrDocEntry]
    errors: list[str]
    def __init__(
        self,
        name: str = "",
        entries: Sequence[StrDocEntry] = (),
        errors: Sequence[str] = (),
    ) -> None: ...
    def append(self, entry: StrDocEntry) -> None: ...
    def __len__(self) -> int: ...
    def __getitem__(self, index: int) -> StrDocEntry: ...
    def __setitem__(self, index: int, entry: StrDocEntry) -> None: ...
    def __iter__(self) -> Iterator[StrDocEntry]: ...
    def find_entry(
        self,
        category_or_key: str,
        identifier: str | None = None,
    ) -> StrEntry | None: ...
    def find_all(
        self,
        category_or_key: str,
        identifier: str | None = None,
    ) -> list[StrEntry]: ...
    def get_text(self, key: str, default: str | None = None) -> str | None: ...
    def set_text(self, key: str, text: str) -> None: ...
    @overload
    def remove(self, target: StrDocEntry) -> bool: ...
    @overload
    def remove(self, targets: Sequence[StrDocEntry]) -> int: ...
    def print(self, options: StrFormatOptions | None = None) -> str: ...
    def __eq__(self, other: object) -> bool: ...

class StrParser:
    @staticmethod
    def parse_file(
        file_path: str | os.PathLike[str],
        strict: bool = False,
        file_content: str | None = None,
    ) -> StrDocument: ...

def parse_str_buffer(
    file_path: str | os.PathLike[str],
    strict: bool,
    file_buffer: Buffer,
) -> StrDocument: ...
def scan_str_for_errors(file_path: str | os.PathLike[str]) -> list[str]: ...
