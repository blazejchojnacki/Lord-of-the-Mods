"""
@file tests/python/hash/test_hash_api.py
@brief Integration and boundary tests for lotm.hash and core NTFS path bindings.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import ctypes
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

import lotm
from lotm import _core
from lotm import hash as lotm_hash
from lotm.hash import (
    DEFAULT_HASH_CHUNK_SIZE,
    MAX_HASH_CHUNK_SIZE,
    HashCancelledError,
    Xxh3_64Hasher,
    xxh3_64_bytes,
    xxh3_64_file,
)

# Windows specific. Change for POSIX
_KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)
_KERNEL32.CreateFileW.argtypes = [
    ctypes.c_wchar_p,
    ctypes.c_uint32,
    ctypes.c_uint32,
    ctypes.c_void_p,
    ctypes.c_uint32,
    ctypes.c_uint32,
    ctypes.c_void_p,
]
_KERNEL32.CreateFileW.restype = ctypes.c_void_p
_KERNEL32.CloseHandle.argtypes = [ctypes.c_void_p]
_KERNEL32.CloseHandle.restype = ctypes.c_int
_KERNEL32.LockFile.argtypes = [
    ctypes.c_void_p,
    ctypes.c_uint32,
    ctypes.c_uint32,
    ctypes.c_uint32,
    ctypes.c_uint32,
]
_KERNEL32.LockFile.restype = ctypes.c_int
_KERNEL32.UnlockFile.argtypes = [
    ctypes.c_void_p,
    ctypes.c_uint32,
    ctypes.c_uint32,
    ctypes.c_uint32,
    ctypes.c_uint32,
]
_KERNEL32.UnlockFile.restype = ctypes.c_int

_GENERIC_READ = 0x80000000
_FILE_SHARE_READ = 0x00000001
_FILE_SHARE_WRITE = 0x00000002
_OPEN_EXISTING = 3
_FILE_ATTRIBUTE_NORMAL = 0x80
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
_ERROR_FILE_NOT_FOUND = 2
_ERROR_PATH_NOT_FOUND = 3
_ERROR_SHARING_VIOLATION = 32
_ERROR_LOCK_VIOLATION = 33
_ERROR_INVALID_NAME = 123

_EMPTY_HEX = "2d06800538d394c2"
_HELLO_WORLD_HEX = "d447b1ea40e6988b"


def test_public_exports_and_constants() -> None:
    """Verify lotm.hash namespace exports, constants, and exception hierarchy."""
    assert hasattr(lotm, "hash")
    assert "hash" in lotm.__all__

    expected = {
        "DEFAULT_HASH_CHUNK_SIZE",
        "MAX_HASH_CHUNK_SIZE",
        "HashCancelledError",
        "Xxh3_64Hasher",
        "xxh3_64_bytes",
        "xxh3_64_file",
    }
    assert set(lotm_hash.__all__) == expected
    assert DEFAULT_HASH_CHUNK_SIZE == 4 * 1024 * 1024
    assert MAX_HASH_CHUNK_SIZE == 64 * 1024 * 1024
    assert issubclass(HashCancelledError, RuntimeError)


def test_xxh3_64_bytes_vectors_and_buffer_types() -> None:
    """Verify xxh3_64_bytes across bytes, bytearray, memoryview, and invalid inputs."""
    assert xxh3_64_bytes(b"") == _EMPTY_HEX
    assert xxh3_64_bytes(bytearray()) == _EMPTY_HEX
    assert xxh3_64_bytes(memoryview(b"")) == _EMPTY_HEX

    assert xxh3_64_bytes(b"hello world") == _HELLO_WORLD_HEX
    assert xxh3_64_bytes(bytearray(b"hello world")) == _HELLO_WORLD_HEX
    assert xxh3_64_bytes(memoryview(b"__hello world__")[2:-2]) == _HELLO_WORLD_HEX

    for invalid in ("hello", 123, None):
        with pytest.raises(TypeError):
            xxh3_64_bytes(invalid)  # type: ignore[arg-type]

    non_contiguous = memoryview(b"abcdef")[::2]
    with pytest.raises(BufferError):
        xxh3_64_bytes(non_contiguous)


def test_streaming_hasher_lifecycle_and_equivalence() -> None:
    """Verify Xxh3_64Hasher incremental updates, non-destructive digests, copy, and reset."""
    h = Xxh3_64Hasher()
    assert h.hexdigest() == _EMPTY_HEX
    assert h.digest() == int(_EMPTY_HEX, 16)
    assert _EMPTY_HEX in repr(h)

    h.update(b"")
    h.update(b"hello")
    mid_hex = h.hexdigest()
    mid_int = h.digest()
    assert mid_hex == xxh3_64_bytes(b"hello")
    assert mid_int == int(mid_hex, 16)

    clone = h.copy()
    h.update(memoryview(bytearray(b" world")))
    assert h.hexdigest() == _HELLO_WORLD_HEX
    assert clone.hexdigest() == mid_hex

    clone.update(b" there")
    assert clone.hexdigest() == xxh3_64_bytes(b"hello there")

    h.reset()
    assert h.hexdigest() == _EMPTY_HEX

    seeded = Xxh3_64Hasher(b"hello world")
    assert seeded.hexdigest() == _HELLO_WORLD_HEX

    none_seeded = Xxh3_64Hasher(None)
    assert none_seeded.hexdigest() == _EMPTY_HEX

    for invalid in ("hello", 123):
        with pytest.raises(TypeError):
            Xxh3_64Hasher(invalid)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            none_seeded.update(invalid)  # type: ignore[arg-type]

    non_contiguous = memoryview(b"abcdef")[::2]
    with pytest.raises(BufferError):
        Xxh3_64Hasher(non_contiguous)
    with pytest.raises(BufferError):
        none_seeded.update(non_contiguous)

    payload = bytes((i * 73 + 11) % 256 for i in range(10_000))
    streamed = Xxh3_64Hasher()
    for start in range(0, len(payload), 257):
        streamed.update(payload[start : start + 257])
    assert streamed.hexdigest() == xxh3_64_bytes(payload)


def test_xxh3_64_file_streaming_paths_and_progress(tmp_path: Path) -> None:
    """Verify xxh3_64_file on empty, multi-chunk, UTF-8, prefixed, and >MAX_PATH files."""
    empty_file = tmp_path / "empty.bin"
    empty_file.write_bytes(b"")
    empty_progress: list[tuple[int, int]] = []
    assert (
        xxh3_64_file(
            empty_file,
            on_progress=lambda read_now, total: empty_progress.append(
                (read_now, total)
            ),
        )
        == _EMPTY_HEX
    )
    assert empty_progress == [(0, 0)]

    payload = bytes((i * 37 + 5) % 256 for i in range(5000))
    expected_hex = xxh3_64_bytes(payload)

    unicode_file = tmp_path / "gdańsk" / "żółć.bin"
    unicode_file.parent.mkdir(parents=True)
    unicode_file.write_bytes(payload)

    events: list[tuple[int, int]] = []
    assert (
        xxh3_64_file(
            str(unicode_file),
            chunk_size=1024,
            on_progress=lambda read_now, total: events.append((read_now, total)),
        )
        == expected_hex
    )
    assert events == [
        (1024, 5000),
        (2048, 5000),
        (3072, 5000),
        (4096, 5000),
        (5000, 5000),
    ]

    prefixed = f"\\\\?\\{unicode_file.resolve()}"
    assert xxh3_64_file(prefixed) == expected_hex

    # >260 character path exceeding Windows MAX_PATH
    deep_dir = tmp_path / ("a" * 70) / ("b" * 70) / ("c" * 70) / ("d" * 70)
    deep_file = deep_dir / "payload.bin"
    ext_dir = Path(f"\\\\?\\{deep_dir.resolve()}")
    ext_file = Path(f"\\\\?\\{deep_file.resolve()}")
    ext_dir.mkdir(parents=True)
    ext_file.write_bytes(payload)
    try:
        assert len(str(deep_file)) > 260
        assert xxh3_64_file(deep_file, chunk_size=2048) == expected_hex
    finally:
        ext_file.unlink(missing_ok=True)
        for cur in (
            ext_dir,
            ext_dir.parent,
            ext_dir.parent.parent,
            ext_dir.parent.parent.parent,
        ):
            if cur.exists():
                cur.rmdir()


def test_xxh3_64_file_validation_os_errors_and_sharing_violation(
    tmp_path: Path,
) -> None:
    """Verify chunk_size bounds, callback type checks, directory error, and Win32 sharing lock mapping."""
    sample = tmp_path / "sample.bin"
    sample.write_bytes(b"hello world")

    for bad_bool in (True, False):
        with pytest.raises(TypeError, match="chunk_size"):
            xxh3_64_file(sample, chunk_size=bad_bool)
    bad_chunk_type: Any = "1024"
    with pytest.raises(TypeError, match="chunk_size"):
        xxh3_64_file(sample, chunk_size=bad_chunk_type)
    for bad_size in (0, -1, MAX_HASH_CHUNK_SIZE + 1, 1 << 100):
        with pytest.raises(ValueError, match="chunk_size"):
            xxh3_64_file(sample, chunk_size=bad_size)

    bad_cb: Any = 123
    with pytest.raises(TypeError, match="on_progress"):
        xxh3_64_file(sample, on_progress=bad_cb)
    with pytest.raises(TypeError, match="is_cancelled"):
        xxh3_64_file(sample, is_cancelled=bad_cb)

    with pytest.raises(ValueError, match="empty"):
        xxh3_64_file("")

    with pytest.raises(ValueError):
        xxh3_64_file("bad\x00name.bin")

    with pytest.raises(OSError) as bad_prefix_exc:
        xxh3_64_file(f"\\\\?\\{sample.resolve().as_posix()}")
    assert bad_prefix_exc.value.winerror in {
        _ERROR_FILE_NOT_FOUND,
        _ERROR_PATH_NOT_FOUND,
        _ERROR_INVALID_NAME,
    }

    with pytest.raises(IsADirectoryError):
        xxh3_64_file(tmp_path)

    with pytest.raises(FileNotFoundError) as missing_exc:
        xxh3_64_file(tmp_path / "missing.bin")
    assert missing_exc.value.winerror == _ERROR_FILE_NOT_FOUND

    # Exclusive Win32 handle (dwShareMode=0) triggers ERROR_SHARING_VIOLATION (32)
    handle = _KERNEL32.CreateFileW(
        str(sample),
        _GENERIC_READ,
        0,
        None,
        _OPEN_EXISTING,
        _FILE_ATTRIBUTE_NORMAL,
        None,
    )
    assert handle != _INVALID_HANDLE_VALUE
    try:
        with pytest.raises(OSError) as lock_exc:
            xxh3_64_file(sample)
        assert lock_exc.value.winerror == _ERROR_SHARING_VIOLATION
    finally:
        _KERNEL32.CloseHandle(handle)

    # Mandatory byte-range lock triggers ERROR_LOCK_VIOLATION (33) during ReadFile
    range_handle = _KERNEL32.CreateFileW(
        str(sample),
        _GENERIC_READ,
        _FILE_SHARE_READ | _FILE_SHARE_WRITE,
        None,
        _OPEN_EXISTING,
        _FILE_ATTRIBUTE_NORMAL,
        None,
    )
    assert range_handle != _INVALID_HANDLE_VALUE
    try:
        assert _KERNEL32.LockFile(range_handle, 0, 0, 11, 0) != 0
        try:
            with pytest.raises(OSError) as range_exc:
                xxh3_64_file(sample)
            assert range_exc.value.winerror == _ERROR_LOCK_VIOLATION
        finally:
            _KERNEL32.UnlockFile(range_handle, 0, 0, 11, 0)
    finally:
        _KERNEL32.CloseHandle(range_handle)


def test_xxh3_64_file_cancellation_callback_exceptions_and_threading(
    tmp_path: Path,
) -> None:
    """Verify cooperative cancellation, verbatim callback error propagation, handle release, and concurrency."""
    payload = bytes(i % 256 for i in range(4096))
    target = tmp_path / "stream.bin"
    target.write_bytes(payload)

    with pytest.raises(HashCancelledError):
        xxh3_64_file(tmp_path / "never_opened.bin", is_cancelled=lambda: True)

    checks = 0

    def _cancel_midstream() -> bool:
        nonlocal checks
        checks += 1
        return checks >= 3

    with pytest.raises(HashCancelledError):
        xxh3_64_file(target, chunk_size=512, is_cancelled=_cancel_midstream)

    class _CustomProgressError(RuntimeError):
        pass

    def _boom_progress(_read: int, _total: int) -> None:
        raise _CustomProgressError("progress failed")

    with pytest.raises(_CustomProgressError, match="progress failed"):
        xxh3_64_file(target, chunk_size=512, on_progress=_boom_progress)

    def _boom_cancel() -> bool:
        raise _CustomProgressError("cancel failed")

    with pytest.raises(_CustomProgressError, match="cancel failed"):
        xxh3_64_file(target, chunk_size=512, is_cancelled=_boom_cancel)

    # Multi-threaded hashing verifies GIL release and thread-local state safety
    expected = xxh3_64_bytes(payload)
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(xxh3_64_file, target, chunk_size=512) for _ in range(16)]
        assert [fut.result() for fut in futures] == [expected] * 16

    # File handle must be completely released on Windows
    target.unlink()
    assert not target.exists()


def test_core_ntfs_path_guard_bindings() -> None:
    """Verify shared C++ NTFS path guard helpers bound on lotm._core."""
    assert _core.is_unsafe_ntfs_component("CON") is True
    assert _core.is_unsafe_ntfs_component("con.big") is True
    assert _core.is_unsafe_ntfs_component("file:ads") is True
    assert _core.is_unsafe_ntfs_component("trailing.") is True
    assert _core.is_unsafe_ntfs_component("normal_file.big") is False

    assert _core.has_win32_namespace_prefix(r"\\?\C:\game\a.big") is True
    assert _core.has_win32_namespace_prefix(r"data\ini\weapon.ini") is False
    assert _core.has_win32_namespace_prefix("//?/C:/game/a.big") is False

    assert _core.is_drive_relative_path(r"C:relative.big") is True
    assert _core.is_drive_relative_path(r"C:\absolute.big") is False
    assert _core.is_drive_relative_path("C:/absolute.big") is True
