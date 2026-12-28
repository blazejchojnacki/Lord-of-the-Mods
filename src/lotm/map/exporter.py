"""
@file src/lotm/map/exporter.py
@brief Zero-dependency stdlib PNG and TGA exporters for SAGE .map heightmaps and minimaps.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
import struct
import zlib
from collections.abc import Buffer, Sequence
from pathlib import Path
from typing import TypeAlias

from lotm._io import write_atomic_bytes

PixelBuffer: TypeAlias = Buffer
_PNG_SIGNATURE: bytes = b"\x89PNG\r\n\x1a\n"
_MAX_PNG_DIMENSION: int = 0x7FFFFFFF
_SUPPORTED_FORMATS: frozenset[str] = frozenset({"png", "tga"})
_PNG_COLOR_CHANNELS: dict[int, int] = {0: 1, 2: 3, 6: 4}


def _require_int(value: int, name: str) -> None:
    """Reject booleans and non-integer values for numeric image parameters."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer, not {type(value).__name__}.")


def _coerce_pixel_bytes(pixels: PixelBuffer) -> bytes:
    """Validate and copy a 1-D C-contiguous byte buffer into immutable bytes."""
    with memoryview(pixels) as view:
        if not view.c_contiguous:
            raise ValueError("Pixel buffer must be C-contiguous.")
        if view.ndim != 1 or view.itemsize != 1:
            raise ValueError(
                "Pixel buffer must be a 1-D sequence of single-byte samples."
            )
        with view.cast("B") as byte_view:
            return byte_view.tobytes()


def _resolve_format(output_path: Path, image_format: str | None) -> str:
    """Resolve and validate the target image format ('png' or 'tga')."""
    if image_format is None:
        fmt = output_path.suffix.lstrip(".").lower()
    else:
        fmt = image_format.lstrip(".").lower()
    if fmt not in _SUPPORTED_FORMATS:
        raise ValueError(
            f"Unsupported image format {fmt!r}; expected one of 'png' or 'tga'."
        )
    return fmt


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    """Encode a single PNG chunk with length header and CRC-32 trailer."""
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def _flip_rows(raw: bytes, height: int, stride: int) -> bytes:
    """Reverse row order in a flat row-major image buffer."""
    if height <= 1:
        return raw
    flipped = bytearray(len(raw))
    dst = 0
    for row in range(height - 1, -1, -1):
        start = row * stride
        flipped[dst : dst + stride] = raw[start : start + stride]
        dst += stride
    return bytes(flipped)


def encode_png(
    width: int,
    height: int,
    pixels: PixelBuffer,
    *,
    color_type: int = 2,
    flip_y: bool = False,
) -> bytes:
    """Encode an 8-bit grayscale, RGB, or RGBA buffer into deterministic PNG bytes.

    Parameters
    ----------
    width : int
        Image width in pixels (must be ``>= 1``).
    height : int
        Image height in pixels (must be ``>= 1``).
    pixels : Buffer
        Row-major pixel data matching ``width * height * channels``.
    color_type : int, optional
        PNG color type: ``0`` (grayscale), ``2`` (RGB, default), or ``6`` (RGBA).
    flip_y : bool, optional
        Flip rows vertically before encoding (e.g. ``True`` for raw south-to-north
        SAGE grids; default ``False`` for already top-down buffers).

    Returns
    -------
    bytes
        Complete PNG file payload.

    Raises
    ------
    ValueError
        If dimensions, ``color_type``, or pixel buffer length are invalid.

    Examples
    --------
    >>> encode_png(1, 1, b"\\xff\\x00\\x00", color_type=2)[:8]
    b'\\x89PNG\\r\\n\\x1a\\n'
    """
    _require_int(width, "width")
    _require_int(height, "height")
    _require_int(color_type, "color_type")
    if (
        width < 1
        or width > _MAX_PNG_DIMENSION
        or height < 1
        or height > _MAX_PNG_DIMENSION
    ):
        raise ValueError(f"PNG dimensions must be between 1 and {_MAX_PNG_DIMENSION}.")
    channels = _PNG_COLOR_CHANNELS.get(color_type)
    if channels is None:
        raise ValueError(
            f"Unsupported PNG color_type {color_type}; expected 0 (gray), 2 (RGB), or 6 (RGBA)."
        )

    raw = _coerce_pixel_bytes(pixels)
    expected = width * height * channels
    if len(raw) != expected:
        raise ValueError(
            f"PNG pixel buffer length ({len(raw)}) does not match expected size ({expected})."
        )

    stride = width * channels
    if flip_y:
        raw = _flip_rows(raw, height, stride)
    scanlines = bytearray()
    for row in range(height):
        start = row * stride
        scanlines.append(0)
        scanlines.extend(raw[start : start + stride])

    ihdr = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    idat = zlib.compress(scanlines, level=6)
    return (
        _PNG_SIGNATURE
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


def encode_tga(
    width: int,
    height: int,
    pixels: PixelBuffer,
    *,
    channels: int = 4,
    top_down: bool = True,
    flip_y: bool = False,
) -> bytes:
    """Encode an 8-bit grayscale, RGB, or RGBA buffer into an uncompressed TGA image.

    Parameters
    ----------
    width : int
        Image width in pixels (``1..65535``).
    height : int
        Image height in pixels (``1..65535``).
    pixels : Buffer
        Row-major pixel data matching ``width * height * channels`` (RGB/RGBA input is
        converted to BGR/BGRA per the TGA specification).
    channels : int, optional
        Channel count: ``1`` (grayscale), ``3`` (RGB), or ``4`` (RGBA, default).
    top_down : bool, optional
        Store scanlines top-to-bottom when ``True`` (default); bottom-to-top otherwise.
    flip_y : bool, optional
        Flip input rows vertically before encoding (e.g. ``True`` for raw south-to-north
        SAGE grids; default ``False`` for already top-down buffers).

    Returns
    -------
    bytes
        Complete uncompressed TGA file payload.

    Raises
    ------
    ValueError
        If dimensions exceed TGA 16-bit limits, ``channels`` is invalid, or buffer length
        does not match.

    Examples
    --------
    >>> len(encode_tga(2, 2, b"\\x00" * 16, channels=4))
    34
    """
    _require_int(width, "width")
    _require_int(height, "height")
    _require_int(channels, "channels")
    if width < 1 or width > 65535 or height < 1 or height > 65535:
        raise ValueError("TGA dimensions must be between 1 and 65535.")
    if channels not in (1, 3, 4):
        raise ValueError(
            f"Unsupported TGA channel count {channels}; expected 1, 3, or 4."
        )

    raw = _coerce_pixel_bytes(pixels)
    expected = width * height * channels
    if len(raw) != expected:
        raise ValueError(
            f"TGA pixel buffer length ({len(raw)}) does not match expected size ({expected})."
        )

    stride = width * channels
    if flip_y:
        raw = _flip_rows(raw, height, stride)

    image_type = 3 if channels == 1 else 2
    pixel_depth = channels * 8
    descriptor = (0x20 if top_down else 0x00) | (0x08 if channels == 4 else 0x00)
    header = struct.pack(
        "<BBBHHBHHHHBB",
        0,
        0,
        image_type,
        0,
        0,
        0,
        0,
        0,
        width,
        height,
        pixel_depth,
        descriptor,
    )

    row_indices = range(height) if top_down else range(height - 1, -1, -1)
    body = bytearray(expected)
    dst = 0
    for row in row_indices:
        src_start = row * stride
        if channels == 1:
            body[dst : dst + stride] = raw[src_start : src_start + stride]
            dst += stride
        elif channels == 3:
            for col in range(0, stride, 3):
                src = src_start + col
                body[dst] = raw[src + 2]
                body[dst + 1] = raw[src + 1]
                body[dst + 2] = raw[src]
                dst += 3
        else:
            for col in range(0, stride, 4):
                src = src_start + col
                body[dst] = raw[src + 2]
                body[dst + 1] = raw[src + 1]
                body[dst + 2] = raw[src]
                body[dst + 3] = raw[src + 3]
                dst += 4

    return header + bytes(body)


def export_heightmap(
    elevations: Sequence[int] | PixelBuffer,
    width: int,
    height: int,
    output_path: str | os.PathLike[str],
    *,
    image_format: str | None = None,
    normalize: bool = True,
    is_16bit: bool = True,
    top_down: bool = True,
    flip_y: bool | None = None,
) -> Path:
    """Export map heightmap elevations to an 8-bit grayscale PNG or TGA file.

    EA SAGE stores heightmap rows south-to-north (``y = 0`` is the southern edge).
    By default, raw integer sequences are flipped vertically (``flip_y=True``) to emit
    north-up images, whereas pre-rendered byte buffers (such as
    ``MapHeightData.to_grayscale_u8()``) default to ``flip_y=False`` to avoid double-flipping.

    Parameters
    ----------
    elevations : Sequence[int] | Buffer
        Flat row-major heightmap buffer of length ``width * height``. Byte buffers are
        written directly as 8-bit grayscale; integer sequences are scaled according to
        ``normalize`` and ``is_16bit``.
    width : int
        Heightmap width in cells.
    height : int
        Heightmap height in cells.
    output_path : str | os.PathLike[str]
        Destination file path.
    image_format : str | None, optional
        Output format (``'png'`` or ``'tga'``); inferred from ``output_path`` suffix when omitted.
    normalize : bool, optional
        Linearly stretch ``[min, max]`` to ``[0, 255]`` for integer sequences (default ``True``).
    is_16bit : bool, optional
        Treat integer sequence samples as 16-bit (``0..65535``) when ``True`` or 8-bit otherwise.
    top_down : bool, optional
        TGA row orientation flag (default ``True``; ignored for PNG).
    flip_y : bool | None, optional
        Explicit vertical flip override (default ``True`` for integer sequences,
        ``False`` for byte buffers).

    Returns
    -------
    Path
        Destination path written atomically.

    Raises
    ------
    ValueError
        If format, dimensions, sample values, or buffer length are invalid.

    Examples
    --------
    >>> import tempfile
    >>> with tempfile.TemporaryDirectory() as d:
    ...     p = export_heightmap([0, 100, 200, 300], 2, 2, Path(d) / "hm.png")
    ...     p.exists()
    True
    """
    _require_int(width, "width")
    _require_int(height, "height")
    if width < 1 or height < 1:
        raise ValueError("Heightmap dimensions must be positive integers.")
    dest = Path(output_path)
    fmt = _resolve_format(dest, image_format)
    expected = width * height

    if isinstance(elevations, Buffer):
        gray = _coerce_pixel_bytes(elevations)
        if len(gray) != expected:
            raise ValueError(
                f"Heightmap buffer length ({len(gray)}) does not match expected size ({expected})."
            )
        effective_flip = False if flip_y is None else flip_y
    else:
        if len(elevations) != expected:
            raise ValueError(
                f"Heightmap sample count ({len(elevations)}) does not match expected size ({expected})."
            )
        max_sample = 65535 if is_16bit else 255
        for value in elevations:
            _require_int(value, "elevation sample")
            if value < 0 or value > max_sample:
                raise ValueError(
                    f"Heightmap sample {value} is outside valid range 0..{max_sample}."
                )
        out = bytearray(expected)
        if normalize:
            low = min(elevations)
            span = max(elevations) - low
            if span > 0:
                for idx, value in enumerate(elevations):
                    out[idx] = ((value - low) * 255) // span
        else:
            for idx, value in enumerate(elevations):
                out[idx] = (value >> 8) if is_16bit else value
        gray = bytes(out)
        effective_flip = True if flip_y is None else flip_y

    payload = (
        encode_png(width, height, gray, color_type=0, flip_y=effective_flip)
        if fmt == "png"
        else encode_tga(
            width, height, gray, channels=1, top_down=top_down, flip_y=effective_flip
        )
    )
    write_atomic_bytes(dest, payload, create_parents=True)
    return dest


def export_minimap(
    pixels: PixelBuffer,
    width: int,
    height: int,
    output_path: str | os.PathLike[str],
    *,
    channels: int = 4,
    image_format: str | None = None,
    top_down: bool = True,
    flip_y: bool = False,
) -> Path:
    """Export an RGB or RGBA minimap buffer to a PNG or TGA file.

    Defaults to ``flip_y=False`` because ``MapBlendTileData.to_minimap_rgba_u8()`` already
    emits north-up rows. Pass ``flip_y=True`` when exporting raw south-to-north SAGE buffers.

    Parameters
    ----------
    pixels : Buffer
        Flat row-major RGB (``channels=3``) or RGBA (``channels=4``) pixel data.
    width : int
        Image width in pixels.
    height : int
        Image height in pixels.
    output_path : str | os.PathLike[str]
        Destination file path.
    channels : int, optional
        Number of color channels per pixel (``3`` or ``4``, default ``4``).
    image_format : str | None, optional
        Output format (``'png'`` or ``'tga'``); inferred from ``output_path`` suffix when omitted.
    top_down : bool, optional
        TGA row orientation flag (default ``True``; ignored for PNG).
    flip_y : bool, optional
        Flip rows vertically before encoding (default ``False``).

    Returns
    -------
    Path
        Destination path written atomically.

    Raises
    ------
    ValueError
        If format, dimensions, ``channels``, or buffer length are invalid.

    Examples
    --------
    >>> import tempfile
    >>> with tempfile.TemporaryDirectory() as d:
    ...     p = export_minimap(b"\\x10\\x20\\x30\\xff" * 4, 2, 2, Path(d) / "mini.tga")
    ...     p.exists()
    True
    """
    _require_int(channels, "channels")
    if channels not in (3, 4):
        raise ValueError(
            f"Unsupported minimap channel count {channels}; expected 3 or 4."
        )
    dest = Path(output_path)
    fmt = _resolve_format(dest, image_format)

    if fmt == "png":
        color_type = 2 if channels == 3 else 6
        payload = encode_png(
            width, height, pixels, color_type=color_type, flip_y=flip_y
        )
    else:
        payload = encode_tga(
            width, height, pixels, channels=channels, top_down=top_down, flip_y=flip_y
        )

    write_atomic_bytes(dest, payload, create_parents=True)
    return dest


__all__ = [
    "PixelBuffer",
    "encode_png",
    "encode_tga",
    "export_heightmap",
    "export_minimap",
]
