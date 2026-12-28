/**
 * @file src/map/world.cpp
 * @brief Implementation of SAGE world chunk decoders, lossless encoders, and MapBuilder.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <map/world.hpp>
#include <map/exceptions.hpp>
#include <map/limits.hpp>

#include <core/endian.hpp>

#include <algorithm>
#include <bit>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <limits>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>
#include <variant>
#include <vector>

namespace lotm::map {

    namespace {

        static_assert(sizeof(float) == sizeof(std::uint32_t), "IEEE-754 32-bit float required.");
        inline constexpr std::size_t GLOBAL_LIGHTING_FLOAT_COUNT = 335u;

        struct TocRollbackGuard {
            MapFile& map_file;
            std::size_t saved_size;
            bool committed{ false };
            explicit TocRollbackGuard(MapFile& mf) noexcept
                : map_file(mf), saved_size(mf.toc().size()) {}
            ~TocRollbackGuard() {
                if (!committed) {
                    map_file.rollback_toc(saved_size);
                }
            }
        };

        [[nodiscard]] std::uint32_t compute_children_data_size(
            const std::vector<MapChunk>& children
        ) {
            constexpr std::uint64_t kMaxU32 = (std::numeric_limits<std::uint32_t>::max)();
            std::uint64_t total = 0;
            for (const auto& child : children) {
                const std::uint64_t entry_size = 10ULL + static_cast<std::uint64_t>(child.data_size);
                if (entry_size > kMaxU32 - total) {
                    throw MapSecurityError("Child chunk container size exceeds 32-bit chunk limit.");
                }
                total += entry_size;
            }
            return static_cast<std::uint32_t>(total);
        }

        [[nodiscard]] std::int32_t checked_round_i32(float value) {
            if (!std::isfinite(value)) {
                throw MapParseError("PolygonTriggers coordinate must be finite.");
            }
            const double rounded = std::round(static_cast<double>(value));
            constexpr double kMin = static_cast<double>((std::numeric_limits<std::int32_t>::min)());
            constexpr double kMax = static_cast<double>((std::numeric_limits<std::int32_t>::max)());
            if (rounded < kMin || rounded > kMax) {
                throw MapParseError("PolygonTriggers coordinate exceeds signed 32-bit integer range.");
            }
            return static_cast<std::int32_t>(rounded);
        }
        inline constexpr std::uint32_t MAX_BUILDER_DIMENSION = 2048u;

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

        [[nodiscard]] bool read_i32_le(
            std::span<const std::uint8_t> buf,
            std::size_t& pos,
            std::int32_t& out
        ) noexcept {
            std::uint32_t raw = 0;
            if (!read_u32_le(buf, pos, raw)) {
                return false;
            }
            out = static_cast<std::int32_t>(raw);
            return true;
        }

        [[nodiscard]] bool read_f32_le(
            std::span<const std::uint8_t> buf,
            std::size_t& pos,
            float& out
        ) noexcept {
            std::uint32_t bits = 0;
            if (!read_u32_le(buf, pos, bits)) {
                return false;
            }
            out = std::bit_cast<float>(bits);
            return true;
        }

        [[nodiscard]] bool read_ascii_u16(
            std::span<const std::uint8_t> buf,
            std::size_t& pos,
            std::string& out
        ) {
            std::uint16_t len = 0;
            if (!read_u16_le(buf, pos, len) || len > buf.size() - pos) {
                return false;
            }
            out.assign(
                reinterpret_cast<const char*>(buf.data() + pos),
                static_cast<std::size_t>(len)
            );
            pos += len;
            return true;
        }

        void append_u16_le(std::vector<std::uint8_t>& out, std::uint16_t value) {
            const std::uint16_t le = lotm::core::to_little_endian(value);
            const std::size_t old_size = out.size();
            out.resize(old_size + sizeof(le));
            std::memcpy(out.data() + old_size, &le, sizeof(le));
        }

        void append_u32_le(std::vector<std::uint8_t>& out, std::uint32_t value) {
            const std::uint32_t le = lotm::core::to_little_endian(value);
            const std::size_t old_size = out.size();
            out.resize(old_size + sizeof(le));
            std::memcpy(out.data() + old_size, &le, sizeof(le));
        }

        void append_i32_le(std::vector<std::uint8_t>& out, std::int32_t value) {
            append_u32_le(out, static_cast<std::uint32_t>(value));
        }

        void append_f32_le(std::vector<std::uint8_t>& out, float value) {
            append_u32_le(out, std::bit_cast<std::uint32_t>(value));
        }

        void append_ascii_u16(std::vector<std::uint8_t>& out, std::string_view text) {
            if (text.size() > (std::numeric_limits<std::uint16_t>::max)()) {
                throw MapParseError("ASCII string exceeds 65535 bytes.");
            }
            append_u16_le(out, static_cast<std::uint16_t>(text.size()));
            out.insert(out.end(), text.begin(), text.end());
        }

        void upsert_leaf_chunk(
            MapFile& map_file,
            std::string_view chunk_name,
            std::uint16_t default_version,
            std::vector<std::uint8_t> payload,
            std::optional<std::uint16_t> forced_version = std::nullopt
        ) {
            const std::uint32_t id = map_file.ensure_toc_entry(chunk_name);
            const auto payload_size = static_cast<std::uint32_t>(payload.size());
            if (auto* existing = map_file.find_chunk(chunk_name)) {
                existing->id = id;
                if (forced_version.has_value()) {
                    existing->version = *forced_version;
                }
                existing->is_container = false;
                existing->children.clear();
                existing->data = std::move(payload);
                existing->data_size = payload_size;
            }
            else {
                MapChunk chunk;
                chunk.id = id;
                chunk.name = std::string(chunk_name);
                chunk.version = forced_version.value_or(default_version);
                chunk.is_container = false;
                chunk.data = std::move(payload);
                chunk.data_size = payload_size;
                map_file.chunks().push_back(std::move(chunk));
            }
        }

        [[nodiscard]] bool decode_build_item(
            std::span<const std::uint8_t> buf,
            std::size_t& pos,
            MapBuildListItem& item
        ) {
            if (!read_ascii_u16(buf, pos, item.building_name) ||
                !read_ascii_u16(buf, pos, item.template_name) ||
                !read_f32_le(buf, pos, item.x) ||
                !read_f32_le(buf, pos, item.y) ||
                !read_f32_le(buf, pos, item.z) ||
                !read_f32_le(buf, pos, item.angle) ||
                pos >= buf.size()) {
                return false;
            }
            item.initially_built = (buf[pos++] != 0u);
            if (!read_u32_le(buf, pos, item.num_rebuilds) ||
                !read_ascii_u16(buf, pos, item.script_name) ||
                !read_u32_le(buf, pos, item.health) ||
                buf.size() - pos < 5u) {
                return false;
            }
            for (std::size_t i = 0; i < 5u; ++i) {
                item.flags[i] = buf[pos++];
            }
            return true;
        }

        void encode_build_item(const MapBuildListItem& item, std::vector<std::uint8_t>& out) {
            append_ascii_u16(out, item.building_name);
            append_ascii_u16(out, item.template_name);
            append_f32_le(out, item.x);
            append_f32_le(out, item.y);
            append_f32_le(out, item.z);
            append_f32_le(out, item.angle);
            out.push_back(item.initially_built ? 1u : 0u);
            append_u32_le(out, item.num_rebuilds);
            append_ascii_u16(out, item.script_name);
            append_u32_le(out, item.health);
            out.insert(out.end(), item.flags.begin(), item.flags.end());
        }

        [[nodiscard]] std::vector<std::uint8_t> build_heightmap_v5_payload(
            std::uint32_t width,
            std::uint32_t height,
            std::uint32_t border,
            std::span<const std::uint16_t> elevations
        ) {
            std::vector<std::uint8_t> out;
            out.reserve(28u + elevations.size() * 2u);
            append_u32_le(out, width);
            append_u32_le(out, height);
            append_u32_le(out, border);
            append_u32_le(out, 1u); // 1 border rect
            append_u32_le(out, width - 2u * border);
            append_u32_le(out, height - 2u * border);
            append_u32_le(out, static_cast<std::uint32_t>(elevations.size()));
            for (const std::uint16_t h : elevations) {
                append_u16_le(out, h);
            }
            return out;
        }

        [[nodiscard]] std::vector<std::uint8_t> build_blendtile_payload(
            std::uint32_t width,
            std::uint32_t height,
            std::uint16_t version,
            std::span<const std::uint16_t> tile_indices,
            const std::vector<std::string>& textures
        ) {
            const std::size_t cells = static_cast<std::size_t>(width) * static_cast<std::size_t>(height);
            const std::size_t row_bits = (static_cast<std::size_t>(width) + 7u) / 8u;
            const std::size_t bitfield_bytes = row_bits * static_cast<std::size_t>(height);
            const std::size_t bytes_per_cell = (version == 18u) ? 15u : 14u;
            const std::size_t bitfield_count = (version == 15u) ? 5u : 6u;

            std::vector<std::uint8_t> out;
            const std::size_t grid_total = 4u + bytes_per_cell * cells + bitfield_count * bitfield_bytes;
            out.reserve(grid_total + 64u + textures.size() * 32u);

            append_u32_le(out, static_cast<std::uint32_t>(cells));
            for (const std::uint16_t tile : tile_indices) {
                append_u16_le(out, tile);
            }
            // Remaining cell grids + bitfield planes zero-initialized (blends, cliffs, passability)
            out.resize(grid_total, 0u);

            const std::uint32_t num_bitmap = static_cast<std::uint32_t>(textures.size()) * 4u;
            append_u32_le(out, num_bitmap);
            append_u32_le(out, 1u); // num_blended_tiles (1-based)
            append_u32_le(out, 1u); // num_cliff_info (1-based)
            append_u32_le(out, static_cast<std::uint32_t>(textures.size()));

            std::uint32_t first_tile = 0;
            for (const auto& tex : textures) {
                append_u32_le(out, first_tile);
                append_u32_le(out, 4u); // num_tiles (2x2)
                append_u32_le(out, 2u); // tile_width
                append_u32_le(out, 0u); // unk
                append_ascii_u16(out, tex);
                first_tile += 4u;
            }
            out.insert(out.end(), 8u, 0u); // 8-byte sentinel tail
            return out;
        }

        [[nodiscard]] MapSide make_default_side(
            std::string_view name,
            std::string_view display_name,
            std::string_view faction,
            bool is_human
        ) {
            MapSide side;
            side.properties = {
                { 0u, "playerName", MapDictValueType::AsciiString, std::string(name) },
                { 0u, "playerIsHuman", MapDictValueType::Bool, is_human },
                { 0u, "playerDisplayName", MapDictValueType::UnicodeString, std::string(display_name) },
                { 0u, "playerFaction", MapDictValueType::AsciiString, std::string(faction) },
                { 0u, "playerAllies", MapDictValueType::AsciiString, std::string() },
                { 0u, "playerEnemies", MapDictValueType::AsciiString, std::string() }
            };
            return side;
        }

        [[nodiscard]] MapTeam make_default_team(std::string_view team_name, std::string_view owner) {
            MapTeam team;
            team.properties = {
                { 0u, "teamName", MapDictValueType::AsciiString, std::string(team_name) },
                { 0u, "teamOwner", MapDictValueType::AsciiString, std::string(owner) },
                { 0u, "teamIsSingleton", MapDictValueType::Bool, true }
            };
            return team;
        }

    } // namespace

    std::vector<MapDictEntry> decode_world_info(const MapFile& map_file) {
        const auto* wi = map_file.find_chunk("WorldInfo");
        if (wi == nullptr) {
            return {};
        }
        auto decoded = decode_dict(wi->data, map_file.toc_map());
        if (!decoded.has_value()) {
            throw MapParseError("Malformed Dict in WorldInfo chunk.");
        }
        return *decoded;
    }

    void set_world_info(MapFile& map_file, std::span<const MapDictEntry> entries) {
        TocRollbackGuard toc_guard(map_file);
        auto bytes = map_file.encode_dict_entries(entries);
        upsert_leaf_chunk(map_file, "WorldInfo", 1u, std::move(bytes));
        toc_guard.committed = true;
    }

    std::optional<MapObject> decode_object(
        const MapChunk& object_chunk,
        const std::unordered_map<std::uint32_t, std::string>& toc_map
    ) {
        const std::span<const std::uint8_t> buf = object_chunk.data;
        std::size_t pos = 0;

        MapObject obj;
        obj.chunk_version = object_chunk.version;
        if (!read_f32_le(buf, pos, obj.x) ||
            !read_f32_le(buf, pos, obj.y) ||
            !read_f32_le(buf, pos, obj.z) ||
            !read_f32_le(buf, pos, obj.angle) ||
            !read_u32_le(buf, pos, obj.road_options) ||
            !read_ascii_u16(buf, pos, obj.type_name)) {
            return std::nullopt;
        }

        if (pos < buf.size()) {
            auto props = decode_dict(buf, toc_map, pos);
            if (!props.has_value()) {
                return std::nullopt;
            }
            obj.properties = std::move(*props);
        }
        return obj;
    }

    std::vector<std::uint8_t> encode_object(const MapObject& obj, MapFile& map_file) {
        std::vector<std::uint8_t> out;
        append_f32_le(out, obj.x);
        append_f32_le(out, obj.y);
        append_f32_le(out, obj.z);
        append_f32_le(out, obj.angle);
        append_u32_le(out, obj.road_options);
        append_ascii_u16(out, obj.type_name);
        const auto dict_bytes = map_file.encode_dict_entries(obj.properties);
        out.insert(out.end(), dict_bytes.begin(), dict_bytes.end());
        return out;
    }

    std::vector<MapObject> decode_objects(const MapFile& map_file) {
        std::vector<MapObject> result;
        const auto* objs = map_file.find_chunk("ObjectsList");
        if (objs == nullptr) {
            return result;
        }
        if (!objs->is_container && !objs->data.empty()) {
            throw MapParseError("Corrupted ObjectsList container payload.");
        }
        result.reserve(objs->children.size());
        for (const auto& child : objs->children) {
            if (child.name != "Object") {
                continue;
            }
            auto decoded = decode_object(child, map_file.toc_map());
            if (!decoded.has_value()) {
                throw MapParseError("Malformed Object chunk payload in ObjectsList.");
            }
            result.push_back(std::move(*decoded));
        }
        return result;
    }

    void set_objects(MapFile& map_file, std::span<const MapObject> objects) {
        TocRollbackGuard toc_guard(map_file);
        const std::uint32_t id_list = map_file.ensure_toc_entry("ObjectsList");
        const std::uint32_t id_obj = map_file.ensure_toc_entry("Object");

        std::vector<MapChunk> children;
        children.reserve(objects.size());
        for (const auto& obj : objects) {
            MapChunk child;
            child.id = id_obj;
            child.name = "Object";
            child.version = obj.chunk_version;
            child.data = encode_object(obj, map_file);
            child.data_size = static_cast<std::uint32_t>(child.data.size());
            children.push_back(std::move(child));
        }

        const std::uint32_t total_size = compute_children_data_size(children);
        if (auto* existing = map_file.find_chunk("ObjectsList")) {
            existing->id = id_list;
            existing->is_container = true;
            existing->data.clear();
            existing->children = std::move(children);
            existing->data_size = total_size;
        }
        else {
            MapChunk list;
            list.id = id_list;
            list.name = "ObjectsList";
            list.version = 3u;
            list.is_container = true;
            list.children = std::move(children);
            list.data_size = total_size;
            map_file.chunks().push_back(std::move(list));
        }
        toc_guard.committed = true;
    }

    std::optional<MapSidesList> decode_sides_list(const MapFile& map_file) {
        const auto* chunk = map_file.find_chunk("SidesList");
        if (chunk == nullptr) {
            return std::nullopt;
        }
        const std::span<const std::uint8_t> buf(chunk->data);
        if (buf.size() < 5u) {
            throw MapParseError("Truncated SidesList chunk.");
        }

        MapSidesList result;
        std::size_t pos = 0;
        result.lead_byte = buf[pos++];
        std::uint32_t side_count = 0;
        if (!read_u32_le(buf, pos, side_count)) {
            throw MapParseError("Truncated SidesList side count.");
        }

        result.sides.reserve((std::min<std::size_t>)(side_count, (buf.size() - pos) / 6u));
        for (std::uint32_t i = 0; i < side_count; ++i) {
            MapSide side;
            std::size_t consumed = 0;
            auto dict = decode_dict(buf, map_file.toc_map(), pos, &consumed);
            if (!dict.has_value()) {
                throw MapParseError("Malformed Dict in SidesList entry.");
            }
            pos += consumed;
            side.properties = std::move(*dict);

            std::uint32_t build_count = 0;
            if (!read_u32_le(buf, pos, build_count)) {
                throw MapParseError("Truncated build list count in SidesList.");
            }
            side.build_list.reserve((std::min<std::size_t>)(build_count, (buf.size() - pos) / 36u));
            for (std::uint32_t b = 0; b < build_count; ++b) {
                MapBuildListItem item;
                if (!decode_build_item(buf, pos, item)) {
                    throw MapParseError("Truncated BuildListItem in SidesList.");
                }
                side.build_list.push_back(std::move(item));
            }
            result.sides.push_back(std::move(side));
        }
        return result;
    }

    void set_sides_list(MapFile& map_file, const MapSidesList& sides_list) {
        TocRollbackGuard toc_guard(map_file);
        std::vector<std::uint8_t> out;
        out.push_back(sides_list.lead_byte);
        append_u32_le(out, static_cast<std::uint32_t>(sides_list.sides.size()));
        for (const auto& side : sides_list.sides) {
            const auto dict_bytes = map_file.encode_dict_entries(side.properties);
            out.insert(out.end(), dict_bytes.begin(), dict_bytes.end());
            append_u32_le(out, static_cast<std::uint32_t>(side.build_list.size()));
            for (const auto& item : side.build_list) {
                encode_build_item(item, out);
            }
        }
        upsert_leaf_chunk(map_file, "SidesList", 6u, std::move(out));
        toc_guard.committed = true;
    }

    std::vector<MapTeam> decode_teams(const MapFile& map_file) {
        std::vector<MapTeam> teams;
        const auto* chunk = map_file.find_chunk("Teams");
        if (chunk == nullptr) {
            return teams;
        }
        const std::span<const std::uint8_t> buf(chunk->data);
        std::size_t pos = 0;
        std::uint32_t count = 0;
        if (!read_u32_le(buf, pos, count)) {
            throw MapParseError("Truncated Teams chunk count.");
        }
        teams.reserve((std::min<std::size_t>)(count, (buf.size() - pos) / 2u));
        for (std::uint32_t i = 0; i < count; ++i) {
            std::size_t consumed = 0;
            auto dict = decode_dict(buf, map_file.toc_map(), pos, &consumed);
            if (!dict.has_value()) {
                throw MapParseError("Malformed Dict in Teams chunk.");
            }
            pos += consumed;
            teams.push_back(MapTeam{ std::move(*dict) });
        }
        return teams;
    }

    void set_teams(MapFile& map_file, std::span<const MapTeam> teams) {
        TocRollbackGuard toc_guard(map_file);
        std::vector<std::uint8_t> out;
        append_u32_le(out, static_cast<std::uint32_t>(teams.size()));
        for (const auto& team : teams) {
            const auto dict_bytes = map_file.encode_dict_entries(team.properties);
            out.insert(out.end(), dict_bytes.begin(), dict_bytes.end());
        }
        upsert_leaf_chunk(map_file, "Teams", 1u, std::move(out));
        toc_guard.committed = true;
    }

    std::vector<MapBuildListEntry> decode_build_lists(const MapFile& map_file) {
        std::vector<MapBuildListEntry> result;
        const auto* chunk = map_file.find_chunk("BuildLists");
        if (chunk == nullptr) {
            return result;
        }
        const std::span<const std::uint8_t> buf(chunk->data);
        std::size_t pos = 0;
        std::uint32_t count = 0;
        if (!read_u32_le(buf, pos, count)) {
            throw MapParseError("Truncated BuildLists chunk count.");
        }
        result.reserve((std::min<std::size_t>)(count, (buf.size() - pos) / 8u));
        for (std::uint32_t i = 0; i < count; ++i) {
            std::uint32_t packed_key = 0;
            std::uint32_t item_count = 0;
            if (!read_u32_le(buf, pos, packed_key) || !read_u32_le(buf, pos, item_count)) {
                throw MapParseError("Truncated BuildLists entry header.");
            }
            MapBuildListEntry entry;
            entry.faction_key_id = packed_key >> 8u;
            const auto it = map_file.toc_map().find(entry.faction_key_id);
            if (it != map_file.toc_map().end()) {
                entry.faction_name = it->second;
            }
            entry.items.reserve((std::min<std::size_t>)(item_count, (buf.size() - pos) / 36u));
            for (std::uint32_t b = 0; b < item_count; ++b) {
                MapBuildListItem item;
                if (!decode_build_item(buf, pos, item)) {
                    throw MapParseError("Truncated BuildListItem in BuildLists.");
                }
                entry.items.push_back(std::move(item));
            }
            result.push_back(std::move(entry));
        }
        return result;
    }

    void set_build_lists(MapFile& map_file, std::span<const MapBuildListEntry> build_lists) {
        TocRollbackGuard toc_guard(map_file);
        std::vector<std::uint8_t> out;
        append_u32_le(out, static_cast<std::uint32_t>(build_lists.size()));
        for (const auto& entry : build_lists) {
            const std::uint32_t key_id = !entry.faction_name.empty()
                ? map_file.ensure_toc_entry(entry.faction_name)
                : entry.faction_key_id;
            if (key_id > MAX_MAP_TOC_ID) {
                throw MapSecurityError("BuildLists faction TOC ID exceeds 24-bit SAGE limit.");
            }
            append_u32_le(out, (key_id << 8u) | 3u);
            append_u32_le(out, static_cast<std::uint32_t>(entry.items.size()));
            for (const auto& item : entry.items) {
                encode_build_item(item, out);
            }
        }
        upsert_leaf_chunk(map_file, "BuildLists", 1u, std::move(out));
        toc_guard.committed = true;
    }

    std::vector<MapTriggerPolygon> decode_trigger_areas(const MapFile& map_file) {
        std::vector<MapTriggerPolygon> triggers;
        const auto* chunk = map_file.find_chunk("TriggerAreas");
        if (chunk == nullptr) {
            return triggers;
        }
        const std::span<const std::uint8_t> buf(chunk->data);
        std::size_t pos = 0;
        std::uint32_t count = 0;
        if (!read_u32_le(buf, pos, count)) {
            throw MapParseError("Truncated TriggerAreas count.");
        }
        triggers.reserve((std::min<std::size_t>)(count, (buf.size() - pos) / 16u));
        for (std::uint32_t i = 0; i < count; ++i) {
            MapTriggerPolygon poly;
            std::uint32_t pt_count = 0;
            if (!read_ascii_u16(buf, pos, poly.name) ||
                !read_ascii_u16(buf, pos, poly.layer) ||
                !read_u32_le(buf, pos, poly.id) ||
                !read_u32_le(buf, pos, pt_count)) {
                throw MapParseError("Truncated TriggerAreas entry header.");
            }
            poly.points.reserve((std::min<std::size_t>)(pt_count, (buf.size() - pos) / 8u));
            for (std::uint32_t p = 0; p < pt_count; ++p) {
                MapPoint3D pt;
                if (!read_f32_le(buf, pos, pt.x) || !read_f32_le(buf, pos, pt.y)) {
                    throw MapParseError("Truncated TriggerAreas point.");
                }
                poly.points.push_back(pt);
            }
            if (!read_u32_le(buf, pos, poly.flags)) {
                throw MapParseError("Truncated TriggerAreas flags.");
            }
            triggers.push_back(std::move(poly));
        }
        return triggers;
    }

    void set_trigger_areas(MapFile& map_file, std::span<const MapTriggerPolygon> triggers) {
        std::vector<std::uint8_t> out;
        append_u32_le(out, static_cast<std::uint32_t>(triggers.size()));
        for (const auto& poly : triggers) {
            append_ascii_u16(out, poly.name);
            append_ascii_u16(out, poly.layer);
            append_u32_le(out, poly.id);
            append_u32_le(out, static_cast<std::uint32_t>(poly.points.size()));
            for (const auto& pt : poly.points) {
                append_f32_le(out, pt.x);
                append_f32_le(out, pt.y);
            }
            append_u32_le(out, poly.flags);
        }
        upsert_leaf_chunk(map_file, "TriggerAreas", 1u, std::move(out));
    }

    std::vector<MapTriggerPolygon> decode_polygon_triggers(const MapFile& map_file) {
        std::vector<MapTriggerPolygon> triggers;
        const auto* chunk = map_file.find_chunk("PolygonTriggers");
        if (chunk == nullptr) {
            return triggers;
        }
        const std::span<const std::uint8_t> buf(chunk->data);
        std::size_t pos = 0;
        std::uint32_t count = 0;
        if (!read_u32_le(buf, pos, count)) {
            throw MapParseError("Truncated PolygonTriggers count.");
        }
        triggers.reserve((std::min<std::size_t>)(count, (buf.size() - pos) / 43u));
        for (std::uint32_t i = 0; i < count; ++i) {
            MapTriggerPolygon poly;
            if (!read_ascii_u16(buf, pos, poly.name) ||
                !read_ascii_u16(buf, pos, poly.layer) ||
                !read_u32_le(buf, pos, poly.id) ||
                buf.size() - pos < 2u) {
                throw MapParseError("Truncated PolygonTriggers entry header.");
            }
            poly.is_water = (buf[pos++] != 0u);
            poly.is_river = (buf[pos++] != 0u);
            if (!read_u32_le(buf, pos, poly.river_start)) {
                throw MapParseError("Truncated PolygonTriggers river_start.");
            }
            for (std::size_t t = 0; t < 6u; ++t) {
                if (!read_ascii_u16(buf, pos, poly.water_textures[t])) {
                    throw MapParseError("Truncated PolygonTriggers water texture.");
                }
            }
            if (pos >= buf.size()) {
                throw MapParseError("Truncated PolygonTriggers water metadata.");
            }
            poly.water_unknown = buf[pos++];
            std::uint32_t pt_count = 0;
            if (!read_u32_le(buf, pos, poly.water_color) ||
                !read_f32_le(buf, pos, poly.water_uv_scroll_x) ||
                !read_f32_le(buf, pos, poly.water_uv_scroll_y) ||
                !read_f32_le(buf, pos, poly.water_alpha) ||
                !read_u32_le(buf, pos, pt_count)) {
                throw MapParseError("Truncated PolygonTriggers water color/points header.");
            }
            poly.points.reserve((std::min<std::size_t>)(pt_count, (buf.size() - pos) / 12u));
            for (std::uint32_t p = 0; p < pt_count; ++p) {
                std::int32_t ix = 0;
                std::int32_t iy = 0;
                std::int32_t iz = 0;
                if (!read_i32_le(buf, pos, ix) ||
                    !read_i32_le(buf, pos, iy) ||
                    !read_i32_le(buf, pos, iz)) {
                    throw MapParseError("Truncated PolygonTriggers point.");
                }
                poly.points.push_back(MapPoint3D{
                    static_cast<float>(ix),
                    static_cast<float>(iy),
                    static_cast<float>(iz)
                    });
            }
            triggers.push_back(std::move(poly));
        }
        return triggers;
    }

    void set_polygon_triggers(MapFile& map_file, std::span<const MapTriggerPolygon> triggers) {
        std::vector<std::uint8_t> out;
        append_u32_le(out, static_cast<std::uint32_t>(triggers.size()));
        for (const auto& poly : triggers) {
            append_ascii_u16(out, poly.name);
            append_ascii_u16(out, poly.layer);
            append_u32_le(out, poly.id);
            out.push_back(poly.is_water ? 1u : 0u);
            out.push_back(poly.is_river ? 1u : 0u);
            append_u32_le(out, poly.river_start);
            for (const auto& tex : poly.water_textures) {
                append_ascii_u16(out, tex);
            }
            out.push_back(poly.water_unknown);
            append_u32_le(out, poly.water_color);
            append_f32_le(out, poly.water_uv_scroll_x);
            append_f32_le(out, poly.water_uv_scroll_y);
            append_f32_le(out, poly.water_alpha);
            append_u32_le(out, static_cast<std::uint32_t>(poly.points.size()));
            for (const auto& pt : poly.points) {
                append_i32_le(out, checked_round_i32(pt.x));
                append_i32_le(out, checked_round_i32(pt.y));
                append_i32_le(out, checked_round_i32(pt.z));
            }
        }
        upsert_leaf_chunk(map_file, "PolygonTriggers", 5u, std::move(out));
    }

    std::vector<MapTriggerPolygon> decode_triggers(const MapFile& map_file) {
        if (map_file.find_chunk("TriggerAreas") != nullptr) {
            return decode_trigger_areas(map_file);
        }
        if (map_file.find_chunk("PolygonTriggers") != nullptr) {
            return decode_polygon_triggers(map_file);
        }
        return {};
    }

    std::vector<MapWaypoint> decode_waypoints(const MapFile& map_file) {
        std::vector<MapWaypoint> result;
        const auto objects = decode_objects(map_file);
        for (const auto& obj : objects) {
            bool is_wp = (obj.type_name == "*Waypoints/Waypoint");
            MapWaypoint wp;
            wp.x = obj.x;
            wp.y = obj.y;
            wp.z = obj.z;
            for (const auto& entry : obj.properties) {
                if (entry.key_name == "waypointName") {
                    if (const auto* s = std::get_if<std::string>(&entry.value)) {
                        wp.name = *s;
                        is_wp = true;
                    }
                }
                else if (entry.key_name == "waypointID") {
                    if (const auto* v = std::get_if<std::int32_t>(&entry.value)) {
                        wp.id = static_cast<std::uint32_t>(*v);
                        is_wp = true;
                    }
                }
                else if (entry.key_name == "waypointPathLabel1") {
                    if (const auto* s = std::get_if<std::string>(&entry.value)) {
                        wp.path_label1 = *s;
                    }
                }
                else if (entry.key_name == "waypointPathLabel2") {
                    if (const auto* s = std::get_if<std::string>(&entry.value)) {
                        wp.path_label2 = *s;
                    }
                }
                else if (entry.key_name == "waypointPathLabel3") {
                    if (const auto* s = std::get_if<std::string>(&entry.value)) {
                        wp.path_label3 = *s;
                    }
                }
                else if (entry.key_name == "waypointTypeOption") {
                    if (const auto* v = std::get_if<std::int32_t>(&entry.value)) {
                        wp.type_option = static_cast<std::uint32_t>(*v);
                    }
                }
            }
            if (is_wp) {
                result.push_back(std::move(wp));
            }
        }
        return result;
    }

    std::vector<MapWaypointLink> decode_waypoint_links(const MapFile& map_file) {
        std::vector<MapWaypointLink> links;
        const auto* chunk = map_file.find_chunk("WaypointsList");
        if (chunk == nullptr) {
            return links;
        }
        const std::span<const std::uint8_t> buf(chunk->data);
        std::size_t pos = 0;
        std::uint32_t count = 0;
        if (!read_u32_le(buf, pos, count)) {
            throw MapParseError("Truncated WaypointsList link count.");
        }
        links.reserve((std::min<std::size_t>)(count, (buf.size() - pos) / 8u));
        for (std::uint32_t i = 0; i < count; ++i) {
            MapWaypointLink link;
            if (!read_u32_le(buf, pos, link.start_id) || !read_u32_le(buf, pos, link.end_id)) {
                throw MapParseError("Truncated WaypointsList link entry.");
            }
            links.push_back(link);
        }
        return links;
    }

    void set_waypoint_links(MapFile& map_file, std::span<const MapWaypointLink> links) {
        std::vector<std::uint8_t> out;
        append_u32_le(out, static_cast<std::uint32_t>(links.size()));
        for (const auto& link : links) {
            append_u32_le(out, link.start_id);
            append_u32_le(out, link.end_id);
        }
        upsert_leaf_chunk(map_file, "WaypointsList", 1u, std::move(out));
    }

    std::vector<MapMPPositionInfo> decode_mp_positions(const MapFile& map_file) {
        std::vector<MapMPPositionInfo> positions;
        const auto* list = map_file.find_chunk("MPPositionList");
        if (list == nullptr) {
            return positions;
        }
        if (!list->is_container && !list->data.empty()) {
            throw MapParseError("Corrupted MPPositionList container payload.");
        }
        positions.reserve(list->children.size());
        for (const auto& child : list->children) {
            if (child.name != "MPPositionInfo") {
                continue;
            }
            const std::span<const std::uint8_t> buf(child.data);
            if (buf.size() < 11u) {
                throw MapParseError("Truncated MPPositionInfo chunk.");
            }
            MapMPPositionInfo info;
            info.is_human = (buf[0] != 0u);
            info.is_computer = (buf[1] != 0u);
            info.load_ai_script = (buf[2] != 0u);
            std::size_t pos = 3u;
            (void)read_i32_le(buf, pos, info.team);
            (void)read_u32_le(buf, pos, info.extra);
            positions.push_back(info);
        }
        return positions;
    }

    void set_mp_positions(MapFile& map_file, std::span<const MapMPPositionInfo> positions) {
        TocRollbackGuard toc_guard(map_file);
        const std::uint32_t id_list = map_file.ensure_toc_entry("MPPositionList");
        const std::uint32_t id_info = map_file.ensure_toc_entry("MPPositionInfo");

        std::vector<MapChunk> children;
        children.reserve(positions.size());
        for (const auto& info : positions) {
            std::vector<std::uint8_t> payload;
            payload.reserve(11u);
            payload.push_back(info.is_human ? 1u : 0u);
            payload.push_back(info.is_computer ? 1u : 0u);
            payload.push_back(info.load_ai_script ? 1u : 0u);
            append_i32_le(payload, info.team);
            append_u32_le(payload, info.extra);

            MapChunk child;
            child.id = id_info;
            child.name = "MPPositionInfo";
            child.version = 1u;
            child.data = std::move(payload);
            child.data_size = 11u;
            children.push_back(std::move(child));
        }

        const std::uint32_t total_size = compute_children_data_size(children);
        if (auto* existing = map_file.find_chunk("MPPositionList")) {
            existing->id = id_list;
            existing->is_container = true;
            existing->data.clear();
            existing->children = std::move(children);
            existing->data_size = total_size;
        }
        else {
            MapChunk list;
            list.id = id_list;
            list.name = "MPPositionList";
            list.version = 0u;
            list.is_container = true;
            list.children = std::move(children);
            list.data_size = total_size;
            map_file.chunks().push_back(std::move(list));
        }
        toc_guard.committed = true;
    }

    std::optional<MapSkyboxSettings> decode_skybox_settings(const MapFile& map_file) {
        const auto* chunk = map_file.find_chunk("SkyboxSettings");
        if (chunk == nullptr) {
            return std::nullopt;
        }
        const std::span<const std::uint8_t> buf(chunk->data);
        std::size_t pos = 0;
        MapSkyboxSettings sky;
        for (float& p : sky.params) {
            if (!read_f32_le(buf, pos, p)) {
                throw MapParseError("Truncated SkyboxSettings float parameters.");
            }
        }
        if (!read_ascii_u16(buf, pos, sky.name)) {
            throw MapParseError("Truncated SkyboxSettings name.");
        }
        return sky;
    }

    void set_skybox_settings(MapFile& map_file, const MapSkyboxSettings& skybox) {
        std::vector<std::uint8_t> out;
        for (const float p : skybox.params) {
            append_f32_le(out, p);
        }
        append_ascii_u16(out, skybox.name);
        upsert_leaf_chunk(map_file, "SkyboxSettings", 1u, std::move(out));
    }

    std::optional<MapEnvironmentData> decode_environment_data(const MapFile& map_file) {
        const auto* chunk = map_file.find_chunk("EnvironmentData");
        if (chunk == nullptr) {
            return std::nullopt;
        }
        const std::span<const std::uint8_t> buf(chunk->data);
        std::size_t pos = 0;
        MapEnvironmentData env;
        if (!read_f32_le(buf, pos, env.water_level) ||
            !read_f32_le(buf, pos, env.cloud_speed) ||
            pos >= buf.size()) {
            throw MapParseError("Truncated EnvironmentData header.");
        }
        env.flags = buf[pos++];
        if (!read_ascii_u16(buf, pos, env.macro_texture) ||
            !read_ascii_u16(buf, pos, env.cloud_texture)) {
            throw MapParseError("Truncated EnvironmentData textures.");
        }
        return env;
    }

    void set_environment_data(MapFile& map_file, const MapEnvironmentData& env) {
        std::vector<std::uint8_t> out;
        append_f32_le(out, env.water_level);
        append_f32_le(out, env.cloud_speed);
        out.push_back(env.flags);
        append_ascii_u16(out, env.macro_texture);
        append_ascii_u16(out, env.cloud_texture);
        upsert_leaf_chunk(map_file, "EnvironmentData", 3u, std::move(out));
    }

    std::optional<MapGlobalLighting> decode_global_lighting(const MapFile& map_file) {
        const auto* chunk = map_file.find_chunk("GlobalLighting");
        if (chunk == nullptr) {
            return std::nullopt;
        }
        const std::span<const std::uint8_t> buf(chunk->data);
        const std::size_t min_size = (chunk->version >= 8u) ? 1360u : 1348u;
        if (buf.size() < min_size) {
            throw MapParseError("Truncated GlobalLighting chunk.");
        }

        std::size_t pos = 0;
        MapGlobalLighting gl;
        gl.version = chunk->version;
        (void)read_u32_le(buf, pos, gl.time_of_day);
        gl.light_floats.resize(GLOBAL_LIGHTING_FLOAT_COUNT, 0.0f);
        for (float& v : gl.light_floats) {
            (void)read_f32_le(buf, pos, v);
        }
        (void)read_u32_le(buf, pos, gl.shadow_color);
        if (chunk->version >= 8u) {
            for (float& t : gl.v8_tail) {
                (void)read_f32_le(buf, pos, t);
            }
        }
        return gl;
    }

    void set_global_lighting(MapFile& map_file, const MapGlobalLighting& lighting) {
        std::vector<std::uint8_t> out;
        out.reserve((lighting.version >= 8u) ? 1360u : 1348u);
        append_u32_le(out, lighting.time_of_day);
        for (std::size_t i = 0; i < GLOBAL_LIGHTING_FLOAT_COUNT; ++i) {
            const float val = (i < lighting.light_floats.size()) ? lighting.light_floats[i] : 0.0f;
            append_f32_le(out, val);
        }
        append_u32_le(out, lighting.shadow_color);
        if (lighting.version >= 8u) {
            for (const float t : lighting.v8_tail) {
                append_f32_le(out, t);
            }
        }
        upsert_leaf_chunk(map_file, "GlobalLighting", lighting.version, std::move(out), lighting.version);
    }

    MapBuilder::MapBuilder(
        std::uint32_t width,
        std::uint32_t height,
        std::uint32_t border,
        MapProfile profile
    )
        : width_(width),
        height_(height),
        border_(border),
        profile_(profile) {
        if (width < 2u || height < 2u || width > MAX_BUILDER_DIMENSION || height > MAX_BUILDER_DIMENSION) {
            throw std::invalid_argument(
                "MapBuilder dimensions must be between 2 and " +
                std::to_string(MAX_BUILDER_DIMENSION) + "."
            );
        }
        if (static_cast<std::uint64_t>(border) * 2ULL >= width ||
            static_cast<std::uint64_t>(border) * 2ULL >= height) {
            throw std::invalid_argument("MapBuilder border must be strictly less than half of width and height.");
        }

        const std::size_t cells = static_cast<std::size_t>(width) * static_cast<std::size_t>(height);
        elevations_.assign(cells, 100u);
        tile_indices_.assign(cells, 0u);
        terrain_textures_.push_back(
            (profile == MapProfile::Bfme1) ? "GrassMediumType44b" : "GrassShire01"
        );
        mp_positions_.assign(8u, MapMPPositionInfo{});
    }

    MapBuilder& MapBuilder::set_name(std::string name) {
        map_name_ = std::move(name);
        return *this;
    }

    MapBuilder& MapBuilder::set_description(std::string description) {
        map_description_ = std::move(description);
        return *this;
    }

    MapBuilder& MapBuilder::set_world_info(std::vector<MapDictEntry> entries) {
        custom_world_info_ = std::move(entries);
        return *this;
    }

    MapBuilder& MapBuilder::set_flat_elevation(std::uint16_t elevation) {
        std::fill(elevations_.begin(), elevations_.end(), elevation);
        return *this;
    }

    MapBuilder& MapBuilder::set_elevations(std::span<const std::uint16_t> elevations) {
        const std::size_t expected = static_cast<std::size_t>(width_) * static_cast<std::size_t>(height_);
        if (elevations.size() != expected) {
            throw std::invalid_argument(
                "Elevation count (" + std::to_string(elevations.size()) +
                ") does not match width * height (" + std::to_string(expected) + ")."
            );
        }
        elevations_.assign(elevations.begin(), elevations.end());
        return *this;
    }

    MapBuilder& MapBuilder::set_terrain_textures(std::vector<std::string> texture_names) {
        if (texture_names.empty()) {
            throw std::invalid_argument("MapBuilder requires at least one terrain texture.");
        }
        terrain_textures_ = std::move(texture_names);
        return *this;
    }

    MapBuilder& MapBuilder::set_tile_indices(std::span<const std::uint16_t> tile_indices) {
        const std::size_t expected = static_cast<std::size_t>(width_) * static_cast<std::size_t>(height_);
        if (tile_indices.size() != expected) {
            throw std::invalid_argument(
                "Tile index count (" + std::to_string(tile_indices.size()) +
                ") does not match width * height (" + std::to_string(expected) + ")."
            );
        }
        tile_indices_.assign(tile_indices.begin(), tile_indices.end());
        return *this;
    }

    MapBuilder& MapBuilder::add_player_start(std::uint32_t player_index, float x, float y, float z) {
        if (player_index == 0u || player_index > 8u) {
            throw std::invalid_argument("Player start index must be between 1 and 8.");
        }
        const std::uint32_t wp_id = next_waypoint_id_++;
        MapObject wp;
        wp.x = x;
        wp.y = y;
        wp.z = z;
        wp.type_name = "*Waypoints/Waypoint";
        wp.properties = {
            { 0u, "waypointID", MapDictValueType::Int, static_cast<std::int32_t>(wp_id) },
            { 0u, "waypointName", MapDictValueType::AsciiString, "Player_" + std::to_string(player_index) + "_Start" },
            { 0u, "originalOwner", MapDictValueType::AsciiString, std::string("PlyrNeutral/teamPlyrNeutral") }
        };
        objects_.push_back(std::move(wp));
        return *this;
    }

    MapBuilder& MapBuilder::add_object(MapObject obj) {
        objects_.push_back(std::move(obj));
        return *this;
    }

    MapBuilder& MapBuilder::add_side(MapSide side) {
        sides_.push_back(std::move(side));
        return *this;
    }

    MapBuilder& MapBuilder::add_team(MapTeam team) {
        teams_.push_back(std::move(team));
        return *this;
    }

    MapBuilder& MapBuilder::add_trigger(MapTriggerPolygon trigger) {
        triggers_.push_back(std::move(trigger));
        return *this;
    }

    MapBuilder& MapBuilder::add_waypoint_link(std::uint32_t start_id, std::uint32_t end_id) {
        waypoint_links_.push_back(MapWaypointLink{ start_id, end_id });
        return *this;
    }

    MapBuilder& MapBuilder::set_scripts(std::vector<MapScriptList> script_lists) {
        script_lists_ = std::move(script_lists);
        return *this;
    }

    MapBuilder& MapBuilder::set_build_lists(std::vector<MapBuildListEntry> build_lists) {
        build_lists_ = std::move(build_lists);
        return *this;
    }

    MapBuilder& MapBuilder::set_environment(MapEnvironmentData env) {
        environment_ = std::move(env);
        return *this;
    }

    MapBuilder& MapBuilder::set_skybox(MapSkyboxSettings skybox) {
        skybox_ = std::move(skybox);
        return *this;
    }

    MapBuilder& MapBuilder::set_global_lighting(MapGlobalLighting lighting) {
        global_lighting_ = std::move(lighting);
        return *this;
    }

    MapFile MapBuilder::build_draft() const {
        MapFile draft;
        const bool is_bfme1 = (profile_ == MapProfile::Bfme1);

        upsert_leaf_chunk(
            draft,
            "HeightMapData",
            5u,
            build_heightmap_v5_payload(width_, height_, border_, elevations_)
        );

        const std::uint16_t blend_version = is_bfme1 ? 15u : 18u;
        upsert_leaf_chunk(
            draft,
            "BlendTileData",
            blend_version,
            build_blendtile_payload(width_, height_, blend_version, tile_indices_, terrain_textures_)
        );

        if (custom_world_info_.has_value()) {
            lotm::map::set_world_info(draft, *custom_world_info_);
        }
        else {
            const std::vector<MapDictEntry> wi = {
                { 0u, "mapName", MapDictValueType::AsciiString, map_name_ },
                { 0u, "mapDescription", MapDictValueType::AsciiString, map_description_ },
                { 0u, "weather", MapDictValueType::Int, std::int32_t{ 0 } },
                { 0u, "compression", MapDictValueType::Int, std::int32_t{ 1 } }
            };
            lotm::map::set_world_info(draft, wi);
        }

        set_mp_positions(draft, mp_positions_);

        MapSidesList sides_list;
        sides_list.lead_byte = 1u;
        if (sides_.empty()) {
            sides_list.sides = {
                make_default_side("", "Neutral", "", false),
                make_default_side("PlyrCivilian", "PlyrCivilian", "FactionCivilian", false),
                make_default_side("PlyrNeutral", "PlyrNeutral", "FactionNeutral", false)
            };
        }
        else {
            sides_list.sides = sides_;
        }
        set_sides_list(draft, sides_list);

        // LibraryMapLists v1 with one empty LibraryMaps v1 child per side
        const std::uint32_t id_lml = draft.ensure_toc_entry("LibraryMapLists");
        const std::uint32_t id_lm = draft.ensure_toc_entry("LibraryMaps");
        MapChunk lml_chunk;
        lml_chunk.id = id_lml;
        lml_chunk.name = "LibraryMapLists";
        lml_chunk.version = 1u;
        lml_chunk.is_container = true;
        for (std::size_t i = 0; i < sides_list.sides.size(); ++i) {
            MapChunk lm_child;
            lm_child.id = id_lm;
            lm_child.name = "LibraryMaps";
            lm_child.version = 1u;
            lm_child.data.assign(4u, 0u);
            lm_child.data_size = 4u;
            lml_chunk.children.push_back(std::move(lm_child));
        }
        draft.chunks().push_back(std::move(lml_chunk));

        if (teams_.empty()) {
            const std::vector<MapTeam> default_teams = {
                make_default_team("team", ""),
                make_default_team("teamPlyrCivilian", "PlyrCivilian"),
                make_default_team("teamPlyrNeutral", "PlyrNeutral")
            };
            set_teams(draft, default_teams);
        }
        else {
            set_teams(draft, teams_);
        }

        const std::uint16_t psl_ver = is_bfme1 ? 5u : 1u;
        if (script_lists_.has_value()) {
            if (script_lists_->size() != sides_list.sides.size()) {
                throw MapValidationError(
                    "MapBuilder script_lists count (" + std::to_string(script_lists_->size()) +
                    ") does not match sides count (" + std::to_string(sides_list.sides.size()) + ")."
                );
            }
            set_player_scripts(draft, *script_lists_, psl_ver);
        }
        else {
            const std::vector<MapScriptList> empty_lists(sides_list.sides.size());
            set_player_scripts(draft, empty_lists, psl_ver);
        }

        if (build_lists_.has_value()) {
            if (build_lists_->size() != sides_list.sides.size()) {
                throw MapValidationError(
                    "MapBuilder build_lists count (" + std::to_string(build_lists_->size()) +
                    ") does not match sides count (" + std::to_string(sides_list.sides.size()) + ")."
                );
            }
            lotm::map::set_build_lists(draft, *build_lists_);
        }
        else {
            std::vector<MapBuildListEntry> build_lists;
            build_lists.reserve(sides_list.sides.size());
            for (const auto& side : sides_list.sides) {
                MapBuildListEntry entry;
                std::string faction;
                for (const auto& prop : side.properties) {
                    if (prop.key_name == "playerFaction") {
                        if (const auto* s = std::get_if<std::string>(&prop.value)) {
                            faction = *s;
                        }
                        break;
                    }
                }
                if (faction.starts_with("Faction") && faction.size() > 7u) {
                    entry.faction_name = faction.substr(7u);
                }
                else if (!faction.empty()) {
                    entry.faction_name = std::move(faction);
                }
                else {
                    entry.faction_name = "UNKNOWN";
                }
                build_lists.push_back(std::move(entry));
            }
            lotm::map::set_build_lists(draft, build_lists);
        }

        set_objects(draft, objects_);

        if (is_bfme1) {
            set_polygon_triggers(draft, triggers_);
        }
        else {
            set_trigger_areas(draft, triggers_);
        }

        if (global_lighting_.has_value()) {
            lotm::map::set_global_lighting(draft, *global_lighting_);
        }
        else {
            MapGlobalLighting gl;
            gl.version = is_bfme1 ? 7u : 8u;
            gl.light_floats.assign(GLOBAL_LIGHTING_FLOAT_COUNT, 0.0f);
            lotm::map::set_global_lighting(draft, gl);
        }

        if (!is_bfme1) {
            upsert_leaf_chunk(draft, "PostEffectsChunk", 1u, std::vector<std::uint8_t>{ 0u });
        }

        set_environment_data(draft, environment_);
        set_waypoint_links(draft, waypoint_links_);

        if (is_bfme1) {
            set_skybox_settings(draft, skybox_);
        }

        return draft;
    }

    MapFile MapBuilder::build() const {
        return MapFile::from_bytes(build_draft().serialize_ckmp());
    }

    std::vector<std::uint8_t> MapBuilder::build_bytes(bool compressed) const {
        return build_draft().to_bytes(compressed);
    }

} // namespace lotm::map
