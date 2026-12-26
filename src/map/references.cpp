/**
 * @file src/map/references.cpp
 * @brief Implementation of zero-copy fast-path reference scanning for EA SAGE .map files.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <map/references.hpp>
#include <map/dict.hpp>
#include <map/exceptions.hpp>
#include <map/limits.hpp>
#include <map/refpack.hpp>
#include <map/scripts.hpp>
#include <map/terrain.hpp>

#include <core/endian.hpp>
#include <core/exceptions.hpp>
#include <core/mmap_file.hpp>

#include <algorithm>
#include <cctype>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <set>
#include <span>
#include <string>
#include <string_view>
#include <unordered_map>
#include <utility>
#include <variant>
#include <vector>

namespace lotm::map {

    namespace {

        [[nodiscard]] bool read_u16_le(
            std::span<const std::uint8_t> buf,
            std::size_t& pos,
            std::uint16_t& out
        ) noexcept {
            if (pos > buf.size() || buf.size() - pos < 2u) {
                return false;
            }
            std::uint16_t raw = 0;
            std::memcpy(&raw, buf.data() + pos, sizeof(raw));
            pos += 2u;
            out = lotm::core::from_little_endian(raw);
            return true;
        }

        [[nodiscard]] bool read_u32_le(
            std::span<const std::uint8_t> buf,
            std::size_t& pos,
            std::uint32_t& out
        ) noexcept {
            if (pos > buf.size() || buf.size() - pos < 4u) {
                return false;
            }
            std::uint32_t raw = 0;
            std::memcpy(&raw, buf.data() + pos, sizeof(raw));
            pos += 4u;
            out = lotm::core::from_little_endian(raw);
            return true;
        }

        [[nodiscard]] bool read_ascii_u16(
            std::span<const std::uint8_t> buf,
            std::size_t& pos,
            std::string_view& out
        ) noexcept {
            std::uint16_t len = 0;
            if (!read_u16_le(buf, pos, len) || len > buf.size() - pos) {
                return false;
            }
            out = std::string_view(
                reinterpret_cast<const char*>(buf.data() + pos),
                static_cast<std::size_t>(len)
            );
            pos += len;
            return true;
        }

        [[nodiscard]] bool is_ident_char(char ch) noexcept {
            const auto u = static_cast<unsigned char>(ch);
            return std::isalnum(u) != 0 || ch == '_';
        }

        [[nodiscard]] bool is_str_ident_char(char ch) noexcept {
            const auto u = static_cast<unsigned char>(ch);
            return std::isalnum(u) != 0 || ch == '_' || ch == '-' || ch == '.';
        }

        [[nodiscard]] bool is_sage_str_key(std::string_view value) noexcept {
            const std::size_t colon = value.find(':');
            if (colon == std::string_view::npos || colon < 2u || colon + 1u >= value.size()) {
                return false;
            }
            if (value.find(':', colon + 1u) != std::string_view::npos) {
                return false;
            }
            const auto first = static_cast<unsigned char>(value[0]);
            if (std::isalpha(first) == 0 && value[0] != '_') {
                return false;
            }
            for (std::size_t i = 0; i < colon; ++i) {
                if (!is_ident_char(value[i])) {
                    return false;
                }
            }
            for (std::size_t i = colon + 1u; i < value.size(); ++i) {
                if (!is_str_ident_char(value[i])) {
                    return false;
                }
            }
            const char last = value.back();
            return last != '.' && last != '-';
        }

        void add_whitespace_tokens(std::string_view text, std::set<std::string>& dest) {
            std::size_t i = 0;
            const std::size_t n = text.size();
            while (i < n) {
                while (i < n && std::isspace(static_cast<unsigned char>(text[i])) != 0) {
                    ++i;
                }
                const std::size_t start = i;
                while (i < n && std::isspace(static_cast<unsigned char>(text[i])) == 0) {
                    ++i;
                }
                if (i > start) {
                    dest.emplace(text.substr(start, i - start));
                }
            }
        }

        struct ReferenceAccumulator {
            std::set<std::string> objects{};
            std::set<std::string> audio_events{};
            std::set<std::string> upgrades{};
            std::set<std::string> sciences{};
            std::set<std::string> special_powers{};
            std::set<std::string> terrain_textures{};
            std::set<std::string> string_keys{};
            std::set<std::string> waypoint_names{};
            std::set<std::string> object_names{};
            std::set<std::string> original_owners{};
        };

        [[nodiscard]] bool parse_inline_chunk(
            std::span<const std::uint8_t> buf,
            std::size_t& pos,
            const std::unordered_map<std::uint32_t, std::string>& toc_map,
            std::string_view& name_out,
            std::uint16_t& version_out,
            std::span<const std::uint8_t>& payload_out
        ) noexcept {
            std::uint32_t id = 0;
            std::uint32_t data_size = 0;
            if (!read_u32_le(buf, pos, id) ||
                !read_u16_le(buf, pos, version_out) ||
                !read_u32_le(buf, pos, data_size) ||
                data_size > buf.size() - pos) {
                return false;
            }
            const auto it = toc_map.find(id);
            name_out = (it != toc_map.end()) ? std::string_view(it->second) : std::string_view{};
            payload_out = buf.subspan(pos, data_size);
            pos += data_size;
            return true;
        }

        void scan_world_info(
            std::span<const std::uint8_t> payload,
            const std::unordered_map<std::uint32_t, std::string>& toc_map,
            ReferenceAccumulator& acc
        ) {
            const auto dict = decode_dict(payload, toc_map);
            if (!dict.has_value()) {
                return;
            }
            for (const auto& entry : *dict) {
                const auto* str_val = std::get_if<std::string>(&entry.value);
                if (str_val == nullptr || str_val->empty()) {
                    continue;
                }
                if (is_sage_str_key(*str_val)) {
                    acc.string_keys.insert(*str_val);
                }
            }
        }

        void scan_objects_list(
            std::span<const std::uint8_t> payload,
            const std::unordered_map<std::uint32_t, std::string>& toc_map,
            ReferenceAccumulator& acc
        ) {
            std::size_t pos = 0;
            while (pos < payload.size()) {
                std::string_view child_name;
                std::uint16_t child_ver = 0;
                std::span<const std::uint8_t> child_payload;
                if (!parse_inline_chunk(payload, pos, toc_map, child_name, child_ver, child_payload)) {
                    break;
                }
                if (child_name != "Object") {
                    continue;
                }

                // Placement header: x, y, z, angle (4 floats) + road_options (u32) = 20 bytes
                if (child_payload.size() < 22u) {
                    continue;
                }
                std::size_t opos = 20u;
                std::string_view type_name;
                if (!read_ascii_u16(child_payload, opos, type_name)) {
                    continue;
                }

                bool has_waypoint_name = false;
                if (opos < child_payload.size()) {
                    if (const auto dict = decode_dict(child_payload, toc_map, opos)) {
                        for (const auto& entry : *dict) {
                            const auto* str_val = std::get_if<std::string>(&entry.value);
                            if (str_val == nullptr || str_val->empty()) {
                                continue;
                            }
                            if (entry.key_name == "waypointName") {
                                has_waypoint_name = true;
                                acc.waypoint_names.insert(*str_val);
                            }
                            else if (entry.key_name == "objectName") {
                                acc.object_names.insert(*str_val);
                            }
                            else if (entry.key_name == "originalOwner") {
                                acc.original_owners.insert(*str_val);
                            }
                            else if (entry.key_name == "objectUpgradesList") {
                                add_whitespace_tokens(*str_val, acc.upgrades);
                            }
                        }
                    }
                }

                const bool is_waypoint = has_waypoint_name ||
                    type_name == "*Waypoints/Waypoint" ||
                    (!type_name.empty() && type_name[0] == '*');
                if (!is_waypoint && !type_name.empty()) {
                    acc.objects.emplace(type_name);
                }
            }
        }

        // Parses SAGE BuildListInfo items inside SidesList or top-level BuildLists when present.
        [[nodiscard]] bool scan_build_list_items(
            std::span<const std::uint8_t> buf,
            std::size_t& pos,
            std::uint32_t item_count,
            ReferenceAccumulator& acc
        ) {
            for (std::uint32_t i = 0; i < item_count; ++i) {
                std::string_view building_name;
                std::string_view template_name;
                if (!read_ascii_u16(buf, pos, building_name) ||
                    !read_ascii_u16(buf, pos, template_name)) {
                    return false;
                }
                if (!template_name.empty()) {
                    acc.objects.emplace(template_name);
                }
                // 3 floats position + 1 float angle + u8 initially_built + u32 num_rebuilds = 21 bytes
                if (buf.size() - pos < 21u) {
                    return false;
                }
                pos += 21u;
                std::string_view script_name;
                if (!read_ascii_u16(buf, pos, script_name)) {
                    return false;
                }
                // u32 health + 5 u8 flags = 9 bytes
                if (buf.size() - pos < 9u) {
                    return false;
                }
                pos += 9u;
            }
            return true;
        }

        void scan_sides_list(
            std::span<const std::uint8_t> payload,
            const std::unordered_map<std::uint32_t, std::string>& toc_map,
            ReferenceAccumulator& acc
        ) {
            if (payload.size() < 5u) {
                return;
            }
            std::size_t pos = 1u; // lead byte (0 or 1 in v6)
            std::uint32_t side_count = 0;
            if (!read_u32_le(payload, pos, side_count)) {
                return;
            }
            for (std::uint32_t i = 0; i < side_count; ++i) {
                std::size_t consumed = 0;
                const auto dict = decode_dict(payload, toc_map, pos, &consumed);
                if (!dict.has_value()) {
                    return;
                }
                pos += consumed;
                std::uint32_t build_count = 0;
                if (!read_u32_le(payload, pos, build_count)) {
                    return;
                }
                if (build_count > 0u && !scan_build_list_items(payload, pos, build_count, acc)) {
                    return;
                }
            }
        }

        void scan_build_lists(
            std::span<const std::uint8_t> payload,
            ReferenceAccumulator& acc
        ) {
            std::size_t pos = 0;
            std::uint32_t side_count = 0;
            if (!read_u32_le(payload, pos, side_count)) {
                return;
            }
            for (std::uint32_t i = 0; i < side_count; ++i) {
                std::uint32_t faction_key = 0;
                std::uint32_t item_count = 0;
                if (!read_u32_le(payload, pos, faction_key) ||
                    !read_u32_le(payload, pos, item_count)) {
                    return;
                }
                if (item_count > 0u && !scan_build_list_items(payload, pos, item_count, acc)) {
                    return;
                }
            }
        }

        void scan_teams(
            std::span<const std::uint8_t> payload,
            const std::unordered_map<std::uint32_t, std::string>& toc_map,
            ReferenceAccumulator& acc
        ) {
            std::size_t pos = 0;
            std::uint32_t team_count = 0;
            if (!read_u32_le(payload, pos, team_count)) {
                return;
            }
            for (std::uint32_t i = 0; i < team_count; ++i) {
                std::size_t consumed = 0;
                const auto dict = decode_dict(payload, toc_map, pos, &consumed);
                if (!dict.has_value()) {
                    return;
                }
                pos += consumed;
                for (const auto& entry : *dict) {
                    const auto* str_val = std::get_if<std::string>(&entry.value);
                    if (str_val == nullptr || str_val->empty()) {
                        continue;
                    }
                    if (entry.key_name.starts_with("teamUnitType")) {
                        acc.objects.insert(*str_val);
                    }
                    else if (entry.key_name.starts_with("teamUnitUpgradeList")) {
                        add_whitespace_tokens(*str_val, acc.upgrades);
                    }
                }
            }
        }

        void scan_script_leaf(
            std::span<const std::uint8_t> payload,
            ReferenceAccumulator& acc
        ) {
            std::size_t pos = 0;
            std::uint32_t opcode = 0;
            std::uint32_t name_key = 0;
            std::uint32_t param_count = 0;
            if (!read_u32_le(payload, pos, opcode) ||
                !read_u32_le(payload, pos, name_key) ||
                !read_u32_le(payload, pos, param_count)) {
                return;
            }

            for (std::uint32_t i = 0; i < param_count; ++i) {
                std::uint32_t ptype = 0;
                if (!read_u32_le(payload, pos, ptype)) {
                    return;
                }
                if (ptype == SCRIPT_PARAM_COORD3D) { // COORD3D (3 IEEE-754 floats)
                    if (payload.size() - pos < 12u) {
                        return;
                    }
                    pos += 12u;
                    continue;
                }

                std::uint32_t raw_int = 0;
                std::uint32_t raw_real = 0;
                std::string_view str_val;
                if (!read_u32_le(payload, pos, raw_int) ||
                    !read_u32_le(payload, pos, raw_real) ||
                    !read_ascii_u16(payload, pos, str_val)) {
                    return;
                }
                if (str_val.empty()) {
                    continue;
                }

                switch (ptype) {
                case 15u: // OBJECT_TYPE
                    acc.objects.emplace(str_val);
                    break;
                case 61u: // OBJECT_TYPE_LIST (capture single-token template names; skip list labels with spaces)
                    if (str_val.find(' ') == std::string_view::npos) {
                        acc.objects.emplace(str_val);
                    }
                    break;
                case 12u: // SOUND
                case 21u: // DIALOG
                case 22u: // MUSIC
                    acc.audio_events.emplace(str_val);
                    break;
                case 25u: // LOCALIZED_TEXT
                    acc.string_keys.emplace(str_val);
                    break;
                case 31u: // SPECIAL_POWER
                    acc.special_powers.emplace(str_val);
                    break;
                case 32u: // SCIENCE
                    acc.sciences.emplace(str_val);
                    break;
                case 33u: // UPGRADE
                    acc.upgrades.emplace(str_val);
                    break;
                default:
                    if (is_sage_str_key(str_val)) {
                        acc.string_keys.emplace(str_val);
                    }
                    break;
                }
            }
        }

        void scan_player_scripts_list(
            std::span<const std::uint8_t> payload,
            const std::unordered_map<std::uint32_t, std::string>& toc_map,
            ReferenceAccumulator& acc
        ) {
            struct ScriptFrame {
                std::string_view name{};
                std::uint16_t version{ 0 };
                std::span<const std::uint8_t> data{};
                std::size_t depth{ 0 };
            };

            std::vector<ScriptFrame> stack;
            stack.push_back(ScriptFrame{ "PlayerScriptsList", 0u, payload, 1u });

            while (!stack.empty()) {
                const ScriptFrame frame = stack.back();
                stack.pop_back();

                if (frame.depth > MAX_MAP_CHUNK_DEPTH) {
                    throw MapSecurityError(
                        "Map script nesting depth exceeds maximum limit (" +
                        std::to_string(MAX_MAP_CHUNK_DEPTH) + ")."
                    );
                }

                if (frame.name == "PlayerScriptsList" ||
                    frame.name == "ScriptList" ||
                    frame.name == "OrCondition") {
                    std::size_t pos = 0;
                    while (pos < frame.data.size()) {
                        std::string_view child_name;
                        std::uint16_t child_ver = 0;
                        std::span<const std::uint8_t> child_payload;
                        if (!parse_inline_chunk(
                            frame.data, pos, toc_map, child_name, child_ver, child_payload
                        )) {
                            break;
                        }
                        stack.push_back(ScriptFrame{
                            child_name, child_ver, child_payload, frame.depth + 1u
                            });
                    }
                }
                else if (frame.name == "ScriptGroup") {
                    std::size_t pos = 0;
                    std::string_view group_name;
                    if (!read_ascii_u16(frame.data, pos, group_name) || frame.data.size() - pos < 2u) {
                        continue;
                    }
                    pos += 2u; // is_active, is_subroutine
                    while (pos < frame.data.size()) {
                        std::string_view child_name;
                        std::uint16_t child_ver = 0;
                        std::span<const std::uint8_t> child_payload;
                        if (!parse_inline_chunk(
                            frame.data, pos, toc_map, child_name, child_ver, child_payload
                        )) {
                            break;
                        }
                        stack.push_back(ScriptFrame{
                            child_name, child_ver, child_payload, frame.depth + 1u
                            });
                    }
                }
                else if (frame.name == "Script") {
                    std::size_t pos = 0;
                    std::string_view s_name;
                    std::string_view s_comment;
                    std::string_view s_cond_comment;
                    std::string_view s_act_comment;
                    if (!read_ascii_u16(frame.data, pos, s_name) ||
                        !read_ascii_u16(frame.data, pos, s_comment) ||
                        !read_ascii_u16(frame.data, pos, s_cond_comment) ||
                        !read_ascii_u16(frame.data, pos, s_act_comment) ||
                        frame.data.size() - pos < 6u) {
                        continue;
                    }
                    pos += 6u; // is_active, is_one_shot, easy, normal, hard, is_subroutine
                    if (frame.version >= 2u) {
                        std::uint32_t delay = 0;
                        if (!read_u32_le(frame.data, pos, delay)) {
                            continue;
                        }
                    }
                    if (frame.version >= 4u) {
                        std::string_view s4;
                        std::string_view s5;
                        if (frame.data.size() - pos < 7u) {
                            continue;
                        }
                        pos += 7u;
                        if (!read_ascii_u16(frame.data, pos, s4) ||
                            !read_ascii_u16(frame.data, pos, s5)) {
                            continue;
                        }
                    }
                    while (pos < frame.data.size()) {
                        std::string_view child_name;
                        std::uint16_t child_ver = 0;
                        std::span<const std::uint8_t> child_payload;
                        if (!parse_inline_chunk(
                            frame.data, pos, toc_map, child_name, child_ver, child_payload
                        )) {
                            break;
                        }
                        stack.push_back(ScriptFrame{
                            child_name, child_ver, child_payload, frame.depth + 1u
                            });
                    }
                }
                else if (frame.name == "Condition" ||
                    frame.name == "ScriptAction" ||
                    frame.name == "ScriptActionFalse") {
                    scan_script_leaf(frame.data, acc);
                }
            }
        }

        void scan_blend_tile_textures(
            std::span<const std::uint8_t> payload,
            std::uint16_t version,
            std::uint32_t width,
            std::uint32_t height,
            ReferenceAccumulator& acc
        ) {
            if (width == 0u || height == 0u) {
                return;
            }
            std::uint64_t bytes_per_cell = 0;
            std::uint64_t bitfield_count = 0;
            if (version == 14u) {
                bytes_per_cell = 14ULL;
                bitfield_count = 4ULL;
            }
            else if (version == 15u) {
                bytes_per_cell = 14ULL;
                bitfield_count = 5ULL;
            }
            else if (version == 18u) {
                bytes_per_cell = 15ULL;
                bitfield_count = 6ULL;
            }
            else {
                return;
            }

            const std::uint64_t w = static_cast<std::uint64_t>(width);
            const std::uint64_t h = static_cast<std::uint64_t>(height);
            if (payload.size() < 20u) {
                return;
            }
            const std::uint64_t max_body = static_cast<std::uint64_t>(payload.size() - 20u);
            const std::uint64_t max_cells = max_body / bytes_per_cell;
            if (w > max_cells / h) {
                return;
            }
            const std::uint64_t cells = w * h;
            const std::uint64_t cell_bytes = cells * bytes_per_cell;
            const std::uint64_t row_bits = (w + 7ULL) / 8ULL;
            const std::uint64_t remaining_after_cells = max_body - cell_bytes;
            if (row_bits > remaining_after_cells / h) {
                return;
            }
            const std::uint64_t bitfield_bytes = row_bits * h;
            if (bitfield_bytes > remaining_after_cells / bitfield_count) {
                return;
            }
            const std::uint64_t tex_hdr_off = 4ULL + cell_bytes + bitfield_count * bitfield_bytes;

            std::size_t pos = static_cast<std::size_t>(tex_hdr_off);
            std::uint32_t num_bitmap = 0;
            std::uint32_t num_blended = 0;
            std::uint32_t num_cliff = 0;
            std::uint32_t class_count = 0;
            if (!read_u32_le(payload, pos, num_bitmap) ||
                !read_u32_le(payload, pos, num_blended) ||
                !read_u32_le(payload, pos, num_cliff) ||
                !read_u32_le(payload, pos, class_count) ||
                class_count > MAX_BLEND_TEXTURE_CLASSES) {
                return;
            }

            for (std::uint32_t i = 0; i < class_count; ++i) {
                if (payload.size() - pos < 16u) {
                    return;
                }
                pos += 16u; // first_tile, num_tiles, tile_width, unk
                std::string_view tex_name;
                if (!read_ascii_u16(payload, pos, tex_name)) {
                    return;
                }
                if (!tex_name.empty()) {
                    acc.terrain_textures.emplace(tex_name);
                }
            }
        }

    } // namespace

    MapReferenceSet extract_map_references(
        std::span<const std::uint8_t> raw_bytes,
        bool include_terrain,
        std::optional<std::size_t> max_bytes
    ) {
        const std::size_t effective_max_bytes = resolve_map_max_bytes(max_bytes);

        std::vector<std::uint8_t> decompressed_storage;
        std::span<const std::uint8_t> buf = raw_bytes;
        if (is_ear_compressed(raw_bytes)) {
            decompressed_storage = decompress_ear_refpack(raw_bytes, effective_max_bytes);
            buf = decompressed_storage;
        }
        else if (raw_bytes.size() > effective_max_bytes) {
            throw MapSecurityError(
                "Uncompressed map size (" + std::to_string(raw_bytes.size()) +
                " bytes) exceeds maximum limit (" + std::to_string(effective_max_bytes) + " bytes)."
            );
        }

        if (buf.size() < 8u ||
            std::string_view(reinterpret_cast<const char*>(buf.data()), 4u) != CKMP_MAGIC) {
            throw MapParseError("Invalid SAGE map: missing 'CkMp' header magic.");
        }

        std::size_t pos = 4u;
        std::uint32_t toc_count = 0;
        if (!read_u32_le(buf, pos, toc_count)) {
            throw MapParseError("Truncated CkMp TOC entry count.");
        }
        if (toc_count > MAX_MAP_TOC_ENTRIES) {
            throw MapSecurityError(
                "CkMp TOC entry count (" + std::to_string(toc_count) +
                ") exceeds limit (" + std::to_string(MAX_MAP_TOC_ENTRIES) + ")."
            );
        }

        const std::size_t toc_reserve = (std::min<std::size_t>)(toc_count, (buf.size() - pos) / 5u);
        std::unordered_map<std::uint32_t, std::string> toc_map;
        toc_map.reserve(toc_reserve);
        for (std::uint32_t i = 0; i < toc_count; ++i) {
            if (pos >= buf.size()) {
                throw MapParseError("Truncated CkMp TOC entry string length.");
            }
            const std::uint8_t name_len = buf[pos++];
            if (name_len > buf.size() - pos) {
                throw MapParseError("Truncated CkMp TOC entry string bytes.");
            }
            std::string name(
                reinterpret_cast<const char*>(buf.data() + pos),
                static_cast<std::size_t>(name_len)
            );
            pos += name_len;

            std::uint32_t id = 0;
            if (!read_u32_le(buf, pos, id)) {
                throw MapParseError("Truncated CkMp TOC entry ID.");
            }
            toc_map.emplace(id, std::move(name));
        }

        ReferenceAccumulator acc;
        std::uint32_t hm_width = 0;
        std::uint32_t hm_height = 0;
        std::span<const std::uint8_t> blend_payload;
        std::uint16_t blend_version = 0;
        bool has_blend = false;

        while (pos < buf.size()) {
            if (buf.size() - pos < 10u) {
                throw MapParseError(
                    "Truncated CkMp chunk header at byte offset " + std::to_string(pos) + "."
                );
            }
            const std::size_t chunk_offset = pos;
            std::uint32_t id = 0;
            std::uint16_t version = 0;
            std::uint32_t data_size = 0;
            (void)read_u32_le(buf, pos, id);
            (void)read_u16_le(buf, pos, version);
            (void)read_u32_le(buf, pos, data_size);

            if (data_size > buf.size() - pos) {
                throw MapParseError(
                    "CkMp chunk payload exceeds enclosing bounds at byte offset " +
                    std::to_string(chunk_offset) + "."
                );
            }

            const std::span<const std::uint8_t> payload = buf.subspan(pos, data_size);
            pos += data_size;

            const auto name_it = toc_map.find(id);
            if (name_it == toc_map.end()) {
                continue;
            }
            const std::string_view chunk_name = name_it->second;

            if (chunk_name == "HeightMapData") {
                if (include_terrain && payload.size() >= 8u) {
                    std::size_t hpos = 0;
                    (void)read_u32_le(payload, hpos, hm_width);
                    (void)read_u32_le(payload, hpos, hm_height);
                }
            }
            else if (chunk_name == "BlendTileData") {
                if (include_terrain) {
                    blend_payload = payload;
                    blend_version = version;
                    has_blend = true;
                }
            }
            else if (chunk_name == "WorldInfo") {
                scan_world_info(payload, toc_map, acc);
            }
            else if (chunk_name == "ObjectsList") {
                scan_objects_list(payload, toc_map, acc);
            }
            else if (chunk_name == "SidesList") {
                scan_sides_list(payload, toc_map, acc);
            }
            else if (chunk_name == "BuildLists") {
                scan_build_lists(payload, acc);
            }
            else if (chunk_name == "Teams") {
                scan_teams(payload, toc_map, acc);
            }
            else if (chunk_name == "PlayerScriptsList") {
                scan_player_scripts_list(payload, toc_map, acc);
            }
            // All other chunks (GlobalLighting, RiverAreas, StandingWaterAreas, StandingWaveAreas,
            // NamedCameras, CameraAnimationList, PostEffectsChunk, SkyboxSettings, Roads, etc.)
            // are skipped in O(1) via pos += data_size above.
        }

        if (include_terrain && has_blend && hm_width > 0u && hm_height > 0u) {
            scan_blend_tile_textures(blend_payload, blend_version, hm_width, hm_height, acc);
        }

        MapReferenceSet result;
        result.objects.assign(acc.objects.begin(), acc.objects.end());
        result.audio_events.assign(acc.audio_events.begin(), acc.audio_events.end());
        result.upgrades.assign(acc.upgrades.begin(), acc.upgrades.end());
        result.sciences.assign(acc.sciences.begin(), acc.sciences.end());
        result.special_powers.assign(acc.special_powers.begin(), acc.special_powers.end());
        result.terrain_textures.assign(acc.terrain_textures.begin(), acc.terrain_textures.end());
        result.string_keys.assign(acc.string_keys.begin(), acc.string_keys.end());
        result.waypoint_names.assign(acc.waypoint_names.begin(), acc.waypoint_names.end());
        result.object_names.assign(acc.object_names.begin(), acc.object_names.end());
        result.original_owners.assign(acc.original_owners.begin(), acc.original_owners.end());
        return result;
    }

    MapReferenceSet extract_map_references(
        const std::filesystem::path& file_path,
        bool include_terrain,
        std::optional<std::size_t> max_bytes
    ) {
        const std::size_t effective_max_bytes = resolve_map_max_bytes(max_bytes);
        try {
            const lotm::core::MMapFile mapped(file_path, effective_max_bytes);
            const std::string_view sv = mapped.view();
            const std::span<const std::uint8_t> bytes(
                reinterpret_cast<const std::uint8_t*>(sv.data()),
                sv.size()
            );
            return extract_map_references(bytes, include_terrain, effective_max_bytes);
        }
        catch (const lotm::core::FileSizeLimitError& err) {
            throw MapSecurityError(err.what());
        }
        catch (const lotm::core::IoError& err) {
            throw MapIoError(err.what());
        }
        catch (const lotm::core::CoreError& err) {
            throw MapError(err.what());
        }
    }

} // namespace lotm::map
