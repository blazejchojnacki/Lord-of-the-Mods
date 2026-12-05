"""
@file src/lotm/_io.py
@brief Shared internal atomic file writing helpers for lotm Python modules.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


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
    """Encode `text` verbatim and write it atomically to `output_file`."""
    return write_atomic_bytes(
        output_file, text.encode(encoding), create_parents=create_parents
    )
