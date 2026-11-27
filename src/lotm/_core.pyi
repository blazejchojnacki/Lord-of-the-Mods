"""
@file src/lotm/_core.pyi
@brief Type stubs for the private C++ native extension core.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

import os
from collections.abc import Buffer, Callable, Iterator, Sequence
from pathlib import Path
from typing import TypeAlias, overload

class big:
    class BigArchiveError(RuntimeError): ...
    class BigFormatError(BigArchiveError): ...
    class BigSecurityError(BigArchiveError): ...

    class ProgressReport:
        @property
        def entry_name(self) -> str: ...
        @property
        def bytes_transferred(self) -> int: ...
        @property
        def file_size(self) -> int: ...
        @property
        def total_bytes_transferred(self) -> int: ...
        @property
        def total_archive_size(self) -> int: ...

    class BigArchive:
        def __init__(self, file_path: str | os.PathLike[str]) -> None: ...
        @property
        def file_path(self) -> Path: ...
        @property
        def closed(self) -> bool: ...
        def close(self) -> None: ...
        def __enter__(self) -> big.BigArchive: ...
        def __exit__(
            self, exc_type: object = None, exc_val: object = None, exc_tb: object = None
        ) -> None: ...
        def resolve(self, entry_name: str) -> big.BigEntry: ...
        def read_entry(self, entry: str | big.BigEntry) -> bytes: ...
        def stream_entry(
            self,
            entry: str | big.BigEntry,
            chunk_callback: Callable[[memoryview], bool | None],
        ) -> None: ...
        def extract_all(
            self,
            output_dir: str | os.PathLike[str],
            progress_callback: Callable[[big.ProgressReport], bool | None]
            | None = None,
            filter_pattern: str = "",
            create_directories: bool = True,
        ) -> None: ...
        def get_entries(self, filter_pattern: str = "") -> list[big.BigEntry]: ...

    class BigEntry:
        @property
        def name(self) -> str: ...
        @property
        def offset(self) -> int: ...
        @property
        def size(self) -> int: ...
        def __eq__(self, other: object) -> bool: ...
        def __lt__(self, other: big.BigEntry) -> bool: ...
        def __hash__(self) -> int: ...

    class BigPacker:
        @staticmethod
        def pack_from_directory(
            source_dir: str | os.PathLike[str],
            output_file: str | os.PathLike[str],
            progress_callback: Callable[[big.ProgressReport], bool | None]
            | None = None,
        ) -> None: ...
        @staticmethod
        def pack_to_memory(
            source: str | os.PathLike[str] | Sequence[tuple[str, Buffer]],
            progress_callback: Callable[[big.ProgressReport], bool | None]
            | None = None,
        ) -> bytes: ...

    class BigDiffResult:
        @property
        def added(self) -> list[big.BigEntry]: ...
        @property
        def removed(self) -> list[big.BigEntry]: ...
        @property
        def modified(self) -> list[big.BigEntry]: ...
        @property
        def unchanged(self) -> list[big.BigEntry]: ...
        @property
        def has_differences(self) -> bool: ...

    class BigDiff:
        @overload
        @staticmethod
        def compare(
            base: big.BigArchive, target: big.BigArchive, filter_pattern: str = ""
        ) -> big.BigDiffResult: ...
        @overload
        @staticmethod
        def compare(
            base: str | os.PathLike[str],
            target: str | os.PathLike[str],
            filter_pattern: str = "",
        ) -> big.BigDiffResult: ...
        @overload
        @staticmethod
        def create_patch_to_memory(
            base: big.BigArchive,
            target: big.BigArchive,
            filter_pattern: str = "",
            progress_callback: Callable[[big.ProgressReport], bool | None]
            | None = None,
        ) -> bytes: ...
        @overload
        @staticmethod
        def create_patch_to_memory(
            base: str | os.PathLike[str],
            target: str | os.PathLike[str],
            filter_pattern: str = "",
            progress_callback: Callable[[big.ProgressReport], bool | None]
            | None = None,
        ) -> bytes: ...
        @overload
        @staticmethod
        def create_patch(
            base: big.BigArchive,
            target: big.BigArchive,
            output_file: str | os.PathLike[str],
            filter_pattern: str = "",
            progress_callback: Callable[[big.ProgressReport], bool | None]
            | None = None,
        ) -> None: ...
        @overload
        @staticmethod
        def create_patch(
            base: str | os.PathLike[str],
            target: str | os.PathLike[str],
            output_file: str | os.PathLike[str],
            filter_pattern: str = "",
            progress_callback: Callable[[big.ProgressReport], bool | None]
            | None = None,
        ) -> None: ...

    class BigOverlayEntry:
        @property
        def entry(self) -> big.BigEntry: ...
        @property
        def source_archive(self) -> Path: ...
        @property
        def override_count(self) -> int: ...
        @property
        def name(self) -> str: ...
        @property
        def size(self) -> int: ...
        @property
        def offset(self) -> int: ...
        def __eq__(self, other: object) -> bool: ...
        def __lt__(self, other: big.BigOverlayEntry) -> bool: ...
        def __hash__(self) -> int: ...

    class BigOverlay:
        def __init__(self) -> None: ...
        @property
        def closed(self) -> bool: ...
        def close(self) -> None: ...
        def __enter__(self) -> big.BigOverlay: ...
        def __exit__(
            self, exc_type: object = None, exc_val: object = None, exc_tb: object = None
        ) -> None: ...
        @staticmethod
        def from_directory(dir_path: str | os.PathLike[str]) -> big.BigOverlay: ...
        @staticmethod
        def from_archives(
            archive_paths: Sequence[str | os.PathLike[str]],
        ) -> big.BigOverlay: ...
        def mount(self, archive_path: str | os.PathLike[str]) -> None: ...
        @property
        def mounted_archives(self) -> list[Path]: ...
        def get_entries(
            self, filter_pattern: str = ""
        ) -> list[big.BigOverlayEntry]: ...
        def resolve(self, entry_name: str) -> big.BigOverlayEntry: ...
        def read_entry(self, entry_name: str) -> bytes: ...
        def stream_entry(
            self, entry_name: str, chunk_callback: Callable[[memoryview], bool | None]
        ) -> None: ...

class ini:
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
        ) -> None: ...
        @staticmethod
        def from_builtin(group_index: int) -> ini.DelimiterGroup: ...
        @staticmethod
        def from_str_schema() -> ini.DelimiterGroup: ...
        @staticmethod
        def builtin_count() -> int: ...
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
            options: ini.FormatOptions | None = None,
        ) -> str: ...
        def __eq__(self, other: object) -> bool: ...

    AstNode: TypeAlias = (
        CommentNode
        | StatementNode
        | IncludeNode
        | DefineNode
        | ScriptNode
        | ini.ConstructLevel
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
        items: list[ini.AstNode]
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
        def append(self, item: ini.AstNode) -> None: ...
        def find_block(
            self,
            block_class: str,
            name: str | None = None,
            identifier: str | None = None,
            *,
            recursive: bool = False,
        ) -> ini.ConstructLevel | None: ...
        def find_all(
            self,
            block_class: str,
            name: str | None = None,
            identifier: str | None = None,
            *,
            recursive: bool = False,
        ) -> list[ini.ConstructLevel]: ...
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
        def __getitem__(self, index: int) -> ini.AstNode: ...
        def __setitem__(self, index: int, item: ini.AstNode) -> None: ...
        def __iter__(self) -> Iterator[ini.AstNode]: ...
        def print(
            self,
            level: int = 0,
            file_type: str = ".ini",
            options: ini.FormatOptions | None = None,
        ) -> str: ...
        def __eq__(self, other: object) -> bool: ...

    class StrEntry:
        category: str
        identifier: str
        comment: str
        header_comment: str
        end_token: str
        end_comment: str
        items: list[ini.StrChildNode]
        def __init__(
            self,
            category: str,
            identifier: str,
            comment: str = "",
            header_comment: str = "",
            end_token: str = "End",
            end_comment: str = "",
            items: Sequence[ini.StrChildNode] = (),
        ) -> None: ...
        def append(self, item: ini.StrChildNode) -> None: ...
        def __len__(self) -> int: ...
        def __getitem__(self, index: int) -> ini.StrChildNode: ...
        def __setitem__(self, index: int, item: ini.StrChildNode) -> None: ...
        def __iter__(self) -> Iterator[ini.StrChildNode]: ...
        def get_text(self, default: str | None = None) -> str | None: ...
        def set_text(self, text: str) -> None: ...
        def print(self, options: ini.FormatOptions | None = None) -> str: ...
        def __eq__(self, other: object) -> bool: ...

    StrDocEntry: TypeAlias = StrEntry | CommentNode | StatementNode
    RootItem: TypeAlias = AstNode | StrEntry

    class StrDocument:
        name: str
        entries: list[ini.StrDocEntry]
        errors: list[str]
        def __init__(
            self,
            name: str = "",
            entries: Sequence[ini.StrDocEntry] = (),
            errors: Sequence[str] = (),
        ) -> None: ...
        def append(self, entry: ini.StrDocEntry) -> None: ...
        def __len__(self) -> int: ...
        def __getitem__(self, index: int) -> ini.StrDocEntry: ...
        def __setitem__(self, index: int, entry: ini.StrDocEntry) -> None: ...
        def __iter__(self) -> Iterator[ini.StrDocEntry]: ...
        def find_entry(
            self,
            category_or_key: str,
            identifier: str | None = None,
        ) -> ini.StrEntry | None: ...
        def find_all(
            self,
            category: str,
            identifier: str | None = None,
        ) -> list[ini.StrEntry]: ...
        def get_text(self, key: str, default: str | None = None) -> str | None: ...
        def set_text(self, key: str, text: str) -> None: ...
        def remove_entry(
            self,
            category_or_key: str,
            identifier: str | None = None,
            *,
            all_occurrences: bool = False,
        ) -> bool: ...
        def print(self, options: ini.FormatOptions | None = None) -> str: ...
        def print(self, options: ini.FormatOptions | None = None) -> str: ...
        def __eq__(self, other: object) -> bool: ...

    class StrParser:
        @staticmethod
        def parse_file(
            file_path: str | os.PathLike[str],
            strict: bool = False,
            file_content: str | None = None,
        ) -> ini.StrDocument: ...

    class ConstructFile:
        name: str
        delimiters: list[ini.DelimiterGroup]
        active_group: int | None
        start_level: int
        strict: bool
        file_content: str | None
        items: list[ini.RootItem]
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
            delimiters: Sequence[ini.DelimiterGroup] = (),
            start_level: int = 0,
            strict: bool = False,
            file_content: str | None = None,
            active_group: int | None = None,
        ) -> None: ...
        def construct(self, preserve_metadata: bool = False) -> None: ...
        def construct_with_metadata(self) -> None: ...
        def append(self, item: ini.RootItem) -> None: ...
        def find_block(
            self,
            block_class: str,
            name: str | None = None,
            identifier: str | None = None,
            *,
            recursive: bool = False,
        ) -> ini.ConstructLevel | None: ...
        def find_all(
            self,
            block_class: str,
            name: str | None = None,
            identifier: str | None = None,
            *,
            recursive: bool = False,
        ) -> list[ini.ConstructLevel]: ...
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
        def __getitem__(self, index: int) -> ini.RootItem: ...
        def __setitem__(self, index: int, item: ini.RootItem) -> None: ...
        def __iter__(self) -> Iterator[ini.RootItem]: ...
        def print(self, options: ini.FormatOptions | None = None) -> str: ...
        def __eq__(self, other: object) -> bool: ...

    @staticmethod
    def parse_str_buffer(
        file_path: str | os.PathLike[str],
        strict: bool,
        file_buffer: Buffer,
    ) -> ini.StrDocument: ...
    @staticmethod
    def recognize_structure(
        file_path: str | os.PathLike[str],
        file_content: str | None = None,
    ) -> tuple[ini.DelimiterGroup | None, int]: ...
    @staticmethod
    def recognize_structure_buffer(
        file_path: str | os.PathLike[str],
        file_buffer: Buffer,
    ) -> tuple[ini.DelimiterGroup | None, int]: ...
    @staticmethod
    def validate_include(
        node: IncludeNode,
        current_file: str | os.PathLike[str],
        virtual_root: str | os.PathLike[str],
    ) -> Path: ...
    @staticmethod
    def load_file(
        full_path: str | os.PathLike[str],
    ) -> tuple[str, list[ini.DelimiterGroup]]: ...
    @staticmethod
    def scan_file_for_errors(file_path: str | os.PathLike[str]) -> list[str]: ...
