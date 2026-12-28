"""
@file tests/python/map/test_map_api.py
@brief Integration tests for lotm.map and lotm._core.map Python bindings, builder, terrain, and diagnostics.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lotm import map as lotm_map
from lotm._core import map as core_map
from lotm.map import (
    MAX_MAP_UNCOMPRESSED_SIZE,
    SCRIPT_PARAM_COORD3D,
    MapAction,
    MapBuilder,
    MapBuildListEntry,
    MapBuildListItem,
    MapChunk,
    MapCondition,
    MapDictEntry,
    MapDictValueType,
    MapEnvironmentData,
    MapError,
    MapFile,
    MapGlobalLighting,
    MapIoError,
    MapMPPositionInfo,
    MapObject,
    MapParseError,
    MapPoint3D,
    MapProfile,
    MapScript,
    MapScriptGroup,
    MapScriptList,
    MapScriptParam,
    MapSecurityError,
    MapSide,
    MapSidesList,
    MapSkyboxSettings,
    MapTeam,
    MapTriggerPolygon,
    MapValidationError,
    MapWaypointLink,
    TocEntry,
    compress_map,
    compress_refpack,
    create_map_builder,
    decode_blend_tile_data,
    decode_dict,
    decode_heightmap,
    decompress_map,
    decompress_refpack,
    disassemble_script,
    disassemble_scripts,
    export_heightmap,
    export_minimap,
    extract_map_references,
    inspect_map,
    is_ear_compressed,
    open_map,
    save_map,
    scan_maps,
)
from lotm.map.parser import _read_source_bytes


def _make_sample_scripts() -> list[MapScriptList]:
    """Create a synthetic ScriptList exercising nested groups, COORD3D, and FALSE actions."""
    cond_true = MapCondition()
    cond_true.version = 6
    cond_true.opcode = 3
    cond_true.name = "CONDITION_TRUE"

    cond_flag = MapCondition()
    cond_flag.version = 6
    cond_flag.opcode = 4
    cond_flag.name = "FLAG"
    cond_flag.is_inverted = 1
    cond_flag.params = [MapScriptParam(param_type=5, string_value="IntroDone")]

    act_radar = MapAction()
    act_radar.version = 3
    act_radar.opcode = 90
    act_radar.name = "RADAR_CREATE_EVENT"
    act_radar.params = [
        MapScriptParam(
            param_type=SCRIPT_PARAM_COORD3D,
            coord_x=10.0,
            coord_y=20.0,
            coord_z=30.0,
        ),
        MapScriptParam(param_type=15, string_value="MordorTroll"),
    ]

    act_audio = MapAction()
    act_audio.version = 3
    act_audio.opcode = 42
    act_audio.name = "PLAY_SOUND_EFFECT"
    act_audio.params = [
        MapScriptParam(param_type=12, string_value="HornOfGondor"),
        MapScriptParam(param_type=25, string_value="SCRIPT:IntroLine"),
    ]

    script = MapScript()
    script.version = 4
    script.name = "IntroScript"
    script.comment = "Synthetic intro"
    script.or_conditions = [[cond_true, cond_flag]]
    script.actions = [act_radar]
    script.false_actions = [act_audio]

    nested_group = MapScriptGroup()
    nested_group.name = "InnerGroup"
    nested_group.scripts = [script]

    outer_group = MapScriptGroup()
    outer_group.name = "OuterGroup"
    outer_group.groups = [nested_group]

    sl = MapScriptList()
    sl.groups = [outer_group]
    return [sl]


def test_exception_hierarchy_and_constants() -> None:
    """Verify lotm.map exception inheritance and exported format limit constants."""
    assert issubclass(MapError, ValueError)
    assert issubclass(MapParseError, MapError)
    assert issubclass(MapIoError, MapError)
    assert issubclass(MapSecurityError, MapError)
    assert issubclass(MapValidationError, MapError)
    assert lotm_map.MAX_MAP_AMPLIFICATION_RATIO == 64
    assert lotm_map.MAX_MAP_AMPLIFICATION_FLOOR == 16 * 1024 * 1024
    assert lotm_map.MAX_MAP_TOC_ID == 0x00FFFFFF
    assert MAX_MAP_UNCOMPRESSED_SIZE == 256 * 1024 * 1024


def test_open_save_handle_free_and_max_bytes(tmp_path: Path) -> None:
    """Verify handle-free open_map(), atomic save_map(), and max_bytes validation."""
    raw_ear = (
        MapBuilder(12, 10, 1)
        .set_name("Osgiliath")
        .set_description("Skirmish")
        .build_bytes(compressed=True)
    )
    map_path = tmp_path / "gdańsk" / "osgiliath.map"
    written = save_map(open_map(raw_ear), map_path, compressed=True)
    assert written == map_path
    assert map_path.is_file()

    mf = open_map(map_path)
    assert mf.was_compressed
    assert mf.uncompressed_size > 0
    assert mf.compressed_size == len(raw_ear)
    assert mf.raw_ckmp_bytes[:4] == b"CkMp"
    assert "MapFile" in repr(mf)

    # Handle-free contract: source file must be removable while MapFile remains alive
    map_path.unlink()
    assert not map_path.exists()
    assert mf.serialize_ckmp()[:4] == b"CkMp"

    # Re-save uncompressed and test validation/error paths
    raw_path = save_map(mf, tmp_path / "plain.map", compressed=False)
    assert not open_map(raw_path).was_compressed

    with pytest.raises(MapIoError):
        open_map(tmp_path / "missing.map")
    with pytest.raises(MapSecurityError):
        open_map(raw_path, max_bytes=16)
    with pytest.raises(MapSecurityError):
        open_map(raw_ear, max_bytes=16)
    with pytest.raises(ValueError, match="between 1 and"):
        open_map(raw_path, max_bytes=0)
    with pytest.raises(ValueError, match="between 1 and"):
        open_map(raw_path, max_bytes=MAX_MAP_UNCOMPRESSED_SIZE + 1)
    with pytest.raises(TypeError, match="integer or None"):
        open_map(raw_path, max_bytes=True)
    for bad_bool in (True, False):
        with pytest.raises(TypeError, match="integer or None"):
            core_map.MapFile.from_file(raw_path, max_bytes=bad_bool)
        with pytest.raises(TypeError, match="integer or None"):
            core_map.MapFile.from_bytes(raw_ear, max_bytes=bad_bool)
        with pytest.raises(TypeError, match="integer or None"):
            core_map.decompress_refpack(raw_ear, max_bytes=bad_bool)
        with pytest.raises(TypeError, match="integer or None"):
            core_map.extract_map_references(raw_ear, max_bytes=bad_bool)
    with pytest.raises(ValueError, match="Unsafe output path"):
        save_map(mf, tmp_path / "bad.map:ads")
    with pytest.raises(ValueError, match="Unsafe output path"):
        save_map(mf, tmp_path / "dir:ads" / "ok.map")
    with pytest.raises(ValueError, match="Unsafe output path"):
        save_map(mf, "C:relative.map")
    with pytest.raises(ValueError, match="Unsafe output path"):
        save_map(mf, "bad\x00.map")


def test_refpack_compress_decompress_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify RefPack codecs, idempotent compress_map(), and buffer validation."""
    raw_ckmp = MapBuilder(8, 8, 1).build_bytes(compressed=False)
    assert not is_ear_compressed(raw_ckmp)

    ear = compress_refpack(raw_ckmp)
    assert is_ear_compressed(ear)
    assert decompress_refpack(ear) == raw_ckmp
    assert decompress_refpack(ear, max_bytes=len(raw_ckmp)) == raw_ckmp

    with pytest.raises(ValueError, match="between 1 and"):
        decompress_refpack(ear, max_bytes=0)
    with pytest.raises(MapSecurityError):
        decompress_refpack(ear, max_bytes=8)

    map_path = tmp_path / "sample.map"
    map_path.write_bytes(ear)
    assert decompress_map(map_path) == raw_ckmp
    assert decompress_map(bytearray(raw_ckmp)) == raw_ckmp

    # compress_map on already-compressed input must not double-wrap EAR\0
    recompressed = compress_map(ear)
    assert is_ear_compressed(recompressed)
    assert decompress_map(recompressed) == raw_ckmp

    with pytest.raises(MapParseError, match="CkMp"):
        decompress_map(b"NOT_A_MAP_DATA")
    with pytest.raises(MapIoError):
        decompress_map(tmp_path / "missing.map")
    with pytest.raises(MapSecurityError):
        decompress_map(map_path, max_bytes=4)
    with pytest.raises(MapSecurityError):
        decompress_map(raw_ckmp, max_bytes=8)

    strided = memoryview(bytearray(raw_ckmp))[::2]
    with pytest.raises(ValueError, match="C-contiguous"):
        decompress_map(strided)

    real_open = Path.open

    def _boom_open(self: Path, *args: object, **kwargs: object) -> object:
        raise OSError("unreadable map")

    monkeypatch.setattr(Path, "open", _boom_open)
    with pytest.raises(MapIoError, match="Cannot read map file"):
        decompress_map(map_path)
    monkeypatch.setattr(Path, "open", real_open)

    # _read_source_bytes rejects non-regular files and growing-file over-reads in one handle open
    import stat

    monkeypatch.setattr(stat, "S_ISREG", lambda _mode: False)
    with pytest.raises(MapIoError, match="not a regular file"):
        _read_source_bytes(map_path)
    monkeypatch.undo()

    with pytest.raises(MapSecurityError, match="exceeds maximum limit"):
        _read_source_bytes(map_path, max_bytes=1)
    with pytest.raises(MapSecurityError, match="Map buffer size"):
        _read_source_bytes(bytearray(b"0123456789"), max_bytes=4)


def test_dict_chunk_world_script_roundtrip_and_builder() -> None:
    """Verify Dict coercion, world/script mutations, disassembly, and BFME1/BFME2 profiles."""
    toc_entry = TocEntry(id=1, name="WorldInfo")
    assert "TocEntry" in repr(toc_entry)

    # Real accepts Python int via coercion in both constructor and setter (bind_map.cpp)
    real_entry = MapDictEntry(
        key_name="cameraMaxHeight",
        type=MapDictValueType.Real,
        value=500,
    )
    assert real_entry.value == pytest.approx(500.0)
    real_entry.value = 750
    assert real_entry.value == pytest.approx(750.0)
    assert "MapDictEntry" in repr(real_entry)

    chunk = MapChunk(name="CustomModChunk", version=2, data=b"\x01\x02")
    assert chunk.data_size == 2
    assert chunk.data == b"\x01\x02"
    chunk.data = b"\x03\x04\x05"
    assert chunk.data_size == 3
    assert "MapChunk" in repr(chunk)

    scripts = _make_sample_scripts()
    side_item = MapBuildListItem()
    side_item.building_name = "Hall_1"
    side_item.template_name = "GondorBarracks"
    side_item.initially_built = True
    side_item.flags = [1, 0, 0, 0, 0]

    side = MapSide(
        properties=[
            MapDictEntry("playerName", MapDictValueType.AsciiString, "PlyrGondor"),
            MapDictEntry(
                "playerDisplayName", MapDictValueType.UnicodeString, "Gdańsk 🗡"
            ),
            MapDictEntry("playerIsHuman", MapDictValueType.Bool, True),
        ],
        build_list=[side_item],
    )
    team = MapTeam(
        properties=[
            MapDictEntry("teamName", MapDictValueType.AsciiString, "teamPlyrGondor"),
            MapDictEntry("teamUnitType1", MapDictValueType.AsciiString, "GondorKnight"),
        ]
    )
    trigger = MapTriggerPolygon()
    trigger.name = "GateZone"
    trigger.id = 1
    trigger.points = [
        MapPoint3D(1.0, 2.0, 3.0),
        MapPoint3D(4.0, 2.0, 3.0),
        MapPoint3D(4.0, 5.0, 3.0),
    ]
    assert "MapPoint3D" in repr(trigger.points[0])
    assert "MapTriggerPolygon" in repr(trigger)

    env = MapEnvironmentData()
    env.macro_texture = "Macro.tga"
    env.cloud_texture = "Cloud.tga"

    gl_v8 = MapGlobalLighting()
    gl_v8.version = 8
    gl_v8.light_floats = [0.25] * 335

    with pytest.raises(TypeError, match="MapProfile or str"):
        create_map_builder(8, 8, profile=123)  # type: ignore[arg-type]

    builder = create_map_builder(12, 12, border=1, profile=" bfme2 ")  # type: ignore[arg-type]
    assert builder.width == 12
    assert builder.height == 12
    assert builder.border == 1
    assert builder.profile == MapProfile.Bfme2

    mf = (
        builder.set_name("Minas Tirith")
        .set_description("Defense")
        .set_flat_elevation(200)
        .set_elevations([200 + i for i in range(144)])
        .set_terrain_textures(["GrassShire01", "CliffErebor01"])
        .set_tile_indices([0] * 144)
        .add_player_start(1, 10.0, 10.0)
        .add_object(MapObject(type_name="GondorBattleTower", x=50.0, y=50.0))
        .add_side(side)
        .add_team(team)
        .add_trigger(trigger)
        .add_waypoint_link(1, 2)
        .set_scripts(scripts)
        .set_environment(env)
        .set_global_lighting(gl_v8)
        .build()
    )

    assert mf.find_chunk("PostEffectsChunk") is not None
    assert mf.find_chunk("SkyboxSettings") is None
    assert mf.find_chunk("Missing") is None

    # Dict roundtrip via MapFile.encode_dict_entries + decode_dict
    new_id = mf.ensure_toc_entry("customFlag")
    assert new_id == mf.name_to_id["customFlag"]
    dict_bytes = mf.encode_dict_entries(
        [MapDictEntry("customFlag", MapDictValueType.Int, 77)]
    )
    decoded_dict = decode_dict(dict_bytes, mf.toc_map)
    assert decoded_dict is not None
    assert decoded_dict[0].value == 77

    # World mutators and getters
    mf.set_world_info(
        [MapDictEntry("mapName", MapDictValueType.AsciiString, "Minas Tirith v2")]
    )
    assert mf.world_info()[0].value == "Minas Tirith v2"
    assert len(mf.objects()) == 2
    assert len(mf.waypoints()) == 1
    assert "MapWaypoint" in repr(mf.waypoints()[0])
    assert "MapObject" in repr(mf.objects()[0])

    sides_out = mf.sides_list()
    assert sides_out is not None
    assert len(sides_out.sides) == 1
    mf.set_sides_list(MapSidesList(sides=sides_out.sides, lead_byte=0))
    sides_check = mf.sides_list()
    assert sides_check is not None
    assert sides_check.lead_byte == 0

    assert len(mf.teams()) == 1
    mf.set_teams(mf.teams())

    bl_entry = MapBuildListEntry(faction_name="Gondor", items=[side_item])
    mf.set_build_lists([bl_entry])
    assert mf.build_lists()[0].faction_name == "Gondor"

    assert len(mf.triggers()) == 1
    assert len(mf.trigger_areas()) == 1
    mf.set_trigger_areas([trigger])

    assert len(mf.waypoint_links()) == 1
    mf.set_waypoint_links([MapWaypointLink(1, 3)])
    assert mf.waypoint_links()[0].end_id == 3

    mf.set_mp_positions([MapMPPositionInfo(is_human=True, is_computer=False, team=0)])
    assert len(mf.mp_positions()) == 1

    mf.set_environment_data(env)
    env_out = mf.environment_data()
    assert env_out is not None
    assert env_out.macro_texture == "Macro.tga"

    mf.set_global_lighting(gl_v8)
    gl_out = mf.global_lighting()
    assert gl_out is not None
    assert gl_out.version == 8

    # Scripts and disassembly
    decoded_scripts = mf.player_scripts()
    assert len(decoded_scripts) == 1
    assert "MapScriptList" in repr(decoded_scripts[0])
    assert "MapScriptGroup" in repr(decoded_scripts[0].groups[0])
    single_script = decoded_scripts[0].groups[0].groups[0].scripts[0]
    assert "MapScript" in repr(single_script)
    assert single_script.actions[0].params[0].is_coord3d
    assert "RADAR_CREATE_EVENT" in single_script.disassemble(indent=2)
    assert "RADAR_CREATE_EVENT" in disassemble_script(single_script)
    assert "OuterGroup" in disassemble_scripts(decoded_scripts)

    # Fast-path reference extraction
    refs = extract_map_references(mf.to_bytes(compressed=True), include_terrain=True)
    assert "MapReferenceSet" in repr(refs)
    assert "GondorBattleTower" in refs.objects
    assert "GondorBarracks" in refs.objects
    assert "GondorKnight" in refs.objects
    assert "MordorTroll" in refs.objects
    assert "HornOfGondor" in refs.audio_events
    assert "SCRIPT:IntroLine" in refs.string_keys
    assert "GrassShire01" in refs.terrain_textures
    assert (
        extract_map_references(mf.to_bytes(), include_terrain=False).terrain_textures
        == []
    )

    # BFME1 profile
    bfme1_builder = create_map_builder(10, 10, border=1, profile="bfme1")
    assert bfme1_builder.profile == MapProfile.Bfme1
    assert create_map_builder(10, 10, border=1, profile=MapProfile.Bfme1).profile == (
        MapProfile.Bfme1
    )
    sky = MapSkyboxSettings()
    sky.name = "MoriaSky"
    bfme1_mf = bfme1_builder.add_trigger(trigger).set_skybox(sky).build()
    assert bfme1_mf.find_chunk("SkyboxSettings") is not None
    assert bfme1_mf.find_chunk("PostEffectsChunk") is None
    assert len(bfme1_mf.polygon_triggers()) == 1
    bfme1_mf.set_polygon_triggers([trigger])
    bfme1_mf.set_skybox_settings(sky)
    sky_out = bfme1_mf.skybox_settings()
    assert sky_out is not None
    assert sky_out.name == "MoriaSky"

    with pytest.raises(ValueError, match="Unsupported map profile"):
        create_map_builder(8, 8, border=1, profile="rotwk")  # type: ignore[arg-type]

    # MapBuilder validation: mismatched script lists / build lists raise MapValidationError
    mismatch_scripts = (
        MapBuilder(8, 8, 1)
        .add_side(side)
        .set_scripts([MapScriptList(), MapScriptList()])
    )
    with pytest.raises(MapValidationError):
        mismatch_scripts.build()

    explicit_bl = MapBuildListEntry(faction_name="Gondor", items=[side_item])
    mismatch_bl = (
        MapBuilder(8, 8, 1).add_side(side).add_side(side).set_build_lists([explicit_bl])
    )
    with pytest.raises(MapValidationError):
        mismatch_bl.build()

    side_with_faction = MapSide(
        properties=[
            MapDictEntry("playerName", MapDictValueType.AsciiString, "PlyrMen"),
            MapDictEntry("playerFaction", MapDictValueType.AsciiString, "FactionMen"),
        ],
        build_list=[side_item],
    )
    derived_mf = (
        MapBuilder(8, 8, 1)
        .add_side(side_with_faction)
        .set_scripts([MapScriptList()])
        .build()
    )
    assert derived_mf.build_lists()[0].faction_name == "Men"

    explicit_mf = (
        MapBuilder(8, 8, 1)
        .add_side(side_with_faction)
        .set_scripts([MapScriptList()])
        .set_build_lists([explicit_bl])
        .build()
    )
    assert explicit_mf.build_lists()[0].faction_name == "Gondor"


def test_terrain_bindings_and_exporter_integration(tmp_path: Path) -> None:
    """Verify HeightMapData, BlendTileData, minimap rendering, and PNG/TGA export."""
    mf = (
        MapBuilder(10, 8, 1)
        .set_terrain_textures(["GrassShire01", "CliffErebor01"])
        .set_elevations([100 + i * 20 for i in range(80)])
        .build()
    )
    hm = mf.heightmap()
    assert hm is not None
    hm_decoded = decode_heightmap(mf)
    assert hm_decoded is not None
    assert hm.width == hm_decoded.width
    assert hm.height == hm_decoded.height
    assert hm.area_cells == 80
    assert hm.bytes_per_sample == 2
    assert hm.playable_width == 8
    assert hm.playable_height == 6
    assert hm.is_in_border(0, 0)
    assert not hm.is_in_border(1, 1)
    assert hm.elevation_at(0, 0) == 100
    assert hm.min_elevation() == 100
    assert hm.max_elevation() == 100 + 79 * 20
    assert "MapHeightData" in repr(hm)

    gray = hm.to_grayscale_u8(normalize=True)
    hm_rgba = hm.to_rgba_u8(normalize=True)
    assert len(gray) == 80
    assert len(hm_rgba) == 320

    bt = mf.blend_tile_data()
    assert bt is not None
    assert decode_blend_tile_data(mf) is not None
    assert "MapBlendTileData" in repr(bt)
    assert "MapTextureClass" in repr(bt.texture_classes[0])
    assert bt.raw_tile_index_at(0, 0) == 0
    assert bt.bitmap_tile_index_at(0, 0) == 0
    assert bt.cliff_info_at(0, 0) == 0
    assert bt.texture_class_index_for_tile(0) == 0
    assert bt.texture_class_index_at(0, 0) == 0
    assert bt.texture_name_at(0, 0) == "GrassShire01"
    assert len(bt.extra_byte_planes) == 7
    assert len(bt.bitfields) == 6
    assert len(bt.bitfield_mask(0)) == 80
    assert len(bt.cliff_mask()) == 80
    assert len(bt.passability_mask()) == 80
    assert len(bt.raw_tail) == 8
    bt.raw_tail = b"\x00" * 8

    minimap_rgba = bt.to_minimap_rgba_u8(hm)
    assert len(minimap_rgba) == 320

    hm_png = export_heightmap(gray, hm.width, hm.height, tmp_path / "hm.png")
    mini_tga = export_minimap(minimap_rgba, bt.width, bt.height, tmp_path / "mini.tga")
    assert hm_png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(mini_tga.read_bytes()) == 18 + 320


def test_diagnostics_inspect_and_scan(tmp_path: Path) -> None:
    """Verify inspect_map(), scan_maps(), and per-chunk error reporting branches."""
    valid_bytes = (
        MapBuilder(8, 8, 1)
        .set_scripts([*_make_sample_scripts(), MapScriptList(), MapScriptList()])
        .build_bytes(True)
    )
    sub_dir = tmp_path / "nested"
    sub_dir.mkdir()
    valid_path = tmp_path / "valid.map"
    valid_path.write_bytes(valid_bytes)
    bad_path = sub_dir / "corrupt.map"
    bad_path.write_bytes(b"BAD_MAP")
    (tmp_path / "readme.txt").write_text("ignore", encoding="utf-8")

    rep_ok = inspect_map(valid_bytes)
    assert rep_ok.valid
    assert rep_ok.path == "<memory>"
    assert rep_ok.width == 8
    assert rep_ok.height == 8
    assert rep_ok.script_count == 1
    assert rep_ok.texture_count == 1

    rep_bad = inspect_map(bad_path)
    assert not rep_bad.valid
    assert rep_bad.top_chunk_count == 0
    assert rep_bad.errors

    assert len(scan_maps(valid_path)) == 1
    assert len(scan_maps(tmp_path, recursive=False)) == 1
    assert len(scan_maps(tmp_path, recursive=True)) == 2
    with pytest.raises(FileNotFoundError):
        scan_maps(tmp_path / "does_not_exist")

    # Cover _is_waypoint_object property branches (waypointName str, waypointID int, non-waypoint)
    wp_map = (
        MapBuilder(8, 8, 1)
        .add_object(
            MapObject(
                type_name="CustomMarkerA",
                properties=[
                    MapDictEntry("waypointName", MapDictValueType.AsciiString, "WP_A")
                ],
            )
        )
        .add_object(
            MapObject(
                type_name="CustomMarkerB",
                properties=[MapDictEntry("waypointID", MapDictValueType.Int, 7)],
            )
        )
        .add_object(
            MapObject(
                type_name="PlainProp",
                properties=[MapDictEntry("waypointID", MapDictValueType.Bool, True)],
            )
        )
        .build_bytes()
    )
    wp_rep = inspect_map(wp_map)
    assert wp_rep.waypoint_count == 2
    assert wp_rep.object_count == 3

    # Build a CkMp map with malformed payloads in every standard chunk to cover error branches
    mf = MapBuilder(8, 8, 1).build()
    corrupted_chunks: list[MapChunk] = []
    bad_names = {
        "HeightMapData",
        "WorldInfo",
        "SidesList",
        "Teams",
        "BuildLists",
        "TriggerAreas",
        "WaypointsList",
        "EnvironmentData",
        "GlobalLighting",
    }
    for chunk in mf.chunks:
        if chunk.name in bad_names:
            corrupted_chunks.append(
                MapChunk(
                    name=chunk.name, version=chunk.version, data=b"\x01", id=chunk.id
                )
            )
        elif chunk.name == "ObjectsList":
            obj_id = mf.ensure_toc_entry("Object")
            bad_obj = MapChunk(name="Object", version=3, data=b"\x01\x02", id=obj_id)
            corrupted_chunks.append(
                MapChunk(
                    name="ObjectsList",
                    version=3,
                    children=[bad_obj],
                    is_container=True,
                    id=chunk.id,
                )
            )
        elif chunk.name == "MPPositionList":
            bad_info = MapChunk(
                name="MPPositionInfo",
                version=1,
                data=b"\x01",
                id=mf.name_to_id["MPPositionInfo"],
            )
            corrupted_chunks.append(
                MapChunk(
                    name="MPPositionList",
                    version=0,
                    children=[bad_info],
                    is_container=True,
                    id=chunk.id,
                )
            )
        elif chunk.name == "PlayerScriptsList":
            sc_id = mf.ensure_toc_entry("Script")
            sl_id = mf.name_to_id["ScriptList"]
            bad_script = MapChunk(name="Script", version=4, data=b"\x05\x00", id=sc_id)
            bad_sl = MapChunk(
                name="ScriptList",
                version=1,
                children=[bad_script],
                is_container=True,
                id=sl_id,
            )
            corrupted_chunks.append(
                MapChunk(
                    name="PlayerScriptsList",
                    version=1,
                    children=[bad_sl],
                    is_container=True,
                    id=chunk.id,
                )
            )
        else:
            corrupted_chunks.append(chunk)
    sky_id = mf.ensure_toc_entry("SkyboxSettings")
    corrupted_chunks.append(
        MapChunk(name="SkyboxSettings", version=1, data=b"\x01", id=sky_id)
    )
    mf.chunks = corrupted_chunks

    rep_chunks = inspect_map(mf.to_bytes())
    assert not rep_chunks.valid
    joined = "\n".join(rep_chunks.errors)
    for expected in (
        "HeightMapData:",
        "BlendTileData:",
        "WorldInfo:",
        "ObjectsList:",
        "SidesList:",
        "Teams:",
        "BuildLists:",
        "Triggers:",
        "WaypointsList:",
        "MPPositionList:",
        "SkyboxSettings:",
        "EnvironmentData:",
        "GlobalLighting:",
        "PlayerScriptsList:",
    ):
        assert expected in joined

    # Confirm core_map module reference stays consistent
    assert core_map.MapFile is MapFile
