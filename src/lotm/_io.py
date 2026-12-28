"""
@file src/lotm/_io.py
@brief Shared internal atomic file writing and encoding-preserving helpers for lotm Python modules.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import codecs
import os
import tempfile
import warnings
from pathlib import Path
from typing import Literal, TypeAlias

from lotm import _core

LineEndingLiteral: TypeAlias = Literal["\r\n", "\n"]


def decode_raw_bytes(raw: bytes, *, normalize_newlines: bool = True) -> str:
    """Decode raw bytes (UTF-8-SIG, UTF-16LE/BE BOM, UTF-8, or CP1252) with optional LF normalisation."""
    if raw.startswith(codecs.BOM_UTF8):
        raw_body = raw[len(codecs.BOM_UTF8) :]
        try:
            text = raw_body.decode("utf-8")
        except UnicodeDecodeError:
            text = raw_body.decode("cp1252", errors="replace")
    elif raw.startswith(codecs.BOM_UTF16_LE):
        text = raw[len(codecs.BOM_UTF16_LE) :].decode("utf-16-le", errors="replace")
    elif raw.startswith(codecs.BOM_UTF16_BE):
        text = raw[len(codecs.BOM_UTF16_BE) :].decode("utf-16-be", errors="replace")
    else:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", errors="replace")
    if not normalize_newlines:
        return text
    return text.replace("\r\n", "\n").replace("\r", "\n")


def encode_text_with_fallback(
    text: str,
    encoding: str = "utf-8",
    *,
    line_ending: LineEndingLiteral | None = None,
    context: str = "",
    stacklevel: int = 2,
) -> tuple[bytes, str]:
    """Encode `text` using `encoding` and optional `line_ending`, warning and falling back to UTF-8 on unencodable chars."""
    result = _core.encode_text(
        text,
        encoding=encoding,
        line_ending=line_ending,
        strict_encoding=False,
        context=context,
    )
    if result.warning is not None:
        warnings.warn(result.warning, UserWarning, stacklevel=stacklevel)
    return result.data, result.encoding


def _validate_output_path(dest: Path) -> None:
    """Reject NUL bytes, drive-relative paths, and NTFS ADS ':' in any non-drive segment."""
    if "\x00" in str(dest):
        raise ValueError(f"Unsafe output path {str(dest)!r}.")
    if dest.drive and not dest.root:
        raise ValueError(f"Unsafe output path {str(dest)!r}.")
    parts_to_check = dest.parts[1:] if dest.drive else dest.parts
    if any(":" in part for part in parts_to_check):
        raise ValueError(f"Unsafe output path {str(dest)!r}.")


def write_atomic_bytes(
    output_file: str | os.PathLike[str],
    data: bytes,
    *,
    create_parents: bool = False,
) -> Path:
    """Write `data` atomically to `output_file` via a sibling `.lotm_tmp` file."""
    dest = Path(output_file)
    _validate_output_path(dest)
    if dest.exists() and dest.is_dir():
        raise ValueError(f"Target output path cannot be a directory: {dest}")
    if create_parents:
        dest.parent.mkdir(parents=True, exist_ok=True)
    elif not dest.parent.is_dir():
        raise FileNotFoundError(
            f"Target output directory '{dest.parent}' does not exist."
        )

    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{dest.name}.", suffix=".lotm_tmp", dir=str(dest.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        try:
            handle = os.fdopen(fd, "wb")
        except BaseException:
            os.close(fd)
            raise
        with handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, dest)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return dest


def write_atomic_text(
    output_file: str | os.PathLike[str],
    text: str,
    *,
    encoding: str = "utf-8",
    line_ending: LineEndingLiteral | None = None,
    create_parents: bool = True,
) -> Path:
    """Encode `text` via `encoding` and `line_ending` (warning on UTF-8 fallback) and write atomically to `output_file`."""
    payload, _ = encode_text_with_fallback(
        text,
        encoding,
        line_ending=line_ending,
        context=os.fspath(output_file),
        stacklevel=3,
    )
    return write_atomic_bytes(output_file, payload, create_parents=create_parents)
