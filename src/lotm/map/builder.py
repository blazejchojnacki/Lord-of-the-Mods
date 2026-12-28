"""
@file src/lotm/map/builder.py
@brief Programmatic SAGE .map builder exports and profile convenience factory.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from typing import Literal, TypeAlias

from lotm._core.map import MapBuilder, MapProfile

MapProfileInput: TypeAlias = MapProfile | Literal["bfme2", "bfme1"]


def _coerce_profile(profile: MapProfileInput | str) -> MapProfile:
    """Convert a MapProfile enum or case-insensitive game string to MapProfile."""
    if isinstance(profile, MapProfile):
        return profile
    if not isinstance(profile, str):
        raise TypeError(
            f"profile must be MapProfile or str, not {type(profile).__name__}."
        )
    normalised = profile.strip().lower()
    if normalised == "bfme2":
        return MapProfile.Bfme2
    if normalised == "bfme1":
        return MapProfile.Bfme1
    raise ValueError(
        f"Unsupported map profile {profile!r}; expected 'bfme2', 'bfme1', or MapProfile."
    )


def create_map_builder(
    width: int,
    height: int,
    *,
    border: int = 16,
    profile: MapProfileInput = MapProfile.Bfme2,
) -> MapBuilder:
    """Create a configured ``MapBuilder`` for BFME2 (default) or BFME1 maps.

    Parameters
    ----------
    width : int
        Total heightmap width in cells (``2..2048``).
    height : int
        Total heightmap height in cells (``2..2048``).
    border : int, optional
        Border cell margin on each edge (must be strictly less than ``min(width, height) / 2``).
    profile : MapProfile | Literal["bfme2", "bfme1"], optional
        Target game chunk profile (defaults to ``MapProfile.Bfme2``).

    Returns
    -------
    MapBuilder
        New map builder ready for fluent configuration and ``.build()`` / ``.build_bytes()``.

    Raises
    ------
    ValueError
        If dimensions, ``border``, or ``profile`` are invalid.

    Examples
    --------
    >>> builder = create_map_builder(12, 12, border=1, profile="bfme1")
    >>> builder.profile == MapProfile.Bfme1
    True
    """
    return MapBuilder(width, height, border, _coerce_profile(profile))


__all__ = [
    "MapBuilder",
    "MapProfile",
    "MapProfileInput",
    "create_map_builder",
]
