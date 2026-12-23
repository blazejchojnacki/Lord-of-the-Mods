"""
@file src/lotm/map/parser.py
@brief High-level Python loaders, atomic savers, RefPack codecs, and reference extraction for SAGE .map files.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
from collections.abc import Buffer
from pathlib import Path
from typing import TypeAlias

from lotm._core import map as _core_map
from lotm._io import write_atomic_bytes

PathLikeStr: TypeAlias = str | os.PathLike[str]


def _validate_max_bytes(max_bytes: int | None) -> int | None:
    """Validate an optional max_bytes limit before forwarding to native bindings."""
    if max_bytes is None:
        return None
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
        raise TypeError(
            f"max_bytes must be an integer or None, not {type(max_bytes).__name__}."
        )
    if max_bytes < 1 or max_bytes > _core_map.MAX_MAP_UNCOMPRESSED_SIZE:
        raise ValueError(
            f"max_bytes must be between 1 and {_core_map.MAX_MAP_UNCOMPRESSED_SIZE}."
        )
    return max_bytes


def _read_source_bytes(
    source: PathLikeStr | Buffer,
    *,
    max_bytes: int | None = None,
) -> bytes:
    """Load raw bytes from a file path or buffer while enforcing size bounds."""
    limit = _validate_max_bytes(max_bytes)
    effective_limit = (
        limit if limit is not None else _core_map.MAX_MAP_UNCOMPRESSED_SIZE
    )
    if isinstance(source, (str, os.PathLike)):
        path = Path(source)
        try:
            size = path.stat().st_size
        except OSError as exc:
            raise _core_map.MapIoError(f"Cannot stat map file '{path}': {exc}") from exc
        if size > effective_limit:
            raise _core_map.MapSecurityError(
                f"Map file size ({size} bytes) exceeds maximum limit ({effective_limit} bytes)."
            )
        try:
            return path.read_bytes()
        except OSError as exc:
            raise _core_map.MapIoError(f"Cannot read map file '{path}': {exc}") from exc

    with memoryview(source) as view:
        if not view.c_contiguous:
            raise ValueError("Map byte buffer must be C-contiguous.")
        raw = view.cast("B").tobytes()
    if len(raw) > effective_limit:
        raise _core_map.MapSecurityError(
            f"Map buffer size ({len(raw)} bytes) exceeds maximum limit ({effective_limit} bytes)."
        )
    return raw


def is_ear_compressed(data: Buffer) -> bool:
    """Return True if ``data`` begins with the 4-byte EA RefPack ``EAR\\0`` magic.

    Parameters
    ----------
    data : Buffer
        Raw bytes-like buffer to inspect.

    Returns
    -------
    bool
        ``True`` when ``data`` starts with ``b"EAR\\x00"``.

    Examples
    --------
    >>> is_ear_compressed(b"EAR\\x00\\x00\\x00\\x00\\x00")
    True
    >>> is_ear_compressed(b"CkMp\\x00\\x00\\x00\\x00")
    False
    """
    return _core_map.is_ear_compressed(data)


def open_map(
    source: PathLikeStr | Buffer,
    *,
    max_bytes: int | None = None,
) -> _core_map.MapFile:
    """Open and parse an EA SAGE ``.map`` file from disk or an in-memory buffer.

    The returned ``MapFile`` is handle-free: any OS file mapping opened while reading
    from disk is released immediately before this function returns.

    Parameters
    ----------
    source : str | os.PathLike[str] | Buffer
        Path to a ``.map`` file on disk, or a bytes-like object containing raw ``CkMp``
        or ``EAR\\0`` RefPack-compressed map bytes.
    max_bytes : int | None, optional
        Optional upper bound on compressed input and uncompressed ``CkMp`` size
        (``1..MAX_MAP_UNCOMPRESSED_SIZE``).

    Returns
    -------
    MapFile
        Handle-free parsed map container.

    Raises
    ------
    ValueError
        If ``max_bytes`` is outside ``1..MAX_MAP_UNCOMPRESSED_SIZE``.
    MapIoError
        If a file path cannot be opened or memory-mapped.
    MapSecurityError
        If size, amplification, TOC, or chunk nesting bounds are exceeded.
    MapParseError
        If the RefPack stream or ``CkMp`` structure is malformed.

    Examples
    --------
    >>> from lotm.map.builder import MapBuilder
    >>> raw = MapBuilder(8, 8, 1).build_bytes(compressed=True)
    >>> mf = open_map(raw)
    >>> mf.was_compressed
    True
    """
    limit = _validate_max_bytes(max_bytes)
    if isinstance(source, (str, os.PathLike)):
        return _core_map.MapFile.from_file(source, max_bytes=limit)
    return _core_map.MapFile.from_bytes(source, max_bytes=limit)


def _validate_output_path(dest: Path) -> None:
    """Reject NUL bytes, drive-relative paths, and NTFS ADS ':' in any non-drive segment."""
    if "\x00" in str(dest):
        raise ValueError(f"Unsafe output path {str(dest)!r}.")
    if dest.drive and not dest.root:
        raise ValueError(f"Unsafe output path {str(dest)!r}.")
    parts_to_check = dest.parts[1:] if dest.drive else dest.parts
    if any(":" in part for part in parts_to_check):
        raise ValueError(f"Unsafe output path {str(dest)!r}.")


def save_map(
    map_file: _core_map.MapFile,
    output_path: PathLikeStr,
    *,
    compressed: bool = False,
    create_parents: bool = True,
) -> Path:
    """Serialise ``map_file`` and write it atomically to ``output_path``.

    Parameters
    ----------
    map_file : MapFile
        In-memory map container to serialise.
    output_path : str | os.PathLike[str]
        Destination ``.map`` file path.
    compressed : bool, optional
        Wrap the serialised ``CkMp`` payload in ``EAR\\0`` RefPack compression when
        ``True`` (default ``False``).
    create_parents : bool, optional
        Create missing parent directories before writing (default ``True``).

    Returns
    -------
    Path
        Destination path written atomically.

    Raises
    ------
    ValueError
        If ``output_path`` points to an existing directory or contains unsafe path tokens.
    MapParseError
        If any chunk is unregistered in the TOC or exceeds field limits.
    MapSecurityError
        If serialised output exceeds size or nesting bounds.

    Examples
    --------
    >>> import tempfile
    >>> from lotm.map.builder import MapBuilder
    >>> with tempfile.TemporaryDirectory() as d:
    ...     p = save_map(MapBuilder(8, 8, 1).build(), Path(d) / "test.map", compressed=True)
    ...     p.is_file()
    True
    """
    dest = Path(output_path)
    _validate_output_path(dest)
    payload = map_file.to_bytes(compressed=compressed)
    return write_atomic_bytes(dest, payload, create_parents=create_parents)


def extract_map_references(
    source: PathLikeStr | Buffer,
    *,
    include_terrain: bool = True,
    max_bytes: int | None = None,
) -> _core_map.MapReferenceSet:
    """Extract cross-file asset references from a ``.map`` without allocating chunk trees.

    Parameters
    ----------
    source : str | os.PathLike[str] | Buffer
        Path to a ``.map`` file or raw ``CkMp`` / ``EAR\\0`` bytes-like buffer.
    include_terrain : bool, optional
        Scan ``BlendTileData`` ``TextureClass`` headers for terrain texture names
        (default ``True``).
    max_bytes : int | None, optional
        Optional byte ceiling enforced on both raw input and uncompressed ``CkMp`` data.

    Returns
    -------
    MapReferenceSet
        Sorted, deduplicated cross-file references (objects, audio events, upgrades,
        sciences, special powers, terrain textures, string keys, waypoints, owners).

    Raises
    ------
    ValueError
        If ``max_bytes`` is outside ``1..MAX_MAP_UNCOMPRESSED_SIZE``.
    MapIoError
        If a file path cannot be opened.
    MapSecurityError
        If size, amplification, TOC, or script nesting limits are exceeded.
    MapParseError
        If headers or RefPack streams are malformed.

    Examples
    --------
    >>> from lotm.map.builder import MapBuilder
    >>> raw = MapBuilder(8, 8, 1).set_terrain_textures(["GrassShire01"]).build_bytes()
    >>> refs = extract_map_references(raw)
    >>> "GrassShire01" in refs.terrain_textures
    True
    """
    limit = _validate_max_bytes(max_bytes)
    return _core_map.extract_map_references(
        source,
        include_terrain=include_terrain,
        max_bytes=limit,
    )


def decompress_map(
    source: PathLikeStr | Buffer,
    *,
    max_bytes: int | None = None,
) -> bytes:
    """Return uncompressed ``CkMp`` map bytes from a compressed or uncompressed source.

    Parameters
    ----------
    source : str | os.PathLike[str] | Buffer
        Path to a ``.map`` file or raw bytes-like buffer.
    max_bytes : int | None, optional
        Optional upper bound on compressed input and uncompressed ``CkMp`` size.

    Returns
    -------
    bytes
        Uncompressed ``CkMp`` map bytes.

    Raises
    ------
    ValueError
        If ``max_bytes`` is invalid or buffer is non-contiguous.
    MapIoError
        If a file path cannot be read.
    MapSecurityError
        If size or amplification limits are exceeded.
    MapParseError
        If the payload is neither valid ``EAR\\0`` RefPack nor ``CkMp``.

    Examples
    --------
    >>> from lotm.map.builder import MapBuilder
    >>> ear = MapBuilder(8, 8, 1).build_bytes(compressed=True)
    >>> decompress_map(ear)[:4]
    b'CkMp'
    """
    limit = _validate_max_bytes(max_bytes)
    raw = _read_source_bytes(source, max_bytes=limit)
    if _core_map.is_ear_compressed(raw):
        ckmp = _core_map.decompress_refpack(raw, max_bytes=limit)
    else:
        ckmp = raw
    if len(ckmp) < 8 or ckmp[:4] != b"CkMp":
        raise _core_map.MapParseError("Invalid SAGE map: missing 'CkMp' header magic.")
    return ckmp


def compress_map(
    source: PathLikeStr | Buffer,
    *,
    max_bytes: int | None = None,
) -> bytes:
    """Return ``EAR\\0`` RefPack-compressed map bytes from an uncompressed or compressed source.

    Already-compressed ``EAR\\0`` inputs are decompressed and validated first so the
    output is never double-wrapped.

    Parameters
    ----------
    source : str | os.PathLike[str] | Buffer
        Path to a ``.map`` file or raw bytes-like buffer.
    max_bytes : int | None, optional
        Optional upper bound on input and uncompressed ``CkMp`` size.

    Returns
    -------
    bytes
        ``EAR\\0`` RefPack-compressed map bytes.

    Raises
    ------
    ValueError
        If ``max_bytes`` is invalid or buffer is non-contiguous.
    MapIoError
        If a file path cannot be read.
    MapSecurityError
        If size or amplification limits are exceeded.
    MapParseError
        If the payload is not a valid SAGE ``CkMp`` map.

    Examples
    --------
    >>> from lotm.map.builder import MapBuilder
    >>> raw = MapBuilder(8, 8, 1).build_bytes(compressed=False)
    >>> compress_map(raw)[:4]
    b'EAR\\x00'
    """
    ckmp = decompress_map(source, max_bytes=max_bytes)
    return _core_map.compress_refpack(ckmp)
