"""
@file src/lotm/_core/map.pyi
@brief Type stubs for lotm._core.map native nanobind bindings.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from collections.abc import Buffer, Sequence
from enum import Enum
from os import PathLike
from typing import Self, TypeAlias

MapDictValue: TypeAlias = bool | int | float | str
PathLikeStr: TypeAlias = str | PathLike[str]

MAX_MAP_COMPRESSED_SIZE: int
MAX_MAP_UNCOMPRESSED_SIZE: int
MAX_MAP_AMPLIFICATION_RATIO: int
MAX_MAP_AMPLIFICATION_FLOOR: int
MAX_MAP_CHUNK_DEPTH: int
MAX_MAP_TOC_ENTRIES: int
MAX_MAP_TOC_ID: int
SCRIPT_PARAM_COORD3D: int
MAX_BLEND_TEXTURE_CLASSES: int

class MapError(ValueError): ...
class MapParseError(MapError): ...
class MapIoError(MapError): ...
class MapSecurityError(MapError): ...
class MapValidationError(MapError): ...

class MapDictValueType(Enum):
    Bool = ...
    Int = ...
    Real = ...
    AsciiString = ...
    UnicodeString = ...

class MapProfile(Enum):
    Bfme2 = ...
    Bfme1 = ...

class TocEntry:
    id: int
    name: str
    def __init__(self, id: int = 0, name: str = "") -> None: ...

class MapDictEntry:
    key_id: int
    key_name: str
    type: MapDictValueType
    value: MapDictValue
    def __init__(
        self,
        key_name: str = "",
        type: MapDictValueType = ...,
        value: MapDictValue = False,
        key_id: int = 0,
    ) -> None: ...

class MapChunk:
    id: int
    name: str
    version: int
    is_container: bool
    children: list[MapChunk]
    def __init__(
        self,
        name: str = "",
        version: int = 0,
        data: Buffer | None = None,
        children: Sequence[MapChunk] = ...,
        is_container: bool = False,
        id: int = 0,
    ) -> None: ...
    @property
    def offset(self) -> int: ...
    @property
    def data_size(self) -> int: ...
    @property
    def data(self) -> bytes: ...
    @data.setter
    def data(self, value: Buffer) -> None: ...

class MapReferenceSet:
    objects: list[str]
    audio_events: list[str]
    upgrades: list[str]
    sciences: list[str]
    special_powers: list[str]
    terrain_textures: list[str]
    string_keys: list[str]
    waypoint_names: list[str]
    object_names: list[str]
    original_owners: list[str]
    def __init__(self) -> None: ...

class MapPoint3D:
    x: float
    y: float
    z: float
    def __init__(self, x: float = 0.0, y: float = 0.0, z: float = 0.0) -> None: ...

class MapObject:
    x: float
    y: float
    z: float
    angle: float
    road_options: int
    type_name: str
    properties: list[MapDictEntry]
    chunk_version: int
    def __init__(
        self,
        type_name: str = "",
        x: float = 0.0,
        y: float = 0.0,
        z: float = 0.0,
        angle: float = 0.0,
        road_options: int = 0,
        properties: Sequence[MapDictEntry] = ...,
        chunk_version: int = 3,
    ) -> None: ...

class MapBuildListItem:
    building_name: str
    template_name: str
    x: float
    y: float
    z: float
    angle: float
    initially_built: bool
    num_rebuilds: int
    script_name: str
    health: int
    flags: list[int]
    def __init__(self) -> None: ...

class MapSide:
    properties: list[MapDictEntry]
    build_list: list[MapBuildListItem]
    def __init__(
        self,
        properties: Sequence[MapDictEntry] = ...,
        build_list: Sequence[MapBuildListItem] = ...,
    ) -> None: ...

class MapSidesList:
    lead_byte: int
    sides: list[MapSide]
    def __init__(
        self,
        sides: Sequence[MapSide] = ...,
        lead_byte: int = 1,
    ) -> None: ...

class MapTeam:
    properties: list[MapDictEntry]
    def __init__(self, properties: Sequence[MapDictEntry] = ...) -> None: ...

class MapBuildListEntry:
    faction_name: str
    faction_key_id: int
    items: list[MapBuildListItem]
    def __init__(
        self,
        faction_name: str = "",
        items: Sequence[MapBuildListItem] = ...,
        faction_key_id: int = 0,
    ) -> None: ...

class MapTriggerPolygon:
    name: str
    layer: str
    id: int
    is_water: bool
    is_river: bool
    river_start: int
    flags: int
    water_textures: list[str]
    water_unknown: int
    water_color: int
    water_uv_scroll_x: float
    water_uv_scroll_y: float
    water_alpha: float
    points: list[MapPoint3D]
    def __init__(self) -> None: ...

class MapWaypoint:
    id: int
    name: str
    x: float
    y: float
    z: float
    path_label1: str
    path_label2: str
    path_label3: str
    type_option: int
    def __init__(self) -> None: ...

class MapWaypointLink:
    start_id: int
    end_id: int
    def __init__(self, start_id: int = 0, end_id: int = 0) -> None: ...

class MapMPPositionInfo:
    is_human: bool
    is_computer: bool
    load_ai_script: bool
    team: int
    extra: int
    def __init__(
        self,
        is_human: bool = True,
        is_computer: bool = True,
        load_ai_script: bool = True,
        team: int = -1,
        extra: int = 0,
    ) -> None: ...

class MapSkyboxSettings:
    params: list[float]
    name: str
    def __init__(self) -> None: ...

class MapEnvironmentData:
    water_level: float
    cloud_speed: float
    flags: int
    macro_texture: str
    cloud_texture: str
    def __init__(self) -> None: ...

class MapGlobalLighting:
    version: int
    time_of_day: int
    light_floats: list[float]
    shadow_color: int
    v8_tail: list[float]
    def __init__(self) -> None: ...

class MapScriptParam:
    param_type: int
    int_value: int
    real_value: float
    string_value: str
    coord_x: float
    coord_y: float
    coord_z: float
    def __init__(
        self,
        param_type: int = 0,
        int_value: int = 0,
        real_value: float = 0.0,
        string_value: str = "",
        coord_x: float = 0.0,
        coord_y: float = 0.0,
        coord_z: float = 0.0,
    ) -> None: ...
    @property
    def is_coord3d(self) -> bool: ...

class MapCondition:
    version: int
    opcode: int
    name: str
    params: list[MapScriptParam]
    v6_enabled: int
    is_inverted: int
    name_key_id: int
    def __init__(self) -> None: ...

class MapAction:
    version: int
    opcode: int
    name: str
    params: list[MapScriptParam]
    v3_enabled: int
    name_key_id: int
    def __init__(self) -> None: ...

class MapScript:
    version: int
    name: str
    comment: str
    condition_comment: str
    action_comment: str
    is_active: bool
    is_one_shot: bool
    easy: bool
    normal: bool
    hard: bool
    is_subroutine: bool
    delay_eval_seconds: int
    v4_flags: int
    v4_b1: int
    v4_b2: int
    v4_b3: int
    v4_target: str
    v4_scope: str
    or_conditions: list[list[MapCondition]]
    actions: list[MapAction]
    false_actions: list[MapAction]
    def __init__(self) -> None: ...
    def disassemble(self, indent: int = 0) -> str: ...

class MapScriptGroup:
    version: int
    name: str
    is_active: bool
    is_subroutine: bool
    scripts: list[MapScript]
    groups: list[MapScriptGroup]
    child_order: list[int]
    def __init__(self) -> None: ...

class MapScriptList:
    version: int
    scripts: list[MapScript]
    groups: list[MapScriptGroup]
    child_order: list[int]
    def __init__(self) -> None: ...

class MapBorderRect:
    x: int
    y: int
    def __init__(self, x: int = 0, y: int = 0) -> None: ...

class MapHeightData:
    version: int
    width: int
    height: int
    border_size: int
    borders: list[MapBorderRect]
    elevation_count: int
    is_16bit: bool
    elevations: list[int]
    def __init__(self) -> None: ...
    @property
    def area_cells(self) -> int: ...
    @property
    def bytes_per_sample(self) -> int: ...
    @property
    def playable_width(self) -> int: ...
    @property
    def playable_height(self) -> int: ...
    def is_in_border(self, x: int, y: int) -> bool: ...
    def elevation_at(self, x: int, y: int) -> int: ...
    def min_elevation(self) -> int: ...
    def max_elevation(self) -> int: ...
    def to_grayscale_u8(self, normalize: bool = True, flip_y: bool = True) -> bytes: ...
    def to_rgba_u8(self, normalize: bool = True, flip_y: bool = True) -> bytes: ...

class MapTextureClass:
    first_tile: int
    num_tiles: int
    tile_width: int
    unknown: int
    name: str
    def __init__(self) -> None: ...

class MapBlendTileData:
    version: int
    width: int
    height: int
    cell_count: int
    tile_indices: list[int]
    blend_tile_indices: list[int]
    single_edge_blend_indices: list[int]
    cliff_info_indices: list[int]
    num_bitmap_tiles: int
    num_blended_tiles: int
    num_cliff_info: int
    texture_classes: list[MapTextureClass]
    def __init__(self) -> None: ...
    @property
    def extra_byte_planes(self) -> list[bytes]: ...
    @property
    def bitfields(self) -> list[bytes]: ...
    @property
    def raw_tail(self) -> bytes: ...
    @raw_tail.setter
    def raw_tail(self, value: Buffer) -> None: ...
    def raw_tile_index_at(self, x: int, y: int) -> int: ...
    def bitmap_tile_index_at(self, x: int, y: int) -> int: ...
    def cliff_info_at(self, x: int, y: int) -> int: ...
    def texture_class_index_for_tile(self, raw_tile_index: int) -> int | None: ...
    def texture_class_index_at(self, x: int, y: int) -> int | None: ...
    def texture_name_at(self, x: int, y: int) -> str: ...
    def bitfield_mask(self, plane_index: int) -> bytes: ...
    def cliff_mask(self) -> bytes: ...
    def passability_mask(self) -> bytes: ...
    def to_minimap_rgba_u8(
        self, heightmap: MapHeightData | None = None, flip_y: bool = True
    ) -> bytes: ...

class MapFile:
    @staticmethod
    def from_file(
        file_path: PathLikeStr,
        *,
        max_bytes: int | None = None,
    ) -> MapFile: ...
    @staticmethod
    def from_bytes(
        raw_bytes: Buffer,
        *,
        max_bytes: int | None = None,
    ) -> MapFile: ...
    @property
    def was_compressed(self) -> bool: ...
    @property
    def compressed_size(self) -> int: ...
    @property
    def uncompressed_size(self) -> int: ...
    @property
    def raw_ckmp_bytes(self) -> bytes: ...
    @property
    def toc(self) -> list[TocEntry]: ...
    @property
    def toc_map(self) -> dict[int, str]: ...
    @property
    def name_to_id(self) -> dict[str, int]: ...
    @property
    def chunks(self) -> list[MapChunk]: ...
    @chunks.setter
    def chunks(self, new_chunks: Sequence[MapChunk]) -> None: ...
    def find_chunk(self, chunk_name: str) -> MapChunk | None: ...
    def ensure_toc_entry(self, name: str) -> int: ...
    def encode_dict_entries(self, entries: Sequence[MapDictEntry]) -> bytes: ...
    def serialize_ckmp(self) -> bytes: ...
    def to_bytes(self, compressed: bool = False) -> bytes: ...
    def world_info(self) -> list[MapDictEntry]: ...
    def set_world_info(self, entries: Sequence[MapDictEntry]) -> None: ...
    def objects(self) -> list[MapObject]: ...
    def set_objects(self, objects: Sequence[MapObject]) -> None: ...
    def sides_list(self) -> MapSidesList | None: ...
    def set_sides_list(self, sides_list: MapSidesList) -> None: ...
    def teams(self) -> list[MapTeam]: ...
    def set_teams(self, teams: Sequence[MapTeam]) -> None: ...
    def build_lists(self) -> list[MapBuildListEntry]: ...
    def set_build_lists(self, build_lists: Sequence[MapBuildListEntry]) -> None: ...
    def triggers(self) -> list[MapTriggerPolygon]: ...
    def trigger_areas(self) -> list[MapTriggerPolygon]: ...
    def set_trigger_areas(self, triggers: Sequence[MapTriggerPolygon]) -> None: ...
    def polygon_triggers(self) -> list[MapTriggerPolygon]: ...
    def set_polygon_triggers(self, triggers: Sequence[MapTriggerPolygon]) -> None: ...
    def waypoints(self) -> list[MapWaypoint]: ...
    def waypoint_links(self) -> list[MapWaypointLink]: ...
    def set_waypoint_links(self, links: Sequence[MapWaypointLink]) -> None: ...
    def mp_positions(self) -> list[MapMPPositionInfo]: ...
    def set_mp_positions(self, positions: Sequence[MapMPPositionInfo]) -> None: ...
    def skybox_settings(self) -> MapSkyboxSettings | None: ...
    def set_skybox_settings(self, skybox: MapSkyboxSettings) -> None: ...
    def environment_data(self) -> MapEnvironmentData | None: ...
    def set_environment_data(self, env: MapEnvironmentData) -> None: ...
    def global_lighting(self) -> MapGlobalLighting | None: ...
    def set_global_lighting(self, lighting: MapGlobalLighting) -> None: ...
    def player_scripts(self) -> list[MapScriptList]: ...
    def set_player_scripts(
        self,
        script_lists: Sequence[MapScriptList],
        list_chunk_version: int | None = None,
    ) -> None: ...
    def heightmap(self) -> MapHeightData | None: ...
    def blend_tile_data(self) -> MapBlendTileData | None: ...

class MapBuilder:
    def __init__(
        self,
        width: int,
        height: int,
        border: int = 16,
        profile: MapProfile = ...,
    ) -> None: ...
    @property
    def width(self) -> int: ...
    @property
    def height(self) -> int: ...
    @property
    def border(self) -> int: ...
    @property
    def profile(self) -> MapProfile: ...
    def set_name(self, name: str) -> Self: ...
    def set_description(self, description: str) -> Self: ...
    def set_world_info(self, entries: Sequence[MapDictEntry]) -> Self: ...
    def set_flat_elevation(self, elevation: int) -> Self: ...
    def set_elevations(self, elevations: Sequence[int]) -> Self: ...
    def set_terrain_textures(self, texture_names: Sequence[str]) -> Self: ...
    def set_tile_indices(self, tile_indices: Sequence[int]) -> Self: ...
    def add_player_start(
        self,
        player_index: int,
        x: float,
        y: float,
        z: float = 0.0,
    ) -> Self: ...
    def add_object(self, obj: MapObject) -> Self: ...
    def add_side(self, side: MapSide) -> Self: ...
    def add_team(self, team: MapTeam) -> Self: ...
    def add_trigger(self, trigger: MapTriggerPolygon) -> Self: ...
    def add_waypoint_link(self, start_id: int, end_id: int) -> Self: ...
    def set_scripts(self, script_lists: Sequence[MapScriptList]) -> Self: ...
    def set_build_lists(self, build_lists: Sequence[MapBuildListEntry]) -> Self: ...
    def set_environment(self, env: MapEnvironmentData) -> Self: ...
    def set_skybox(self, skybox: MapSkyboxSettings) -> Self: ...
    def set_global_lighting(self, lighting: MapGlobalLighting) -> Self: ...
    def build(self) -> MapFile: ...
    def build_bytes(self, compressed: bool = False) -> bytes: ...

def is_ear_compressed(data: Buffer) -> bool: ...
def decompress_refpack(
    data: Buffer,
    *,
    max_bytes: int | None = None,
) -> bytes: ...
def compress_refpack(data: Buffer) -> bytes: ...
def extract_map_references(
    source: PathLikeStr | Buffer,
    *,
    include_terrain: bool = True,
    max_bytes: int | None = None,
) -> MapReferenceSet: ...
def decode_dict(
    payload: Buffer,
    toc_map: dict[int, str],
    offset: int = 0,
) -> list[MapDictEntry] | None: ...
def disassemble_script(script: MapScript, indent: int = 0) -> str: ...
def disassemble_scripts(script_lists: Sequence[MapScriptList]) -> str: ...
def decode_heightmap(map_file: MapFile) -> MapHeightData | None: ...
def decode_blend_tile_data(map_file: MapFile) -> MapBlendTileData | None: ...
