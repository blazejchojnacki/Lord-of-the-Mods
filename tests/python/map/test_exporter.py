"""
@file tests/python/map/test_exporter.py
@brief Unit and security tests for zero-dependency PNG and TGA map exporters.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
import struct
import zlib
from pathlib import Path

import pytest

from lotm._io import write_atomic_bytes
from lotm.map.exporter import (
    encode_png,
    encode_tga,
    export_heightmap,
    export_minimap,
)


def _parse_png_chunks(payload: bytes) -> list[tuple[bytes, bytes]]:
    """Parse PNG chunks while validating signature and per-chunk CRC-32 checksums."""
    assert payload[:8] == b"\x89PNG\r\n\x1a\n"
    chunks: list[tuple[bytes, bytes]] = []
    pos = 8
    while pos < len(payload):
        (length,) = struct.unpack(">I", payload[pos : pos + 4])
        pos += 4
        chunk_type = payload[pos : pos + 4]
        pos += 4
        data = payload[pos : pos + length]
        pos += length
        (stored_crc,) = struct.unpack(">I", payload[pos : pos + 4])
        pos += 4
        assert stored_crc == (zlib.crc32(chunk_type + data) & 0xFFFFFFFF)
        chunks.append((chunk_type, data))
    return chunks


def test_encode_png_formats_and_determinism() -> None:
    """Verify grayscale, RGB, and RGBA PNG chunks, scanlines, and deterministic output."""
    cases = [
        (0, bytes([10, 20, 30, 40])),
        (2, bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 1, 2, 3])),
        (
            6,
            bytes([10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120, 1, 2, 3, 255]),
        ),
    ]
    for color_type, raw in cases:
        first = encode_png(2, 2, raw, color_type=color_type)
        second = encode_png(2, 2, bytearray(raw), color_type=color_type)
        assert first == second

        chunks = _parse_png_chunks(first)
        assert [name for name, _ in chunks] == [b"IHDR", b"IDAT", b"IEND"]
        width, height, bit_depth, ct, comp, flt, interlace = struct.unpack(
            ">IIBBBBB", chunks[0][1]
        )
        assert (width, height, bit_depth, ct, comp, flt, interlace) == (
            2,
            2,
            8,
            color_type,
            0,
            0,
            0,
        )
        channels = {0: 1, 2: 3, 6: 4}[color_type]
        stride = 2 * channels
        expected_scanlines = b"\x00" + raw[:stride] + b"\x00" + raw[stride:]
        assert zlib.decompress(chunks[1][1]) == expected_scanlines
        assert chunks[2][1] == b""


def test_encode_png_validation_and_buffer_checks() -> None:
    """Reject invalid dimensions, bool inputs, unsupported color types, and bad buffers."""
    with pytest.raises(ValueError, match="between 1 and"):
        encode_png(0, 1, b"\x00", color_type=0)
    with pytest.raises(ValueError, match="between 1 and"):
        encode_png(0x80000000, 1, b"\x00", color_type=0)
    with pytest.raises(TypeError, match="must be an integer"):
        encode_png(True, 1, b"\x00", color_type=0)
    with pytest.raises(TypeError, match="must be an integer"):
        encode_png(1, 1, b"\x00", color_type=False)
    with pytest.raises(ValueError, match="Unsupported PNG color_type"):
        encode_png(1, 1, b"\x00", color_type=3)
    with pytest.raises(ValueError, match="does not match expected size"):
        encode_png(2, 2, b"\x00", color_type=0)

    # Non-contiguous and multi-dimensional memoryview buffers
    full = bytearray([1, 2, 3, 4])
    strided = memoryview(full)[::2]
    with pytest.raises(ValueError, match="C-contiguous"):
        encode_png(2, 1, strided, color_type=0)

    as_int16 = memoryview(full).cast("H")
    with pytest.raises(ValueError, match="single-byte"):
        encode_png(2, 1, as_int16, color_type=0)


def test_encode_tga_channels_and_orientation() -> None:
    """Verify grayscale, RGB->BGR, RGBA->BGRA, and top-down/bottom-up TGA encoding."""
    gray = bytes([1, 2, 3, 4])
    tga_gray = encode_tga(2, 2, gray, channels=1, top_down=True)
    header = struct.unpack("<BBBHHBHHHHBB", tga_gray[:18])
    assert (header[2], header[8], header[9], header[10], header[11]) == (
        3,
        2,
        2,
        8,
        0x20,
    )
    assert tga_gray[18:] == gray

    rgb = bytes([10, 20, 30, 40, 50, 60])
    tga_rgb = encode_tga(1, 2, rgb, channels=3, top_down=False)
    assert tga_rgb[17] == 0x00
    assert tga_rgb[18:] == bytes([60, 50, 40, 30, 20, 10])

    rgba = bytes([10, 20, 30, 200, 40, 50, 60, 250])
    tga_rgba = encode_tga(2, 1, rgba, channels=4, top_down=True)
    assert tga_rgba[17] == 0x28
    assert tga_rgba[18:] == bytes([30, 20, 10, 200, 60, 50, 40, 250])

    # Explicit flip_y=True reverses rows before PNG and TGA encoding
    flipped_png = encode_png(2, 2, bytes([1, 2, 3, 4]), color_type=0, flip_y=True)
    flipped_chunks = _parse_png_chunks(flipped_png)
    assert zlib.decompress(flipped_chunks[1][1]) == b"\x00\x03\x04\x00\x01\x02"

    flipped_tga = encode_tga(
        2, 2, bytes([1, 2, 3, 4]), channels=1, top_down=True, flip_y=True
    )
    assert flipped_tga[18:] == bytes([3, 4, 1, 2])


def test_encode_tga_validation() -> None:
    """Reject out-of-range dimensions, booleans, invalid channels, and length mismatches."""
    with pytest.raises(ValueError, match="1 and 65535"):
        encode_tga(65536, 1, b"\x00", channels=1)
    with pytest.raises(TypeError, match="must be an integer"):
        encode_tga(1, True, b"\x00", channels=1)
    with pytest.raises(ValueError, match="Unsupported TGA channel count"):
        encode_tga(1, 1, b"\x00\x00", channels=2)
    with pytest.raises(ValueError, match="does not match expected size"):
        encode_tga(2, 2, b"\x00", channels=1)


def test_export_heightmap_variants_and_errors(tmp_path: Path) -> None:
    """Cover byte buffers, 8/16-bit sequences, normalization, flat grids, and validation."""
    png_out = export_heightmap(
        bytes([0, 64, 128, 255]), 2, 2, tmp_path / "sub" / "hm.png"
    )
    assert png_out.is_file()
    assert _parse_png_chunks(png_out.read_bytes())[0][0] == b"IHDR"

    tga_out = export_heightmap(
        [0, 32768, 65535, 16384],
        2,
        2,
        tmp_path / "hm_norm.bin",
        image_format="tga",
        normalize=True,
        is_16bit=True,
        top_down=False,
        flip_y=False,
    )
    assert tga_out.read_bytes()[18:] == bytes([255, 63, 0, 127])

    flat_out = export_heightmap(
        [512, 512, 512, 512],
        2,
        2,
        tmp_path / "hm_flat.tga",
        normalize=True,
        is_16bit=True,
    )
    assert flat_out.read_bytes()[18:] == bytes([0, 0, 0, 0])

    raw_16 = export_heightmap(
        [0x0100, 0x0200, 0x1000, 0xFF00],
        2,
        2,
        tmp_path / "hm_raw16.tga",
        normalize=False,
        is_16bit=True,
    )
    # Sequence[int] defaults to north-up (flip_y=True): row 1 ([16, 255]) precedes row 0 ([1, 2])
    assert raw_16.read_bytes()[18:] == bytes([16, 255, 1, 2])

    raw_8 = export_heightmap(
        [1, 2, 3, 4],
        2,
        2,
        tmp_path / "hm_raw8.tga",
        normalize=False,
        is_16bit=False,
    )
    assert raw_8.read_bytes()[18:] == bytes([3, 4, 1, 2])

    # Pre-rendered Buffer (including memoryview) defaults to flip_y=False (no double-flip)
    buf_default = export_heightmap(
        memoryview(bytes([1, 2, 3, 4])),
        2,
        2,
        tmp_path / "hm_buf_default.tga",
    )
    assert buf_default.read_bytes()[18:] == bytes([1, 2, 3, 4])

    buf_flipped = export_heightmap(
        memoryview(bytes([1, 2, 3, 4])),
        2,
        2,
        tmp_path / "hm_buf_flipped.tga",
        flip_y=True,
    )
    assert buf_flipped.read_bytes()[18:] == bytes([3, 4, 1, 2])

    with pytest.raises(ValueError, match="positive integers"):
        export_heightmap([0], 0, 1, tmp_path / "bad.png")
    with pytest.raises(ValueError, match="Unsupported image format"):
        export_heightmap([0], 1, 1, tmp_path / "bad.bmp")
    with pytest.raises(ValueError, match="buffer length"):
        export_heightmap(b"\x00\x01", 2, 2, tmp_path / "bad.png")
    with pytest.raises(ValueError, match="sample count"):
        export_heightmap([0, 1], 2, 2, tmp_path / "bad.png")
    with pytest.raises(ValueError, match="outside valid range"):
        export_heightmap([256], 1, 1, tmp_path / "bad.png", is_16bit=False)
    with pytest.raises(TypeError, match="must be an integer"):
        export_heightmap([True], 1, 1, tmp_path / "bad.png")
    with pytest.raises(ValueError, match="Unsafe output path"):
        export_heightmap([0], 1, 1, tmp_path / "bad.png:hidden", image_format="png")


def test_export_minimap_and_atomic_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cover RGB/RGBA minimap export, ADS rejection, and temp-file cleanup on errors."""
    rgb = bytes([255, 0, 0, 0, 255, 0])
    mini_png = export_minimap(rgb, 2, 1, tmp_path / "mini.png", channels=3)
    assert mini_png.is_file()
    chunks = _parse_png_chunks(mini_png.read_bytes())
    assert struct.unpack(">IIBBBBB", chunks[0][1])[3] == 2

    rgba = bytes([10, 20, 30, 255, 40, 50, 60, 128])
    mini_tga = export_minimap(rgba, 2, 1, tmp_path / "mini.tga", channels=4)
    assert mini_tga.read_bytes()[17] == 0x28

    # memoryview Buffer + explicit flip_y=True on minimap export
    rgb_2x2 = bytes([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12])
    mini_flipped = export_minimap(
        memoryview(rgb_2x2),
        2,
        2,
        tmp_path / "mini_flip.tga",
        channels=3,
        flip_y=True,
    )
    assert mini_flipped.read_bytes()[18:] == bytes(
        [9, 8, 7, 12, 11, 10, 3, 2, 1, 6, 5, 4]
    )

    with pytest.raises(ValueError, match="cannot be a directory"):
        write_atomic_bytes(tmp_path, b"abc")

    with pytest.raises(ValueError, match="Unsupported minimap channel count"):
        export_minimap(rgb, 2, 1, tmp_path / "bad.png", channels=1)
    with pytest.raises(ValueError, match="Unsafe output path"):
        export_minimap(rgba, 2, 1, tmp_path / "mini.tga:ads", image_format="tga")

    target = tmp_path / "atomic_fail.bin"

    def _boom_replace(src: Path, dst: Path) -> None:
        raise OSError("replace failure")

    monkeypatch.setattr(os, "replace", _boom_replace)
    with pytest.raises(OSError, match="replace failure"):
        write_atomic_bytes(target, b"abc", create_parents=True)
    assert not target.exists()
    assert list(tmp_path.glob("*.lotm_tmp")) == []

    real_fdopen = os.fdopen
    real_close = os.close
    closed_fds: list[int] = []

    def _track_close(fd: int) -> None:
        closed_fds.append(fd)
        real_close(fd)

    def _boom_fdopen(fd: int, mode: str = "r") -> object:
        raise OSError("fdopen failure")

    monkeypatch.setattr(os, "close", _track_close)
    monkeypatch.setattr(os, "fdopen", _boom_fdopen)
    with pytest.raises(OSError, match="fdopen failure"):
        write_atomic_bytes(target, b"xyz", create_parents=True)
    assert len(closed_fds) == 1
    assert list(tmp_path.glob("*.lotm_tmp")) == []
    monkeypatch.setattr(os, "fdopen", real_fdopen)

    real_unlink = Path.unlink

    def _boom_unlink(self: Path, missing_ok: bool = False) -> None:
        if self.suffix == ".lotm_tmp":
            raise OSError("unlink failure")
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", _boom_unlink)
    with pytest.raises(OSError, match="replace failure"):
        write_atomic_bytes(target, b"err", create_parents=True)
    monkeypatch.setattr(Path, "unlink", real_unlink)
    for leftover in tmp_path.glob("*.lotm_tmp"):
        leftover.unlink(missing_ok=True)
