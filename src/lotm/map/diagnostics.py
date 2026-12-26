"""
@file src/lotm/map/diagnostics.py
@brief Read-only structural inspection and batch validation helpers for SAGE .map files.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
from collections.abc import Buffer
from dataclasses import dataclass
from pathlib import Path

from lotm._core import map as _core_map
from lotm.map.parser import PathLikeStr, _validate_max_bytes, open_map


@dataclass(frozen=True, slots=True)
class MapInspectionReport:
    """Structured read-only inspection and validation summary for a SAGE ``.map`` file.

    Attributes
    ----------
    path : str
        Display path or label for the inspected map.
    valid : bool
        ``True`` when the container and all recognised standard chunks decoded without errors.
    was_compressed : bool
        ``True`` when the map was wrapped in ``EAR\\0`` RefPack compression.
    compressed_size : int
        Raw input byte size.
    uncompressed_size : int
        Uncompressed ``CkMp`` byte size.
    toc_count : int
        Number of entries in the ``CkMp`` string table.
    top_chunk_count : int
        Number of top-level chunks.
    chunk_versions : dict[str, int]
        Mapping of top-level chunk names to their observed format revisions.
    width : int | None
        Heightmap width in cells, or ``None`` if ``HeightMapData`` is absent/invalid.
    height : int | None
        Heightmap height in cells, or ``None`` if ``HeightMapData`` is absent/invalid.
    border_size : int | None
        Heightmap border margin in cells, or ``None`` if absent/invalid.
    object_count : int
        Total decoded ``Object`` chunks (including waypoints).
    waypoint_count : int
        Total decoded waypoint objects.
    trigger_count : int
        Total decoded ``TriggerAreas`` or ``PolygonTriggers`` polygons.
    script_list_count : int
        Number of ``ScriptList`` children under ``PlayerScriptsList``.
    script_count : int
        Total number of ``Script`` nodes across all lists and nested ``ScriptGroup`` trees.
    texture_count : int
        Number of ``BlendTileData`` ``TextureClass`` entries.
    errors : tuple[str, ...]
        Non-empty tuple of diagnostic error messages when ``valid`` is ``False``.

    Examples
    --------
    >>> from lotm.map.builder import MapBuilder
    >>> report = inspect_map(MapBuilder(8, 8, 1).build_bytes())
    >>> (report.valid, report.width, report.height)
    (True, 8, 8)
    """

    path: str
    valid: bool
    was_compressed: bool
    compressed_size: int
    uncompressed_size: int
    toc_count: int
    top_chunk_count: int
    chunk_versions: dict[str, int]
    width: int | None
    height: int | None
    border_size: int | None
    object_count: int
    waypoint_count: int
    trigger_count: int
    script_list_count: int
    script_count: int
    texture_count: int
    errors: tuple[str, ...]


def _count_scripts(script_lists: list[_core_map.MapScriptList]) -> int:
    """Count all MapScript nodes iteratively across all ScriptList and nested ScriptGroup trees."""
    total = 0
    for sl in script_lists:
        total += len(sl.scripts)
        stack: list[_core_map.MapScriptGroup] = list(sl.groups)
        while stack:
            group = stack.pop()
            total += len(group.scripts)
            stack.extend(group.groups)
    return total


def _is_waypoint_object(obj: _core_map.MapObject) -> bool:
    """Return True if ``obj`` matches the waypoint predicate used by ``decode_waypoints()``."""
    if obj.type_name == "*Waypoints/Waypoint":
        return True
    for entry in obj.properties:
        if entry.key_name == "waypointName" and isinstance(entry.value, str):
            return True
        if (
            entry.key_name == "waypointID"
            and isinstance(entry.value, int)
            and not isinstance(entry.value, bool)
        ):
            return True
    return False


def _inspect_open_map(
    map_file: _core_map.MapFile, display_path: str
) -> MapInspectionReport:
    """Validate all recognised standard chunks on an already-opened ``MapFile``."""
    errors: list[str] = []
    chunk_versions = {chunk.name: chunk.version for chunk in map_file.chunks}

    width: int | None = None
    height: int | None = None
    border_size: int | None = None
    try:
        hm = map_file.heightmap()
        if hm is not None:
            width = hm.width
            height = hm.height
            border_size = hm.border_size
    except _core_map.MapError as exc:
        errors.append(f"HeightMapData: {exc}")

    texture_count = 0
    try:
        bt = map_file.blend_tile_data()
        if bt is not None:
            texture_count = len(bt.texture_classes)
    except _core_map.MapError as exc:
        errors.append(f"BlendTileData: {exc}")

    try:
        map_file.world_info()
    except _core_map.MapError as exc:
        errors.append(f"WorldInfo: {exc}")

    object_count = 0
    waypoint_count = 0
    try:
        objects = map_file.objects()
        object_count = len(objects)
        waypoint_count = sum(1 for obj in objects if _is_waypoint_object(obj))
    except _core_map.MapError as exc:
        errors.append(f"ObjectsList: {exc}")

    try:
        map_file.sides_list()
    except _core_map.MapError as exc:
        errors.append(f"SidesList: {exc}")

    try:
        map_file.teams()
    except _core_map.MapError as exc:
        errors.append(f"Teams: {exc}")

    try:
        map_file.build_lists()
    except _core_map.MapError as exc:
        errors.append(f"BuildLists: {exc}")

    trigger_count = 0
    try:
        trigger_count = len(map_file.triggers())
    except _core_map.MapError as exc:
        errors.append(f"Triggers: {exc}")

    try:
        map_file.waypoint_links()
    except _core_map.MapError as exc:
        errors.append(f"WaypointsList: {exc}")

    try:
        map_file.mp_positions()
    except _core_map.MapError as exc:
        errors.append(f"MPPositionList: {exc}")

    try:
        map_file.skybox_settings()
    except _core_map.MapError as exc:
        errors.append(f"SkyboxSettings: {exc}")

    try:
        map_file.environment_data()
    except _core_map.MapError as exc:
        errors.append(f"EnvironmentData: {exc}")

    try:
        map_file.global_lighting()
    except _core_map.MapError as exc:
        errors.append(f"GlobalLighting: {exc}")

    script_list_count = 0
    script_count = 0
    try:
        script_lists = map_file.player_scripts()
        script_list_count = len(script_lists)
        script_count = _count_scripts(script_lists)
    except _core_map.MapError as exc:
        errors.append(f"PlayerScriptsList: {exc}")

    return MapInspectionReport(
        path=display_path,
        valid=len(errors) == 0,
        was_compressed=map_file.was_compressed,
        compressed_size=map_file.compressed_size,
        uncompressed_size=map_file.uncompressed_size,
        toc_count=len(map_file.toc),
        top_chunk_count=len(map_file.chunks),
        chunk_versions=chunk_versions,
        width=width,
        height=height,
        border_size=border_size,
        object_count=object_count,
        waypoint_count=waypoint_count,
        trigger_count=trigger_count,
        script_list_count=script_list_count,
        script_count=script_count,
        texture_count=texture_count,
        errors=tuple(errors),
    )


def inspect_map(
    source: PathLikeStr | Buffer,
    *,
    label: str | None = None,
    max_bytes: int | None = None,
) -> MapInspectionReport:
    """Inspect and validate a SAGE ``.map`` file or buffer without modifying it.

    Parameters
    ----------
    source : str | os.PathLike[str] | Buffer
        Path to a ``.map`` file on disk or raw bytes-like buffer.
    label : str | None, optional
        Display label for the report (defaults to the path string or ``"<memory>"``).
    max_bytes : int | None, optional
        Optional byte limit enforced on compressed and uncompressed map sizes.

    Returns
    -------
    MapInspectionReport
        Structured summary including structural counts and any parse/security errors.

    Raises
    ------
    ValueError
        If ``max_bytes`` is outside ``1..MAX_MAP_UNCOMPRESSED_SIZE``.
    TypeError
        If ``max_bytes`` is not an integer or ``None``.

    Examples
    --------
    >>> from lotm.map.builder import MapBuilder
    >>> report = inspect_map(MapBuilder(10, 8, 1).build_bytes(compressed=True))
    >>> report.valid and report.was_compressed
    True
    """
    limit = _validate_max_bytes(max_bytes)
    display_path = (
        label
        if label is not None
        else (
            os.fspath(source) if isinstance(source, (str, os.PathLike)) else "<memory>"
        )
    )

    try:
        map_file = open_map(source, max_bytes=limit)
    except (_core_map.MapError, OSError) as exc:
        return MapInspectionReport(
            path=display_path,
            valid=False,
            was_compressed=False,
            compressed_size=0,
            uncompressed_size=0,
            toc_count=0,
            top_chunk_count=0,
            chunk_versions={},
            width=None,
            height=None,
            border_size=None,
            object_count=0,
            waypoint_count=0,
            trigger_count=0,
            script_list_count=0,
            script_count=0,
            texture_count=0,
            errors=(str(exc),),
        )

    return _inspect_open_map(map_file, display_path)


def scan_maps(
    target: PathLikeStr,
    *,
    recursive: bool = True,
    max_bytes: int | None = None,
) -> list[MapInspectionReport]:
    """Validate and inspect a single ``.map`` file or all ``.map`` files in a directory.

    Parameters
    ----------
    target : str | os.PathLike[str]
        Path to a ``.map`` file or directory containing ``.map`` files.
    recursive : bool, optional
        Recurse into subdirectories when ``target`` is a directory (default ``True``).
    max_bytes : int | None, optional
        Optional byte ceiling applied to each scanned map.

    Returns
    -------
    list[MapInspectionReport]
        Inspection reports sorted deterministically by normalised path.

    Raises
    ------
    FileNotFoundError
        If ``target`` does not exist.
    ValueError
        If ``max_bytes`` is outside ``1..MAX_MAP_UNCOMPRESSED_SIZE``.

    Examples
    --------
    >>> import tempfile
    >>> from lotm.map.builder import MapBuilder
    >>> from lotm.map.parser import save_map
    >>> with tempfile.TemporaryDirectory() as d:
    ...     _ = save_map(MapBuilder(8, 8, 1).build(), Path(d) / "a.map")
    ...     len(scan_maps(d))
    1
    """
    limit = _validate_max_bytes(max_bytes)
    path = Path(target)
    if not path.exists():
        raise FileNotFoundError(f"Map target path does not exist: {path}")

    if path.is_file():
        return [inspect_map(path, max_bytes=limit)]

    iterator = path.rglob("*") if recursive else path.iterdir()
    map_paths = sorted(
        (p for p in iterator if p.is_file() and p.suffix.lower() == ".map"),
        key=lambda p: p.as_posix().lower(),
    )
    return [inspect_map(p, max_bytes=limit) for p in map_paths]


__all__ = [
    "MapInspectionReport",
    "inspect_map",
    "scan_maps",
]
