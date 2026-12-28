/**
 * @file tests/cpp/map/test_map_world_scripts.cpp
 * @brief Unit tests for SAGE world chunk decoders/mutators, PlayerScriptsList AST/disassembler, and MapBuilder.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>

#include <core/endian.hpp>
#include <map/chunk.hpp>
#include <map/dict.hpp>
#include <map/exceptions.hpp>
#include <map/limits.hpp>
#include <map/references.hpp>
#include <map/refpack.hpp>
#include <map/scripts.hpp>
#include <map/world.hpp>

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <limits>
#include <locale>
#include <stdexcept>
#include <string>
#include <string_view>
#include <variant>
#include <vector>

using namespace lotm::map;

namespace {

    void append_u32_le(std::vector<std::uint8_t>& out, std::uint32_t value) {
        const std::uint32_t le = lotm::core::to_little_endian(value);
        const std::size_t old_size = out.size();
        out.resize(old_size + sizeof(le));
        std::memcpy(out.data() + old_size, &le, sizeof(le));
    }

    void append_ascii_u16(std::vector<std::uint8_t>& out, std::string_view text) {
        const std::uint16_t len = lotm::core::to_little_endian(static_cast<std::uint16_t>(text.size()));
        const std::size_t old_size = out.size();
        out.resize(old_size + sizeof(len));
        std::memcpy(out.data() + old_size, &len, sizeof(len));
        out.insert(out.end(), text.begin(), text.end());
    }

    [[nodiscard]] MapFile make_empty_map() {
        const std::vector<std::uint8_t> raw = { 'C', 'k', 'M', 'p', 0, 0, 0, 0 };
        return MapFile::from_bytes(raw);
    }

    [[nodiscard]] bool contains(const std::vector<std::string>& items, std::string_view needle) {
        return std::ranges::find(items, needle) != items.end();
    }

    void set_raw_chunk(
        MapFile& map_file,
        std::string_view name,
        std::uint16_t version,
        std::vector<std::uint8_t> payload
    ) {
        const std::uint32_t id = map_file.ensure_toc_entry(name);
        if (auto* existing = map_file.find_chunk(name)) {
            existing->id = id;
            existing->version = version;
            existing->is_container = false;
            existing->children.clear();
            existing->data = std::move(payload);
            existing->data_size = static_cast<std::uint32_t>(existing->data.size());
        }
        else {
            MapChunk chunk;
            chunk.id = id;
            chunk.name = std::string(name);
            chunk.version = version;
            chunk.data = std::move(payload);
            chunk.data_size = static_cast<std::uint32_t>(chunk.data.size());
            map_file.chunks().push_back(std::move(chunk));
        }
    }

} // namespace

TEST_CASE("lotm::map world chunk decoders and lossless mutators roundtrip cleanly", "[map][world]") {
    SECTION("Absent chunks return empty defaults or std::nullopt") {
        const MapFile empty = make_empty_map();
        CHECK(decode_world_info(empty).empty());
        CHECK(decode_objects(empty).empty());
        CHECK_FALSE(decode_sides_list(empty).has_value());
        CHECK(decode_teams(empty).empty());
        CHECK(decode_build_lists(empty).empty());
        CHECK(decode_trigger_areas(empty).empty());
        CHECK(decode_polygon_triggers(empty).empty());
        CHECK(decode_triggers(empty).empty());
        CHECK(decode_waypoints(empty).empty());
        CHECK(decode_waypoint_links(empty).empty());
        CHECK(decode_mp_positions(empty).empty());
        CHECK_FALSE(decode_skybox_settings(empty).has_value());
        CHECK_FALSE(decode_environment_data(empty).has_value());
        CHECK_FALSE(decode_global_lighting(empty).has_value());
        CHECK(decode_player_scripts(empty).empty());
    }

    SECTION("Roundtrips WorldInfo, Objects, Waypoints, Sides, Teams, BuildLists, Triggers, MP, Skybox, Env, and Lighting") {
        MapFile map_file = make_empty_map();

        // Untouched sibling chunk must survive all mutations byte-identically
        const std::vector<std::uint8_t> custom_bytes = { 0x11u, 0x22u, 0x33u, 0x44u, 0x55u };
        set_raw_chunk(map_file, "CustomModChunk", 9u, custom_bytes);

        set_world_info(map_file, std::vector<MapDictEntry>{
            { 0u, "mapName", MapDictValueType::AsciiString, std::string("Erebor") },
            { 0u, "weather", MapDictValueType::Int, std::int32_t{ 2 } }
        });

        MapObject unit;
        unit.x = 120.5f;
        unit.y = 240.25f;
        unit.z = 12.0f;
        unit.angle = 1.5f;
        unit.road_options = 4u;
        unit.type_name = "DwarvenGuardian";
        unit.properties = {
            { 0u, "objectName", MapDictValueType::AsciiString, std::string("Guard01") },
            { 0u, "objectInitialHealth", MapDictValueType::Int, std::int32_t{ 100 } }
        };

        MapObject wp;
        wp.x = 50.0f;
        wp.y = 60.0f;
        wp.z = 1.0f;
        wp.type_name = "*Waypoints/Waypoint";
        wp.properties = {
            { 0u, "waypointID", MapDictValueType::Int, std::int32_t{ 7 } },
            { 0u, "waypointName", MapDictValueType::AsciiString, std::string("GatePath1") },
            { 0u, "waypointPathLabel1", MapDictValueType::AsciiString, std::string("MainRoad") },
            { 0u, "waypointPathLabel2", MapDictValueType::AsciiString, std::string("Secondary") },
            { 0u, "waypointPathLabel3", MapDictValueType::AsciiString, std::string("Fallback") },
            { 0u, "waypointTypeOption", MapDictValueType::Int, std::int32_t{ 2 } }
        };
        set_objects(map_file, std::vector<MapObject>{ unit, wp });

        MapBuildListItem build_item;
        build_item.building_name = "Barracks_1";
        build_item.template_name = "DwarvenHallOfWarriors";
        build_item.x = 15.0f;
        build_item.y = 25.0f;
        build_item.z = 0.0f;
        build_item.angle = 0.75f;
        build_item.initially_built = true;
        build_item.num_rebuilds = 3u;
        build_item.script_name = "OnBuild";
        build_item.health = 85u;
        build_item.flags = { 1u, 0u, 1u, 0u, 1u };

        MapSidesList sides_list;
        sides_list.lead_byte = 0u;
        MapSide side;
        side.properties = {
            { 0u, "playerName", MapDictValueType::AsciiString, std::string("PlyrDwarves") },
            { 0u, "playerIsHuman", MapDictValueType::Bool, true }
        };
        side.build_list.push_back(build_item);
        sides_list.sides.push_back(side);
        set_sides_list(map_file, sides_list);

        MapTeam team;
        team.properties = {
            { 0u, "teamName", MapDictValueType::AsciiString, std::string("teamPlyrDwarves") },
            { 0u, "teamUnitType1", MapDictValueType::AsciiString, std::string("DwarvenPhalanx") }
        };
        set_teams(map_file, std::vector<MapTeam>{ team });

        MapBuildListEntry bl_entry;
        bl_entry.faction_name = "Dwarves";
        bl_entry.items.push_back(build_item);
        set_build_lists(map_file, std::vector<MapBuildListEntry>{ bl_entry });

        MapTriggerPolygon area;
        area.name = "ThroneRoom";
        area.layer = "Default";
        area.id = 4u;
        area.flags = 1u;
        area.points = { { 10.0f, 20.0f, 0.0f },{ 30.0f, 40.0f, 0.0f },{ 10.0f, 40.0f, 0.0f } };
        set_trigger_areas(map_file, std::vector<MapTriggerPolygon>{ area });

        set_waypoint_links(map_file, std::vector<MapWaypointLink>{ { 7u, 8u }, { 8u, 9u } });

        std::vector<MapMPPositionInfo> mp_positions = {
            MapMPPositionInfo{ true, false, true, 0, 12u },
            MapMPPositionInfo{ false, true, false, -1, 0u }
        };
        set_mp_positions(map_file, mp_positions);

        MapSkyboxSettings skybox;
        skybox.params = { 1.0f, 2.0f, 3.0f, 4.0f, 5.0f };
        skybox.name = "EreborSky";
        set_skybox_settings(map_file, skybox);

        MapEnvironmentData env;
        env.water_level = 7.5f;
        env.cloud_speed = 0.5f;
        env.flags = 1u;
        env.macro_texture = "Macro.tga";
        env.cloud_texture = "Cloud.tga";
        set_environment_data(map_file, env);

        MapGlobalLighting gl_v8;
        gl_v8.version = 8u;
        gl_v8.time_of_day = 3u;
        gl_v8.light_floats.assign(335u, 0.25f);
        gl_v8.shadow_color = 0x11223344u;
        gl_v8.v8_tail = { 0.5f, 0.75f, 1.0f };
        set_global_lighting(map_file, gl_v8);

        // Full CkMp serialize -> parse roundtrip
        const MapFile reloaded = MapFile::from_bytes(map_file.to_bytes(false));

        const auto* untouched = reloaded.find_chunk("CustomModChunk");
        REQUIRE(untouched != nullptr);
        CHECK(untouched->version == 9u);
        CHECK(untouched->data == custom_bytes);

        const auto wi = decode_world_info(reloaded);
        REQUIRE(wi.size() == 2u);
        CHECK(std::get<std::string>(wi[0].value) == "Erebor");
        CHECK(std::get<std::int32_t>(wi[1].value) == 2);

        const auto objs = decode_objects(reloaded);
        REQUIRE(objs.size() == 2u);
        CHECK(objs[0].type_name == "DwarvenGuardian");
        CHECK(objs[0].road_options == 4u);
        CHECK(objs[0].x == 120.5f);

        const auto wps = decode_waypoints(reloaded);
        REQUIRE(wps.size() == 1u);
        CHECK(wps[0].id == 7u);
        CHECK(wps[0].name == "GatePath1");
        CHECK(wps[0].path_label1 == "MainRoad");
        CHECK(wps[0].path_label2 == "Secondary");
        CHECK(wps[0].path_label3 == "Fallback");
        CHECK(wps[0].type_option == 2u);

        const auto sides_out = decode_sides_list(reloaded);
        REQUIRE(sides_out.has_value());
        CHECK(sides_out->lead_byte == 0u);
        REQUIRE(sides_out->sides.size() == 1u);
        REQUIRE(sides_out->sides[0].build_list.size() == 1u);
        CHECK(sides_out->sides[0].build_list[0].template_name == "DwarvenHallOfWarriors");
        CHECK(sides_out->sides[0].build_list[0].initially_built);
        CHECK(sides_out->sides[0].build_list[0].flags == build_item.flags);

        const auto teams_out = decode_teams(reloaded);
        REQUIRE(teams_out.size() == 1u);
        CHECK(teams_out[0].properties.size() == 2u);

        const auto bl_out = decode_build_lists(reloaded);
        REQUIRE(bl_out.size() == 1u);
        CHECK(bl_out[0].faction_name == "Dwarves");
        REQUIRE(bl_out[0].items.size() == 1u);
        CHECK(bl_out[0].items[0].building_name == "Barracks_1");

        const auto ta_out = decode_triggers(reloaded);
        REQUIRE(ta_out.size() == 1u);
        CHECK(ta_out[0].name == "ThroneRoom");
        CHECK(ta_out[0].flags == 1u);
        REQUIRE(ta_out[0].points.size() == 3u);
        CHECK(ta_out[0].points[1].x == 30.0f);

        const auto links_out = decode_waypoint_links(reloaded);
        REQUIRE(links_out.size() == 2u);
        CHECK(links_out[0].start_id == 7u);
        CHECK(links_out[1].end_id == 9u);

        const auto mp_out = decode_mp_positions(reloaded);
        REQUIRE(mp_out.size() == 2u);
        CHECK(mp_out[0].is_human);
        CHECK_FALSE(mp_out[0].is_computer);
        CHECK(mp_out[0].extra == 12u);
        CHECK(mp_out[1].team == -1);

        const auto sky_out = decode_skybox_settings(reloaded);
        REQUIRE(sky_out.has_value());
        CHECK(sky_out->name == "EreborSky");
        CHECK(sky_out->params[3] == 4.0f);

        const auto env_out = decode_environment_data(reloaded);
        REQUIRE(env_out.has_value());
        CHECK(env_out->water_level == 7.5f);
        CHECK(env_out->macro_texture == "Macro.tga");
        CHECK(env_out->cloud_texture == "Cloud.tga");

        const auto gl_out = decode_global_lighting(reloaded);
        REQUIRE(gl_out.has_value());
        CHECK(gl_out->version == 8u);
        CHECK(gl_out->time_of_day == 3u);
        CHECK(gl_out->shadow_color == 0x11223344u);
        CHECK(gl_out->v8_tail[1] == 0.75f);

        // BFME1 PolygonTriggers v5 and GlobalLighting v7 roundtrip
        MapFile bfme1_map = make_empty_map();
        MapTriggerPolygon river;
        river.name = "Anduin";
        river.layer = "Water";
        river.id = 11u;
        river.is_water = true;
        river.is_river = true;
        river.river_start = 2u;
        river.water_color = 0x00112233u;
        river.water_alpha = 0.75f;
        river.points = { { 100.0f, 200.0f, 50.0f },{ 150.0f, 250.0f, 50.0f } };
        set_polygon_triggers(bfme1_map, std::vector<MapTriggerPolygon>{ river });

        MapGlobalLighting gl_v7;
        gl_v7.version = 7u;
        gl_v7.time_of_day = 1u;
        gl_v7.light_floats.assign(335u, 0.5f);
        gl_v7.shadow_color = 0xAABBCCDDu;
        set_global_lighting(bfme1_map, gl_v7);

        const MapFile bfme1_reloaded = MapFile::from_bytes(bfme1_map.to_bytes(false));
        const auto poly_out = decode_triggers(bfme1_reloaded);
        REQUIRE(poly_out.size() == 1u);
        CHECK(poly_out[0].name == "Anduin");
        CHECK(poly_out[0].is_water);
        CHECK(poly_out[0].is_river);
        CHECK(poly_out[0].river_start == 2u);
        REQUIRE(poly_out[0].points.size() == 2u);
        CHECK(poly_out[0].points[0].z == 50.0f);

        const auto gl7_out = decode_global_lighting(bfme1_reloaded);
        REQUIRE(gl7_out.has_value());
        CHECK(gl7_out->version == 7u);
        CHECK(gl7_out->shadow_color == 0xAABBCCDDu);
    }

    SECTION("Rejects malformed, truncated, and forged-count world chunks cleanly") {
        MapFile map_file = make_empty_map();

        std::vector<std::uint8_t> forged_u32;
        append_u32_le(forged_u32, 0xFFFFFFFFu);

        set_raw_chunk(map_file, "WorldInfo", 1u, std::vector<std::uint8_t>{ 0x01u });
        CHECK_THROWS_AS((void)decode_world_info(map_file), MapParseError);

        // Truncated Object returns std::nullopt
        MapChunk bad_obj;
        bad_obj.data = { 0u, 1u, 2u };
        CHECK_FALSE(decode_object(bad_obj, {}).has_value());

        // SidesList truncated + forged count
        set_raw_chunk(map_file, "SidesList", 6u, std::vector<std::uint8_t>{ 1u, 2u });
        CHECK_THROWS_AS((void)decode_sides_list(map_file), MapParseError);
        std::vector<std::uint8_t> forged_sides = { 1u };
        append_u32_le(forged_sides, 0xFFFFFFFFu);
        set_raw_chunk(map_file, "SidesList", 6u, forged_sides);
        CHECK_THROWS_AS((void)decode_sides_list(map_file), MapParseError);

        // Teams forged count
        set_raw_chunk(map_file, "Teams", 1u, forged_u32);
        CHECK_THROWS_AS((void)decode_teams(map_file), MapParseError);

        // BuildLists forged count + >24-bit key ID guard
        set_raw_chunk(map_file, "BuildLists", 1u, forged_u32);
        CHECK_THROWS_AS((void)decode_build_lists(map_file), MapParseError);
        MapBuildListEntry bad_bl;
        bad_bl.faction_key_id = MAX_MAP_TOC_ID + 1u;
        CHECK_THROWS_AS(set_build_lists(map_file, std::vector<MapBuildListEntry>{ bad_bl }), MapSecurityError);

        // TriggerAreas, PolygonTriggers, WaypointsList forged counts
        set_raw_chunk(map_file, "TriggerAreas", 1u, forged_u32);
        CHECK_THROWS_AS((void)decode_trigger_areas(map_file), MapParseError);
        set_raw_chunk(map_file, "PolygonTriggers", 5u, forged_u32);
        CHECK_THROWS_AS((void)decode_polygon_triggers(map_file), MapParseError);
        set_raw_chunk(map_file, "WaypointsList", 1u, forged_u32);
        CHECK_THROWS_AS((void)decode_waypoint_links(map_file), MapParseError);

        // SkyboxSettings, EnvironmentData, GlobalLighting truncated
        set_raw_chunk(map_file, "SkyboxSettings", 1u, std::vector<std::uint8_t>{ 0u, 1u });
        CHECK_THROWS_AS((void)decode_skybox_settings(map_file), MapParseError);
        set_raw_chunk(map_file, "EnvironmentData", 3u, std::vector<std::uint8_t>{ 0u, 1u });
        CHECK_THROWS_AS((void)decode_environment_data(map_file), MapParseError);
        set_raw_chunk(map_file, "GlobalLighting", 8u, std::vector<std::uint8_t>(1348u, 0u));
        CHECK_THROWS_AS((void)decode_global_lighting(map_file), MapParseError);

        // MPPositionInfo truncated
        MapFile mp_bad = make_empty_map();
        const std::uint32_t id_list = mp_bad.ensure_toc_entry("MPPositionList");
        const std::uint32_t id_info = mp_bad.ensure_toc_entry("MPPositionInfo");
        MapChunk list_chunk;
        list_chunk.id = id_list;
        list_chunk.name = "MPPositionList";
        list_chunk.is_container = true;
        list_chunk.children.push_back(MapChunk{ id_info, "MPPositionInfo", 1u, 0u, 2u, false,{ 1u, 1u },{} });
        mp_bad.chunks().push_back(std::move(list_chunk));
        CHECK_THROWS_AS((void)decode_mp_positions(mp_bad), MapParseError);
    }
}

TEST_CASE("lotm::map PlayerScriptsList AST roundtrips v2/v4 scripts and disassembles cleanly", "[map][scripts]") {
    SECTION("Roundtrips nested ScriptGroups, v2/v4 Scripts, COORD3D params, and disassembles IF/OR/AND/NOT/THEN/ELSE") {
        MapFile map_file = make_empty_map();
        const std::vector<std::uint8_t> untouched_payload = { 0xCAu, 0xFEu };
        set_raw_chunk(map_file, "CustomSibling", 1u, untouched_payload);

        MapCondition c_true;
        c_true.version = 6u;
        c_true.opcode = 3u;
        c_true.name = "CONDITION_TRUE";
        c_true.v6_enabled = 1u;
        c_true.is_inverted = 0u;

        MapCondition c_inv;
        c_inv.version = 6u;
        c_inv.opcode = 4u;
        c_inv.name = "FLAG";
        c_inv.v6_enabled = 1u;
        c_inv.is_inverted = 1u;
        c_inv.params = {
            MapScriptParam{ 5u, 0, 0.0f, "IntroDone", 0.0f, 0.0f, 0.0f },
            MapScriptParam{ 8u, 1, 0.0f, "", 0.0f, 0.0f, 0.0f }
        };

        MapCondition c_or;
        c_or.version = 4u;
        c_or.opcode = 5u;
        c_or.name = "TIMER_EXPIRED";
        c_or.params = { MapScriptParam{ 4u, 0, 2.5f, "", 0.0f, 0.0f, 0.0f } };

        MapAction a_coord;
        a_coord.version = 3u;
        a_coord.opcode = 90u;
        a_coord.name = "RADAR_CREATE_EVENT";
        a_coord.v3_enabled = 1u;
        a_coord.params = {
            MapScriptParam{ SCRIPT_PARAM_COORD3D, 0, 0.0f, "", 10.0f, 20.0f, 30.0f },
            MapScriptParam{ 30u, 0, 0.0f, "", 0.0f, 0.0f, 0.0f }
        };

        MapAction a_false;
        a_false.version = 2u;
        a_false.opcode = 1u;
        a_false.name = "SET_FLAG";
        a_false.params = { MapScriptParam{ 5u, 0, 0.0f, "Fallback", 0.0f, 0.0f, 0.0f } };

        MapScript s_v4;
        s_v4.version = 4u;
        s_v4.name = "IntroScript";
        s_v4.comment = "Starts intro";
        s_v4.is_active = true;
        s_v4.is_one_shot = true;
        s_v4.is_subroutine = false;
        s_v4.delay_eval_seconds = 5u;
        s_v4.v4_flags = 1u;
        s_v4.v4_target = "<This Team>";
        s_v4.v4_scope = "ALL";
        s_v4.or_conditions = { { c_true, c_inv },{ c_or } };
        s_v4.actions = { a_coord };
        s_v4.false_actions = { a_false };

        MapScript s_v2;
        s_v2.version = 2u;
        s_v2.name = "LegacySub";
        s_v2.is_active = false;
        s_v2.is_one_shot = false;
        s_v2.is_subroutine = true;
        s_v2.delay_eval_seconds = 2u;
        s_v2.actions = { a_false };

        MapScriptGroup inner_group;
        inner_group.name = "NestedGroup";
        inner_group.is_active = false;
        inner_group.is_subroutine = true;
        inner_group.scripts = { s_v2 };

        MapScriptGroup outer_group;
        outer_group.name = "OuterGroup";
        outer_group.scripts = { s_v4 };
        outer_group.groups = { inner_group };
        outer_group.child_order = { 1u, 0u }; // group before script

        MapScriptList list0;
        list0.scripts = { s_v2 };
        list0.groups = { outer_group };
        list0.child_order = { 1u, 0u };

        MapScriptList list1; // empty ScriptList

        set_player_scripts(map_file, std::vector<MapScriptList>{ list0, list1 }, std::uint16_t{ 1 });

        const MapFile reloaded = MapFile::from_bytes(map_file.to_bytes(false));
        const auto* sibling = reloaded.find_chunk("CustomSibling");
        REQUIRE(sibling != nullptr);
        CHECK(sibling->data == untouched_payload);

        const auto decoded = decode_player_scripts(reloaded);
        REQUIRE(decoded.size() == 2u);
        CHECK(decoded[1].scripts.empty());
        CHECK(decoded[1].groups.empty());

        CHECK(decoded[0].child_order == std::vector<std::uint8_t>{ 1u, 0u });
        REQUIRE(decoded[0].scripts.size() == 1u);
        REQUIRE(decoded[0].groups.size() == 1u);
        const auto& dec_outer = decoded[0].groups[0];
        CHECK(dec_outer.name == "OuterGroup");
        CHECK(dec_outer.child_order == std::vector<std::uint8_t>{ 1u, 0u });
        REQUIRE(dec_outer.groups.size() == 1u);
        CHECK(dec_outer.groups[0].name == "NestedGroup");
        CHECK(dec_outer.groups[0].is_subroutine);

        REQUIRE(dec_outer.scripts.size() == 1u);
        const auto& dec_s4 = dec_outer.scripts[0];
        CHECK(dec_s4.name == "IntroScript");
        CHECK(dec_s4.delay_eval_seconds == 5u);
        CHECK(dec_s4.v4_target == "<This Team>");
        REQUIRE(dec_s4.or_conditions.size() == 2u);
        REQUIRE(dec_s4.or_conditions[0].size() == 2u);
        CHECK(dec_s4.or_conditions[0][1].is_inverted == 1u);
        REQUIRE(dec_s4.actions.size() == 1u);
        REQUIRE(dec_s4.actions[0].params.size() == 2u);
        CHECK(dec_s4.actions[0].params[0].is_coord3d());
        CHECK(dec_s4.actions[0].params[0].coord_x == 10.0f);
        CHECK(dec_s4.actions[0].params[0].coord_z == 30.0f);
        REQUIRE(dec_s4.false_actions.size() == 1u);

        const std::string listing = disassemble_scripts(decoded);
        const std::size_t pos_list = listing.find("ScriptList #0:");
        const std::size_t pos_outer = listing.find("Group \"OuterGroup\" [active]:");
        const std::size_t pos_nested = listing.find("Group \"NestedGroup\" [inactive, subroutine]:");
        const std::size_t pos_intro = listing.find("Script \"IntroScript\"");
        const std::size_t pos_legacy = listing.rfind("Script \"LegacySub\"");
        CHECK(pos_list != std::string::npos);
        CHECK(pos_outer != std::string::npos);
        CHECK(pos_nested != std::string::npos);
        CHECK(pos_intro != std::string::npos);
        CHECK(pos_legacy != std::string::npos);
        // Verify child_order = { 1u, 0u } (group before script) is preserved in disassembly
        CHECK(pos_outer < pos_legacy);
        CHECK(pos_nested < pos_intro);
        CHECK(listing.find("AND NOT FLAG(\"IntroDone\", 1)") != std::string::npos);
        CHECK(listing.find("OR\n") != std::string::npos);
        CHECK(listing.find("TIMER_EXPIRED(2.5)") != std::string::npos);
        CHECK(listing.find("RADAR_CREATE_EVENT((10, 20, 30), 0)") != std::string::npos);
        CHECK(listing.find("ELSE\n") != std::string::npos);
    }

    SECTION("Preserves unknown TOC IDs, rejects truncated tails, and enforces strong TOC exception safety") {
        // PolygonTriggers rejects non-finite and out-of-range int32 coordinates
        MapFile trig_map = make_empty_map();
        MapTriggerPolygon bad_poly;
        bad_poly.name = "NaNPoly";
        bad_poly.points = { MapPoint3D{ std::numeric_limits<float>::quiet_NaN(), 0.0f, 0.0f } };
        CHECK_THROWS_AS(set_polygon_triggers(trig_map, std::vector<MapTriggerPolygon>{ bad_poly }), MapParseError);
        bad_poly.points = { MapPoint3D{ 3.0e9f, 0.0f, 0.0f } };
        CHECK_THROWS_AS(set_polygon_triggers(trig_map, std::vector<MapTriggerPolygon>{ bad_poly }), MapParseError);

        // BuildLists strong exception safety on >24-bit TOC ID after adding a new faction name
        MapFile bl_map = make_empty_map();
        const std::size_t saved_toc = bl_map.toc().size();
        MapBuildListEntry ok_bl;
        ok_bl.faction_name = "NewStagedFaction";
        MapBuildListEntry bad_bl;
        bad_bl.faction_key_id = MAX_MAP_TOC_ID + 1u;
        CHECK_THROWS_AS(
            set_build_lists(bl_map, std::vector<MapBuildListEntry>{ ok_bl, bad_bl }),
            MapSecurityError
        );
        CHECK(bl_map.toc().size() == saved_toc);

        // Unknown TOC ID roundtrip in BuildLists (no "<unknown_id_N>" placeholder written)
        MapBuildListEntry unk_bl;
        unk_bl.faction_key_id = 7777u;
        set_build_lists(bl_map, std::vector<MapBuildListEntry>{ unk_bl });
        const auto dec_bl = decode_build_lists(bl_map);
        REQUIRE(dec_bl.size() == 1u);
        CHECK(dec_bl[0].faction_key_id == 7777u);
        CHECK(dec_bl[0].faction_name.empty());

        // Unknown TOC ID roundtrip in Condition / ScriptAction + truncated v6/v3 tail rejection
        MapFile sc_map = make_empty_map();
        MapCondition unk_cond;
        unk_cond.version = 6u;
        unk_cond.opcode = 1u;
        unk_cond.name_key_id = 8888u;
        MapAction unk_act;
        unk_act.version = 3u;
        unk_act.opcode = 2u;
        unk_act.name_key_id = 9999u;
        MapScript unk_sc;
        unk_sc.name = "UnkOps";
        unk_sc.or_conditions = { { unk_cond } };
        unk_sc.actions = { unk_act };
        MapScriptList unk_list;
        unk_list.scripts = { unk_sc };
        set_player_scripts(sc_map, std::vector<MapScriptList>{ unk_list });
        const MapFile sc_reloaded = MapFile::from_bytes(sc_map.to_bytes(false));
        const auto dec_unk = decode_player_scripts(sc_reloaded);
        REQUIRE(dec_unk.size() == 1u);
        REQUIRE(dec_unk[0].scripts.size() == 1u);
        CHECK(dec_unk[0].scripts[0].or_conditions[0][0].name.empty());
        CHECK(dec_unk[0].scripts[0].or_conditions[0][0].name_key_id == 8888u);
        CHECK(dec_unk[0].scripts[0].actions[0].name.empty());
        CHECK(dec_unk[0].scripts[0].actions[0].name_key_id == 9999u);
    }

    SECTION("Enforces ScriptGroup depth limit and rejects forged/truncated script payloads") {
        MapFile map_file = make_empty_map();

        // Build ScriptGroup chain exceeding MAX_MAP_CHUNK_DEPTH
        MapScriptGroup deep;
        deep.name = "Leaf";
        for (std::size_t d = 0; d <= MAX_MAP_CHUNK_DEPTH + 1u; ++d) {
            MapScriptGroup parent;
            parent.name = "Parent_" + std::to_string(d);
            parent.groups.push_back(std::move(deep));
            deep = std::move(parent);
        }
        MapScriptList too_deep_list;
        too_deep_list.groups.push_back(std::move(deep));
        CHECK_THROWS_AS(
            set_player_scripts(map_file, std::vector<MapScriptList>{ too_deep_list }),
            MapSecurityError
        );

        // Truncated Script inside PlayerScriptsList throws MapParseError
        MapFile bad_map = make_empty_map();
        const std::uint32_t id_psl = bad_map.ensure_toc_entry("PlayerScriptsList");
        const std::uint32_t id_sl = bad_map.ensure_toc_entry("ScriptList");
        const std::uint32_t id_sc = bad_map.ensure_toc_entry("Script");
        MapChunk psl{ id_psl, "PlayerScriptsList", 1u, 0u, 0u, true,{},{} };
        MapChunk sl{ id_sl, "ScriptList", 1u, 0u, 0u, true,{},{} };
        sl.children.push_back(MapChunk{ id_sc, "Script", 4u, 0u, 2u, false,{ 0x05u, 0x00u },{} });
        psl.children.push_back(std::move(sl));
        bad_map.chunks().push_back(std::move(psl));
        CHECK_THROWS_AS((void)decode_player_scripts(bad_map), MapParseError);
    }
}

TEST_CASE("lotm::map MapBuilder builds playable BFME2 (default) and BFME1 maps", "[map][builder]") {
    SECTION("BFME2 default profile builds valid compressed and uncompressed maps with references") {
        MapBuilder builder(16u, 16u, 2u);
        CHECK(builder.width() == 16u);
        CHECK(builder.height() == 16u);
        CHECK(builder.border() == 2u);
        CHECK(builder.profile() == MapProfile::Bfme2);

        std::vector<std::uint16_t> elevs(256u, 150u);
        std::vector<std::uint16_t> tiles(256u, 0u);
        MapObject tower;
        tower.x = 80.0f;
        tower.y = 80.0f;
        tower.type_name = "GondorBattleTower";

        MapTriggerPolygon zone;
        zone.name = "CenterZone";
        zone.id = 1u;
        zone.points = { { 40.0f, 40.0f, 0.0f },{ 120.0f, 40.0f, 0.0f },{ 120.0f, 120.0f, 0.0f } };

        builder
            .set_name("Test Skirmish")
            .set_description("Generated by MapBuilder")
            .set_flat_elevation(120u)
            .set_elevations(elevs)
            .set_terrain_textures({ "GrassShire01", "CliffErebor02" })
            .set_tile_indices(tiles)
            .add_player_start(1u, 20.0f, 20.0f)
            .add_player_start(2u, 140.0f, 140.0f)
            .add_object(tower)
            .add_trigger(zone)
            .add_waypoint_link(1u, 2u);

        const auto compressed = builder.build_bytes(true);
        REQUIRE(is_ear_compressed(compressed));

        const MapFile map_file = MapFile::from_bytes(compressed);
        REQUIRE(map_file.find_chunk("HeightMapData") != nullptr);
        CHECK(map_file.find_chunk("HeightMapData")->version == 5u);
        REQUIRE(map_file.find_chunk("BlendTileData") != nullptr);
        CHECK(map_file.find_chunk("BlendTileData")->version == 18u);
        REQUIRE(map_file.find_chunk("GlobalLighting") != nullptr);
        CHECK(map_file.find_chunk("GlobalLighting")->version == 8u);
        CHECK(map_file.find_chunk("PostEffectsChunk") != nullptr);
        CHECK(map_file.find_chunk("TriggerAreas") != nullptr);
        CHECK(map_file.find_chunk("SkyboxSettings") == nullptr);
        REQUIRE(map_file.find_chunk("PlayerScriptsList") != nullptr);
        CHECK(map_file.find_chunk("PlayerScriptsList")->version == 1u);
        CHECK(decode_mp_positions(map_file).size() == 8u);
        CHECK(decode_waypoints(map_file).size() == 2u);
        CHECK(decode_triggers(map_file).size() == 1u);
        CHECK(decode_waypoint_links(map_file).size() == 1u);

        const MapReferenceSet refs = extract_map_references(compressed, true);
        CHECK(contains(refs.objects, "GondorBattleTower"));
        CHECK(contains(refs.terrain_textures, "GrassShire01"));
        CHECK(contains(refs.terrain_textures, "CliffErebor02"));
        CHECK(contains(refs.waypoint_names, "Player_1_Start"));
        CHECK(contains(refs.waypoint_names, "Player_2_Start"));
    }

    SECTION("BFME1 profile emits BlendTileData v15, GlobalLighting v7, PolygonTriggers v5, PlayerScriptsList v5, SkyboxSettings v1") {
        MapBuilder builder(12u, 12u, 1u, MapProfile::Bfme1);
        CHECK(builder.profile() == MapProfile::Bfme1);

        MapTriggerPolygon poly;
        poly.name = "FordArea";
        poly.id = 1u;
        poly.is_water = true;
        poly.points = { { 10.0f, 10.0f, 5.0f },{ 50.0f, 10.0f, 5.0f },{ 50.0f, 50.0f, 5.0f } };

        MapSkyboxSettings sky;
        sky.name = "MoriaSky";

        builder
            .set_name("BFME1 Map")
            .add_player_start(1u, 30.0f, 30.0f)
            .add_trigger(poly)
            .set_skybox(sky);

        const MapFile map_file = builder.build();
        REQUIRE(map_file.find_chunk("BlendTileData") != nullptr);
        CHECK(map_file.find_chunk("BlendTileData")->version == 15u);
        REQUIRE(map_file.find_chunk("GlobalLighting") != nullptr);
        CHECK(map_file.find_chunk("GlobalLighting")->version == 7u);
        REQUIRE(map_file.find_chunk("PlayerScriptsList") != nullptr);
        CHECK(map_file.find_chunk("PlayerScriptsList")->version == 5u);
        CHECK(map_file.find_chunk("PolygonTriggers") != nullptr);
        CHECK(map_file.find_chunk("TriggerAreas") == nullptr);
        CHECK(map_file.find_chunk("PostEffectsChunk") == nullptr);

        const auto decoded_sky = decode_skybox_settings(map_file);
        REQUIRE(decoded_sky.has_value());
        CHECK(decoded_sky->name == "MoriaSky");

        const auto decoded_triggers = decode_triggers(map_file);
        REQUIRE(decoded_triggers.size() == 1u);
        CHECK(decoded_triggers[0].is_water);
    }

    SECTION("MapBuilder validates dimensions, border, grid counts, textures, and player indices") {
        CHECK_THROWS_AS(MapBuilder(1u, 16u, 0u), std::invalid_argument);
        CHECK_THROWS_AS(MapBuilder(16u, 3000u, 0u), std::invalid_argument);
        CHECK_THROWS_AS(MapBuilder(16u, 16u, 8u), std::invalid_argument);

        MapBuilder b(8u, 8u, 1u);
        CHECK_THROWS_AS(b.set_elevations(std::vector<std::uint16_t>(10u, 0u)), std::invalid_argument);
        CHECK_THROWS_AS(b.set_tile_indices(std::vector<std::uint16_t>(10u, 0u)), std::invalid_argument);
        CHECK_THROWS_AS(b.set_terrain_textures({}), std::invalid_argument);
        CHECK_THROWS_AS(b.add_player_start(0u, 0.0f, 0.0f), std::invalid_argument);
        CHECK_THROWS_AS(b.add_player_start(9u, 0.0f, 0.0f), std::invalid_argument);
    }

    SECTION("Enforces MapValidationError on side/script/build_lists mismatch, derives factions, and matches build_bytes") {
        MapBuilder b(8u, 8u, 1u);
        b.set_scripts({ MapScriptList{} }); // 1 vs 3 default sides
        CHECK_THROWS_AS((void)b.build(), MapValidationError);
        CHECK_THROWS_AS((void)b.build_bytes(false), MapValidationError);

        MapBuilder b2(8u, 8u, 1u);
        b2.set_build_lists({ MapBuildListEntry{ "Custom", 0u, {} } }); // 1 vs 3 default sides
        CHECK_THROWS_AS((void)b2.build(), MapValidationError);

        // Derived BuildLists faction names strip leading "Faction" prefix
        const MapFile derived = MapBuilder(8u, 8u, 1u).build();
        const auto bl = decode_build_lists(derived);
        REQUIRE(bl.size() == 3u);
        CHECK(bl[0].faction_name == "UNKNOWN");
        CHECK(bl[1].faction_name == "Civilian");
        CHECK(bl[2].faction_name == "Neutral");

        // Explicit set_build_lists and build_bytes parity
        MapBuilder b3(8u, 8u, 1u);
        b3.set_build_lists({
            MapBuildListEntry{ "UNKNOWN", 0u, {} },
            MapBuildListEntry{ "Men", 0u, {} },
            MapBuildListEntry{ "Isengard", 0u, {} },
        });
        CHECK(b3.build_bytes(false) == b3.build().to_bytes(false));
        const auto explicit_bl = decode_build_lists(b3.build());
        REQUIRE(explicit_bl.size() == 3u);
        CHECK(explicit_bl[1].faction_name == "Men");
        CHECK(explicit_bl[2].faction_name == "Isengard");
    }

    SECTION("Throws MapParseError on malformed Objects, corrupt pure containers, and rolls back WorldInfo TOC") {
        // Malformed Object with truncated trailing Dict
        MapFile mf = MapBuilder(8u, 8u, 1u).build();
        const std::uint32_t obj_id = mf.ensure_toc_entry("Object");
        std::vector<std::uint8_t> bad_obj_payload(20u, 0u);
        append_ascii_u16(bad_obj_payload, "GondorSoldier");
        bad_obj_payload.push_back(0x05u); // truncated Dict pair_count
        MapChunk bad_obj;
        bad_obj.id = obj_id;
        bad_obj.name = "Object";
        bad_obj.version = 3u;
        bad_obj.data = std::move(bad_obj_payload);
        bad_obj.data_size = static_cast<std::uint32_t>(bad_obj.data.size());
        auto* objs = mf.find_chunk("ObjectsList");
        REQUIRE(objs != nullptr);
        objs->is_container = true;
        objs->children = { bad_obj };
        CHECK_THROWS_AS((void)decode_objects(mf), MapParseError);

        // Corrupted pure container chunks (!is_container && !data.empty())
        for (const char* name : { "ObjectsList", "MPPositionList", "PlayerScriptsList" }) {
            MapFile cmf = MapBuilder(8u, 8u, 1u).build();
            auto* c = cmf.find_chunk(name);
            REQUIRE(c != nullptr);
            c->is_container = false;
            c->children.clear();
            c->data = { 0xDEu, 0xADu, 0xBEu, 0xEFu };
            c->data_size = 4u;
            if (std::string_view(name) == "ObjectsList") {
                CHECK_THROWS_AS((void)decode_objects(cmf), MapParseError);
            }
            else if (std::string_view(name) == "MPPositionList") {
                CHECK_THROWS_AS((void)decode_mp_positions(cmf), MapParseError);
            }
            else {
                CHECK_THROWS_AS((void)decode_player_scripts(cmf), MapParseError);
            }
        }

        // Corrupted ScriptList inside PlayerScriptsList
        {
            MapFile cmf = MapBuilder(8u, 8u, 1u).build();
            auto* psl = cmf.find_chunk("PlayerScriptsList");
            REQUIRE(psl != nullptr);
            REQUIRE(!psl->children.empty());
            psl->children[0].is_container = false;
            psl->children[0].children.clear();
            psl->children[0].data = { 0x01u, 0x02u };
            psl->children[0].data_size = 2u;
            CHECK_THROWS_AS((void)decode_player_scripts(cmf), MapParseError);
        }

        // set_world_info rolls back TOC entries when encode_dict_entries fails mid-call
        {
            MapFile rm;
            const std::size_t before = rm.toc().size();
            const std::vector<MapDictEntry> bad_entries = {
                { 0u, "ValidNewKey", MapDictValueType::Bool, true },
                { 0u, "BadTypeKey", MapDictValueType::Int, std::string("wrong-type") },
            };
            CHECK_THROWS_AS(set_world_info(rm, bad_entries), MapParseError);
            CHECK(rm.toc().size() == before);
            CHECK(rm.name_to_id().find("ValidNewKey") == rm.name_to_id().end());
        }
    }

    SECTION("Disassembler uses classic locale and op_id fallback for unresolved opcodes") {
        MapScript sc;
        sc.name = "LocaleTest";
        sc.is_active = true;
        MapAction act;
        act.name = "";
        act.name_key_id = 42u;
        act.params.push_back(MapScriptParam{ 0u, 0, 1.5f, "", 0.0f, 0.0f, 0.0f });
        sc.actions.push_back(act);
        const std::string text = disassemble_script(sc);
        CHECK(text.find("<op_id_42>(1.5)") != std::string::npos);
    }
}
