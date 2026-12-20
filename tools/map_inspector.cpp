/**
 * @file tools/map_inspector.cpp
 * @brief Phase 0 empirical corpus inspector for EA SAGE .map files (loose files, directories, or .big archives).
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <big/big_archive.hpp>
#include <core/endian.hpp>
#include <core/path_utils.hpp>
#include <core/string_utils.hpp>
#include <map/chunk.hpp>
#include <map/exceptions.hpp>

#include <algorithm>
#include <charconv>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <exception>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <map>
#include <set>
#include <span>
#include <sstream>
#include <string>
#include <string_view>
#include <system_error>
#include <tuple>
#include <utility>
#include <variant>
#include <vector>

namespace fs = std::filesystem;

namespace {

    struct ChunkStats {
        std::size_t count{ 0 };
        std::uint32_t min_size{ UINT32_MAX };
        std::uint32_t max_size{ 0 };
        bool has_children{ false };
    };

    struct BlendProbeSample {
        std::string map_label{};
        std::uint16_t version{ 0 };
        std::uint32_t width{ 0 };
        std::uint32_t height{ 0 };
        std::uint32_t cell_count{ 0 };
        std::size_t total_size{ 0 };
        std::size_t tex_header_offset{ 0 };
        std::size_t after_tex_offset{ 0 };
        std::uint32_t num_bitmap_tiles{ 0 };
        std::uint32_t num_blended_tiles{ 0 };
        std::uint32_t num_cliff_info{ 0 };
        std::uint32_t texture_class_count{ 0 };
        std::vector<std::string> sample_textures{};
        std::vector<std::uint8_t> after_tex_head{};
    };

    struct RawChunkSample {
        std::string map_label{};
        std::string chunk_name{};
        std::uint16_t version{ 0 };
        std::size_t total_size{ 0 };
        std::size_t base_offset{ 0 };
        std::vector<std::uint8_t> bytes{};
    };

    struct P1ProbeSummary {
        std::size_t blend_found{ 0 };
        std::size_t blend_missing{ 0 };
        std::set<std::tuple<std::uint16_t, std::uint32_t, std::uint32_t>> blend_seen_dims{};
        std::vector<BlendProbeSample> blend_samples{};
        std::vector<std::string> blend_failures{};

        std::set<std::uint8_t> sides_lead_bytes{};
        std::size_t sides_ok{ 0 };
        std::size_t sides_fail{ 0 };
        std::size_t sides_with_build_items{ 0 };
        std::vector<RawChunkSample> sides_build_samples{};

        std::size_t build_lists_total{ 0 };
        std::size_t build_lists_nonempty{ 0 };
        std::vector<RawChunkSample> build_list_samples{};

        std::size_t poly_triggers_total{ 0 };
        std::size_t poly_triggers_nonempty{ 0 };
        std::vector<RawChunkSample> poly_trigger_samples{};

        std::size_t groups_ok{ 0 };
        std::size_t groups_fail{ 0 };
        std::size_t scripts_ok{ 0 };
        std::size_t scripts_fail{ 0 };
        std::size_t leaf_ok{ 0 };
        std::size_t leaf_fail{ 0 };
        std::size_t coord3d_params{ 0 };
        std::size_t v4_nondefault_headers{ 0 };
        std::map<std::tuple<std::string, std::uint16_t, std::size_t>, std::size_t> leaf_tail_sizes{};
        std::map<std::uint32_t, std::size_t> param_type_counts{};
        std::vector<std::string> v4_header_samples{};
        std::vector<std::string> script_errors{};
    };

    void print_usage() {
        std::cerr
            << "Usage: lotm_map_inspector <map-file|directory|big-archive> "
            << "[--tree] [--toc] [--world-info] [--objects] [--all-objects] "
            << "[--hex <name1,name2|*> ...] [--hex-limit <bytes>] [--hex-max-matches <count>] "
            << "[--probe-p1] [--filter <glob>] [--dump-uncompressed <out.map>]\n";
    }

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

    [[nodiscard]] std::uint32_t peek_u32_le(
        std::span<const std::uint8_t> buf,
        std::size_t offset
    ) noexcept {
        std::uint32_t raw = 0;
        std::memcpy(&raw, buf.data() + offset, sizeof(raw));
        return lotm::core::from_little_endian(raw);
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

    [[nodiscard]] bool parse_size_arg(std::string_view arg, std::size_t& out) noexcept {
        if (arg.empty()) {
            return false;
        }
        std::size_t value = 0;
        const auto [ptr, ec] = std::from_chars(arg.data(), arg.data() + arg.size(), value);
        if (ec != std::errc{} || ptr != arg.data() + arg.size()) {
            return false;
        }
        out = value;
        return true;
    }

    void append_csv_names(std::string_view csv, std::vector<std::string>& out) {
        std::size_t pos = 0;
        while (pos <= csv.size()) {
            const std::size_t comma = csv.find(',', pos);
            const std::string_view token = (comma == std::string_view::npos)
                ? csv.substr(pos)
                : csv.substr(pos, comma - pos);
            if (!token.empty()) {
                out.emplace_back(token);
            }
            if (comma == std::string_view::npos) {
                break;
            }
            pos = comma + 1;
        }
    }

    [[nodiscard]] std::string format_dict_value(const lotm::map::MapDictEntry& entry) {
        return std::visit([](const auto& v) -> std::string {
            using T = std::decay_t<decltype(v)>;
            if constexpr (std::is_same_v<T, bool>) {
                return v ? "true" : "false";
            }
            else if constexpr (std::is_same_v<T, std::int32_t>) {
                return std::to_string(v);
            }
            else if constexpr (std::is_same_v<T, float>) {
                return std::to_string(v);
            }
            else {
                return "\"" + v + "\"";
            }
            }, entry.value);
    }

    void print_hex_slice(std::span<const std::uint8_t> slice, std::size_t base_offset) {
        const auto saved_flags = std::cout.flags();
        const char saved_fill = std::cout.fill();

        for (std::size_t row = 0; row < slice.size(); row += 16u) {
            std::cout << "  " << std::hex << std::setfill('0') << std::setw(8)
                << (base_offset + row) << ": ";

            for (std::size_t col = 0; col < 16u; ++col) {
                if (row + col < slice.size()) {
                    std::cout << std::setw(2) << static_cast<unsigned int>(slice[row + col]) << ' ';
                }
                else {
                    std::cout << "   ";
                }
                if (col == 7u) {
                    std::cout << ' ';
                }
            }

            std::cout << " |";
            for (std::size_t col = 0; col < 16u && row + col < slice.size(); ++col) {
                const std::uint8_t byte = slice[row + col];
                std::cout << ((byte >= 0x20u && byte <= 0x7Eu) ? static_cast<char>(byte) : '.');
            }
            std::cout << "|\n";
        }

        std::cout.flags(saved_flags);
        std::cout.fill(saved_fill);
    }

    [[nodiscard]] bool is_printable_ascii(std::string_view s) noexcept {
        if (s.empty()) {
            return false;
        }
        for (const char ch : s) {
            const auto u = static_cast<unsigned char>(ch);
            if (u < 0x20u || u > 0x7Eu) {
                return false;
            }
        }
        return true;
    }

    void probe_blend_tile_data(
        std::string_view map_label,
        const lotm::map::MapFile& map_file,
        P1ProbeSummary& probe
    ) {
        const auto* hm_chunk = map_file.find_chunk("HeightMapData");
        const auto* bt_chunk = map_file.find_chunk("BlendTileData");
        if (hm_chunk == nullptr || bt_chunk == nullptr) {
            return;
        }
        const auto hm = lotm::map::decode_heightmap_preview(*hm_chunk);
        if (!hm.has_value()) {
            return;
        }

        const std::span<const std::uint8_t> data(bt_chunk->data);
        if (data.size() < 40u) {
            ++probe.blend_missing;
            return;
        }
        const std::uint32_t cell_count = peek_u32_le(data, 0u);
        const std::size_t min_start = (std::min)(
            data.size(),
            static_cast<std::size_t>(4u) + static_cast<std::size_t>(cell_count) * 8u
            );

        bool found = false;
        for (std::size_t off = min_start; off + 36u <= data.size(); ++off) {
            if (peek_u32_le(data, off + 16u) != 0u || peek_u32_le(data, off + 28u) != 0u) {
                continue;
            }
            const std::uint32_t num_bitmap = peek_u32_le(data, off);
            const std::uint32_t num_blended = peek_u32_le(data, off + 4u);
            const std::uint32_t num_cliff = peek_u32_le(data, off + 8u);
            const std::uint32_t class_count = peek_u32_le(data, off + 12u);

            if (num_bitmap == 0u || num_bitmap > 65536u ||
                num_blended == 0u || num_blended > 262144u ||
                num_cliff == 0u || num_cliff > 262144u ||
                class_count == 0u || class_count > 512u) {
                continue;
            }

            std::size_t pos = off + 16u;
            std::uint32_t expected_first = 0u;
            bool valid_table = true;
            std::vector<std::string> sample_names;

            for (std::uint32_t i = 0; i < class_count; ++i) {
                std::uint32_t first_tile = 0u;
                std::uint32_t num_tiles = 0u;
                std::uint32_t tile_width = 0u;
                std::uint32_t unk = 0u;
                std::string tex_name;
                if (!read_u32_le(data, pos, first_tile) ||
                    !read_u32_le(data, pos, num_tiles) ||
                    !read_u32_le(data, pos, tile_width) ||
                    !read_u32_le(data, pos, unk) ||
                    !read_ascii_u16(data, pos, tex_name)) {
                    valid_table = false;
                    break;
                }
                if (first_tile != expected_first ||
                    num_tiles == 0u ||
                    tile_width == 0u || tile_width > 32u ||
                    tile_width * tile_width != num_tiles ||
                    unk != 0u ||
                    tex_name.size() > 128u ||
                    !is_printable_ascii(tex_name)) {
                    valid_table = false;
                    break;
                }
                expected_first += num_tiles;
                if (sample_names.size() < 4u) {
                    sample_names.push_back(std::move(tex_name));
                }
            }

            if (valid_table && expected_first == num_bitmap) {
                found = true;
                ++probe.blend_found;

                const auto key = std::make_tuple(bt_chunk->version, hm->width, hm->height);
                if (!probe.blend_seen_dims.contains(key) && probe.blend_samples.size() < 12u) {
                    probe.blend_seen_dims.insert(key);
                    BlendProbeSample sample;
                    sample.map_label = std::string(map_label);
                    sample.version = bt_chunk->version;
                    sample.width = hm->width;
                    sample.height = hm->height;
                    sample.cell_count = cell_count;
                    sample.total_size = data.size();
                    sample.tex_header_offset = off;
                    sample.after_tex_offset = pos;
                    sample.num_bitmap_tiles = num_bitmap;
                    sample.num_blended_tiles = num_blended;
                    sample.num_cliff_info = num_cliff;
                    sample.texture_class_count = class_count;
                    sample.sample_textures = std::move(sample_names);
                    const std::size_t head_len = (std::min<std::size_t>)(data.size() - pos, 64u);
                    sample.after_tex_head.assign(
                        data.begin() + static_cast<std::ptrdiff_t>(pos),
                        data.begin() + static_cast<std::ptrdiff_t>(pos + head_len)
                    );
                    probe.blend_samples.push_back(std::move(sample));
                }
                break;
            }
        }

        if (!found) {
            ++probe.blend_missing;
            if (probe.blend_failures.size() < 5u) {
                probe.blend_failures.push_back(
                    std::string(map_label) + " (v" + std::to_string(bt_chunk->version) +
                    ", " + std::to_string(hm->width) + "x" + std::to_string(hm->height) +
                    ", size=" + std::to_string(data.size()) + ")"
                );
            }
        }
    }

    void probe_sides_build_polygons(
        std::string_view map_label,
        const lotm::map::MapFile& map_file,
        P1ProbeSummary& probe
    ) {
        if (const auto* sides = map_file.find_chunk("SidesList")) {
            const std::span<const std::uint8_t> data(sides->data);
            std::size_t pos = 0;
            bool ok = false;
            if (data.size() >= 5u) {
                probe.sides_lead_bytes.insert(data[pos++]);
                std::uint32_t side_count = 0;
                if (read_u32_le(data, pos, side_count)) {
                    ok = true;
                    for (std::uint32_t i = 0; i < side_count; ++i) {
                        std::size_t consumed = 0;
                        const auto dict = lotm::map::decode_dict(data, map_file.toc_map(), pos, &consumed);
                        if (!dict.has_value()) {
                            ok = false;
                            break;
                        }
                        pos += consumed;
                        std::uint32_t build_count = 0;
                        if (!read_u32_le(data, pos, build_count)) {
                            ok = false;
                            break;
                        }
                        if (build_count > 0u) {
                            ++probe.sides_with_build_items;
                            if (probe.sides_build_samples.size() < 2u) {
                                const std::size_t dump_len = (std::min<std::size_t>)(data.size() - pos, 512u);
                                RawChunkSample sample;
                                sample.map_label = std::string(map_label);
                                sample.chunk_name = "SidesList[side " + std::to_string(i) +
                                    ", build_count=" + std::to_string(build_count) + "]";
                                sample.version = sides->version;
                                sample.total_size = data.size();
                                sample.base_offset = pos;
                                sample.bytes.assign(
                                    data.begin() + static_cast<std::ptrdiff_t>(pos),
                                    data.begin() + static_cast<std::ptrdiff_t>(pos + dump_len)
                                );
                                probe.sides_build_samples.push_back(std::move(sample));
                            }
                            ok = true;
                            pos = data.size();
                            break;
                        }
                    }
                    if (ok && pos != data.size()) {
                        ok = false;
                    }
                }
            }
            if (ok) {
                ++probe.sides_ok;
            }
            else {
                ++probe.sides_fail;
            }
        }

        if (const auto* bl = map_file.find_chunk("BuildLists")) {
            ++probe.build_lists_total;
            const std::span<const std::uint8_t> data(bl->data);
            std::size_t pos = 0;
            std::uint32_t side_count = 0;
            if (read_u32_le(data, pos, side_count)) {
                const std::size_t empty_size = 4u + static_cast<std::size_t>(side_count) * 8u;
                if (data.size() > empty_size) {
                    ++probe.build_lists_nonempty;
                    if (probe.build_list_samples.size() < 2u) {
                        const std::size_t dump_len = (std::min<std::size_t>)(data.size(), 512u);
                        RawChunkSample sample;
                        sample.map_label = std::string(map_label);
                        sample.chunk_name = "BuildLists";
                        sample.version = bl->version;
                        sample.total_size = data.size();
                        sample.base_offset = 0u;
                        sample.bytes.assign(data.begin(), data.begin() + static_cast<std::ptrdiff_t>(dump_len));
                        probe.build_list_samples.push_back(std::move(sample));
                    }
                }
            }
        }

        if (const auto* poly = map_file.find_chunk("PolygonTriggers")) {
            ++probe.poly_triggers_total;
            const std::span<const std::uint8_t> data(poly->data);
            std::size_t pos = 0;
            std::uint32_t count = 0;
            if (read_u32_le(data, pos, count) && count > 0u) {
                ++probe.poly_triggers_nonempty;
                if (probe.poly_trigger_samples.size() < 2u) {
                    const std::size_t dump_len = (std::min<std::size_t>)(data.size(), 512u);
                    RawChunkSample sample;
                    sample.map_label = std::string(map_label);
                    sample.chunk_name = "PolygonTriggers";
                    sample.version = poly->version;
                    sample.total_size = data.size();
                    sample.base_offset = 0u;
                    sample.bytes.assign(data.begin(), data.begin() + static_cast<std::ptrdiff_t>(dump_len));
                    probe.poly_trigger_samples.push_back(std::move(sample));
                }
            }
        }
    }

    [[nodiscard]] bool parse_inline_chunk_header(
        std::span<const std::uint8_t> buf,
        std::size_t& pos,
        const std::unordered_map<std::uint32_t, std::string>& toc_map,
        std::string& name,
        std::uint16_t& version,
        std::span<const std::uint8_t>& payload
    ) {
        std::uint32_t id = 0;
        std::uint32_t data_size = 0;
        if (!read_u32_le(buf, pos, id) ||
            !read_u16_le(buf, pos, version) ||
            !read_u32_le(buf, pos, data_size) ||
            data_size > buf.size() - pos) {
            return false;
        }
        const auto it = toc_map.find(id);
        name = (it != toc_map.end()) ? it->second : ("<unknown_" + std::to_string(id) + ">");
        payload = buf.subspan(pos, data_size);
        pos += data_size;
        return true;
    }

    void probe_script_leaf(
        std::string_view map_label,
        const std::string& chunk_name,
        std::uint16_t version,
        std::span<const std::uint8_t> payload,
        P1ProbeSummary& probe
    ) {
        std::size_t pos = 0;
        std::uint32_t opcode = 0;
        std::uint32_t name_key = 0;
        std::uint32_t param_count = 0;
        if (!read_u32_le(payload, pos, opcode) ||
            !read_u32_le(payload, pos, name_key) ||
            !read_u32_le(payload, pos, param_count)) {
            ++probe.leaf_fail;
            if (probe.script_errors.size() < 10u) {
                probe.script_errors.push_back(
                    std::string(map_label) + ": truncated " + chunk_name + " v" + std::to_string(version)
                );
            }
            return;
        }

        for (std::uint32_t i = 0; i < param_count; ++i) {
            std::uint32_t ptype = 0;
            if (!read_u32_le(payload, pos, ptype)) {
                ++probe.leaf_fail;
                if (probe.script_errors.size() < 10u) {
                    probe.script_errors.push_back(
                        std::string(map_label) + ": truncated param type in " + chunk_name +
                        " v" + std::to_string(version) + " param #" + std::to_string(i)
                    );
                }
                return;
            }
            ++probe.param_type_counts[ptype];

            if (ptype == 18u) { // COORD3D: 3 IEEE-754 floats (x, y, z)
                if (payload.size() - pos < 12u) {
                    ++probe.leaf_fail;
                    return;
                }
                pos += 12u;
                ++probe.coord3d_params;
            }
            else {
                std::uint32_t raw_int = 0;
                std::uint32_t raw_real = 0;
                std::string str_val;
                if (!read_u32_le(payload, pos, raw_int) ||
                    !read_u32_le(payload, pos, raw_real) ||
                    !read_ascii_u16(payload, pos, str_val)) {
                    ++probe.leaf_fail;
                    if (probe.script_errors.size() < 10u) {
                        probe.script_errors.push_back(
                            std::string(map_label) + ": failed param #" + std::to_string(i) +
                            " (ptype=" + std::to_string(ptype) + ") in " + chunk_name +
                            " v" + std::to_string(version) + " (size=" + std::to_string(payload.size()) + ")"
                        );
                    }
                    return;
                }
            }
        }

        const std::size_t tail = payload.size() - pos;
        ++probe.leaf_ok;
        ++probe.leaf_tail_sizes[{ chunk_name, version, tail }];
    }

    void probe_script_node(
        std::string_view map_label,
        const std::string& node_name,
        std::uint16_t node_version,
        std::span<const std::uint8_t> node_data,
        const std::unordered_map<std::uint32_t, std::string>& toc_map,
        P1ProbeSummary& probe
    ) {
        struct WorkItem {
            std::string name{};
            std::uint16_t version{ 0 };
            std::span<const std::uint8_t> payload{};
        };

        std::vector<WorkItem> stack;
        stack.push_back(WorkItem{ node_name, node_version, node_data });

        while (!stack.empty()) {
            const WorkItem item = stack.back();
            stack.pop_back();

            if (item.name == "ScriptGroup") {
                std::size_t pos = 0;
                std::string group_name;
                if (!read_ascii_u16(item.payload, pos, group_name) || item.payload.size() - pos < 2u) {
                    ++probe.groups_fail;
                    continue;
                }
                pos += 2u; // active, is_subroutine

                bool ok = true;
                while (pos < item.payload.size()) {
                    std::string child_name;
                    std::uint16_t child_ver = 0;
                    std::span<const std::uint8_t> child_payload;
                    if (!parse_inline_chunk_header(
                        item.payload, pos, toc_map, child_name, child_ver, child_payload
                    )) {
                        ok = false;
                        break;
                    }
                    stack.push_back(WorkItem{ std::move(child_name), child_ver, child_payload });
                }
                if (ok) {
                    ++probe.groups_ok;
                }
                else {
                    ++probe.groups_fail;
                    if (probe.script_errors.size() < 10u) {
                        probe.script_errors.push_back(
                            std::string(map_label) + ": failed ScriptGroup v" +
                            std::to_string(item.version) + " '" + group_name + "'"
                        );
                    }
                }
            }
            else if (item.name == "Script") {
                std::size_t pos = 0;
                std::string s_name;
                std::string s_comment;
                std::string s_cond_comment;
                std::string s_act_comment;
                if (!read_ascii_u16(item.payload, pos, s_name) ||
                    !read_ascii_u16(item.payload, pos, s_comment) ||
                    !read_ascii_u16(item.payload, pos, s_cond_comment) ||
                    !read_ascii_u16(item.payload, pos, s_act_comment) ||
                    item.payload.size() - pos < 6u) {
                    ++probe.scripts_fail;
                    continue;
                }
                pos += 6u; // is_active, is_one_shot, easy, normal, hard, is_subroutine

                if (item.version >= 2u) {
                    std::uint32_t delay = 0;
                    if (!read_u32_le(item.payload, pos, delay)) {
                        ++probe.scripts_fail;
                        continue;
                    }
                }
                if (item.version >= 4u) {
                    if (item.payload.size() - pos < 7u) {
                        ++probe.scripts_fail;
                        continue;
                    }
                    std::uint32_t u_v4 = 0;
                    (void)read_u32_le(item.payload, pos, u_v4);
                    const std::uint8_t b1 = item.payload[pos++];
                    const std::uint8_t b2 = item.payload[pos++];
                    const std::uint8_t b3 = item.payload[pos++];
                    std::string s4;
                    std::string s5;
                    if (!read_ascii_u16(item.payload, pos, s4) ||
                        !read_ascii_u16(item.payload, pos, s5)) {
                        ++probe.scripts_fail;
                        continue;
                    }
                    if (u_v4 != 0u || b1 != 0u || b2 != 0u || b3 != 1u || !s4.empty() || s5 != "ALL") {
                        ++probe.v4_nondefault_headers;
                        if (probe.v4_header_samples.size() < 5u) {
                            std::ostringstream oss;
                            oss << map_label << " '" << s_name << "': u32=" << u_v4
                                << " flags=[" << static_cast<unsigned int>(b1) << ','
                                << static_cast<unsigned int>(b2) << ','
                                << static_cast<unsigned int>(b3) << "] s4=\"" << s4
                                << "\" s5=\"" << s5 << "\"";
                            probe.v4_header_samples.push_back(oss.str());
                        }
                    }
                }

                bool ok = true;
                while (pos < item.payload.size()) {
                    std::string child_name;
                    std::uint16_t child_ver = 0;
                    std::span<const std::uint8_t> child_payload;
                    if (!parse_inline_chunk_header(
                        item.payload, pos, toc_map, child_name, child_ver, child_payload
                    )) {
                        ok = false;
                        break;
                    }
                    if (child_name == "OrCondition") {
                        std::size_t cpos = 0;
                        while (cpos < child_payload.size()) {
                            std::string cond_name;
                            std::uint16_t cond_ver = 0;
                            std::span<const std::uint8_t> cond_payload;
                            if (!parse_inline_chunk_header(
                                child_payload, cpos, toc_map, cond_name, cond_ver, cond_payload
                            )) {
                                ok = false;
                                break;
                            }
                            probe_script_leaf(map_label, cond_name, cond_ver, cond_payload, probe);
                        }
                        if (!ok) {
                            break;
                        }
                    }
                    else if (child_name == "ScriptAction" || child_name == "ScriptActionFalse") {
                        probe_script_leaf(map_label, child_name, child_ver, child_payload, probe);
                    }
                    else {
                        ok = false;
                        break;
                    }
                }

                if (ok) {
                    ++probe.scripts_ok;
                }
                else {
                    ++probe.scripts_fail;
                    if (probe.script_errors.size() < 10u) {
                        probe.script_errors.push_back(
                            std::string(map_label) + ": failed Script v" +
                            std::to_string(item.version) + " '" + s_name + "'"
                        );
                    }
                }
            }
        }
    }

    void probe_map_p1(
        std::string_view map_label,
        const lotm::map::MapFile& map_file,
        P1ProbeSummary& probe
    ) {
        probe_blend_tile_data(map_label, map_file, probe);
        probe_sides_build_polygons(map_label, map_file, probe);

        if (const auto* psl = map_file.find_chunk("PlayerScriptsList")) {
            for (const auto& sl : psl->children) {
                for (const auto& item : sl.children) {
                    probe_script_node(map_label, item.name, item.version, item.data, map_file.toc_map(), probe);
                }
            }
        }
    }

    void print_p1_probe_report(const P1ProbeSummary& probe) {
        std::cout << "\n================ P1 BINARY LAYOUT PROBE ================\n";
        std::cout << "BlendTileData: matched=" << probe.blend_found
            << " missing=" << probe.blend_missing << '\n';
        for (const auto& s : probe.blend_samples) {
            const std::size_t grid_bytes = s.tex_header_offset - 4u;
            const std::size_t base_8 = static_cast<std::size_t>(s.cell_count) * 8u;
            const std::size_t extra = (grid_bytes >= base_8) ? (grid_bytes - base_8) : 0u;
            const std::size_t row_bits = (static_cast<std::size_t>(s.width) + 7u) / 8u;
            const std::size_t tail = s.total_size - s.after_tex_offset;
            std::cout << "  [Blend v" << s.version << "] " << s.width << "x" << s.height
                << " (" << s.map_label << ")\n"
                << "    tex_hdr_off=" << s.tex_header_offset
                << " grid_bytes=" << grid_bytes
                << " extra_over_8N=" << extra
                << " extra/H=" << (s.height > 0 ? static_cast<double>(extra) / static_cast<double>(s.height) : 0.0)
                << " row_bits=" << row_bits
                << " | bmp=" << s.num_bitmap_tiles
                << " blend=" << s.num_blended_tiles
                << " cliff=" << s.num_cliff_info
                << " classes=" << s.texture_class_count
                << " tail_after_tex=" << tail << " B\n";
            std::cout << "    textures:";
            for (const auto& t : s.sample_textures) {
                std::cout << " \"" << t << "\"";
            }
            std::cout << "\n    after_tex_head:\n";
            print_hex_slice(s.after_tex_head, s.after_tex_offset);
        }
        for (const auto& f : probe.blend_failures) {
            std::cout << "  [Blend MISSING] " << f << '\n';
        }

        std::cout << "\nSidesList v6: ok=" << probe.sides_ok
            << " fail=" << probe.sides_fail
            << " sides_with_build_items=" << probe.sides_with_build_items
            << " lead_bytes=[";
        bool first_b = true;
        for (const std::uint8_t b : probe.sides_lead_bytes) {
            if (!first_b) {
                std::cout << ',';
            }
            std::cout << static_cast<unsigned int>(b);
            first_b = false;
        }
        std::cout << "]\n";
        for (const auto& s : probe.sides_build_samples) {
            std::cout << "  [SAMPLE] " << s.map_label << " " << s.chunk_name
                << " v" << s.version << " (total=" << s.total_size << " B)\n";
            print_hex_slice(s.bytes, s.base_offset);
        }

        std::cout << "\nBuildLists v1: total=" << probe.build_lists_total
            << " nonempty=" << probe.build_lists_nonempty << '\n';
        for (const auto& s : probe.build_list_samples) {
            std::cout << "  [SAMPLE] " << s.map_label << " " << s.chunk_name
                << " v" << s.version << " (total=" << s.total_size << " B)\n";
            print_hex_slice(s.bytes, s.base_offset);
        }

        std::cout << "\nPolygonTriggers v5: total=" << probe.poly_triggers_total
            << " nonempty=" << probe.poly_triggers_nonempty << '\n';
        for (const auto& s : probe.poly_trigger_samples) {
            std::cout << "  [SAMPLE] " << s.map_label << " " << s.chunk_name
                << " v" << s.version << " (total=" << s.total_size << " B)\n";
            print_hex_slice(s.bytes, s.base_offset);
        }

        std::cout << "\nScripts AST Probe:\n"
            << "  ScriptGroup: ok=" << probe.groups_ok << " fail=" << probe.groups_fail << '\n'
            << "  Script:      ok=" << probe.scripts_ok << " fail=" << probe.scripts_fail
            << " (v4 non-default headers=" << probe.v4_nondefault_headers << ")\n"
            << "  Leaves:      ok=" << probe.leaf_ok << " fail=" << probe.leaf_fail
            << " (COORD3D params=" << probe.coord3d_params << ")\n";
        for (const auto& [key, count] : probe.leaf_tail_sizes) {
            std::cout << "    " << std::get<0>(key) << " v" << std::get<1>(key)
                << " tail=" << std::get<2>(key) << " B : count=" << count << '\n';
        }
        if (!probe.v4_header_samples.empty()) {
            std::cout << "  v4 Non-Default Header Samples:\n";
            for (const auto& sample : probe.v4_header_samples) {
                std::cout << "    " << sample << '\n';
            }
        }
        if (!probe.script_errors.empty()) {
            std::cout << "  Script Probe Errors:\n";
            for (const auto& err : probe.script_errors) {
                std::cout << "    " << err << '\n';
            }
        }
        std::cout << "========================================================\n";
    }

    void collect_chunk_stats(
        const std::vector<lotm::map::MapChunk>& chunks,
        std::map<std::pair<std::string, std::uint16_t>, ChunkStats>& corpus_stats
    ) {
        struct Frame {
            const std::vector<lotm::map::MapChunk>* list{ nullptr };
        };
        std::vector<Frame> stack;
        stack.push_back(Frame{ &chunks });

        while (!stack.empty()) {
            const Frame frame = stack.back();
            stack.pop_back();
            for (const auto& chunk : *frame.list) {
                auto& st = corpus_stats[{ chunk.name, chunk.version }];
                ++st.count;
                st.min_size = (std::min)(st.min_size, chunk.data_size);
                st.max_size = (std::max)(st.max_size, chunk.data_size);
                if (!chunk.children.empty()) {
                    st.has_children = true;
                    stack.push_back(Frame{ &chunk.children });
                }
            }
        }
    }

    void print_chunk_tree(const std::vector<lotm::map::MapChunk>& chunks) {
        struct PrintFrame {
            const lotm::map::MapChunk* chunk{ nullptr };
            std::size_t depth{ 0 };
        };
        std::vector<PrintFrame> stack;
        for (std::size_t i = chunks.size(); i > 0; --i) {
            stack.push_back(PrintFrame{ &chunks[i - 1], 0 });
        }

        while (!stack.empty()) {
            const PrintFrame frame = stack.back();
            stack.pop_back();

            const auto& c = *frame.chunk;
            for (std::size_t d = 0; d < frame.depth; ++d) {
                std::cout << "  ";
            }
            std::cout << "- " << c.name << " v" << c.version
                << " (" << c.data_size << " B, offset 0x" << std::hex << c.offset << std::dec << ")";
            if (!c.children.empty()) {
                std::cout << " [" << c.children.size() << " children]";
            }
            std::cout << '\n';

            // Avoid flooding stdout on maps with thousands of Object chunks unless top-level or small
            if (!c.children.empty()) {
                const bool summarize_objects = (c.name == "ObjectsList" && c.children.size() > 20);
                if (summarize_objects) {
                    for (std::size_t d = 0; d <= frame.depth; ++d) {
                        std::cout << "  ";
                    }
                    std::cout << "... (" << c.children.size() << " Object chunks; use --objects to inspect)\n";
                }
                else {
                    for (std::size_t i = c.children.size(); i > 0; --i) {
                        stack.push_back(PrintFrame{ &c.children[i - 1], frame.depth + 1 });
                    }
                }
            }
        }
    }

    struct InspectOptions {
        bool show_tree{ false };
        bool show_toc{ false };
        bool show_world_info{ false };
        bool show_objects{ false };
        bool show_all_objects{ false };
        bool probe_p1{ false };
        std::vector<std::string> hex_chunks{};
        std::size_t hex_limit{ 512u };
        std::size_t hex_max_matches{ 2u };
        fs::path dump_path{};
    };

    [[nodiscard]] bool matches_hex_filter(
        std::string_view chunk_name,
        const std::vector<std::string>& hex_chunks
    ) noexcept {
        for (const auto& pattern : hex_chunks) {
            if (pattern == "*" || pattern == chunk_name) {
                return true;
            }
        }
        return false;
    }

    void dump_matching_chunks_hex(
        const std::vector<lotm::map::MapChunk>& chunks,
        const InspectOptions& opts
    ) {
        if (opts.hex_chunks.empty()) {
            return;
        }

        std::map<std::pair<std::string, std::uint16_t>, std::size_t> shown_counts;
        std::vector<const lotm::map::MapChunk*> stack;
        for (std::size_t i = chunks.size(); i > 0; --i) {
            stack.push_back(&chunks[i - 1]);
        }

        while (!stack.empty()) {
            const auto* c = stack.back();
            stack.pop_back();

            if (matches_hex_filter(c->name, opts.hex_chunks)) {
                auto& shown = shown_counts[{ c->name, c->version }];
                if (opts.hex_max_matches == 0u || shown < opts.hex_max_matches) {
                    ++shown;
                    std::cout << "\n[HEX #" << shown << "] " << c->name << " v" << c->version
                        << " (" << c->data.size() << " B, offset 0x"
                        << std::hex << c->offset << std::dec << ")\n";

                    const std::span<const std::uint8_t> data(c->data);
                    const bool dump_full = (opts.hex_limit == 0u) ||
                        (opts.hex_limit >= (data.size() + 1u) / 2u);

                    if (dump_full) {
                        print_hex_slice(data, 0u);
                    }
                    else {
                        print_hex_slice(data.subspan(0u, opts.hex_limit), 0u);
                        const std::size_t tail_offset = data.size() - opts.hex_limit;
                        std::cout << "  ... (" << (tail_offset - opts.hex_limit) << " B omitted) ...\n";
                        print_hex_slice(data.subspan(tail_offset, opts.hex_limit), tail_offset);
                    }
                }
            }

            for (std::size_t i = c->children.size(); i > 0; --i) {
                stack.push_back(&c->children[i - 1]);
            }
        }
    }

    void inspect_loaded_map(
        std::string_view label,
        const lotm::map::MapFile& map_file,
        const InspectOptions& opts,
        std::map<std::pair<std::string, std::uint16_t>, ChunkStats>& corpus_stats,
        P1ProbeSummary& probe
    ) {
        collect_chunk_stats(map_file.chunks(), corpus_stats);

        if (opts.probe_p1) {
            probe_map_p1(label, map_file, probe);
        }

        const bool quiet_probe = opts.probe_p1 &&
            !opts.show_tree && !opts.show_toc && !opts.show_world_info &&
            !opts.show_objects && opts.hex_chunks.empty() && opts.dump_path.empty();
        if (quiet_probe) {
            return;
        }

        std::cout << "\n=== " << label << " ===\n";
        std::cout << "Format: " << (map_file.was_compressed() ? "EAR\\0 RefPack -> CkMp" : "CkMp (uncompressed)")
            << " | Raw: " << map_file.compressed_size() << " B"
            << " | Uncompressed: " << map_file.uncompressed_size() << " B"
            << " | TOC: " << map_file.toc().size()
            << " | Top Chunks: " << map_file.chunks().size() << '\n';

        if (const auto* hm_chunk = map_file.find_chunk("HeightMapData")) {
            if (const auto hm = lotm::map::decode_heightmap_preview(*hm_chunk)) {
                const double bpc = (hm->elevation_count > 0)
                    ? static_cast<double>(hm->remaining_bytes) / static_cast<double>(hm->elevation_count)
                    : 0.0;
                std::cout << "HeightMapData v" << hm_chunk->version
                    << ": " << hm->width << "x" << hm->height
                    << " (border=" << hm->border_size
                    << ", elevations=" << hm->elevation_count
                    << ", tail=" << hm->remaining_bytes << " B, ~"
                    << std::fixed << std::setprecision(2) << bpc << " B/cell)\n";
            }
        }

        if (opts.show_toc) {
            std::cout << "TOC Symbols:\n";
            for (const auto& entry : map_file.toc()) {
                std::cout << "  [" << entry.id << "] " << entry.name << '\n';
            }
        }

        if (opts.show_tree) {
            std::cout << "Chunk Tree:\n";
            print_chunk_tree(map_file.chunks());
        }

        if (opts.show_world_info) {
            if (const auto* wi = map_file.find_chunk("WorldInfo")) {
                std::size_t consumed = 0;
                const auto dict = lotm::map::decode_dict(wi->data, map_file.toc_map(), 0, &consumed);
                if (dict.has_value()) {
                    std::cout << "WorldInfo v" << wi->version << " (" << dict->size()
                        << " entries, " << consumed << "/" << wi->data_size << " B):\n";
                    for (const auto& item : *dict) {
                        std::cout << "  " << item.key_name << " = " << format_dict_value(item) << '\n';
                    }
                }
                else {
                    std::cout << "WorldInfo v" << wi->version << ": failed Dict decode (" << wi->data_size << " B)\n";
                }
            }
        }

        if (opts.show_objects) {
            if (const auto* objs = map_file.find_chunk("ObjectsList")) {
                std::map<std::string, std::size_t> counts;
                std::size_t decoded = 0;
                for (const auto& child : objs->children) {
                    if (child.name != "Object") {
                        continue;
                    }
                    if (const auto preview = lotm::map::decode_object_preview(child, map_file.toc_map())) {
                        ++counts[preview->type_name];
                        ++decoded;
                    }
                }
                std::cout << "ObjectsList v" << objs->version << ": "
                    << decoded << "/" << objs->children.size() << " decoded, "
                    << counts.size() << " unique template(s)\n";

                std::vector<std::pair<std::string, std::size_t>> ranked(counts.begin(), counts.end());
                std::ranges::sort(ranked, [](const auto& a, const auto& b) {
                    if (a.second != b.second) {
                        return a.second > b.second;
                    }
                    return a.first < b.first;
                    });

                const std::size_t limit = opts.show_all_objects ? ranked.size() : (std::min<std::size_t>)(ranked.size(), 20);
                for (std::size_t i = 0; i < limit; ++i) {
                    std::cout << "  " << std::setw(5) << ranked[i].second << "  " << ranked[i].first << '\n';
                }
                if (ranked.size() > limit) {
                    std::cout << "  ... (" << (ranked.size() - limit) << " more; pass --all-objects)\n";
                }
            }
        }

        if (!opts.hex_chunks.empty()) {
            dump_matching_chunks_hex(map_file.chunks(), opts);
        }

        if (!opts.dump_path.empty()) {
            std::ofstream out(opts.dump_path, std::ios::binary);
            if (!out.is_open()) {
                throw lotm::map::MapIoError("Cannot open dump file: " + lotm::core::to_utf8(opts.dump_path));
            }
            const auto bytes = map_file.raw_ckmp_bytes();
            out.write(reinterpret_cast<const char*>(bytes.data()), static_cast<std::streamsize>(bytes.size()));
            if (!out) {
                throw lotm::map::MapIoError("Failed writing dump file: " + lotm::core::to_utf8(opts.dump_path));
            }
            std::cout << "Dumped uncompressed CkMp (" << bytes.size() << " B) to: "
                << lotm::core::to_utf8(opts.dump_path) << '\n';
        }
    }

} // namespace

int main(int argc, char* argv[]) {
    if (argc < 2) {
        print_usage();
        return EXIT_FAILURE;
    }

    const fs::path target = lotm::core::utf8_to_path(argv[1]);
    InspectOptions opts;
    std::string filter_pattern = "*.map";

    for (int i = 2; i < argc; ++i) {
        const std::string_view arg{ argv[i] };
        if (arg == "--tree") {
            opts.show_tree = true;
        }
        else if (arg == "--toc") {
            opts.show_toc = true;
        }
        else if (arg == "--world-info") {
            opts.show_world_info = true;
        }
        else if (arg == "--objects") {
            opts.show_objects = true;
        }
        else if (arg == "--all-objects") {
            opts.show_objects = true;
            opts.show_all_objects = true;
        }
        else if (arg == "--probe-p1") {
            opts.probe_p1 = true;
        }
        else if (arg == "--hex") {
            if (i + 1 >= argc) {
                std::cerr << "Error: --hex requires a comma-separated chunk name list or '*'.\n";
                return EXIT_FAILURE;
            }
            append_csv_names(argv[++i], opts.hex_chunks);
        }
        else if (arg == "--hex-limit") {
            if (i + 1 >= argc || !parse_size_arg(argv[++i], opts.hex_limit)) {
                std::cerr << "Error: --hex-limit requires a non-negative integer.\n";
                return EXIT_FAILURE;
            }
        }
        else if (arg == "--hex-max-matches") {
            if (i + 1 >= argc || !parse_size_arg(argv[++i], opts.hex_max_matches)) {
                std::cerr << "Error: --hex-max-matches requires a non-negative integer.\n";
                return EXIT_FAILURE;
            }
        }
        else if (arg == "--filter") {
            if (i + 1 >= argc) {
                std::cerr << "Error: --filter requires a glob pattern.\n";
                return EXIT_FAILURE;
            }
            filter_pattern = argv[++i];
        }
        else if (arg == "--dump-uncompressed") {
            if (i + 1 >= argc) {
                std::cerr << "Error: --dump-uncompressed requires an output path.\n";
                return EXIT_FAILURE;
            }
            opts.dump_path = lotm::core::utf8_to_path(argv[++i]);
        }
        else {
            std::cerr << "Error: Unknown argument: " << arg << '\n';
            print_usage();
            return EXIT_FAILURE;
        }
    }

    if (!fs::exists(target)) {
        std::cerr << "Error: Target path does not exist: " << lotm::core::to_utf8(target) << '\n';
        return EXIT_FAILURE;
    }

    std::size_t scanned = 0;
    std::size_t compressed_count = 0;
    std::size_t failed = 0;
    std::map<std::pair<std::string, std::uint16_t>, ChunkStats> corpus_stats;
    P1ProbeSummary probe;

    const std::string ext = lotm::core::to_utf8(target.extension());
    try {
        if (fs::is_regular_file(target) && lotm::core::iequals_ascii(ext, ".big")) {
            const lotm::big::BigArchive archive(target);
            const auto entries = archive.get_entries(filter_pattern);
            if (!opts.dump_path.empty() && entries.size() != 1) {
                std::cerr << "Warning: --dump-uncompressed ignored for multi-map archive ("
                    << entries.size() << " matching entries).\n";
                opts.dump_path.clear();
            }
            for (const auto& entry : entries) {
                ++scanned;
                try {
                    const auto payload = archive.read_entry(entry);
                    const auto map_file = lotm::map::MapFile::from_bytes(payload);
                    if (map_file.was_compressed()) {
                        ++compressed_count;
                    }
                    inspect_loaded_map(entry.name, map_file, opts, corpus_stats, probe);
                }
                catch (const std::exception& ex) {
                    ++failed;
                    std::cerr << "[ERROR] " << entry.name << ": " << ex.what() << '\n';
                }
            }
        }
        else if (fs::is_regular_file(target)) {
            ++scanned;
            const auto map_file = lotm::map::MapFile::from_file(target);
            if (map_file.was_compressed()) {
                ++compressed_count;
            }
            inspect_loaded_map(lotm::core::to_utf8(target), map_file, opts, corpus_stats, probe);
        }
        else {
            std::vector<fs::path> map_files;
            std::error_code ec;
            for (const auto& entry : fs::recursive_directory_iterator(
                target, fs::directory_options::skip_permission_denied, ec
            )) {
                if (entry.is_regular_file(ec) &&
                    lotm::core::ends_with_ci(lotm::core::to_utf8(entry.path()), ".map")) {
                    map_files.push_back(entry.path());
                }
            }
            std::ranges::sort(map_files);

            if (!opts.dump_path.empty() && map_files.size() != 1) {
                std::cerr << "Warning: --dump-uncompressed ignored for directory scan ("
                    << map_files.size() << " maps).\n";
                opts.dump_path.clear();
            }

            for (const auto& path : map_files) {
                ++scanned;
                const std::string label = lotm::core::to_utf8(path);
                try {
                    const auto map_file = lotm::map::MapFile::from_file(path);
                    if (map_file.was_compressed()) {
                        ++compressed_count;
                    }
                    inspect_loaded_map(label, map_file, opts, corpus_stats, probe);
                }
                catch (const std::exception& ex) {
                    ++failed;
                    std::cerr << "[ERROR] " << label << ": " << ex.what() << '\n';
                }
            }
        }
    }
    catch (const std::exception& ex) {
        std::cerr << "[FATAL] " << ex.what() << '\n';
        return EXIT_FAILURE;
    }

    if (opts.probe_p1) {
        print_p1_probe_report(probe);
    }

    std::cout << "\n================ MAP CORPUS SUMMARY ================\n"
        << "Maps Scanned:     " << scanned << '\n'
        << "Compressed (EAR): " << compressed_count << '\n'
        << "Uncompressed:     " << (scanned - failed - compressed_count) << '\n'
        << "Failed:           " << failed << '\n';

    if (!corpus_stats.empty()) {
        std::cout << "\nObserved (Chunk, Version) Inventory:\n";
        for (const auto& [key, st] : corpus_stats) {
            std::cout << "  " << std::left << std::setw(32) << key.first
                << " v" << std::setw(4) << key.second
                << " count=" << std::setw(7) << st.count
                << " size=[" << st.min_size << ".." << st.max_size << "] B"
                << (st.has_children ? " [container]" : "") << '\n';
        }
    }
    std::cout << "====================================================\n";

    return (failed == 0) ? EXIT_SUCCESS : EXIT_FAILURE;
}
