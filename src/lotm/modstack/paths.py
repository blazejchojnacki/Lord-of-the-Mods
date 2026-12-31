"""
@file src/lotm/modstack/paths.py
@brief NTFS-aligned Unicode case folding, extended-length paths, root canonicalization, and manifest path validation.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import ctypes
import os
import re
import unicodedata
from collections.abc import Mapping
from ctypes import wintypes
from pathlib import Path

from lotm import _core

from .exceptions import ManifestValidationError

# Windows specific. Change for POSIX
_KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)

_LOCALE_NAME_INVARIANT = ""
_LCMAP_UPPERCASE = 0x00000200
_ERROR_INSUFFICIENT_BUFFER = 122
_FILE_SHARE_READ = 0x00000001
_FILE_SHARE_WRITE = 0x00000002
_FILE_SHARE_DELETE = 0x00000004
_OPEN_EXISTING = 3
_FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
_FILE_ATTRIBUTE_DIRECTORY = 0x00000010
_INVALID_FILE_ATTRIBUTES = 0xFFFFFFFF
_VOLUME_NAME_DOS = 0x00000000
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
_MAX_PATH = 260


class _FILETIME(ctypes.Structure):
    _fields_ = [
        ("dwLowDateTime", wintypes.DWORD),
        ("dwHighDateTime", wintypes.DWORD),
    ]


class _BY_HANDLE_FILE_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("dwFileAttributes", wintypes.DWORD),
        ("ftCreationTime", _FILETIME),
        ("ftLastAccessTime", _FILETIME),
        ("ftLastWriteTime", _FILETIME),
        ("dwVolumeSerialNumber", wintypes.DWORD),
        ("nFileSizeHigh", wintypes.DWORD),
        ("nFileSizeLow", wintypes.DWORD),
        ("nNumberOfLinks", wintypes.DWORD),
        ("nFileIndexHigh", wintypes.DWORD),
        ("nFileIndexLow", wintypes.DWORD),
    ]


_KERNEL32.LCMapStringEx.argtypes = [
    ctypes.c_wchar_p,
    wintypes.DWORD,
    ctypes.c_wchar_p,
    ctypes.c_int,
    ctypes.c_void_p,
    ctypes.c_int,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_size_t,
]
_KERNEL32.LCMapStringEx.restype = ctypes.c_int

_KERNEL32.GetFullPathNameW.argtypes = [
    ctypes.c_wchar_p,
    wintypes.DWORD,
    ctypes.c_void_p,
    ctypes.c_void_p,
]
_KERNEL32.GetFullPathNameW.restype = wintypes.DWORD

_KERNEL32.GetFileAttributesW.argtypes = [ctypes.c_wchar_p]
_KERNEL32.GetFileAttributesW.restype = wintypes.DWORD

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

_KERNEL32.GetFileInformationByHandle.argtypes = [
    ctypes.c_void_p,
    ctypes.POINTER(_BY_HANDLE_FILE_INFORMATION),
]
_KERNEL32.GetFileInformationByHandle.restype = wintypes.BOOL

_KERNEL32.GetFinalPathNameByHandleW.argtypes = [
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.DWORD,
    wintypes.DWORD,
]
_KERNEL32.GetFinalPathNameByHandleW.restype = wintypes.DWORD

_KERNEL32.CloseHandle.argtypes = [ctypes.c_void_p]
_KERNEL32.CloseHandle.restype = wintypes.BOOL

RESERVED_ROOT_IDS: frozenset[str] = frozenset(
    {"library", "archive", "revisions", "state"}
)
MOD_ID_PATTERN = re.compile(r"\A[A-Za-z0-9](?:[A-Za-z0-9._-]{0,126}[A-Za-z0-9_-])?\Z")
ROOT_ID_PATTERN = re.compile(r"\A[a-z][a-z0-9_-]{0,31}\Z")
HEX_DIGEST_PATTERN = re.compile(r"\A[0-9a-f]{16}\Z")


def ntfs_casefold(text: str) -> str:
    """
    Normalize ``text`` to Unicode NFC and apply 1:1 BMP NTFS-aligned invariant uppercase mapping.

    Uses Win32 ``LCMapStringEx(LOCALE_NAME_INVARIANT, LCMAP_UPPERCASE, ...)`` without
    linguistic casing so ligatures and sharp-s (``ß``, ``ﬁ``) remain single codepoints
    matching NTFS ``$UpCase`` semantics rather than expanding like ``str.casefold()``.
    """
    if not text:
        return ""
    nfc = unicodedata.normalize("NFC", text)
    src_units = len(nfc.encode("utf-16-le")) // 2
    buf = ctypes.create_unicode_buffer(src_units + 1)
    written = _KERNEL32.LCMapStringEx(
        _LOCALE_NAME_INVARIANT,
        _LCMAP_UPPERCASE,
        nfc,
        src_units,
        ctypes.byref(buf),
        src_units,
        None,
        None,
        0,
    )
    if written == 0:  # pragma: no cover - invariant non-linguistic mapping is 1:1
        err = ctypes.get_last_error()
        if err == _ERROR_INSUFFICIENT_BUFFER:
            needed = _KERNEL32.LCMapStringEx(
                _LOCALE_NAME_INVARIANT,
                _LCMAP_UPPERCASE,
                nfc,
                src_units,
                None,
                0,
                None,
                None,
                0,
            )
            if needed > 0:
                buf = ctypes.create_unicode_buffer(needed + 1)
                written = _KERNEL32.LCMapStringEx(
                    _LOCALE_NAME_INVARIANT,
                    _LCMAP_UPPERCASE,
                    nfc,
                    src_units,
                    ctypes.byref(buf),
                    needed,
                    None,
                    None,
                    0,
                )
        if written == 0:
            raise OSError(None, "LCMapStringEx failed", None, ctypes.get_last_error())
    return ctypes.wstring_at(ctypes.addressof(buf), written)


def normalize_path_key(path_key: str) -> str:
    """Normalize a manifest or virtual path key to forward slashes with NTFS-aligned case folding."""
    return ntfs_casefold(path_key.replace("\\", "/"))


def to_extended_path(path: str | os.PathLike[str]) -> str:
    """Resolve ``path`` to an absolute Win32 extended-length path (``\\\\?\\`` or ``\\\\?\\UNC\\``)."""
    raw = os.fspath(path)
    if not raw or "\x00" in raw:
        raise ValueError("Path cannot be empty or contain NUL characters.")
    if raw.startswith(("\\\\?\\", "\\\\.\\")):
        return raw

    capacity = _MAX_PATH
    while True:
        buf = ctypes.create_unicode_buffer(capacity)
        needed = _KERNEL32.GetFullPathNameW(raw, capacity, ctypes.byref(buf), None)
        if needed == 0:  # pragma: no cover - OS failure
            err = ctypes.get_last_error()
            raise OSError(None, f"GetFullPathNameW failed for {raw!r}", raw, err)
        if needed < capacity:
            full = ctypes.wstring_at(ctypes.addressof(buf), needed)
            break
        capacity = needed + 1

    if full.startswith(("\\\\?\\", "\\\\.\\")):
        return full
    if full.startswith("\\\\"):
        return "\\\\?\\UNC\\" + full[2:]
    return "\\\\?\\" + full


def strip_extended_prefix(path_str: str) -> str:
    """Remove Win32 extended-length prefixes (``\\\\?\\`` and ``\\\\?\\UNC\\``) from ``path_str``."""
    if path_str.startswith("\\\\?\\UNC\\"):
        return "\\\\" + path_str[8:]
    if path_str.startswith("\\\\?\\"):
        return path_str[4:]
    return path_str


def to_display_path(path: str | os.PathLike[str]) -> Path:
    """Return a standard ``Path`` unless the stripped path exceeds ``MAX_PATH`` (260 chars)."""
    ext = to_extended_path(path)
    stripped = strip_extended_prefix(ext)
    if len(stripped) >= _MAX_PATH:
        return Path(ext)
    return Path(stripped)


def canonicalize_directory(path: str | os.PathLike[str]) -> Path:
    """Canonicalize an existing directory via ``GetFinalPathNameByHandleW``."""
    ext = to_extended_path(path)
    handle = _KERNEL32.CreateFileW(
        ext,
        0,
        _FILE_SHARE_READ | _FILE_SHARE_WRITE | _FILE_SHARE_DELETE,
        None,
        _OPEN_EXISTING,
        _FILE_FLAG_BACKUP_SEMANTICS,
        None,
    )
    if handle is None or handle == _INVALID_HANDLE_VALUE:
        err = ctypes.get_last_error()
        raise OSError(None, f"Cannot open directory {str(path)!r}", str(path), err)
    try:
        info = _BY_HANDLE_FILE_INFORMATION()
        if not _KERNEL32.GetFileInformationByHandle(handle, ctypes.byref(info)):
            err = ctypes.get_last_error()  # pragma: no cover - OS failure
            raise OSError(  # pragma: no cover - OS failure
                None,
                f"GetFileInformationByHandle failed for {str(path)!r}",
                str(path),
                err,
            )
        if (info.dwFileAttributes & _FILE_ATTRIBUTE_DIRECTORY) == 0:
            raise NotADirectoryError(f"Path is not a directory: {path}")

        capacity = _MAX_PATH
        while True:
            buf = ctypes.create_unicode_buffer(capacity)
            needed = _KERNEL32.GetFinalPathNameByHandleW(
                handle, ctypes.byref(buf), capacity, _VOLUME_NAME_DOS
            )
            if needed == 0:  # pragma: no cover - OS failure
                err = ctypes.get_last_error()
                raise OSError(
                    None,
                    f"GetFinalPathNameByHandleW failed for {str(path)!r}",
                    str(path),
                    err,
                )
            if needed < capacity:
                final_str = ctypes.wstring_at(ctypes.addressof(buf), needed)
                break
            capacity = needed + 1
    finally:
        _KERNEL32.CloseHandle(handle)
    return to_display_path(final_str)


def _canonical_cmp_key(path: str | os.PathLike[str]) -> str:
    """Return a trailing-separator-stripped NTFS-folded comparison key for an absolute path."""
    stripped = strip_extended_prefix(to_extended_path(path))
    trimmed = stripped.rstrip("\\")
    if len(trimmed) == 2 and trimmed[1] == ":":
        trimmed += "\\"
    return ntfs_casefold(trimmed)


def is_path_within(
    candidate: str | os.PathLike[str],
    parent: str | os.PathLike[str],
) -> bool:
    """Return True if ``candidate`` equals or resides beneath ``parent`` on a separator boundary."""
    cand_key = _canonical_cmp_key(candidate)
    parent_key = _canonical_cmp_key(parent)
    if cand_key == parent_key:
        return True
    prefix = parent_key if parent_key.endswith("\\") else parent_key + "\\"
    return cand_key.startswith(prefix)


def paths_overlap(
    first: str | os.PathLike[str],
    second: str | os.PathLike[str],
) -> bool:
    """Return True if two directory paths are equal or in an ancestor/descendant relationship."""
    return is_path_within(first, second) or is_path_within(second, first)


def validate_mod_id(mod_id: str) -> str:
    """Validate a Template-1 ``mod_id`` against regex and Windows reserved device name rules."""
    if not isinstance(mod_id, str) or not MOD_ID_PATTERN.match(mod_id):
        raise ManifestValidationError(
            f"Invalid mod_id {mod_id!r}: must match {MOD_ID_PATTERN.pattern!r}.",
            mod_id=mod_id if isinstance(mod_id, str) else None,
        )
    if _core.is_unsafe_ntfs_component(mod_id):
        raise ManifestValidationError(
            f"Invalid mod_id {mod_id!r}: unsafe or reserved Windows NTFS name.",
            mod_id=mod_id,
        )
    return mod_id


def validate_root_id(root_id: str, *, mod_id: str | None = None) -> str:
    """Validate a manifest or store ``root_id``."""
    if not isinstance(root_id, str) or not ROOT_ID_PATTERN.match(root_id):
        raise ManifestValidationError(
            f"Invalid root_id {root_id!r}: must match {ROOT_ID_PATTERN.pattern!r}.",
            mod_id=mod_id,
        )
    if root_id in RESERVED_ROOT_IDS:
        raise ManifestValidationError(
            f"Invalid root_id {root_id!r}: reserved store directory name.",
            mod_id=mod_id,
        )
    return root_id


def is_hex_digest(value: object) -> bool:
    """Return True if ``value`` is a strictly lowercase 16-character hexadecimal XXH3-64 digest."""
    return isinstance(value, str) and HEX_DIGEST_PATTERN.match(value) is not None


def split_and_validate_path_key(
    path_key: str,
    *,
    mod_id: str | None = None,
) -> tuple[str, str]:
    """Validate ``<root_id>/<relative_path>`` and return ``(root_id, relative_path)``."""
    if not isinstance(path_key, str) or not path_key:
        raise ManifestValidationError(
            "Manifest path key must be a non-empty string.",
            mod_id=mod_id,
        )
    if "\x00" in path_key:
        raise ManifestValidationError(
            f"Manifest path key {path_key!r} contains NUL byte.",
            mod_id=mod_id,
            path_key=path_key,
        )
    if "\\" in path_key:
        raise ManifestValidationError(
            f"Manifest path key {path_key!r} must use forward slashes ('/') only.",
            mod_id=mod_id,
            path_key=path_key,
        )
    if path_key.startswith("/") or path_key.endswith("/"):
        raise ManifestValidationError(
            f"Manifest path key {path_key!r} cannot have leading or trailing slashes.",
            mod_id=mod_id,
            path_key=path_key,
        )
    if "/" not in path_key:
        raise ManifestValidationError(
            f"Manifest path key {path_key!r} must have format '<root_id>/<relative_path>'.",
            mod_id=mod_id,
            path_key=path_key,
        )
    root_id, relative_path = path_key.split("/", 1)
    validate_root_id(root_id, mod_id=mod_id)

    win_rel = relative_path.replace("/", "\\")
    if _core.has_win32_namespace_prefix(win_rel) or _core.is_drive_relative_path(
        win_rel
    ):
        raise ManifestValidationError(
            f"Unsafe relative path in manifest key {path_key!r}.",
            mod_id=mod_id,
            path_key=path_key,
        )

    segments = relative_path.split("/")
    for seg in segments:
        if not seg or _core.is_unsafe_ntfs_component(seg):
            raise ManifestValidationError(
                f"Unsafe NTFS path segment {seg!r} in manifest key {path_key!r}.",
                mod_id=mod_id,
                path_key=path_key,
            )
    return root_id, relative_path


def validate_roots_no_overlap(
    roots: Mapping[str, Path],
    *,
    store_directory: Path | None = None,
) -> dict[str, Path]:
    """
    Canonicalize and validate root mappings, rejecting duplicate, aliased, or overlapping roots.

    Allows ``store_directory`` to reside inside a root (scans exclude it), while rejecting
    any root equal to or nested inside ``store_directory``.
    """
    if not roots:
        raise ValueError("At least one root mapping must be provided.")

    canonical_store: Path | None = None
    if store_directory is not None:
        store_attrs = _KERNEL32.GetFileAttributesW(to_extended_path(store_directory))
        canonical_store = (
            canonicalize_directory(store_directory)
            if store_attrs != _INVALID_FILE_ATTRIBUTES
            else to_display_path(store_directory)
        )

    resolved: dict[str, Path] = {}
    for root_id, raw_path in roots.items():
        validate_root_id(root_id)
        canon = canonicalize_directory(raw_path)
        if canonical_store is not None and is_path_within(canon, canonical_store):
            raise ValueError(
                f"Root {root_id!r} ({canon}) cannot equal or reside inside "
                f"store directory ({canonical_store})."
            )
        for existing_id, existing_path in resolved.items():
            if paths_overlap(canon, existing_path):
                raise ValueError(
                    f"Root {root_id!r} ({canon}) overlaps with root "
                    f"{existing_id!r} ({existing_path})."
                )
        resolved[root_id] = canon
    return resolved


__all__ = [
    "HEX_DIGEST_PATTERN",
    "MOD_ID_PATTERN",
    "RESERVED_ROOT_IDS",
    "ROOT_ID_PATTERN",
    "canonicalize_directory",
    "is_hex_digest",
    "is_path_within",
    "normalize_path_key",
    "ntfs_casefold",
    "paths_overlap",
    "split_and_validate_path_key",
    "strip_extended_prefix",
    "to_display_path",
    "to_extended_path",
    "validate_mod_id",
    "validate_root_id",
    "validate_roots_no_overlap",
]
