"""
@file src/lotm/game_ui/apt.py
@brief Bounded string and localization key extraction for SAGE .apt and .const UI files.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
import re
import stat
import struct
from collections.abc import Buffer, Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, TypeAlias

SUPPORTED_EXTENSIONS: tuple[str, ...] = (".apt", ".const")
MAX_UI_FILE_SIZE: int = 64 * 1024 * 1024  # 64 MiB safety ceiling

CONST_MAGIC: bytes = b"Apt constant file\x1a"
APT_MAGIC_PREFIX: bytes = b"Apt Data:"

_CONST_HEADER_SIZE: int = 32
_CONST_MAGIC_PADDED_LEN: int = 20
_CONST_ENTRY_SIZE: int = 8
_CONST_TYPE_STRING: int = 1
_MAX_CONST_AMPLIFICATION: int = 4

_ASCII_STRING_RE: re.Pattern[bytes] = re.compile(rb"[\x20-\x7E]{3,}")

SourceKind: TypeAlias = Literal["const_pool", "string_scan"]


class GameUiError(RuntimeError):
    """Base exception for SAGE game UI (`.apt` / `.const`) extraction failures."""


class GameUiIoError(GameUiError):
    """Raised when a `.apt` or `.const` file cannot be opened or read from disk."""


class GameUiSecurityError(GameUiError):
    """Raised when a `.apt` or `.const` payload exceeds configured byte limits."""


@dataclass(frozen=True)
class AptStringReference:
    """
    A ``CATEGORY:Identifier`` localization key reference extracted from a SAGE ``.apt`` or ``.const`` file.

    Attributes
    ----------
    key : str
        Matched ``CATEGORY:Identifier`` localization key as written in the UI string.
    category : str
        Category prefix before ``:`` (e.g. ``"APT"``, ``"GUI"``, ``"OBJECT"``).
    identifier : str
        Localization identifier after ``:``.
    offset : int
        0-based byte offset of the enclosing string within the ``.apt`` or ``.const`` payload.
    source_text : str
        Full decoded string containing the reference (e.g. ``"$APT:PlayGame"``).
    source_kind : Literal["const_pool", "string_scan"]
        ``"const_pool"`` when read from a structured ``.const`` constant table,
        or ``"string_scan"`` when discovered via bounded ASCII string scanning.
    """

    key: str
    category: str
    identifier: str
    offset: int
    source_text: str
    source_kind: SourceKind


def _resolve_max_bytes(max_bytes: int | None) -> int:
    """Validate optional `max_bytes` override against `[0, MAX_UI_FILE_SIZE]`."""
    if max_bytes is None:
        return MAX_UI_FILE_SIZE
    if isinstance(max_bytes, bool):
        raise TypeError("max_bytes must be an int or None, not bool.")
    if max_bytes < 0 or max_bytes > MAX_UI_FILE_SIZE:
        raise ValueError(f"max_bytes must be between 0 and {MAX_UI_FILE_SIZE}.")
    return max_bytes


def _read_bounded_file(
    path: str | os.PathLike[str],
    *,
    max_bytes: int | None,
) -> bytes:
    """Read a regular `.apt` or `.const` file while bounding allocation to `limit + 1` bytes."""
    limit = _resolve_max_bytes(max_bytes)
    target = Path(path)
    try:
        with target.open("rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise GameUiIoError(f"UI path is not a regular file: {target}")
            raw = handle.read(limit + 1)
    except OSError as exc:
        raise GameUiIoError(f"Cannot read UI file '{target}': {exc}") from exc
    if len(raw) > limit:
        raise GameUiSecurityError(
            f"UI file '{target}' exceeds maximum allowed size ({limit} bytes)."
        )
    return raw


def _try_parse_const_pool(raw: bytes) -> list[tuple[int, str]] | None:
    """Parse a structured SAGE `.const` constant table, returning `None` if header is absent or corrupt."""
    total_len = len(raw)
    if total_len < _CONST_HEADER_SIZE or not raw.startswith(CONST_MAGIC):
        return None

    _, item_count, items_offset = struct.unpack_from(
        "<III", raw, _CONST_MAGIC_PADDED_LEN
    )
    if items_offset < _CONST_HEADER_SIZE or items_offset > total_len:
        return None
    if item_count > (total_len - items_offset) // _CONST_ENTRY_SIZE:
        return None

    max_decoded_bytes = min(total_len * _MAX_CONST_AMPLIFICATION, MAX_UI_FILE_SIZE)
    decoded_bytes = 0
    strings: list[tuple[int, str]] = []
    seen_offsets: set[int] = set()

    for idx in range(item_count):
        entry_offset = items_offset + idx * _CONST_ENTRY_SIZE
        entry_type, entry_value = struct.unpack_from("<II", raw, entry_offset)
        if (
            entry_type != _CONST_TYPE_STRING
            or entry_value >= total_len
            or entry_value in seen_offsets
        ):
            continue
        seen_offsets.add(entry_value)

        remaining_budget = max_decoded_bytes - decoded_bytes
        search_end = min(total_len, entry_value + remaining_budget + 1)
        nul_pos = raw.find(b"\x00", entry_value, search_end)
        if nul_pos == -1:
            if search_end < total_len or (total_len - entry_value) > remaining_budget:
                raise GameUiSecurityError(
                    "Constant pool decoded string budget exceeded (overlapping pointer amplification)."
                )
            end_pos = total_len
        else:
            end_pos = nul_pos

        span_len = end_pos - entry_value
        if span_len == 0:
            continue
        decoded_bytes += span_len
        decoded = raw[entry_value:end_pos].decode("cp1252", errors="replace")
        strings.append((entry_value, decoded))

    return strings


def _scan_ascii_strings(raw: bytes) -> list[tuple[int, str]]:
    """Extract contiguous printable ASCII string runs from binary `.apt` or headerless UI payloads."""
    scan_start = 0
    if raw.startswith(APT_MAGIC_PREFIX):
        scan_start = len(APT_MAGIC_PREFIX)
        total_len = len(raw)
        while scan_start < total_len and 0x20 <= raw[scan_start] <= 0x7E:
            scan_start += 1
    return [
        (match.start(), match.group().decode("ascii"))
        for match in _ASCII_STRING_RE.finditer(raw, scan_start)
    ]


def _extract_raw_strings(
    data: Buffer,
    *,
    max_bytes: int | None,
) -> tuple[list[tuple[int, str]], SourceKind]:
    """Extract `(offset, string)` pairs and their source kind from bounded UI bytes."""
    limit = _resolve_max_bytes(max_bytes)
    with memoryview(data) as view:
        nbytes = view.nbytes
        if nbytes > limit:
            raise GameUiSecurityError(
                f"UI payload ({nbytes} bytes) exceeds maximum allowed size ({limit} bytes)."
            )
        if nbytes == 0:
            return [], "string_scan"
        raw = data if isinstance(data, bytes) else view.tobytes()

    const_strings = _try_parse_const_pool(raw)
    if const_strings is not None:
        return const_strings, "const_pool"
    return _scan_ascii_strings(raw), "string_scan"


def _is_cat_start(ch: str) -> bool:
    """Return True if `ch` can begin a SAGE `.str` category token."""
    return ch.isascii() and (ch.isalpha() or ch == "_")


def _is_cat_char(ch: str) -> bool:
    """Return True if `ch` can appear inside a SAGE `.str` category token."""
    return ch.isascii() and (ch.isalnum() or ch == "_")


def _is_ident_char(ch: str) -> bool:
    """Return True if `ch` can appear inside a SAGE `.str` identifier token."""
    return ch.isascii() and (ch.isalnum() or ch in ("_", "-", "."))


def _scan_str_keys_in_text(
    text: str,
    allowed_categories: frozenset[str] | None,
) -> list[tuple[str, str, str]]:
    """Extract `(key, category, identifier)` matches from a single decoded UI string."""
    matches: list[tuple[str, str, str]] = []
    n = len(text)
    i = 0

    while i < n:
        ch = text[i]
        if _is_cat_start(ch):
            start = i
            i += 1
            while i < n and _is_cat_char(text[i]):
                i += 1
            cat = text[start:i]

            if (
                i < n
                and text[i] == ":"
                and (start == 0 or text[start - 1] != ":")
                and (
                    (
                        allowed_categories is not None
                        and cat.lower() in allowed_categories
                    )
                    or (allowed_categories is None and len(cat) >= 2)
                )
            ):
                if text[i : i + 3] == "://":
                    i += 3
                    continue
                ident_start = i + 1
                j = ident_start
                while j < n and _is_ident_char(text[j]):
                    j += 1
                raw_end = j
                while j > ident_start and text[j - 1] in (".", "-"):
                    j -= 1
                if j > ident_start and (raw_end >= n or text[raw_end] != ":"):
                    ident = text[ident_start:j]
                    matches.append((f"{cat}:{ident}", cat, ident))
                    i = raw_end
                    continue
            continue
        i += 1

    return matches


def extract_apt_strings(
    data: Buffer,
    *,
    max_bytes: int | None = None,
) -> list[tuple[int, str]]:
    """
    Extract raw decoded strings and their byte offsets from a SAGE ``.apt`` or ``.const`` payload.

    Structured ``.const`` files starting with ``Apt constant file\\x1a`` are decoded from
    their constant pool table; ``.apt`` payloads (or headerless blobs) fall back to
    bounded printable-ASCII string scanning.

    Parameters
    ----------
    data : Buffer
        Raw bytes (or any buffer-protocol object) of a ``.apt`` or ``.const`` file.
    max_bytes : int | None, default=None
        Optional byte ceiling enforced before scanning (defaults to ``MAX_UI_FILE_SIZE``).

    Returns
    -------
    list[tuple[int, str]]
        Ordered ``(byte_offset, text)`` pairs extracted from ``data``.

    Raises
    ------
    TypeError
        If ``max_bytes`` is a ``bool`` or ``data`` does not implement the buffer protocol.
    ValueError
        If ``max_bytes`` is negative or exceeds ``MAX_UI_FILE_SIZE``.
    GameUiSecurityError
        If ``data`` exceeds the configured byte limit or triggers constant-pool amplification bounds.
    """
    strings, _ = _extract_raw_strings(data, max_bytes=max_bytes)
    return strings


def extract_apt_strings_from_file(
    path: str | os.PathLike[str],
    *,
    max_bytes: int | None = None,
) -> list[tuple[int, str]]:
    """
    Read a ``.apt`` or ``.const`` file from disk and extract ``(byte_offset, text)`` strings.

    Parameters
    ----------
    path : str | os.PathLike[str]
        Filesystem path to a ``.apt`` or ``.const`` file.
    max_bytes : int | None, default=None
        Optional byte ceiling enforced while reading from disk (defaults to ``MAX_UI_FILE_SIZE``).

    Returns
    -------
    list[tuple[int, str]]
        Ordered ``(byte_offset, text)`` pairs extracted from the file.

    Raises
    ------
    TypeError
        If ``max_bytes`` is a ``bool``.
    ValueError
        If ``max_bytes`` is negative or exceeds ``MAX_UI_FILE_SIZE``.
    GameUiIoError
        If ``path`` does not exist, is not a regular file, or cannot be read.
    GameUiSecurityError
        If the file exceeds the configured byte limit or triggers constant-pool amplification bounds.
    """
    raw = _read_bounded_file(path, max_bytes=max_bytes)
    return extract_apt_strings(raw, max_bytes=max_bytes)


def extract_apt_str_keys(
    data: Buffer,
    *,
    categories: Collection[str] | None = None,
    max_bytes: int | None = None,
) -> list[AptStringReference]:
    """
    Extract ``CATEGORY:Identifier`` localization key references from ``.apt`` or ``.const`` bytes.

    Parameters
    ----------
    data : Buffer
        Raw bytes (or any buffer-protocol object) of a ``.apt`` or ``.const`` file.
    categories : Collection[str] | None, default=None
        Optional case-insensitive allowlist of ``.str`` category prefixes to match.
        When ``None``, matches any well-formed ``CATEGORY:Identifier`` key with a
        category length of at least 2 characters.
    max_bytes : int | None, default=None
        Optional byte ceiling enforced before scanning (defaults to ``MAX_UI_FILE_SIZE``).

    Returns
    -------
    list[AptStringReference]
        Ordered localization key references discovered in ``data``.

    Raises
    ------
    TypeError
        If ``max_bytes`` is a ``bool`` or ``data`` does not implement the buffer protocol.
    ValueError
        If ``max_bytes`` is negative or exceeds ``MAX_UI_FILE_SIZE``.
    GameUiSecurityError
        If ``data`` exceeds the configured byte limit or triggers constant-pool amplification bounds.
    """
    allowed = (
        frozenset(cat.lower() for cat in categories) if categories is not None else None
    )
    strings, source_kind = _extract_raw_strings(data, max_bytes=max_bytes)
    refs: list[AptStringReference] = []
    seen: set[tuple[int, str]] = set()

    for offset, text in strings:
        for full_key, category, identifier in _scan_str_keys_in_text(text, allowed):
            dedup_key = (offset, full_key.lower())
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            refs.append(
                AptStringReference(
                    key=full_key,
                    category=category,
                    identifier=identifier,
                    offset=offset,
                    source_text=text,
                    source_kind=source_kind,
                )
            )

    return refs


def extract_apt_str_keys_from_file(
    path: str | os.PathLike[str],
    *,
    categories: Collection[str] | None = None,
    max_bytes: int | None = None,
) -> list[AptStringReference]:
    """
    Read a ``.apt`` or ``.const`` file from disk and extract ``CATEGORY:Identifier`` key references.

    Parameters
    ----------
    path : str | os.PathLike[str]
        Filesystem path to a ``.apt`` or ``.const`` file.
    categories : Collection[str] | None, default=None
        Optional case-insensitive allowlist of ``.str`` category prefixes to match.
    max_bytes : int | None, default=None
        Optional byte ceiling enforced while reading from disk (defaults to ``MAX_UI_FILE_SIZE``).

    Returns
    -------
    list[AptStringReference]
        Ordered localization key references discovered in the file.

    Raises
    ------
    TypeError
        If ``max_bytes`` is a ``bool``.
    ValueError
        If ``max_bytes`` is negative or exceeds ``MAX_UI_FILE_SIZE``.
    GameUiIoError
        If ``path`` does not exist, is not a regular file, or cannot be read.
    GameUiSecurityError
        If the file exceeds the configured byte limit or triggers constant-pool amplification bounds.
    """
    raw = _read_bounded_file(path, max_bytes=max_bytes)
    return extract_apt_str_keys(raw, categories=categories, max_bytes=max_bytes)
