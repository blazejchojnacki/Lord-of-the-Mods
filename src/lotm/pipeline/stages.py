"""
@file src/lotm/pipeline/stages.py
@brief Pluggable entry transformation stages for the lotm.pipeline archive bridge.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import warnings
from collections.abc import Buffer, Callable
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from lotm._io import encode_text_with_fallback
from lotm.big._paths import _normalize_entry_path
from lotm.ini import ConstructFile, IniFormatOptions, parse_ini
from lotm.lua import (
    DEFAULT_LUA_VERSION,
    LuaDiagnostic,
    LuaDialectInput,
    LuaDocument,
    LuaFormatOptions,
    LuaLintOptions,
    LuaParseError,
    LuaScriptWarning,
    format_lua_text,
    lint_lua,
    minify_lua,
    parse_lua,
)
from lotm.map import MapFile, open_map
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
            preserve_trailing_newline=ini_options.preserve_trailing_newline,
        )
    return StrFormatOptions()


def _resolve_lua_format_options(
    ini_options: IniFormatOptions | None,
    lua_options: LuaFormatOptions | None,
) -> LuaFormatOptions:
    """Resolve effective `LuaFormatOptions` from explicit `lua_options` or shared `IniFormatOptions` fields."""
    if lua_options is not None:
        return lua_options
    if ini_options is not None:
        if ini_options.lua_options is not None:
            base = ini_options.lua_options
            return LuaFormatOptions(
                indent=base.indent,
                expand_single_line_blocks=base.expand_single_line_blocks,
                normalize_operator_spacing=base.normalize_operator_spacing,
                normalize_comments=base.normalize_comments,
                coalesce_blank_lines=base.coalesce_blank_lines,
                allow_ini_comments=False,
                dialect=base.dialect,
            )
        return LuaFormatOptions(
            indent=ini_options.indent,
            normalize_comments=ini_options.normalize_comments,
            coalesce_blank_lines=ini_options.coalesce_blank_lines,
        )
    return LuaFormatOptions()


def _format_lua_with_warnings(
    entry_name: str,
    source: str,
    options: LuaFormatOptions,
    *,
    stacklevel: int,
) -> str:
    """Format `source` with `options`, emitting `LuaScriptWarning` on error fallback."""
    result = format_lua_text(source, options=options)
    if result.had_errors:
        for diag in result.diagnostics:
            if diag.severity == "error":
                warnings.warn(
                    f"{entry_name}:{diag.line}:{diag.column}: "
                    f"[{diag.code}] {diag.message}",
                    LuaScriptWarning,
                    stacklevel=stacklevel,
                )
    return result.formatted_text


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
        """Parse `payload` zero-copy into a `ConstructFile`, mutate it, and encode preserving source encoding and line endings."""
        doc = parse_ini(entry_name, strict=strict, file_content=payload)
        self.mutator(doc)
        rendered = (
            doc.print()
            if self.format_options is None
            else doc.print(self.format_options)
        )
        encoded, _ = encode_text_with_fallback(
            rendered,
            doc.source_encoding,
            line_ending=doc.source_line_ending,
            context=entry_name,
            stacklevel=3,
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
        """Parse `payload` zero-copy into a `StrDocument`, mutate it, and encode preserving source encoding and line endings."""
        doc = parse_str(entry_name, strict=strict, file_content=payload)
        self.mutator(doc)
        rendered = (
            doc.print()
            if self.format_options is None
            else doc.print(self.format_options)
        )
        encoded, _ = encode_text_with_fallback(
            rendered,
            doc.source_encoding,
            line_ending=doc.source_line_ending,
            context=entry_name,
            stacklevel=3,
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
        """Parse `payload` zero-copy and serialize it preserving source encoding and line endings."""
        lower = _normalize_entry_path(entry_name)
        if lower.endswith(".str"):
            str_opts = _resolve_str_format_options(self.options, self.str_options)
            str_doc = parse_str(entry_name, strict=strict, file_content=payload)
            encoded, _ = encode_text_with_fallback(
                str_doc.print(str_opts),
                str_doc.source_encoding,
                line_ending=str_doc.source_line_ending,
                context=entry_name,
                stacklevel=3,
            )
            return encoded
        ini_opts = self.options if self.options is not None else IniFormatOptions()
        ini_doc = parse_ini(entry_name, strict=strict, file_content=payload)
        encoded, _ = encode_text_with_fallback(
            ini_doc.print(ini_opts),
            ini_doc.source_encoding,
            line_ending=ini_doc.source_line_ending,
            context=entry_name,
            stacklevel=3,
        )
        return encoded


@dataclass(frozen=True)
class LuaAstStage:
    """
    Mutates and serialises `.lua` script entries parsed from zero-copy archive buffers.

    Parameters
    ----------
    mutator : Callable[[LuaDocument], None]
        In-place mutator invoked on the parsed `LuaDocument`.
    format_options : LuaFormatOptions | None, default=None
        Optional serialisation options passed to `LuaDocument.print()`.
    allow_ini_comments : bool, default=False
        If True, treats `;` and `//` outside strings as SAGE INI line comments.
    dialect : LuaDialect | str, default="4.0"
        Target Lua version profile.
    """

    mutator: Callable[[LuaDocument], None]
    format_options: LuaFormatOptions | None = None
    allow_ini_comments: bool = False
    dialect: LuaDialectInput = DEFAULT_LUA_VERSION

    def matches(self, entry_name: str) -> bool:
        """Return True if `entry_name` ends with `.lua` (case-insensitive)."""
        return _normalize_entry_path(entry_name).endswith(".lua")

    def apply(self, entry_name: str, payload: Buffer, *, strict: bool = False) -> bytes:
        """Parse `payload` zero-copy into a `LuaDocument`, mutate it, and encode preserving source encoding and line endings."""
        doc = parse_lua(
            entry_name,
            strict=strict,
            file_content=payload,
            allow_ini_comments=self.allow_ini_comments,
            dialect=self.dialect,
        )
        self.mutator(doc)
        rendered = (
            doc.print()
            if self.format_options is None
            else _format_lua_with_warnings(
                entry_name, doc.source, self.format_options, stacklevel=4
            )
        )
        encoded, _ = encode_text_with_fallback(
            rendered,
            doc.source_encoding,
            line_ending=doc.source_line_ending,
            context=entry_name,
            stacklevel=3,
        )
        return encoded


@dataclass(frozen=True)
class LuaFormatStage:
    """
    Formats or minifies `.lua` archive entries using `lotm.lua`.

    Parameters
    ----------
    options : LuaFormatOptions | None, default=None
        Optional explicit formatter options. Overrides `allow_ini_comments` and `dialect`.
    minify : bool, default=False
        If True, strips comments and non-semantic whitespace via `minify_lua()` instead of
        pretty-printing.
    allow_ini_comments : bool, default=False
        Used when `options` is `None` to allow `;` and `//` SAGE INI comments.
    dialect : LuaDialect | str, default="4.0"
        Target Lua version profile when `options` is `None`.
    """

    options: LuaFormatOptions | None = None
    minify: bool = False
    allow_ini_comments: bool = False
    dialect: LuaDialectInput = DEFAULT_LUA_VERSION

    def matches(self, entry_name: str) -> bool:
        """Return True if `entry_name` ends with `.lua` (case-insensitive)."""
        return _normalize_entry_path(entry_name).endswith(".lua")

    def apply(self, entry_name: str, payload: Buffer, *, strict: bool = False) -> bytes:
        """Parse `payload` zero-copy and format or minify preserving source encoding and line endings."""
        eff_opts = (
            self.options
            if self.options is not None
            else LuaFormatOptions(
                allow_ini_comments=self.allow_ini_comments,
                dialect=self.dialect,
            )
        )
        doc = parse_lua(
            entry_name,
            strict=strict,
            file_content=payload,
            allow_ini_comments=eff_opts.allow_ini_comments,
            dialect=eff_opts.dialect,
        )
        if self.minify:
            if doc.has_errors:
                for diag in doc.diagnostics:
                    if diag.severity == "error":
                        warnings.warn(
                            f"{entry_name}:{diag.line}:{diag.column}: "
                            f"[{diag.code}] {diag.message}",
                            LuaScriptWarning,
                            stacklevel=3,
                        )
                rendered = doc.source
            else:
                rendered = minify_lua(
                    doc.source,
                    allow_ini_comments=eff_opts.allow_ini_comments,
                    dialect=eff_opts.dialect,
                )
        else:
            rendered = _format_lua_with_warnings(
                entry_name, doc.source, eff_opts, stacklevel=4
            )
        encoded, _ = encode_text_with_fallback(
            rendered,
            doc.source_encoding,
            line_ending=doc.source_line_ending,
            context=entry_name,
            stacklevel=3,
        )
        return encoded


@dataclass(frozen=True)
class LuaValidateStage:
    """
    Pass-through validation and static-linting stage for `.lua` archive entries.

    Parameters
    ----------
    allow_ini_comments : bool, default=False
        Whether to treat `;` and `//` outside strings as SAGE INI line comments when
        `lint_options` is `None`.
    dialect : LuaDialect | str, default="4.0"
        Target Lua version profile when `lint_options` is `None`.
    lint_options : LuaLintOptions | None, default=None
        When provided, runs `lint_lua()` with these options; otherwise runs `validate_lua()`.
    fail_on_error : bool, default=True
        If True (or when `strict=True`), raises `LuaParseError` on the first error diagnostic.
    fail_on_warning : bool, default=False
        If True, raises `LuaParseError` on the first warning diagnostic.
    diagnostics : list[tuple[str, LuaDiagnostic]] | None, default=None
        Optional collector list appended with `(entry_name, diagnostic)` pairs for each finding.
    """

    allow_ini_comments: bool = False
    dialect: LuaDialectInput = DEFAULT_LUA_VERSION
    lint_options: LuaLintOptions | None = None
    fail_on_error: bool = True
    fail_on_warning: bool = False
    diagnostics: list[tuple[str, LuaDiagnostic]] | None = None

    def matches(self, entry_name: str) -> bool:
        """Return True if `entry_name` ends with `.lua` (case-insensitive)."""
        return _normalize_entry_path(entry_name).endswith(".lua")

    def apply(self, entry_name: str, payload: Buffer, *, strict: bool = False) -> bytes:
        """Validate or lint `payload` and return its bytes unchanged when permitted."""
        eff_allow_ini = (
            self.lint_options.allow_ini_comments
            if self.lint_options is not None
            else self.allow_ini_comments
        )
        eff_dialect: LuaDialectInput = (
            self.lint_options.dialect if self.lint_options is not None else self.dialect
        )
        doc = parse_lua(
            entry_name,
            strict=False,
            file_content=payload,
            allow_ini_comments=eff_allow_ini,
            dialect=eff_dialect,
        )
        diags = (
            lint_lua(doc.source, options=self.lint_options)
            if self.lint_options is not None
            else list(doc.diagnostics)
        )
        if self.diagnostics is not None:
            self.diagnostics.extend((entry_name, d) for d in diags)
        errors = [d for d in diags if d.severity == "error"]
        warns = [d for d in diags if d.severity == "warning"]
        if (self.fail_on_error or strict) and errors:
            first = errors[0]
            raise LuaParseError(
                f"{entry_name}:{first.line}:{first.column}: [{first.code}] {first.message}"
            )
        if self.fail_on_warning and warns:
            first_warn = warns[0]
            raise LuaParseError(
                f"{entry_name}:{first_warn.line}:{first_warn.column}: "
                f"[{first_warn.code}] {first_warn.message}"
            )
        return bytes(payload)


@dataclass(frozen=True)
class MapStage:
    """
    Mutates and serializes EA SAGE `.map` entries parsed from zero-copy archive buffers.

    Parameters
    ----------
    mutator : Callable[[MapFile], None] | None, default=None
        Optional callback modifying the opened `MapFile` in-place.
    compressed : bool | None, default=None
        Target compression format: `True` for `EAR\\0` RefPack, `False` for raw `CkMp`,
        or `None` (default) to preserve the input entry's compression state.
    max_bytes : int | None, default=None
        Optional per-call byte ceiling enforced on both input and uncompressed `CkMp` size.
    """

    mutator: Callable[[MapFile], None] | None = None
    compressed: bool | None = None
    max_bytes: int | None = None

    def matches(self, entry_name: str) -> bool:
        """Return True if `entry_name` ends with `.map` (case-insensitive)."""
        return _normalize_entry_path(entry_name).endswith(".map")

    def apply(self, entry_name: str, payload: Buffer, *, strict: bool = False) -> bytes:
        """Parse `payload` as a `MapFile`, apply `mutator`, and serialize to bytes."""
        _ = (entry_name, strict)
        map_file = open_map(payload, max_bytes=self.max_bytes)
        if self.mutator is not None:
            self.mutator(map_file)
        target_compressed = (
            map_file.was_compressed if self.compressed is None else self.compressed
        )
        if target_compressed == map_file.was_compressed and (
            self.mutator is None or map_file.serialize_ckmp() == map_file.raw_ckmp_bytes
        ):
            return bytes(payload)
        return map_file.to_bytes(compressed=target_compressed)
