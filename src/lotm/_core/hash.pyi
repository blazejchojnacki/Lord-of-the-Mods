"""
@file src/lotm/_core/hash.pyi
@brief Type stubs for the native lotm._core.hash C++ submodule.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

import os
from collections.abc import Buffer, Callable

DEFAULT_HASH_CHUNK_SIZE: int
MAX_HASH_CHUNK_SIZE: int

class HashCancelledError(RuntimeError): ...

class Xxh3_64Hasher:
    def __init__(self, data: Buffer | None = None) -> None: ...
    def update(self, data: Buffer) -> None: ...
    def digest(self) -> int: ...
    def hexdigest(self) -> str: ...
    def reset(self) -> None: ...
    def copy(self) -> Xxh3_64Hasher: ...

def xxh3_64_bytes(data: Buffer) -> str: ...
def xxh3_64_file(
    path: str | os.PathLike[str],
    *,
    chunk_size: int = ...,
    on_progress: Callable[[int, int], None] | None = None,
    is_cancelled: Callable[[], bool] | None = None,
) -> str: ...
