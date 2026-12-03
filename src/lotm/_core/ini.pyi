"""
@file src/lotm/_core/ini.pyi
@brief Type stubs for the native lotm._core.ini C++ submodule.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

import os
from collections.abc import Buffer, Iterator, Sequence
from pathlib import Path
from typing import TypeAlias, overload

LEVEL_INDENT: str
DEFAULT_END: str
MAX_INI_DEPTH: int
MAX_INI_FILE_SIZE: int
SAGE_MAX_BLOCK_NAME_LEN: int
SAGE_MAX_IDENTIFIER_LEN: int

class IniParseError(ValueError): ...

class DelimiterGroup:
    @overload
    def __init__(self) -> None: ...
    @overload
    def __init__(
        self,
        levels: Sequence[Sequence[str]],
        optional_levels: Sequence[int] = (),
        name: str = "",
    ) -> None: ...
    @staticmethod
    def from_builtin(group_index: int) -> DelimiterGroup: ...
    @staticmethod
    def from_str_schema() -> DelimiterGroup: ...
    @staticmethod
    def builtin_count() -> int: ...
    @property
    def name(self) -> str: ...
    @property
    def is_static(self) -> bool: ...
    @property
    def is_str_schema(self) -> bool: ...
    @property
    def schema_index(self) -> int | None: ...
    @property
    def optional_levels(self) -> list[int]: ...
    def is_optional_level(self, schema_index: int) -> bool: ...
    def mandatory_depth_of(self, schema_index: int) -> int: ...
    def first_schema_index_for_depth(self, logical_depth: int) -> int: ...
    def to_list(self) -> list[list[str]]: ...
    def __len__(self) -> int: ...
    def __getitem__(self, index: int) -> list[str]: ...
    def __iter__(self) -> Iterator[list[str]]: ...
    def __eq__(self, other: object) -> bool: ...

class FormatOptions:
    indent: str
    enforce_equals: bool
    normalize_end_tokens: bool
    normalize_header_spacing: bool
    normalize_statement_equals: bool
    normalize_comments: bool
    coalesce_blank_lines: bool
    def __init__(
        self,
        indent: str = "    ",
        enforce_equals: bool = False,
        normalize_end_tokens: bool = False,
        normalize_header_spacing: bool = False,
        normalize_statement_equals: bool = False,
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

class IncludeNode:
    raw_path: str
    comment: str
    def __init__(self, raw_path: str = "", comment: str = "") -> None: ...
    @property
    def clean_path(self) -> str: ...
    def __eq__(self, other: object) -> bool: ...

class DefineNode:
    text: str
    comment: str
    def __init__(self, text: str = "", comment: str = "") -> None: ...
    def __eq__(self, other: object) -> bool: ...

class ScriptNode:
    name: str
    identifier: str
    comment: str
    header_comment: str
    end_token: str
    end_comment: str
    content: list[str]
    def __init__(
        self,
        name: str = "BeginScript",
        identifier: str = "",
        comment: str = "",
        header_comment: str = "",
        end_token: str = "EndScript",
        end_comment: str = "",
        content: Sequence[str] = (),
    ) -> None: ...
    def print(
        self,
        level: int = 0,
        file_type: str = ".ini",
        options: FormatOptions | None = None,
    ) -> str: ...
    def __eq__(self, other: object) -> bool: ...

AstNode: TypeAlias = (
    CommentNode | StatementNode | IncludeNode | DefineNode | ScriptNode | ConstructLevel
)
StrChildNode: TypeAlias = CommentNode | StatementNode

class ConstructLevel:
    _class: str
    name: str
    identifier: str
    comment: str
    header_comment: str
    end_token: str
    end_comment: str
    canonical_class: str
    missing_equals: bool
    items: list[AstNode]
    def __init__(
        self,
        _class: str = "",
        name: str = "",
        identifier: str = "",
        comment: str = "",
        header_comment: str = "",
        end_token: str = "",
        end_comment: str = "",
        canonical_class: str = "",
        missing_equals: bool = False,
    ) -> None: ...
    def append(self, item: AstNode) -> None: ...
    def find_block(
        self,
        block_class: str,
        name: str | None = None,
        identifier: str | None = None,
        *,
        recursive: bool = False,
    ) -> ConstructLevel | None: ...
    def find_all(
        self,
        block_class: str,
        name: str | None = None,
        identifier: str | None = None,
        *,
        recursive: bool = False,
    ) -> list[ConstructLevel]: ...
    def get_value(self, key: str, default: str | None = None) -> str | None: ...
    def get_all_values(self, key: str) -> list[str]: ...
    def set_value(self, key: str, value: str) -> None: ...
    def remove_value(self, key: str, *, all_occurrences: bool = False) -> bool: ...
    def remove_block(
        self,
        block_class: str,
        name: str | None = None,
        identifier: str | None = None,
    ) -> bool: ...
    def __len__(self) -> int: ...
    def __getitem__(self, index: int) -> AstNode: ...
    def __setitem__(self, index: int, item: AstNode) -> None: ...
    def __iter__(self) -> Iterator[AstNode]: ...
    def print(
        self,
        level: int = 0,
        file_type: str = ".ini",
        options: FormatOptions | None = None,
    ) -> str: ...
    def __eq__(self, other: object) -> bool: ...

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
    def print(self, options: FormatOptions | None = None) -> str: ...
    def __eq__(self, other: object) -> bool: ...

StrDocEntry: TypeAlias = StrEntry | CommentNode | StatementNode
RootItem: TypeAlias = AstNode | StrEntry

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
        category: str,
        identifier: str | None = None,
    ) -> list[StrEntry]: ...
    def get_text(self, key: str, default: str | None = None) -> str | None: ...
    def set_text(self, key: str, text: str) -> None: ...
    def remove_entry(
        self,
        category_or_key: str,
        identifier: str | None = None,
        *,
        all_occurrences: bool = False,
    ) -> bool: ...
    def print(self, options: FormatOptions | None = None) -> str: ...
    def __eq__(self, other: object) -> bool: ...

class StrParser:
    @staticmethod
    def parse_file(
        file_path: str | os.PathLike[str],
        strict: bool = False,
        file_content: str | None = None,
    ) -> StrDocument: ...

class ConstructFile:
    name: str
    delimiters: list[DelimiterGroup]
    active_group: int | None
    start_level: int
    strict: bool
    file_content: str | None
    items: list[RootItem]
    current_level: int
    errors: list[str]
    warnings: list[str]
    @overload
    def __init__(
        self,
        name: str | os.PathLike[str],
        strict: bool,
        file_buffer: Buffer,
    ) -> None: ...
    @overload
    def __init__(
        self,
        name: str | os.PathLike[str] = "",
        strict: bool = False,
        file_content: str | None = None,
    ) -> None: ...
    @overload
    def __init__(
        self,
        name: str | os.PathLike[str],
        delimiters: Sequence[DelimiterGroup] = (),
        start_level: int = 0,
        strict: bool = False,
        file_content: str | None = None,
        active_group: int | None = None,
    ) -> None: ...
    def construct(self, preserve_metadata: bool = False) -> None: ...
    def construct_with_metadata(self) -> None: ...
    def append(self, item: RootItem) -> None: ...
    def find_block(
        self,
        block_class: str,
        name: str | None = None,
        identifier: str | None = None,
        *,
        recursive: bool = False,
    ) -> ConstructLevel | None: ...
    def find_all(
        self,
        block_class: str,
        name: str | None = None,
        identifier: str | None = None,
        *,
        recursive: bool = False,
    ) -> list[ConstructLevel]: ...
    def get_value(self, key: str, default: str | None = None) -> str | None: ...
    def get_all_values(self, key: str) -> list[str]: ...
    def set_value(self, key: str, value: str) -> None: ...
    def remove_value(self, key: str, *, all_occurrences: bool = False) -> bool: ...
    def remove_block(
        self,
        block_class: str,
        name: str | None = None,
        identifier: str | None = None,
    ) -> bool: ...
    def __len__(self) -> int: ...
    def __getitem__(self, index: int) -> RootItem: ...
    def __setitem__(self, index: int, item: RootItem) -> None: ...
    def __iter__(self) -> Iterator[RootItem]: ...
    def print(self, options: FormatOptions | None = None) -> str: ...
    def __eq__(self, other: object) -> bool: ...

def parse_str_buffer(
    file_path: str | os.PathLike[str],
    strict: bool,
    file_buffer: Buffer,
) -> StrDocument: ...
def recognize_structure(
    file_path: str | os.PathLike[str],
    file_content: str | None = None,
) -> tuple[DelimiterGroup | None, int]: ...
def recognize_structure_buffer(
    file_path: str | os.PathLike[str],
    file_buffer: Buffer,
) -> tuple[DelimiterGroup | None, int]: ...
def validate_include(
    node: IncludeNode,
    current_file: str | os.PathLike[str],
    virtual_root: str | os.PathLike[str],
) -> Path: ...
def load_file(
    full_path: str | os.PathLike[str],
) -> tuple[str, list[DelimiterGroup]]: ...
def scan_file_for_errors(file_path: str | os.PathLike[str]) -> list[str]: ...
