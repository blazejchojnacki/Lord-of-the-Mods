"""
@file src/lotm/_core/ini.pyi
@brief Type stubs for the native lotm._core.ini C++ submodule.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

import builtins
import enum
import os
from collections.abc import Buffer, Iterator, Sequence
from pathlib import Path
from typing import Literal, Self, TypeAlias, overload

from . import (
    EncodeResult as EncodeResult,
)
from . import (
    EncodingError as EncodingError,
)
from . import (
    LineEndingLiteral as LineEndingLiteral,
)
from .lua import (
    LuaDialectInput,
    LuaFormatOptions,
)
from .lua import (
    LuaScriptWarning as LuaScriptWarning,
)

LEVEL_INDENT: str
DEFAULT_END: str
MAX_INI_DEPTH: int
MAX_INI_FILE_SIZE: int
SAGE_MAX_BLOCK_NAME_LEN: int
SAGE_MAX_IDENTIFIER_LEN: int

class IniError(ValueError): ...
class IniParseError(IniError): ...
class IniIoError(IniError): ...
class IniSecurityError(IniError): ...
class IniAmbiguousMatchError(IniError): ...

class Arity(enum.Enum):
    Zero = ...
    One = ...
    Two = ...
    Any = ...

DiagnosticSeverity: TypeAlias = Literal["error", "warning"]

class IniDiagnostic:
    @property
    def message(self) -> str: ...
    @property
    def severity(self) -> DiagnosticSeverity: ...
    @property
    def line(self) -> int: ...
    @property
    def column(self) -> int: ...
    @property
    def code(self) -> str: ...
    def __eq__(self, other: object) -> bool: ...

class ChildDelimiterSpec:
    @property
    def raw_token(self) -> str: ...
    @property
    def delimiter(self) -> str: ...
    @property
    def expects_equals(self) -> bool: ...
    @property
    def is_structured_value(self) -> bool: ...
    @property
    def arity(self) -> Arity: ...
    @property
    def is_optional_wrapper(self) -> bool: ...
    def __eq__(self, other: object) -> bool: ...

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
    def builtin_count() -> int: ...
    @property
    def name(self) -> str: ...
    @property
    def is_static(self) -> bool: ...
    @property
    def schema_index(self) -> int | None: ...
    @property
    def optional_levels(self) -> list[int]: ...
    def is_optional_level(self, schema_index: int) -> bool: ...
    def mandatory_depth_of(self, schema_index: int) -> int: ...
    def first_schema_index_for_depth(self, logical_depth: int) -> int: ...
    def can_nest(
        self,
        parent_delimiter: str,
        child_delimiter: str,
        *,
        level: int | None = None,
    ) -> bool: ...
    def allowed_children(
        self,
        parent_delimiter: str | None = None,
        *,
        level: int | None = None,
    ) -> list[str]: ...
    def allowed_child_specs(
        self,
        parent_delimiter: str | None = None,
        *,
        level: int | None = None,
    ) -> list[ChildDelimiterSpec]: ...
    def to_list(self) -> list[list[str]]: ...
    def __len__(self) -> int: ...
    def __getitem__(self, index: int) -> list[str]: ...
    def __iter__(self) -> Iterator[list[str]]: ...
    def __eq__(self, other: object) -> bool: ...

class IniFormatOptions:
    indent: str
    enforce_equals: bool
    normalize_end_tokens: bool
    normalize_header_spacing: bool
    normalize_statement_equals: bool
    normalize_comments: bool
    coalesce_blank_lines: bool
    format_scripts: bool
    lua_options: LuaFormatOptions | None
    preserve_trailing_newline: bool
    def __init__(
        self,
        indent: str = "    ",
        enforce_equals: bool = False,
        normalize_end_tokens: bool = False,
        normalize_header_spacing: bool = False,
        normalize_statement_equals: bool = False,
        normalize_comments: bool = False,
        coalesce_blank_lines: bool = False,
        format_scripts: bool = False,
        lua_options: LuaFormatOptions | None = None,
        preserve_trailing_newline: bool = False,
    ) -> None: ...
    @staticmethod
    def canonical(*, indent: str = "    ") -> IniFormatOptions: ...
    def __eq__(self, other: object) -> bool: ...

class CommentNode:
    text: str
    def __init__(self, text: str = "") -> None: ...
    @property
    def source_line(self) -> int: ...
    @property
    def source_end_line(self) -> int: ...
    def clone(self) -> Self: ...
    def __eq__(self, other: object) -> bool: ...

class StatementNode:
    text: str
    comment: str
    def __init__(self, text: str = "", comment: str = "") -> None: ...
    @property
    def key(self) -> str: ...
    @property
    def value(self) -> str: ...
    @property
    def has_equals(self) -> bool: ...
    @property
    def source_line(self) -> int: ...
    def clone(self) -> Self: ...
    def set_key_value(
        self,
        key: str,
        value: str,
        *,
        has_equals: bool | None = None,
    ) -> None: ...
    def __eq__(self, other: object) -> bool: ...

class IncludeNode:
    raw_path: str
    comment: str
    def __init__(self, raw_path: str = "", comment: str = "") -> None: ...
    @property
    def clean_path(self) -> str: ...
    @property
    def source_line(self) -> int: ...
    def clone(self) -> Self: ...
    def __eq__(self, other: object) -> bool: ...

class DefineNode:
    text: str
    comment: str
    def __init__(self, text: str = "", comment: str = "") -> None: ...
    @property
    def source_line(self) -> int: ...
    def clone(self) -> Self: ...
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
    @property
    def source_line(self) -> int: ...
    @property
    def source_end_line(self) -> int: ...
    def clone(self) -> Self: ...
    def update(
        self,
        *,
        name: str | None = None,
        identifier: str | None = None,
        comment: str | None = None,
        header_comment: str | None = None,
        end_token: str | None = None,
        end_comment: str | None = None,
        content: Sequence[str] | None = None,
    ) -> None: ...
    def print(
        self,
        level: int = 0,
        file_type: str = ".ini",
        options: IniFormatOptions | None = None,
    ) -> str: ...
    def __eq__(self, other: object) -> bool: ...

AstNode: TypeAlias = (
    CommentNode | StatementNode | IncludeNode | DefineNode | ScriptNode | ConstructLevel
)

class ConstructLevel:
    property: str
    delimiter: str
    has_equals: bool
    args: list[str]
    comment: str
    header_comment: str
    end_token: str
    end_comment: str
    expects_equals: bool
    items: list[AstNode]
    def __init__(
        self,
        delimiter: str = "",
        args: Sequence[str] = (),
        property: str = "",
        has_equals: bool = False,
        comment: str = "",
        header_comment: str = "",
        end_token: str = "",
        end_comment: str = "",
        expects_equals: bool = False,
    ) -> None: ...
    @builtins.property
    def expected_arity(self) -> Arity: ...
    @builtins.property
    def source_line(self) -> int: ...
    @builtins.property
    def source_end_line(self) -> int: ...
    def append(self, item: AstNode) -> None: ...
    def insert(self, index: int, item: AstNode) -> None: ...
    def pop(self, index: int = -1) -> AstNode: ...
    def move(self, from_index: int, to_index: int) -> None: ...
    def clear(self) -> None: ...
    def clone(self) -> Self: ...
    def update(
        self,
        *,
        delimiter: str | None = None,
        args: Sequence[str] | None = None,
        property: str | None = None,
        has_equals: bool | None = None,
        comment: str | None = None,
        header_comment: str | None = None,
        end_token: str | None = None,
        end_comment: str | None = None,
        expects_equals: bool | None = None,
        expected_arity: Arity | None = None,
    ) -> None: ...
    def find_block(
        self,
        delimiter: str,
        *args: str,
        property: str | None = None,
        recursive: bool = False,
    ) -> ConstructLevel | None: ...
    def find_all(
        self,
        delimiter: str,
        *args: str,
        property: str | None = None,
        recursive: bool = False,
    ) -> list[ConstructLevel]: ...
    def get_value(self, key: str, default: str | None = None) -> str | None: ...
    def get_all_values(self, key: str) -> list[str]: ...
    def set_value(self, key: str, value: str) -> None: ...
    def remove_value(self, key: str, *, all_occurrences: bool = False) -> bool: ...
    @overload
    def remove(self, target: AstNode) -> bool: ...
    @overload
    def remove(self, targets: Sequence[AstNode]) -> int: ...
    def move_to(
        self,
        node: AstNode,
        destination: ConstructFile | ConstructLevel,
        index: int | None = None,
    ) -> None: ...
    def __len__(self) -> int: ...
    def __getitem__(self, index: int) -> AstNode: ...
    def __setitem__(self, index: int, item: AstNode) -> None: ...
    def __delitem__(self, index: int) -> None: ...
    def __iter__(self) -> Iterator[AstNode]: ...
    def print(
        self,
        level: int = 0,
        file_type: str = ".ini",
        options: IniFormatOptions | None = None,
    ) -> str: ...
    def __eq__(self, other: object) -> bool: ...

class ConstructFile:
    name: str
    delimiters: list[DelimiterGroup]
    active_group: int | None
    start_level: int
    strict: bool
    file_content: str | None
    items: list[AstNode]
    current_level: int
    errors: list[str]
    warnings: list[str]
    @overload
    def __init__(
        self,
        name: str | os.PathLike[str],
        strict: bool,
        file_buffer: Buffer,
        *,
        max_bytes: int | None = None,
    ) -> None: ...
    @overload
    def __init__(
        self,
        name: str | os.PathLike[str] = "",
        strict: bool = False,
        file_content: str | None = None,
        *,
        max_bytes: int | None = None,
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
        *,
        max_bytes: int | None = None,
    ) -> None: ...
    @property
    def source_encoding(self) -> str: ...
    @property
    def source_line_ending(self) -> LineEndingLiteral: ...
    @property
    def has_bom(self) -> bool: ...
    @property
    def has_trailing_newline(self) -> bool: ...
    def construct(self, preserve_metadata: bool = False) -> None: ...
    def construct_with_metadata(self) -> None: ...
    def append(self, item: AstNode) -> None: ...
    def insert(self, index: int, item: AstNode) -> None: ...
    def pop(self, index: int = -1) -> AstNode: ...
    def move(self, from_index: int, to_index: int) -> None: ...
    def clear(self) -> None: ...
    def clone(self) -> Self: ...
    def find_block(
        self,
        delimiter: str,
        *args: str,
        property: str | None = None,
        recursive: bool = False,
    ) -> ConstructLevel | None: ...
    def find_all(
        self,
        delimiter: str,
        *args: str,
        property: str | None = None,
        recursive: bool = False,
    ) -> list[ConstructLevel]: ...
    def get_value(self, key: str, default: str | None = None) -> str | None: ...
    def get_all_values(self, key: str) -> list[str]: ...
    def set_value(self, key: str, value: str) -> None: ...
    def remove_value(self, key: str, *, all_occurrences: bool = False) -> bool: ...
    @overload
    def remove(self, target: AstNode) -> bool: ...
    @overload
    def remove(self, targets: Sequence[AstNode]) -> int: ...
    def move_to(
        self,
        node: AstNode,
        destination: ConstructFile | ConstructLevel,
        index: int | None = None,
    ) -> None: ...
    def __len__(self) -> int: ...
    def __getitem__(self, index: int) -> AstNode: ...
    def __setitem__(self, index: int, item: AstNode) -> None: ...
    def __delitem__(self, index: int) -> None: ...
    def __iter__(self) -> Iterator[AstNode]: ...
    def validate_move(
        self,
        source_node: AstNode,
        target_parent: ConstructFile | ConstructLevel | None,
        target_index: int | None = None,
    ) -> str | None: ...
    def validate(
        self,
        validate_scripts: bool = True,
        lua_dialect: LuaDialectInput = ...,
    ) -> list[IniDiagnostic]: ...
    def repair(self, unsafe: bool = False) -> list[IniDiagnostic]: ...
    def print(self, options: IniFormatOptions | None = None) -> str: ...
    def to_bytes(
        self,
        options: IniFormatOptions | None = None,
        *,
        encoding: str | None = None,
        line_ending: LineEndingLiteral | None = None,
        strict_encoding: bool = True,
        preserve_trailing_newline: bool = True,
    ) -> EncodeResult: ...
    def __eq__(self, other: object) -> bool: ...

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
