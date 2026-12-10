"""
@file src/lotm/big/_paths.py
@brief Internal virtual archive path helpers for EA BIG4 entries.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import warnings
from collections.abc import Mapping, Sequence


def _to_big_path(entry_name: str) -> str:
    """Normalize virtual archive directory separators to EA BIG4 backslashes."""
    return entry_name.replace("/", "\\")


def _normalize_entry_path(entry_name: str) -> str:
    """Normalize a virtual archive entry path for case-insensitive extension matching."""
    return entry_name.replace("\\", "/").lower()


def _prepare_filter_pattern(
    filter_pattern: Sequence[str],
    available_by_key: Mapping[str, str],
    *,
    stacklevel: int = 3,
) -> list[str]:
    """Normalize an exact-entry sequence filter and warn on missing requested entries."""
    if isinstance(filter_pattern, (bytes, bytearray)):
        raise TypeError("filter_pattern must be str, Sequence[str], or None.")
    matched: list[str] = []
    for raw_entry in filter_pattern:
        if not isinstance(raw_entry, str):
            raise TypeError("filter_pattern sequence elements must be str instances.")
        norm_key = _normalize_entry_path(raw_entry)
        canonical = available_by_key.get(norm_key)
        if canonical is None:
            warnings.warn(
                f"Requested entry not found in archive: '{raw_entry}'",
                UserWarning,
                stacklevel=stacklevel,
            )
            continue
        matched.append(canonical)
    return matched
