"""
@file src/lotm/modstack/filesystem.py
@brief Win32/NTFS filesystem primitives, exclusive .modstack.lock, hash-on-copy, and running-game detection.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import uuid
from collections.abc import Callable, Mapping
from ctypes import wintypes
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Self

from lotm.hash import (
    DEFAULT_HASH_CHUNK_SIZE,
    MAX_HASH_CHUNK_SIZE,
    HashCancelledError,
    Xxh3_64Hasher,
    xxh3_64_file,
)

from .exceptions import (
    DriftError,
    FileLockError,
    ModStackCancelledError,
    ModStackError,
    StoreLockError,
)
from .paths import (
    is_path_within,
    strip_extended_prefix,
    to_display_path,
    to_extended_path,
)

# Windows specific. Change for POSIX
_KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)

_GENERIC_READ = 0x80000000
_GENERIC_WRITE = 0x40000000
_FILE_SHARE_READ = 0x00000001
_FILE_SHARE_WRITE = 0x00000002
_OPEN_EXISTING = 3
_OPEN_ALWAYS = 4
_FILE_ATTRIBUTE_READONLY = 0x00000001
_FILE_ATTRIBUTE_DIRECTORY = 0x00000010
_FILE_ATTRIBUTE_NORMAL = 0x00000080
_FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400
_FILE_FLAG_SEQUENTIAL_SCAN = 0x08000000
_FILE_SUPPORTS_HARD_LINKS = 0x00400000
_INVALID_FILE_ATTRIBUTES = 0xFFFFFFFF
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
_MOVEFILE_REPLACE_EXISTING = 0x00000001
_FILE_BEGIN = 0
_TH32CS_SNAPPROCESS = 0x00000002
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_ERROR_INSUFFICIENT_BUFFER = 122

ERROR_FILE_NOT_FOUND = 2
ERROR_PATH_NOT_FOUND = 3
ERROR_ACCESS_DENIED = 5
ERROR_NOT_SAME_DEVICE = 17
ERROR_SHARING_VIOLATION = 32
ERROR_LOCK_VIOLATION = 33
_LOCK_WIN32_ERRORS = frozenset({ERROR_SHARING_VIOLATION, ERROR_LOCK_VIOLATION})


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


_KERNEL32.GetFileAttributesW.argtypes = [ctypes.c_wchar_p]
_KERNEL32.GetFileAttributesW.restype = wintypes.DWORD

_KERNEL32.SetFileAttributesW.argtypes = [ctypes.c_wchar_p, wintypes.DWORD]
_KERNEL32.SetFileAttributesW.restype = wintypes.BOOL

_KERNEL32.DeleteFileW.argtypes = [ctypes.c_wchar_p]
_KERNEL32.DeleteFileW.restype = wintypes.BOOL

_KERNEL32.RemoveDirectoryW.argtypes = [ctypes.c_wchar_p]
_KERNEL32.RemoveDirectoryW.restype = wintypes.BOOL

_KERNEL32.CreateHardLinkW.argtypes = [
    ctypes.c_wchar_p,
    ctypes.c_wchar_p,
    ctypes.c_void_p,
]
_KERNEL32.CreateHardLinkW.restype = wintypes.BOOL

_KERNEL32.MoveFileExW.argtypes = [
    ctypes.c_wchar_p,
    ctypes.c_wchar_p,
    wintypes.DWORD,
]
_KERNEL32.MoveFileExW.restype = wintypes.BOOL

_KERNEL32.CreateFileW.argtypes = [
    ctypes.c_wchar_p,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.c_void_p,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.c_void_p,
]
_KERNEL32.CreateFileW.restype = ctypes.c_void_p

_KERNEL32.SetFilePointerEx.argtypes = [
    ctypes.c_void_p,
    ctypes.c_int64,
    ctypes.c_void_p,
    wintypes.DWORD,
]
_KERNEL32.SetFilePointerEx.restype = wintypes.BOOL

_KERNEL32.SetEndOfFile.argtypes = [ctypes.c_void_p]
_KERNEL32.SetEndOfFile.restype = wintypes.BOOL

_KERNEL32.WriteFile.argtypes = [
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.c_void_p,
]
_KERNEL32.WriteFile.restype = wintypes.BOOL

_KERNEL32.ReadFile.argtypes = [
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.c_void_p,
]
_KERNEL32.ReadFile.restype = wintypes.BOOL

_KERNEL32.FlushFileBuffers.argtypes = [ctypes.c_void_p]
_KERNEL32.FlushFileBuffers.restype = wintypes.BOOL

_KERNEL32.GetFileSizeEx.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int64)]
_KERNEL32.GetFileSizeEx.restype = wintypes.BOOL

_KERNEL32.GetVolumePathNameW.argtypes = [
    ctypes.c_wchar_p,
    ctypes.c_wchar_p,
    wintypes.DWORD,
]
_KERNEL32.GetVolumePathNameW.restype = wintypes.BOOL

_KERNEL32.GetVolumeInformationW.argtypes = [
    ctypes.c_wchar_p,
    ctypes.c_wchar_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.POINTER(wintypes.DWORD),
    ctypes.POINTER(wintypes.DWORD),
    ctypes.c_wchar_p,
    wintypes.DWORD,
]
_KERNEL32.GetVolumeInformationW.restype = wintypes.BOOL

_KERNEL32.CloseHandle.argtypes = [ctypes.c_void_p]
_KERNEL32.CloseHandle.restype = wintypes.BOOL

_KERNEL32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
_KERNEL32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p

_KERNEL32.Process32FirstW.argtypes = [
    ctypes.c_void_p,
    ctypes.POINTER(_PROCESSENTRY32W),
]
_KERNEL32.Process32FirstW.restype = wintypes.BOOL

_KERNEL32.Process32NextW.argtypes = [
    ctypes.c_void_p,
    ctypes.POINTER(_PROCESSENTRY32W),
]
_KERNEL32.Process32NextW.restype = wintypes.BOOL

_KERNEL32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_KERNEL32.OpenProcess.restype = ctypes.c_void_p

_KERNEL32.QueryFullProcessImageNameW.argtypes = [
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.c_void_p,
    ctypes.POINTER(wintypes.DWORD),
]
_KERNEL32.QueryFullProcessImageNameW.restype = wintypes.BOOL


def _raise_win32_error(path: Path | str, winerror: int, action: str) -> None:
    """Translate Win32 error code into FileLockError (32/33) or OSError."""
    if winerror in _LOCK_WIN32_ERRORS:
        raise FileLockError(path, winerror)
    raise OSError(None, f"{action} failed for {str(path)!r}", str(path), winerror)


def hash_file_checked(
    path: Path | str,
    *,
    chunk_size: int = DEFAULT_HASH_CHUNK_SIZE,
    on_progress: Callable[[int, int], None] | None = None,
    is_cancelled: Callable[[], bool] | None = None,
) -> str:
    """Hash ``path`` via ``lotm.hash.xxh3_64_file`` mapping locks and cancellation to ModStack errors."""
    try:
        return xxh3_64_file(
            path,
            chunk_size=chunk_size,
            on_progress=on_progress,
            is_cancelled=is_cancelled,
        )
    except HashCancelledError as exc:
        raise ModStackCancelledError(str(exc)) from exc
    except OSError as exc:
        if exc.winerror in _LOCK_WIN32_ERRORS:
            raise FileLockError(path, exc.winerror) from exc
        raise


def get_file_attributes(path: Path | str) -> int | None:
    """Return Win32 file attributes bitmask, or ``None`` if the path does not exist."""
    ext = to_extended_path(path)
    attrs = _KERNEL32.GetFileAttributesW(ext)
    if attrs == _INVALID_FILE_ATTRIBUTES:
        err = ctypes.get_last_error()
        if err in (ERROR_FILE_NOT_FOUND, ERROR_PATH_NOT_FOUND):
            return None
        _raise_win32_error(path, err, "GetFileAttributesW")
    return int(attrs)


def is_reparse_point(path: Path | str) -> bool:
    """Return True if ``path`` exists and carries ``FILE_ATTRIBUTE_REPARSE_POINT``."""
    attrs = get_file_attributes(path)
    return attrs is not None and (attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0


def is_readonly(path: Path | str) -> bool:
    """Return True if ``path`` exists and carries ``FILE_ATTRIBUTE_READONLY``."""
    attrs = get_file_attributes(path)
    return attrs is not None and (attrs & _FILE_ATTRIBUTE_READONLY) != 0


def set_readonly(path: Path | str, readonly: bool) -> bool:
    """
    Set or clear ``FILE_ATTRIBUTE_READONLY`` on ``path`` without clobbering other NTFS flags.

    Returns the previous read-only state.
    """
    ext = to_extended_path(path)
    attrs = get_file_attributes(path)
    if attrs is None:
        raise FileNotFoundError(f"Path does not exist: {path}")
    was_readonly = (attrs & _FILE_ATTRIBUTE_READONLY) != 0
    if readonly:
        new_attrs = attrs | _FILE_ATTRIBUTE_READONLY
    else:
        new_attrs = attrs & ~_FILE_ATTRIBUTE_READONLY
        if new_attrs == 0:
            new_attrs = _FILE_ATTRIBUTE_NORMAL
    if new_attrs != attrs and not _KERNEL32.SetFileAttributesW(ext, new_attrs):
        _raise_win32_error(path, ctypes.get_last_error(), "SetFileAttributesW")
    return was_readonly


def get_file_identity(path: Path | str) -> tuple[int, int, int, int, int]:
    """Return ``(size_bytes, mtime_ns, ctime_ns, st_dev, st_ino)`` for ``path`` without following links."""
    st = os.lstat(to_extended_path(path))
    return (st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_dev, st.st_ino)


def _split_path_root_and_tail(boundary: Path, target: Path) -> tuple[Path, list[str]]:
    """Return ``target``'s actual boundary-length prefix and remaining child components."""
    b_stripped = strip_extended_prefix(to_extended_path(boundary)).rstrip("\\")
    t_stripped = strip_extended_prefix(to_extended_path(target)).rstrip("\\")
    is_unc = t_stripped.startswith("\\\\")
    b_parts = [part for part in b_stripped.split("\\") if part]
    t_parts = [part for part in t_stripped.split("\\") if part]
    prefix_parts = t_parts[: len(b_parts)]
    prefix = ("\\\\" if is_unc else "") + "\\".join(prefix_parts)
    if len(prefix) == 2 and prefix[1] == ":":
        prefix += "\\"
    return Path(prefix), t_parts[len(b_parts) :]


def assert_no_reparse_points(
    boundary_dir: Path | str,
    target_path: Path | str,
) -> None:
    """
    Verify that ``target_path`` lies within ``boundary_dir`` and that no intermediate
    component or existing leaf carries ``FILE_ATTRIBUTE_REPARSE_POINT``.
    """
    boundary = to_display_path(boundary_dir)
    target = to_display_path(target_path)
    if not is_path_within(target, boundary):
        raise ModStackError(
            f"Target path {target} escapes boundary directory {boundary}."
        )

    t_root, components = _split_path_root_and_tail(boundary, target)
    if is_reparse_point(t_root):
        raise ModStackError(f"Reparse point forbidden at boundary: {t_root}")

    if not components:
        return

    current = t_root
    for component in components:
        current = current / component
        attrs = get_file_attributes(current)
        if attrs is None:
            break
        if (attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0:
            raise ModStackError(
                f"Reparse point (symlink/junction) forbidden in path: {current}"
            )


def ensure_parent_dirs_safe(
    boundary_dir: Path | str,
    target_path: Path | str,
) -> None:
    """Create missing parent directories under ``boundary_dir`` while rejecting reparse points."""
    assert_no_reparse_points(boundary_dir, target_path)
    boundary = to_display_path(boundary_dir)
    target = to_display_path(target_path)
    if is_path_within(boundary, target):
        return

    t_root, components = _split_path_root_and_tail(boundary, target.parent)
    if not components:
        return

    current = t_root
    for component in components:
        current = current / component
        attrs = get_file_attributes(current)
        if attrs is None:
            os.mkdir(to_extended_path(current))
        elif (attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0:
            raise ModStackError(
                f"Reparse point (symlink/junction) forbidden in path: {current}"
            )
        elif (attrs & _FILE_ATTRIBUTE_DIRECTORY) == 0:
            raise NotADirectoryError(f"Expected directory, found file: {current}")


def _restore_readonly_best_effort(path: Path | str) -> None:
    """Best-effort restore ``FILE_ATTRIBUTE_READONLY`` after a failed mutating call."""
    try:
        set_readonly(path, True)
    except OSError:  # pragma: no cover - best-effort cleanup
        pass


def unlink_file(
    path: Path | str,
    *,
    surviving_link_path: Path | str | None = None,
    restore_surviving_readonly: bool = False,
) -> None:
    """Clear ``FILE_ATTRIBUTE_READONLY`` and delete ``path``, optionally restoring read-only on a surviving link."""
    attrs = get_file_attributes(path)
    if attrs is None:
        raise FileNotFoundError(f"File does not exist: {path}")
    if (attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0:
        raise ModStackError(f"Refusing to delete reparse point: {path}")
    if (attrs & _FILE_ATTRIBUTE_DIRECTORY) != 0:
        raise IsADirectoryError(f"Refusing to unlink directory: {path}")
    was_readonly = (attrs & _FILE_ATTRIBUTE_READONLY) != 0
    if was_readonly:
        set_readonly(path, False)

    ext = to_extended_path(path)
    if not _KERNEL32.DeleteFileW(ext):
        err = ctypes.get_last_error()
        if was_readonly:
            _restore_readonly_best_effort(path)
        _raise_win32_error(path, err, "DeleteFileW")

    if surviving_link_path is not None and restore_surviving_readonly:
        set_readonly(surviving_link_path, True)


def create_hardlink(
    source: Path | str,
    dest: Path | str,
    *,
    set_dest_readonly: bool = False,
) -> None:
    """Create an NTFS hardlink at ``dest`` pointing to ``source``."""
    src_attrs = get_file_attributes(source)
    if src_attrs is None:
        raise FileNotFoundError(f"Hardlink source does not exist: {source}")
    if (src_attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0:
        raise ModStackError(f"Refusing to hardlink reparse point: {source}")

    if not _KERNEL32.CreateHardLinkW(
        to_extended_path(dest), to_extended_path(source), None
    ):
        _raise_win32_error(dest, ctypes.get_last_error(), "CreateHardLinkW")

    set_readonly(dest, set_dest_readonly)


def replace_file_atomic(
    source: Path | str,
    dest: Path | str,
    *,
    set_dest_readonly: bool = False,
) -> None:
    """Atomically move/replace ``dest`` with ``source`` via ``MoveFileExW`` after clearing read-only."""
    dest_attrs = get_file_attributes(dest)
    dest_was_readonly = False
    if dest_attrs is not None:
        if (dest_attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0:
            raise ModStackError(f"Refusing to overwrite reparse point: {dest}")
        if (dest_attrs & _FILE_ATTRIBUTE_DIRECTORY) != 0:
            raise IsADirectoryError(f"Refusing to overwrite directory: {dest}")
        dest_was_readonly = (dest_attrs & _FILE_ATTRIBUTE_READONLY) != 0
        if dest_was_readonly:
            set_readonly(dest, False)

    if not _KERNEL32.MoveFileExW(
        to_extended_path(source),
        to_extended_path(dest),
        _MOVEFILE_REPLACE_EXISTING,
    ):
        err = ctypes.get_last_error()
        if dest_was_readonly:
            _restore_readonly_best_effort(dest)
        _raise_win32_error(dest, err, "MoveFileExW")

    if set_dest_readonly:
        set_readonly(dest, True)


def make_sibling_temp_path(dest: Path | str) -> Path:
    """Generate a unique sibling ``.lotm_tmp`` path beside ``dest``."""
    dest_path = Path(dest)
    return dest_path.parent / f".{dest_path.name}.{uuid.uuid4().hex[:12]}.lotm_tmp"


def volume_supports_hardlinks(path: Path | str) -> bool:
    """Return True if the Win32 volume hosting ``path`` advertises ``FILE_SUPPORTS_HARD_LINKS``."""
    ext_path = to_extended_path(path)
    capacity = max(260, len(ext_path) + 2)
    vol_buf = ctypes.create_unicode_buffer(capacity)
    if not _KERNEL32.GetVolumePathNameW(ext_path, vol_buf, capacity):
        return False
    fs_flags = wintypes.DWORD(0)
    if not _KERNEL32.GetVolumeInformationW(
        vol_buf.value,
        None,
        0,
        None,
        None,
        ctypes.byref(fs_flags),
        None,
        0,
    ):
        return False
    return bool(fs_flags.value & _FILE_SUPPORTS_HARD_LINKS)


def stream_copy_with_hash(
    source: Path | str,
    dest: Path | str,
    *,
    temp_path: Path | str | None = None,
    chunk_size: int = DEFAULT_HASH_CHUNK_SIZE,
    set_dest_readonly: bool = False,
    expected_hash: str | None = None,
    on_progress: Callable[[int, int], None] | None = None,
    is_cancelled: Callable[[], bool] | None = None,
) -> str:
    """
    Copy ``source`` to ``dest`` atomically via a staged ``.lotm_tmp`` file while computing
    its ``xxh3_64`` digest inline in a single pass.
    """
    if isinstance(chunk_size, bool) or not isinstance(chunk_size, int):
        raise TypeError("chunk_size must be an integer.")
    if chunk_size < 1 or chunk_size > MAX_HASH_CHUNK_SIZE:
        raise ValueError(f"chunk_size must be between 1 and {MAX_HASH_CHUNK_SIZE}.")

    if is_cancelled is not None and is_cancelled():
        raise ModStackCancelledError("Copy cancelled before start.")

    src_attrs = get_file_attributes(source)
    if src_attrs is None:
        raise FileNotFoundError(f"Copy source does not exist: {source}")
    if (src_attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0:
        raise ModStackError(f"Refusing to copy reparse point: {source}")
    if (src_attrs & _FILE_ATTRIBUTE_DIRECTORY) != 0:
        raise IsADirectoryError(f"Refusing to copy directory: {source}")

    dest_attrs = get_file_attributes(dest)
    if dest_attrs is not None:
        if (dest_attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0:
            raise ModStackError(f"Refusing to overwrite reparse point: {dest}")
        if (dest_attrs & _FILE_ATTRIBUTE_DIRECTORY) != 0:
            raise IsADirectoryError(f"Refusing to overwrite directory: {dest}")

    tmp = Path(temp_path) if temp_path is not None else make_sibling_temp_path(dest)
    ext_src = to_extended_path(source)
    ext_tmp = to_extended_path(tmp)

    hasher = Xxh3_64Hasher()
    committed = False
    try:
        src_handle = _KERNEL32.CreateFileW(
            ext_src,
            _GENERIC_READ,
            _FILE_SHARE_READ,
            None,
            _OPEN_EXISTING,
            _FILE_ATTRIBUTE_NORMAL | _FILE_FLAG_SEQUENTIAL_SCAN,
            None,
        )
        if src_handle is None or src_handle == _INVALID_HANDLE_VALUE:
            _raise_win32_error(source, ctypes.get_last_error(), "CreateFileW")

        try:
            file_size = ctypes.c_int64(0)
            if not _KERNEL32.GetFileSizeEx(src_handle, ctypes.byref(file_size)):
                _raise_win32_error(  # pragma: no cover - OS failure
                    source, ctypes.get_last_error(), "GetFileSizeEx"
                )
            total_bytes = int(file_size.value)
            bytes_copied = 0
            with open(ext_tmp, "wb") as dst_fh:
                if total_bytes == 0:
                    if is_cancelled is not None and is_cancelled():
                        raise ModStackCancelledError("Copy cancelled.")
                    if on_progress is not None:
                        on_progress(0, 0)
                else:
                    buf_size = min(chunk_size, total_bytes)
                    buf = ctypes.create_string_buffer(buf_size)
                    buf_view = memoryview(buf)
                    read_now = wintypes.DWORD(0)
                    while True:
                        if is_cancelled is not None and is_cancelled():
                            raise ModStackCancelledError("Copy cancelled.")
                        if not _KERNEL32.ReadFile(
                            src_handle,
                            ctypes.byref(buf),
                            buf_size,
                            ctypes.byref(read_now),
                            None,
                        ):
                            _raise_win32_error(
                                source, ctypes.get_last_error(), "ReadFile"
                            )
                        if read_now.value == 0:
                            break
                        chunk = buf_view[: read_now.value]
                        hasher.update(chunk)
                        dst_fh.write(chunk)
                        bytes_copied += read_now.value
                        if on_progress is not None:
                            on_progress(bytes_copied, total_bytes)
                dst_fh.flush()
                os.fsync(dst_fh.fileno())
        finally:
            _KERNEL32.CloseHandle(src_handle)

        computed_hash = hasher.hexdigest()
        if expected_hash is not None and computed_hash != expected_hash:
            raise DriftError(
                f"Source file changed during copy ({source}): "
                f"expected {expected_hash}, got {computed_hash}.",
                expected_hash=expected_hash,
                actual_hash=computed_hash,
            )

        replace_file_atomic(tmp, dest, set_dest_readonly=set_dest_readonly)
        committed = True
    finally:
        if not committed:
            try:
                if get_file_attributes(tmp) is not None:
                    unlink_file(tmp)
            except OSError:
                pass

    return computed_hash


def move_file_with_hash(
    source: Path | str,
    dest: Path | str,
    *,
    temp_path: Path | str | None = None,
    chunk_size: int = DEFAULT_HASH_CHUNK_SIZE,
    set_dest_readonly: bool = False,
    expected_hash: str | None = None,
    on_progress: Callable[[int, int], None] | None = None,
    is_cancelled: Callable[[], bool] | None = None,
) -> tuple[bool, str | None]:
    """
    Move ``source`` to ``dest`` atomically, falling back to single-pass hash-on-copy
    plus source unlink on ``ERROR_NOT_SAME_DEVICE``.

    ``expected_hash`` is verified pre-commit only on the cross-volume copy fallback
    (same-volume ``MoveFileExW`` is an atomic metadata rename).

    Returns ``(was_cross_volume, computed_digest_or_none)``.
    """
    if is_cancelled is not None and is_cancelled():
        raise ModStackCancelledError("Move cancelled before start.")

    src_attrs = get_file_attributes(source)
    if src_attrs is None:
        raise FileNotFoundError(f"Move source does not exist: {source}")
    if (src_attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0:
        raise ModStackError(f"Refusing to move reparse point: {source}")
    if (src_attrs & _FILE_ATTRIBUTE_DIRECTORY) != 0:
        raise IsADirectoryError(f"Refusing to move directory: {source}")

    dest_attrs = get_file_attributes(dest)
    dest_was_readonly = False
    if dest_attrs is not None:
        if (dest_attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0:
            raise ModStackError(f"Refusing to overwrite reparse point: {dest}")
        if (dest_attrs & _FILE_ATTRIBUTE_DIRECTORY) != 0:
            raise IsADirectoryError(f"Refusing to overwrite directory: {dest}")
        dest_was_readonly = (dest_attrs & _FILE_ATTRIBUTE_READONLY) != 0
        if dest_was_readonly:
            set_readonly(dest, False)

    if _KERNEL32.MoveFileExW(
        to_extended_path(source),
        to_extended_path(dest),
        _MOVEFILE_REPLACE_EXISTING,
    ):
        set_readonly(dest, set_dest_readonly)
        return (False, None)

    err = ctypes.get_last_error()
    if err != ERROR_NOT_SAME_DEVICE:
        if dest_was_readonly:
            _restore_readonly_best_effort(dest)
        _raise_win32_error(dest, err, "MoveFileExW")

    try:
        digest = stream_copy_with_hash(
            source,
            dest,
            temp_path=temp_path,
            chunk_size=chunk_size,
            set_dest_readonly=set_dest_readonly,
            expected_hash=expected_hash,
            on_progress=on_progress,
            is_cancelled=is_cancelled,
        )
    except BaseException:
        if dest_was_readonly:
            _restore_readonly_best_effort(dest)
        raise
    unlink_file(source)
    return (True, digest)


def prune_empty_dirs(
    start_dir: Path | str,
    boundary_dir: Path | str,
) -> None:
    """Remove empty directories upward from ``start_dir`` without removing ``boundary_dir``."""
    boundary = to_display_path(boundary_dir)
    current = to_display_path(start_dir)
    while True:
        if not is_path_within(current, boundary):
            break
        if is_path_within(boundary, current):
            break
        attrs = get_file_attributes(current)
        if attrs is None:
            current = current.parent
            continue
        if (attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0:
            break
        if (attrs & _FILE_ATTRIBUTE_DIRECTORY) == 0:
            break
        if not _KERNEL32.RemoveDirectoryW(to_extended_path(current)):
            break
        current = current.parent


def purge_orphan_temp_files(store_directory: Path | str) -> int:
    """Recursively remove orphaned ``.lotm_tmp`` files inside ``store_directory``."""
    root = to_display_path(store_directory)
    if get_file_attributes(root) is None:
        return 0
    removed = 0
    stack: list[Path] = [root]
    while stack:
        current = stack.pop()
        attrs = get_file_attributes(current)
        if attrs is None or (attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0:
            continue
        try:
            with os.scandir(to_extended_path(current)) as it:
                entries = list(it)
        except OSError:  # pragma: no cover - transient OS error
            continue
        for entry in entries:
            child = current / entry.name
            child_attrs = get_file_attributes(child)
            if (
                child_attrs is None
                or (child_attrs & _FILE_ATTRIBUTE_REPARSE_POINT) != 0
            ):
                continue
            if (child_attrs & _FILE_ATTRIBUTE_DIRECTORY) != 0:
                stack.append(child)
            elif entry.name.endswith(".lotm_tmp"):
                unlink_file(child)
                removed += 1
    return removed


def _read_lock_holder(lock_path: Path) -> dict[str, Any] | None:
    """Read lock-holder JSON metadata with shared access, returning None on empty/partial data."""
    ext = to_extended_path(lock_path)
    handle = _KERNEL32.CreateFileW(
        ext,
        _GENERIC_READ,
        _FILE_SHARE_READ | _FILE_SHARE_WRITE,
        None,
        _OPEN_EXISTING,
        _FILE_ATTRIBUTE_NORMAL,
        None,
    )
    if handle is None or handle == _INVALID_HANDLE_VALUE:
        return None
    try:
        chunks: list[bytes] = []
        buf = ctypes.create_string_buffer(4096)
        read_now = wintypes.DWORD(0)
        total = 0
        while total < 65536:
            ok = _KERNEL32.ReadFile(
                handle, ctypes.byref(buf), 4096, ctypes.byref(read_now), None
            )
            if not ok or read_now.value == 0:
                break
            chunks.append(buf.raw[: read_now.value])
            total += read_now.value
    finally:
        _KERNEL32.CloseHandle(handle)

    raw = b"".join(chunks).strip()
    if not raw:
        return None
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return parsed if isinstance(parsed, dict) else None


class StoreLock:
    """Exclusive Win32 write lockfile (``.modstack.lock``) with shared-read holder metadata."""

    LOCK_FILENAME = ".modstack.lock"

    def __init__(self, store_directory: Path | str) -> None:
        self._lock_path = Path(store_directory) / self.LOCK_FILENAME
        self._handle: int | None = None

    @property
    def lock_path(self) -> Path:
        """Return the ``.modstack.lock`` filesystem path."""
        return self._lock_path

    @property
    def acquired(self) -> bool:
        """Return True while this lock instance holds the OS handle."""
        return self._handle is not None

    def acquire(self) -> None:
        """Acquire exclusive write access to ``.modstack.lock`` or raise ``StoreLockError``."""
        if self._handle is not None:
            return
        if is_reparse_point(self._lock_path):
            raise ModStackError(
                f"Refusing to acquire lock on reparse point: {self._lock_path}"
            )
        ext = to_extended_path(self._lock_path)
        handle = _KERNEL32.CreateFileW(
            ext,
            _GENERIC_WRITE,
            _FILE_SHARE_READ,
            None,
            _OPEN_ALWAYS,
            _FILE_ATTRIBUTE_NORMAL,
            None,
        )
        if handle is None or handle == _INVALID_HANDLE_VALUE:
            err = ctypes.get_last_error()
            if err in _LOCK_WIN32_ERRORS:
                holder = _read_lock_holder(self._lock_path)
                raise StoreLockError(
                    f"ModStack store is locked by another process: {self._lock_path}",
                    lock_holder=holder,
                )
            _raise_win32_error(self._lock_path, err, "CreateFileW")

        try:
            if not _KERNEL32.SetFilePointerEx(handle, 0, None, _FILE_BEGIN):
                _raise_win32_error(  # pragma: no cover - OS failure
                    self._lock_path, ctypes.get_last_error(), "SetFilePointerEx"
                )
            if not _KERNEL32.SetEndOfFile(handle):
                _raise_win32_error(  # pragma: no cover - OS failure
                    self._lock_path, ctypes.get_last_error(), "SetEndOfFile"
                )
            metadata = {
                "pid": os.getpid(),
                "process_name": Path(sys.executable).name,
                "acquired_at_utc": datetime.now(UTC).isoformat(),
            }
            payload = json.dumps(metadata, ensure_ascii=False).encode("utf-8")
            written = wintypes.DWORD(0)
            if not _KERNEL32.WriteFile(
                handle, payload, len(payload), ctypes.byref(written), None
            ):
                _raise_win32_error(  # pragma: no cover - OS failure
                    self._lock_path, ctypes.get_last_error(), "WriteFile"
                )
            _KERNEL32.FlushFileBuffers(handle)
        except BaseException:  # pragma: no cover - OS failure cleanup
            _KERNEL32.CloseHandle(handle)
            raise

        self._handle = int(handle)

    def release(self) -> None:
        """Release the OS lock handle without deleting ``.modstack.lock``."""
        if self._handle is not None:
            _KERNEL32.CloseHandle(self._handle)
            self._handle = None

    def __enter__(self) -> Self:
        self.acquire()
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        self.release()


def detect_running_processes_in_roots(
    roots: Mapping[str, Path],
) -> tuple[tuple[tuple[int, Path, str], ...], tuple[str, ...]]:
    """
    Enumerate running processes and detect executables running from any registered root.

    Returns ``(matches, warnings)`` where each match is ``(pid, executable_path, root_id)``.
    Processes returning ``ERROR_ACCESS_DENIED`` are skipped with a summary warning.
    """
    if not roots:
        return ((), ())

    snapshot = _KERNEL32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if snapshot is None or snapshot == _INVALID_HANDLE_VALUE:  # pragma: no cover
        err = ctypes.get_last_error()
        return (
            (),
            (f"Unable to enumerate running processes (Win32 error {err}).",),
        )

    matches: list[tuple[int, Path, str]] = []
    skipped_denied = 0
    current_pid = os.getpid()

    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        has_more = bool(_KERNEL32.Process32FirstW(snapshot, ctypes.byref(entry)))
        while has_more:
            pid = int(entry.th32ProcessID)
            if pid not in (0, 4, current_pid):
                proc_handle = _KERNEL32.OpenProcess(
                    _PROCESS_QUERY_LIMITED_INFORMATION, False, pid
                )
                if proc_handle is None or proc_handle == 0:
                    if ctypes.get_last_error() == ERROR_ACCESS_DENIED:
                        skipped_denied += 1
                else:
                    try:
                        capacity = 512
                        exe_str: str | None = None
                        while capacity <= 32768:
                            buf = ctypes.create_unicode_buffer(capacity)
                            size = wintypes.DWORD(capacity)
                            if _KERNEL32.QueryFullProcessImageNameW(
                                proc_handle, 0, ctypes.byref(buf), ctypes.byref(size)
                            ):
                                exe_str = ctypes.wstring_at(
                                    ctypes.addressof(buf), size.value
                                )
                                break
                            if ctypes.get_last_error() != _ERROR_INSUFFICIENT_BUFFER:
                                break
                            capacity *= 2
                        if exe_str:
                            exe_path = to_display_path(exe_str)
                            for root_id, root_path in roots.items():
                                if is_path_within(exe_path, root_path):
                                    matches.append((pid, exe_path, root_id))
                                    break
                    finally:
                        _KERNEL32.CloseHandle(proc_handle)
            has_more = bool(_KERNEL32.Process32NextW(snapshot, ctypes.byref(entry)))
    finally:
        _KERNEL32.CloseHandle(snapshot)

    warnings: list[str] = []
    if skipped_denied > 0:
        warnings.append(
            f"Skipped {skipped_denied} protected process(es) with ERROR_ACCESS_DENIED during running-game check."
        )
    return (tuple(matches), tuple(warnings))


__all__ = [
    "ERROR_ACCESS_DENIED",
    "ERROR_FILE_NOT_FOUND",
    "ERROR_LOCK_VIOLATION",
    "ERROR_NOT_SAME_DEVICE",
    "ERROR_PATH_NOT_FOUND",
    "ERROR_SHARING_VIOLATION",
    "StoreLock",
    "assert_no_reparse_points",
    "create_hardlink",
    "detect_running_processes_in_roots",
    "ensure_parent_dirs_safe",
    "get_file_attributes",
    "get_file_identity",
    "hash_file_checked",
    "is_readonly",
    "is_reparse_point",
    "make_sibling_temp_path",
    "move_file_with_hash",
    "prune_empty_dirs",
    "purge_orphan_temp_files",
    "replace_file_atomic",
    "set_readonly",
    "stream_copy_with_hash",
    "unlink_file",
    "volume_supports_hardlinks",
]
