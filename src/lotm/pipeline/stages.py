"""
@file src/lotm/pipeline/stages.py
@brief Pluggable entry transformation stages for the lotm.pipeline archive bridge.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from collections.abc import Buffer, Callable
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from lotm._io import encode_text_with_fallback
from lotm.big._paths import _normalize_entry_path
from lotm.ini import ConstructFile, IniFormatOptions, parse_ini
from lotm.strings import StrDocument, StrFormatOptions, parse_str


def _resolve_str_format_options(
    ini_options: IniFormatOptions | None,
    str_options: StrFormatOptions | None,
) -> StrFormatOptions:
    """Resolve effective `StrFormatOptions` from explicit `str_options` or shared `IniFormatOptions` fields."""
    if str_options is not None:
        return str_options
    if ini_options is not None:
        return StrFormatOptions(
            indent=ini_options.indent,
            normalize_end_tokens=ini_options.normalize_end_tokens,
            normalize_header_spacing=ini_options.normalize_header_spacing,
            normalize_comments=ini_options.normalize_comments,
            coalesce_blank_lines=ini_options.coalesce_blank_lines,
        )
    return StrFormatOptions()


@runtime_checkable
class EntryStage(Protocol):
    """Protocol for modular archive entry transformations across asset formats."""

    def matches(self, entry_name: str) -> bool:
        """Return True if this stage applies to the normalized or raw entry path."""
        ...

    def apply(self, entry_name: str, payload: Buffer, *, strict: bool = False) -> bytes:
        """Transform a raw entry payload buffer into serialized bytes."""
        ...


@dataclass(frozen=True)
class IniAstStage:
    """
    Mutates and serializes `.ini` or `.inc` entries parsed from zero-copy archive buffers.

    Parameters
    ----------
    mutator : Callable[[ConstructFile], None]
        In-place AST mutator invoked on the parsed `ConstructFile`.
    extensions : tuple[str, ...], default=(".ini", ".inc")
        Lowercase filename extensions handled by this stage.
    format_options : IniFormatOptions | None, default=None
        Optional serialization options passed to `ConstructFile.print()`.
    """

    mutator: Callable[[ConstructFile], None]
    extensions: tuple[str, ...] = (".ini", ".inc")
    format_options: IniFormatOptions | None = None

    def matches(self, entry_name: str) -> bool:
        """Return True if `entry_name` ends with a configured `.ini`/`.inc` extension."""
        lower = _normalize_entry_path(entry_name)
        return any(lower.endswith(ext) for ext in self.extensions)

    def apply(self, entry_name: str, payload: Buffer, *, strict: bool = False) -> bytes:
        """Parse `payload` zero-copy into a `ConstructFile`, mutate it, and encode preserving source encoding."""
        doc = parse_ini(entry_name, strict=strict, file_content=payload)
        self.mutator(doc)
        rendered = (
            doc.print()
            if self.format_options is None
            else doc.print(self.format_options)
        )
        encoded, _ = encode_text_with_fallback(
            rendered, doc.source_encoding, context=entry_name, stacklevel=3
        )
        return encoded


@dataclass(frozen=True)
class StrAstStage:
    """
    Mutates and serializes `.str` localization entries parsed from zero-copy archive buffers.

    Parameters
    ----------
    mutator : Callable[[StrDocument], None]
        In-place AST mutator invoked on the parsed `StrDocument`.
    format_options : StrFormatOptions | None, default=None
        Optional serialization options passed to `StrDocument.print()`.
    """

    mutator: Callable[[StrDocument], None]
    format_options: StrFormatOptions | None = None

    def matches(self, entry_name: str) -> bool:
        """Return True if `entry_name` ends with `.str` (case-insensitive)."""
        return _normalize_entry_path(entry_name).endswith(".str")

    def apply(self, entry_name: str, payload: Buffer, *, strict: bool = False) -> bytes:
        """Parse `payload` zero-copy into a `StrDocument`, mutate it, and encode preserving source encoding."""
        doc = parse_str(entry_name, strict=strict, file_content=payload)
        self.mutator(doc)
        rendered = (
            doc.print()
            if self.format_options is None
            else doc.print(self.format_options)
        )
        encoded, _ = encode_text_with_fallback(
            rendered, doc.source_encoding, context=entry_name, stacklevel=3
        )
        return encoded


@dataclass(frozen=True)
class FormatConfigStage:
    """
    Formats `.ini`, `.inc`, or `.str` archive entries using `IniFormatOptions` / `StrFormatOptions`.

    Parameters
    ----------
    options : IniFormatOptions | None, default=None
        Serialization options applied during INI/INC AST printing (and projected onto `.str`
        when `str_options` is `None`).
    str_options : StrFormatOptions | None, default=None
        Optional dedicated `.str` serialization options overriding `options`.
    extensions : tuple[str, ...], default=(".ini", ".inc", ".str")
        Lowercase filename extensions formatted by this stage.
    """

    options: IniFormatOptions | None = None
    str_options: StrFormatOptions | None = None
    extensions: tuple[str, ...] = (".ini", ".inc", ".str")

    def matches(self, entry_name: str) -> bool:
        """Return True if `entry_name` has a supported configuration or localization extension."""
        lower = _normalize_entry_path(entry_name)
        return any(lower.endswith(ext) for ext in self.extensions)

    def apply(self, entry_name: str, payload: Buffer, *, strict: bool = False) -> bytes:
        """Parse `payload` zero-copy and serialize it preserving source encoding."""
        lower = _normalize_entry_path(entry_name)
        if lower.endswith(".str"):
            str_opts = _resolve_str_format_options(self.options, self.str_options)
            str_doc = parse_str(entry_name, strict=strict, file_content=payload)
            encoded, _ = encode_text_with_fallback(
                str_doc.print(str_opts),
                str_doc.source_encoding,
                context=entry_name,
                stacklevel=3,
            )
            return encoded
        ini_opts = self.options if self.options is not None else IniFormatOptions()
        ini_doc = parse_ini(entry_name, strict=strict, file_content=payload)
        encoded, _ = encode_text_with_fallback(
            ini_doc.print(ini_opts),
            ini_doc.source_encoding,
            context=entry_name,
            stacklevel=3,
        )
        return encoded
