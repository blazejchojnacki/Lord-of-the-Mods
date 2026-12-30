"""
@file src/lotm/hash/__init__.py
@brief Public Python API for native XXH3-64 buffer, file, and incremental hashing.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
from collections.abc import Buffer, Callable

from lotm._core import hash as _core_hash
from lotm._core.hash import (
    DEFAULT_HASH_CHUNK_SIZE as DEFAULT_HASH_CHUNK_SIZE,
)
from lotm._core.hash import (
    MAX_HASH_CHUNK_SIZE as MAX_HASH_CHUNK_SIZE,
)
from lotm._core.hash import (
    HashCancelledError as HashCancelledError,
)
from lotm._core.hash import (
    Xxh3_64Hasher as Xxh3_64Hasher,
)


def xxh3_64_bytes(data: Buffer) -> str:
    """
    Compute the 64-bit XXH3 digest of an in-memory buffer.

    Parameters
    ----------
    data : Buffer
        Contiguous bytes-like object (``bytes``, ``bytearray``, ``memoryview``).

    Returns
    -------
    str
        16-character lowercase hexadecimal XXH3-64 digest.

    Raises
    ------
    TypeError
        If ``data`` does not implement the Python Buffer Protocol.
    BufferError
        If ``data`` is not contiguous (for example, a strided ``memoryview`` slice).

    Examples
    --------
    >>> xxh3_64_bytes(b"")
    '2d06800538d394c2'
    >>> xxh3_64_bytes(b"hello world")
    'd447b1ea40e6988b'
    """
    return _core_hash.xxh3_64_bytes(data)


def xxh3_64_file(
    path: str | os.PathLike[str],
    *,
    chunk_size: int = DEFAULT_HASH_CHUNK_SIZE,
    on_progress: Callable[[int, int], None] | None = None,
    is_cancelled: Callable[[], bool] | None = None,
) -> str:
    """
    Stream a file sequentially and compute its 64-bit XXH3 digest.

    Uses Win32 sequential reads (``FILE_FLAG_SEQUENTIAL_SCAN``) with extended-length
    ``\\\\?\\`` path normalization while releasing the Python GIL during I/O.

    Parameters
    ----------
    path : str | os.PathLike[str]
        Filesystem path to the target file.
    chunk_size : int, default=DEFAULT_HASH_CHUNK_SIZE
        Sequential read buffer size in bytes (``1..MAX_HASH_CHUNK_SIZE``).
    on_progress : Callable[[int, int], None] | None, default=None
        Optional callback invoked with ``(bytes_read, total_bytes)`` after each read
        (and once with ``(0, 0)`` for empty files).
    is_cancelled : Callable[[], bool] | None, default=None
        Optional cooperative cancellation predicate checked before each read.

    Returns
    -------
    str
        16-character lowercase hexadecimal XXH3-64 digest.

    Raises
    ------
    TypeError
        If ``chunk_size`` is not an ``int`` (booleans rejected) or callbacks are not callable.
    ValueError
        If ``chunk_size`` is outside ``1..MAX_HASH_CHUNK_SIZE`` or ``path`` is empty/contains NUL.
    HashCancelledError
        If ``is_cancelled()`` returns a truthy value.
    IsADirectoryError
        If ``path`` refers to a directory.
    OSError
        If the file cannot be opened, queried, or read (preserving ``.winerror`` for sharing/lock errors).

    Examples
    --------
    >>> import tempfile
    >>> from pathlib import Path
    >>> with tempfile.TemporaryDirectory() as d:
    ...     p = Path(d) / "sample.bin"
    ...     _ = p.write_bytes(b"hello world")
    ...     xxh3_64_file(p)
    'd447b1ea40e6988b'
    """
    if "\x00" in os.fspath(path):
        raise ValueError("Hash file path cannot be empty or contain NUL characters.")
    return _core_hash.xxh3_64_file(
        path,
        chunk_size=chunk_size,
        on_progress=on_progress,
        is_cancelled=is_cancelled,
    )


__all__ = [
    "DEFAULT_HASH_CHUNK_SIZE",
    "MAX_HASH_CHUNK_SIZE",
    "HashCancelledError",
    "Xxh3_64Hasher",
    "xxh3_64_bytes",
    "xxh3_64_file",
]
