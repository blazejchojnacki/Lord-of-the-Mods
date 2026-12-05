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


def decode_raw_bytes(raw: bytes) -> str:
    """Decode raw bytes (UTF-8-SIG, UTF-16LE/BE BOM, UTF-8, or CP1252) with normalized LF endings."""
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
    return text.replace("\r\n", "\n").replace("\r", "\n")


def encode_text_with_fallback(
    text: str,
    encoding: str = "utf-8",
    *,
    context: str = "",
    stacklevel: int = 2,
) -> tuple[bytes, str]:
    """Encode `text` using `encoding` (preserving BOMs), warning and falling back to UTF-8 on unencodable chars."""
    canonical = codecs.lookup(encoding).name
    try:
        if canonical == "utf-16-le":
            return codecs.BOM_UTF16_LE + text.encode("utf-16-le"), canonical
        if canonical == "utf-16-be":
            return codecs.BOM_UTF16_BE + text.encode("utf-16-be"), canonical
        return text.encode(canonical), canonical
    except UnicodeEncodeError as exc:
        target_note = f" for '{context}'" if context else ""
        warnings.warn(
            f"Cannot encode text{target_note} using '{canonical}' ({exc.reason}); "
            "falling back to 'utf-8'.",
            UserWarning,
            stacklevel=stacklevel,
        )
        return text.encode("utf-8"), "utf-8"


def write_atomic_bytes(
    output_file: str | os.PathLike[str],
    data: bytes,
    *,
    create_parents: bool = False,
) -> Path:
    """Write `data` atomically to `output_file` via a sibling `.lotm_tmp` file."""
    dest = Path(output_file)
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
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, dest)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    return dest


def write_atomic_text(
    output_file: str | os.PathLike[str],
    text: str,
    *,
    encoding: str = "utf-8",
    create_parents: bool = True,
) -> Path:
    """Encode `text` via `encoding` (warning on UTF-8 fallback) and write atomically to `output_file`."""
    payload, _ = encode_text_with_fallback(
        text,
        encoding,
        context=os.fspath(output_file),
        stacklevel=3,
    )
    return write_atomic_bytes(output_file, payload, create_parents=create_parents)
