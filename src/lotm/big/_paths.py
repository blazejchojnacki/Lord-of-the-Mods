"""
@file src/lotm/big/_paths.py
@brief Internal virtual archive path helpers for EA BIG4 entries.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import warnings
from collections.abc import Sequence
from collections.abc import Set as AbstractSet


def _to_big_path(entry_name: str) -> str:
    """Normalize virtual archive directory separators to EA BIG4 backslashes."""
    return entry_name.replace("/", "\\")


def _normalize_entry_path(entry_name: str) -> str:
    """Normalize a virtual archive entry path for case-insensitive extension matching."""
    return entry_name.replace("\\", "/").lower()


def _prepare_filter_pattern(
    filter_pattern: str | Sequence[str] | None,
    available_keys: AbstractSet[str],
    *,
    stacklevel: int = 3,
) -> str | list[str]:
    """Normalize a glob or exact-entry sequence filter and warn on missing requested entries."""
    if filter_pattern is None:
        return ""
    if isinstance(filter_pattern, str):
        return filter_pattern

    matched: list[str] = []
    for raw_entry in filter_pattern:
        norm_key = _normalize_entry_path(raw_entry)
        if norm_key not in available_keys:
            warnings.warn(
                f"Requested entry not found in archive: '{raw_entry}'",
                UserWarning,
                stacklevel=stacklevel,
            )
            continue
        matched.append(raw_entry)
    return matched
