/**
 * @file include/map/scripts.hpp
 * @brief EA SAGE PlayerScriptsList (v1/v5) AST decoders, encoders, and human-readable disassembler.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <map/chunk.hpp>

#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <vector>

namespace lotm::map {

    inline constexpr std::uint32_t SCRIPT_PARAM_COORD3D = 16u;

    struct MapScriptParam {
        std::uint32_t param_type{ 0 };
        std::int32_t int_value{ 0 };
        float real_value{ 0.0f };
        std::string string_value{};
        float coord_x{ 0.0f };
        float coord_y{ 0.0f };
        float coord_z{ 0.0f };

        [[nodiscard]] bool is_coord3d() const noexcept {
            return param_type == SCRIPT_PARAM_COORD3D;
        }
    };

    struct MapCondition {
        std::uint16_t version{ 6 };
        std::uint32_t opcode{ 0 };
        std::string name{};
        std::vector<MapScriptParam> params{};
        std::uint32_t v6_enabled{ 1 };
        std::uint32_t is_inverted{ 0 };
        std::uint32_t name_key_id{ 0 };
    };

    struct MapAction {
        std::uint16_t version{ 3 };
        std::uint32_t opcode{ 0 };
        std::string name{};
        std::vector<MapScriptParam> params{};
        std::uint32_t v3_enabled{ 1 };
        std::uint32_t name_key_id{ 0 };
    };

    struct MapScript {
        std::uint16_t version{ 4 };
        std::string name{};
        std::string comment{};
        std::string condition_comment{};
        std::string action_comment{};
        bool is_active{ true };
        bool is_one_shot{ true };
        bool easy{ true };
        bool normal{ true };
        bool hard{ true };
        bool is_subroutine{ false };
        std::uint32_t delay_eval_seconds{ 0 };
        std::uint32_t v4_flags{ 0 };
        std::uint8_t v4_b1{ 0 };
        std::uint8_t v4_b2{ 0 };
        std::uint8_t v4_b3{ 1 };
        std::string v4_target{};
        std::string v4_scope{ "ALL" };
        std::vector<std::vector<MapCondition>> or_conditions{};
        std::vector<MapAction> actions{};
        std::vector<MapAction> false_actions{};
    };

    struct MapScriptGroup {
        std::uint16_t version{ 3 };
        std::string name{};
        bool is_active{ true };
        bool is_subroutine{ false };
        std::vector<MapScript> scripts{};
        std::vector<MapScriptGroup> groups{};
        std::vector<std::uint8_t> child_order{}; // 0 = script, 1 = group
    };

    struct MapScriptList {
        std::uint16_t version{ 1 };
        std::vector<MapScript> scripts{};
        std::vector<MapScriptGroup> groups{};
        std::vector<std::uint8_t> child_order{}; // 0 = script, 1 = group
    };

    /**
     * @brief Decodes all `ScriptList` entries from `PlayerScriptsList` (`v1` BFME2 or `v5` BFME1).
     *        Returns an empty vector if `PlayerScriptsList` is absent.
     *
     * @throws MapSecurityError If nested `ScriptGroup` depth exceeds `MAX_MAP_CHUNK_DEPTH`.
     * @throws MapParseError If script chunk payloads are malformed or truncated.
     */
    [[nodiscard]] std::vector<MapScriptList> decode_player_scripts(const MapFile& map_file);

    /**
     * @brief Encodes and writes `script_lists` into `map_file`'s `PlayerScriptsList` chunk,
     *        preserving untouched sibling chunks byte-identically.
     *
     * @throws MapSecurityError If nested `ScriptGroup` depth or TOC limits are exceeded.
     * @throws MapParseError If string lengths exceed 16-bit limits.
     */
    void set_player_scripts(
        MapFile& map_file,
        std::span<const MapScriptList> script_lists,
        std::optional<std::uint16_t> list_chunk_version = std::nullopt
    );

    /**
     * @brief Formats a single `MapScript` into a human-readable IF / THEN / ELSE disassembly.
     */
    [[nodiscard]] std::string disassemble_script(const MapScript& script, std::size_t indent = 0u);

    /**
     * @brief Formats all player `MapScriptList` hierarchies into a human-readable disassembly.
     */
    [[nodiscard]] std::string disassemble_scripts(std::span<const MapScriptList> script_lists);

} // namespace lotm::map
