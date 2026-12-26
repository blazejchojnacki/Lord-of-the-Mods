"""
@file src/lotm/map/__init__.py
@brief Public Python API for EA SAGE .map parsing, editing, building, exporting, and diagnostics.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from typing import TypeAlias

from lotm._core.map import MAX_BLEND_TEXTURE_CLASSES as MAX_BLEND_TEXTURE_CLASSES
from lotm._core.map import MAX_MAP_AMPLIFICATION_FLOOR as MAX_MAP_AMPLIFICATION_FLOOR
from lotm._core.map import MAX_MAP_AMPLIFICATION_RATIO as MAX_MAP_AMPLIFICATION_RATIO
from lotm._core.map import MAX_MAP_CHUNK_DEPTH as MAX_MAP_CHUNK_DEPTH
from lotm._core.map import MAX_MAP_COMPRESSED_SIZE as MAX_MAP_COMPRESSED_SIZE
from lotm._core.map import MAX_MAP_TOC_ENTRIES as MAX_MAP_TOC_ENTRIES
from lotm._core.map import MAX_MAP_TOC_ID as MAX_MAP_TOC_ID
from lotm._core.map import MAX_MAP_UNCOMPRESSED_SIZE as MAX_MAP_UNCOMPRESSED_SIZE
from lotm._core.map import SCRIPT_PARAM_COORD3D as SCRIPT_PARAM_COORD3D
from lotm._core.map import MapAction as MapAction
from lotm._core.map import MapBlendTileData as MapBlendTileData
from lotm._core.map import MapBorderRect as MapBorderRect
from lotm._core.map import MapBuilder as MapBuilder
from lotm._core.map import MapBuildListEntry as MapBuildListEntry
from lotm._core.map import MapBuildListItem as MapBuildListItem
from lotm._core.map import MapChunk as MapChunk
from lotm._core.map import MapCondition as MapCondition
from lotm._core.map import MapDictEntry as MapDictEntry
from lotm._core.map import MapDictValueType as MapDictValueType
from lotm._core.map import MapEnvironmentData as MapEnvironmentData
from lotm._core.map import MapError as MapError
from lotm._core.map import MapFile as MapFile
from lotm._core.map import MapGlobalLighting as MapGlobalLighting
from lotm._core.map import MapHeightData as MapHeightData
from lotm._core.map import MapIoError as MapIoError
from lotm._core.map import MapMPPositionInfo as MapMPPositionInfo
from lotm._core.map import MapObject as MapObject
from lotm._core.map import MapParseError as MapParseError
from lotm._core.map import MapPoint3D as MapPoint3D
from lotm._core.map import MapProfile as MapProfile
from lotm._core.map import MapReferenceSet as MapReferenceSet
from lotm._core.map import MapScript as MapScript
from lotm._core.map import MapScriptGroup as MapScriptGroup
from lotm._core.map import MapScriptList as MapScriptList
from lotm._core.map import MapScriptParam as MapScriptParam
from lotm._core.map import MapSecurityError as MapSecurityError
from lotm._core.map import MapSide as MapSide
from lotm._core.map import MapSidesList as MapSidesList
from lotm._core.map import MapSkyboxSettings as MapSkyboxSettings
from lotm._core.map import MapTeam as MapTeam
from lotm._core.map import MapTextureClass as MapTextureClass
from lotm._core.map import MapTriggerPolygon as MapTriggerPolygon
from lotm._core.map import MapValidationError as MapValidationError
from lotm._core.map import MapWaypoint as MapWaypoint
from lotm._core.map import MapWaypointLink as MapWaypointLink
from lotm._core.map import TocEntry as TocEntry
from lotm._core.map import compress_refpack as compress_refpack
from lotm._core.map import decode_blend_tile_data as decode_blend_tile_data
from lotm._core.map import decode_dict as decode_dict
from lotm._core.map import decode_heightmap as decode_heightmap
from lotm._core.map import decompress_refpack as decompress_refpack
from lotm._core.map import disassemble_script as disassemble_script
from lotm._core.map import disassemble_scripts as disassemble_scripts

from .builder import MapProfileInput, create_map_builder
from .diagnostics import MapInspectionReport, inspect_map, scan_maps
from .exporter import encode_png, encode_tga, export_heightmap, export_minimap
from .parser import (
    compress_map,
    decompress_map,
    extract_map_references,
    is_ear_compressed,
    open_map,
    save_map,
)

MapDictValue: TypeAlias = bool | int | float | str

__all__ = [
    "MAX_BLEND_TEXTURE_CLASSES",
    "MAX_MAP_AMPLIFICATION_FLOOR",
    "MAX_MAP_AMPLIFICATION_RATIO",
    "MAX_MAP_CHUNK_DEPTH",
    "MAX_MAP_COMPRESSED_SIZE",
    "MAX_MAP_TOC_ENTRIES",
    "MAX_MAP_TOC_ID",
    "MAX_MAP_UNCOMPRESSED_SIZE",
    "SCRIPT_PARAM_COORD3D",
    "MapAction",
    "MapBlendTileData",
    "MapBorderRect",
    "MapBuildListEntry",
    "MapBuildListItem",
    "MapBuilder",
    "MapChunk",
    "MapCondition",
    "MapDictEntry",
    "MapDictValue",
    "MapDictValueType",
    "MapEnvironmentData",
    "MapError",
    "MapFile",
    "MapGlobalLighting",
    "MapHeightData",
    "MapInspectionReport",
    "MapIoError",
    "MapMPPositionInfo",
    "MapObject",
    "MapParseError",
    "MapPoint3D",
    "MapProfile",
    "MapProfileInput",
    "MapReferenceSet",
    "MapScript",
    "MapScriptGroup",
    "MapScriptList",
    "MapScriptParam",
    "MapSecurityError",
    "MapSide",
    "MapSidesList",
    "MapSkyboxSettings",
    "MapTeam",
    "MapTextureClass",
    "MapTriggerPolygon",
    "MapValidationError",
    "MapWaypoint",
    "MapWaypointLink",
    "TocEntry",
    "compress_map",
    "compress_refpack",
    "create_map_builder",
    "decode_blend_tile_data",
    "decode_dict",
    "decode_heightmap",
    "decompress_map",
    "decompress_refpack",
    "disassemble_script",
    "disassemble_scripts",
    "encode_png",
    "encode_tga",
    "export_heightmap",
    "export_minimap",
    "extract_map_references",
    "inspect_map",
    "is_ear_compressed",
    "open_map",
    "save_map",
    "scan_maps",
]
