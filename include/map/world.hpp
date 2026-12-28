/**
 * @file include/map/world.hpp
 * @brief Specialized decoders, lossless mutators, and programmatic MapBuilder for EA SAGE world chunks.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <map/chunk.hpp>
#include <map/dict.hpp>
#include <map/scripts.hpp>

#include <array>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <unordered_map>
#include <vector>

namespace lotm::map {

    enum class MapProfile : std::uint8_t {
        Bfme2 = 0,
        Bfme1 = 1
    };

    struct MapPoint3D {
        float x{ 0.0f };
        float y{ 0.0f };
        float z{ 0.0f };
    };

    struct MapObject {
        float x{ 0.0f };
        float y{ 0.0f };
        float z{ 0.0f };
        float angle{ 0.0f };
        std::uint32_t road_options{ 0 };
        std::string type_name{};
        std::vector<MapDictEntry> properties{};
        std::uint16_t chunk_version{ 3 };
    };

    struct MapBuildListItem {
        std::string building_name{};
        std::string template_name{};
        float x{ 0.0f };
        float y{ 0.0f };
        float z{ 0.0f };
        float angle{ 0.0f };
        bool initially_built{ false };
        std::uint32_t num_rebuilds{ 0 };
        std::string script_name{};
        std::uint32_t health{ 100 };
        std::array<std::uint8_t, 5> flags{};
    };

    struct MapSide {
        std::vector<MapDictEntry> properties{};
        std::vector<MapBuildListItem> build_list{};
    };

    struct MapSidesList {
        std::uint8_t lead_byte{ 1 };
        std::vector<MapSide> sides{};
    };

    struct MapTeam {
        std::vector<MapDictEntry> properties{};
    };

    struct MapBuildListEntry {
        std::string faction_name{};
        std::uint32_t faction_key_id{ 0 };
        std::vector<MapBuildListItem> items{};
    };

    struct MapTriggerPolygon {
        std::string name{};
        std::string layer{};
        std::uint32_t id{ 0 };
        bool is_water{ false };
        bool is_river{ false };
        std::uint32_t river_start{ 0 };
        std::uint32_t flags{ 0 };
        std::array<std::string, 6> water_textures{
            "TWWater01.tga",
            "Noise0000.tga",
            "TWAlphaEdge.tga",
            "WaterSurfaceBubbles.tga",
            "WaterRippleBump.tga",
            "SkyEnv.tga"
        };
        std::uint8_t water_unknown{ 0 };
        std::uint32_t water_color{ 0x00FFFFFFu };
        float water_uv_scroll_x{ 0.06f };
        float water_uv_scroll_y{ 0.06f };
        float water_alpha{ 1.0f };
        std::vector<MapPoint3D> points{};
    };

    struct MapWaypoint {
        std::uint32_t id{ 0 };
        std::string name{};
        float x{ 0.0f };
        float y{ 0.0f };
        float z{ 0.0f };
        std::string path_label1{};
        std::string path_label2{};
        std::string path_label3{};
        std::uint32_t type_option{ 0 };
    };

    struct MapWaypointLink {
        std::uint32_t start_id{ 0 };
        std::uint32_t end_id{ 0 };
    };

    struct MapMPPositionInfo {
        bool is_human{ true };
        bool is_computer{ true };
        bool load_ai_script{ true };
        std::int32_t team{ -1 };
        std::uint32_t extra{ 0 };
    };

    struct MapSkyboxSettings {
        std::array<float, 5> params{ 0.0f, 0.0f, 0.0f, 1.0f, 0.0f };
        std::string name{ "DefaultSky" };
    };

    struct MapEnvironmentData {
        float water_level{ 5.0f };
        float cloud_speed{ 0.94f };
        std::uint8_t flags{ 0 };
        std::string macro_texture{ "TSNoiseUrb.tga" };
        std::string cloud_texture{ "TSCloudMed.tga" };
    };

    struct MapGlobalLighting {
        std::uint16_t version{ 8 };
        std::uint32_t time_of_day{ 2 };
        std::vector<float> light_floats{}; // 335 floats (1,340 B) in v7 and v8
        std::uint32_t shadow_color{ 0x7FA0A0A0u };
        std::array<float, 3> v8_tail{ 1.0f, 1.0f, 1.0f };
    };

    // WorldInfo v1
    [[nodiscard]] std::vector<MapDictEntry> decode_world_info(const MapFile& map_file);
    void set_world_info(MapFile& map_file, std::span<const MapDictEntry> entries);

    // ObjectsList v3 & Object v3
    [[nodiscard]] std::optional<MapObject> decode_object(
        const MapChunk& object_chunk,
        const std::unordered_map<std::uint32_t, std::string>& toc_map
    );
    [[nodiscard]] std::vector<std::uint8_t> encode_object(const MapObject& obj, MapFile& map_file);
    [[nodiscard]] std::vector<MapObject> decode_objects(const MapFile& map_file);
    void set_objects(MapFile& map_file, std::span<const MapObject> objects);

    // SidesList v6
    [[nodiscard]] std::optional<MapSidesList> decode_sides_list(const MapFile& map_file);
    void set_sides_list(MapFile& map_file, const MapSidesList& sides_list);

    // Teams v1
    [[nodiscard]] std::vector<MapTeam> decode_teams(const MapFile& map_file);
    void set_teams(MapFile& map_file, std::span<const MapTeam> teams);

    // BuildLists v1
    [[nodiscard]] std::vector<MapBuildListEntry> decode_build_lists(const MapFile& map_file);
    void set_build_lists(MapFile& map_file, std::span<const MapBuildListEntry> build_lists);

    // TriggerAreas v1 (BFME2) & PolygonTriggers v5 (BFME1)
    [[nodiscard]] std::vector<MapTriggerPolygon> decode_trigger_areas(const MapFile& map_file);
    void set_trigger_areas(MapFile& map_file, std::span<const MapTriggerPolygon> triggers);
    [[nodiscard]] std::vector<MapTriggerPolygon> decode_polygon_triggers(const MapFile& map_file);
    void set_polygon_triggers(MapFile& map_file, std::span<const MapTriggerPolygon> triggers);
    [[nodiscard]] std::vector<MapTriggerPolygon> decode_triggers(const MapFile& map_file);

    // Waypoints & WaypointsList v1
    [[nodiscard]] std::vector<MapWaypoint> decode_waypoints(const MapFile& map_file);
    [[nodiscard]] std::vector<MapWaypointLink> decode_waypoint_links(const MapFile& map_file);
    void set_waypoint_links(MapFile& map_file, std::span<const MapWaypointLink> links);

    // MPPositionList v0 / MPPositionInfo v1
    [[nodiscard]] std::vector<MapMPPositionInfo> decode_mp_positions(const MapFile& map_file);
    void set_mp_positions(MapFile& map_file, std::span<const MapMPPositionInfo> positions);

    // SkyboxSettings v1 (BFME1), EnvironmentData v3, GlobalLighting v7/v8
    [[nodiscard]] std::optional<MapSkyboxSettings> decode_skybox_settings(const MapFile& map_file);
    void set_skybox_settings(MapFile& map_file, const MapSkyboxSettings& skybox);
    [[nodiscard]] std::optional<MapEnvironmentData> decode_environment_data(const MapFile& map_file);
    void set_environment_data(MapFile& map_file, const MapEnvironmentData& env);
    [[nodiscard]] std::optional<MapGlobalLighting> decode_global_lighting(const MapFile& map_file);
    void set_global_lighting(MapFile& map_file, const MapGlobalLighting& lighting);

    /**
     * @brief Programmatic builder for minimal playable BFME2 (default) or BFME1 SAGE `.map` files.
     */
    class MapBuilder {
    public:
        explicit MapBuilder(
            std::uint32_t width,
            std::uint32_t height,
            std::uint32_t border = 16u,
            MapProfile profile = MapProfile::Bfme2
        );

        [[nodiscard]] std::uint32_t width() const noexcept { return width_; }
        [[nodiscard]] std::uint32_t height() const noexcept { return height_; }
        [[nodiscard]] std::uint32_t border() const noexcept { return border_; }
        [[nodiscard]] MapProfile profile() const noexcept { return profile_; }

        MapBuilder& set_name(std::string name);
        MapBuilder& set_description(std::string description);
        MapBuilder& set_world_info(std::vector<MapDictEntry> entries);
        MapBuilder& set_flat_elevation(std::uint16_t elevation);
        MapBuilder& set_elevations(std::span<const std::uint16_t> elevations);
        MapBuilder& set_terrain_textures(std::vector<std::string> texture_names);
        MapBuilder& set_tile_indices(std::span<const std::uint16_t> tile_indices);
        MapBuilder& add_player_start(std::uint32_t player_index, float x, float y, float z = 0.0f);
        MapBuilder& add_object(MapObject obj);
        MapBuilder& add_side(MapSide side);
        MapBuilder& add_team(MapTeam team);
        MapBuilder& add_trigger(MapTriggerPolygon trigger);
        MapBuilder& add_waypoint_link(std::uint32_t start_id, std::uint32_t end_id);
        MapBuilder& set_scripts(std::vector<MapScriptList> script_lists);
        MapBuilder& set_build_lists(std::vector<MapBuildListEntry> build_lists);
        MapBuilder& set_environment(MapEnvironmentData env);
        MapBuilder& set_skybox(MapSkyboxSettings skybox);
        MapBuilder& set_global_lighting(MapGlobalLighting lighting);

        [[nodiscard]] MapFile build() const;
        [[nodiscard]] std::vector<std::uint8_t> build_bytes(bool compressed = false) const;

    private:
        [[nodiscard]] MapFile build_draft() const;

        std::uint32_t width_{ 0 };
        std::uint32_t height_{ 0 };
        std::uint32_t border_{ 0 };
        MapProfile profile_{ MapProfile::Bfme2 };
        std::string map_name_{ "Untitled" };
        std::string map_description_{};
        std::optional<std::vector<MapDictEntry>> custom_world_info_{};
        std::vector<std::uint16_t> elevations_{};
        std::vector<std::string> terrain_textures_{};
        std::vector<std::uint16_t> tile_indices_{};
        std::vector<MapObject> objects_{};
        std::vector<MapSide> sides_{};
        std::vector<MapTeam> teams_{};
        std::vector<MapTriggerPolygon> triggers_{};
        std::vector<MapWaypointLink> waypoint_links_{};
        std::vector<MapMPPositionInfo> mp_positions_{};
        std::optional<std::vector<MapScriptList>> script_lists_{};
        std::optional<std::vector<MapBuildListEntry>> build_lists_{};
        MapEnvironmentData environment_{};
        MapSkyboxSettings skybox_{};
        std::optional<MapGlobalLighting> global_lighting_{};
        std::uint32_t next_waypoint_id_{ 1u };
    };

} // namespace lotm::map
