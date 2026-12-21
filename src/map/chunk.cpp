/**
 * @file src/map/chunk.cpp
 * @brief Implementation of CkMp TOC, iterative chunk tree walker, and exploratory binary decoders.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <map/chunk.hpp>
#include <map/exceptions.hpp>
#include <map/limits.hpp>
#include <map/refpack.hpp>

#include <core/encoding.hpp>
#include <core/endian.hpp>
#include <core/exceptions.hpp>
#include <core/mmap_file.hpp>
#include <core/path_utils.hpp>

#include <bit>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <string>
#include <string_view>
#include <utility>

namespace lotm::map {

    namespace {

        static_assert(sizeof(float) == sizeof(std::uint32_t), "IEEE-754 32-bit float required.");

        [[nodiscard]] bool read_u16_le(
            std::span<const std::uint8_t> buf,
            std::size_t& pos,
            std::uint16_t& out
        ) noexcept {
            if (pos > buf.size() || buf.size() - pos < 2) {
                return false;
            }
            std::uint16_t raw = 0;
            std::memcpy(&raw, buf.data() + pos, sizeof(raw));
            pos += 2;
            out = lotm::core::from_little_endian(raw);
            return true;
        }

        [[nodiscard]] bool read_u32_le(
            std::span<const std::uint8_t> buf,
            std::size_t& pos,
            std::uint32_t& out
        ) noexcept {
            if (pos > buf.size() || buf.size() - pos < 4) {
                return false;
            }
            std::uint32_t raw = 0;
            std::memcpy(&raw, buf.data() + pos, sizeof(raw));
            pos += 4;
            out = lotm::core::from_little_endian(raw);
            return true;
        }

        [[nodiscard]] bool read_i32_le(
            std::span<const std::uint8_t> buf,
            std::size_t& pos,
            std::int32_t& out
        ) noexcept {
            std::uint32_t u = 0;
            if (!read_u32_le(buf, pos, u)) {
                return false;
            }
            out = static_cast<std::int32_t>(u);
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

        // Known pure-container chunks whose payloads consist solely of nested CkMp chunks.
        [[nodiscard]] bool is_known_pure_container(std::string_view chunk_name) noexcept {
            return chunk_name == "ObjectsList" ||
                chunk_name == "MPPositionList" ||
                chunk_name == "PlayerScriptsList" ||
                chunk_name == "ScriptList" ||
                chunk_name == "OrCondition";
        }

        // Validates that [start, end) parses cleanly as 1+ CkMp child chunks with known TOC IDs.
        [[nodiscard]] bool is_exact_child_chunk_sequence(
            std::span<const std::uint8_t> full_buf,
            std::size_t start,
            std::size_t end,
            const std::unordered_map<std::uint32_t, std::string>& toc_map
        ) noexcept {
            if (start >= end) {
                return false;
            }
            std::size_t pos = start;
            std::size_t count = 0;
            while (pos < end) {
                if (end - pos < 10) {
                    return false;
                }
                std::uint32_t id = 0;
                std::uint16_t version = 0;
                std::uint32_t data_size = 0;
                if (!read_u32_le(full_buf, pos, id) ||
                    !read_u16_le(full_buf, pos, version) ||
                    !read_u32_le(full_buf, pos, data_size)) {
                    return false;
                }
                if (!toc_map.contains(id)) {
                    return false;
                }
                if (data_size > end - pos) {
                    return false;
                }
                pos += data_size;
                ++count;
            }
            return count > 0 && pos == end;
        }

        struct ChunkParseTask {
            std::vector<MapChunk>* target{ nullptr };
            std::size_t start{ 0 };
            std::size_t end{ 0 };
            std::size_t depth{ 0 };
        };

    } // namespace

    MapFile MapFile::from_file(const std::filesystem::path& file_path) {
        try {
            const lotm::core::MMapFile mapped(file_path, MAX_MAP_UNCOMPRESSED_SIZE);
            const std::string_view sv = mapped.view();
            const std::span<const std::uint8_t> bytes(
                reinterpret_cast<const std::uint8_t*>(sv.data()),
                sv.size()
            );
            return from_bytes(bytes);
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

    MapFile MapFile::from_bytes(std::span<const std::uint8_t> raw_bytes) {
        MapFile map_file;
        map_file.compressed_size_ = raw_bytes.size();

        if (is_ear_compressed(raw_bytes)) {
            map_file.was_compressed_ = true;
            map_file.raw_ckmp_ = decompress_ear_refpack(raw_bytes);
        }
        else {
            if (raw_bytes.size() > MAX_MAP_UNCOMPRESSED_SIZE) {
                throw MapSecurityError(
                    "Uncompressed map size (" + std::to_string(raw_bytes.size()) +
                    " bytes) exceeds maximum limit (" + std::to_string(MAX_MAP_UNCOMPRESSED_SIZE) + " bytes)."
                );
            }
            map_file.was_compressed_ = false;
            map_file.raw_ckmp_.assign(raw_bytes.begin(), raw_bytes.end());
        }

        const std::span<const std::uint8_t> buf = map_file.raw_ckmp_;
        if (buf.size() < 8 ||
            std::string_view(reinterpret_cast<const char*>(buf.data()), 4) != CKMP_MAGIC) {
            throw MapParseError("Invalid SAGE map: missing 'CkMp' header magic.");
        }

        std::size_t pos = 4;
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

        map_file.toc_.reserve(toc_count);
        map_file.id_to_name_.reserve(toc_count);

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

            map_file.id_to_name_.emplace(id, name);
            map_file.toc_.push_back(TocEntry{ id, std::move(name) });
        }

        // Iterative chunk tree parsing (avoids call-stack recursion and enforces MAX_MAP_CHUNK_DEPTH)
        std::vector<ChunkParseTask> work_stack;
        work_stack.push_back(ChunkParseTask{ &map_file.chunks_, pos, buf.size(), 0 });

        while (!work_stack.empty()) {
            const ChunkParseTask task = work_stack.back();
            work_stack.pop_back();

            if (task.depth > MAX_MAP_CHUNK_DEPTH) {
                throw MapSecurityError(
                    "Map chunk nesting depth exceeds maximum limit (" +
                    std::to_string(MAX_MAP_CHUNK_DEPTH) + ")."
                );
            }

            std::size_t cur = task.start;
            std::vector<std::size_t> container_indices;
            std::vector<std::pair<std::size_t, std::size_t>> container_ranges;

            while (cur < task.end) {
                if (task.end - cur < 10) {
                    throw MapParseError(
                        "Truncated CkMp chunk header at byte offset " + std::to_string(cur) + "."
                    );
                }
                const std::size_t chunk_offset = cur;
                std::uint32_t id = 0;
                std::uint16_t version = 0;
                std::uint32_t data_size = 0;
                (void)read_u32_le(buf, cur, id);
                (void)read_u16_le(buf, cur, version);
                (void)read_u32_le(buf, cur, data_size);

                if (data_size > task.end - cur) {
                    throw MapParseError(
                        "CkMp chunk payload exceeds enclosing bounds at byte offset " +
                        std::to_string(chunk_offset) + "."
                    );
                }

                const auto name_it = map_file.id_to_name_.find(id);
                std::string chunk_name = (name_it != map_file.id_to_name_.end())
                    ? name_it->second
                    : ("<unknown_id_" + std::to_string(id) + ">");

                const std::size_t payload_start = cur;
                const std::size_t payload_end = cur + data_size;
                cur = payload_end;

                MapChunk chunk;
                chunk.id = id;
                chunk.name = std::move(chunk_name);
                chunk.version = version;
                chunk.offset = chunk_offset;
                chunk.data_size = data_size;
                chunk.data.assign(
                    buf.begin() + static_cast<std::ptrdiff_t>(payload_start),
                    buf.begin() + static_cast<std::ptrdiff_t>(payload_end)
                );

                const bool recurse = is_known_pure_container(chunk.name) &&
                    is_exact_child_chunk_sequence(buf, payload_start, payload_end, map_file.id_to_name_);

                task.target->push_back(std::move(chunk));
                if (recurse) {
                    container_indices.push_back(task.target->size() - 1);
                    container_ranges.emplace_back(payload_start, payload_end);
                }
            }

            // Push container children after task.target stops growing so pointers stay valid
            for (std::size_t i = container_indices.size(); i > 0; --i) {
                const std::size_t idx = container_indices[i - 1];
                const auto [c_start, c_end] = container_ranges[i - 1];
                work_stack.push_back(ChunkParseTask{
                    &((*task.target)[idx].children),
                    c_start,
                    c_end,
                    task.depth + 1
                    });
            }
        }

        return map_file;
    }

    const MapChunk* MapFile::find_chunk(std::string_view chunk_name) const noexcept {
        for (const auto& chunk : chunks_) {
            if (chunk.name == chunk_name) {
                return &chunk;
            }
        }
        return nullptr;
    }

    std::optional<std::vector<MapDictEntry>> decode_dict(
        std::span<const std::uint8_t> payload,
        const std::unordered_map<std::uint32_t, std::string>& toc_map,
        std::size_t offset,
        std::size_t* bytes_consumed
    ) {
        if (offset > payload.size()) {
            return std::nullopt;
        }
        std::size_t pos = offset;
        std::uint16_t pair_count = 0;
        if (!read_u16_le(payload, pos, pair_count)) {
            return std::nullopt;
        }

        std::vector<MapDictEntry> entries;
        entries.reserve(pair_count);

        for (std::uint16_t i = 0; i < pair_count; ++i) {
            std::uint32_t packed_key = 0;
            if (!read_u32_le(payload, pos, packed_key)) {
                return std::nullopt;
            }

            const std::uint8_t raw_type = static_cast<std::uint8_t>(packed_key & 0xFFu);
            const std::uint32_t key_id = packed_key >> 8u;
            const auto key_it = toc_map.find(key_id);
            std::string key_name = (key_it != toc_map.end())
                ? key_it->second
                : ("<unknown_id_" + std::to_string(key_id) + ">");

            MapDictEntry entry;
            entry.key_id = key_id;
            entry.key_name = std::move(key_name);

            switch (raw_type) {
            case 0: { // BOOL
                if (pos >= payload.size()) {
                    return std::nullopt;
                }
                entry.type = MapDictValueType::Bool;
                entry.value = (payload[pos++] != 0u);
                break;
            }
            case 1: { // INT
                std::int32_t val = 0;
                if (!read_i32_le(payload, pos, val)) {
                    return std::nullopt;
                }
                entry.type = MapDictValueType::Int;
                entry.value = val;
                break;
            }
            case 2: { // REAL
                float val = 0.0f;
                if (!read_f32_le(payload, pos, val)) {
                    return std::nullopt;
                }
                entry.type = MapDictValueType::Real;
                entry.value = val;
                break;
            }
            case 3: { // ASCII_STRING
                std::uint16_t len = 0;
                if (!read_u16_le(payload, pos, len) || len > payload.size() - pos) {
                    return std::nullopt;
                }
                entry.type = MapDictValueType::AsciiString;
                entry.value = std::string(
                    reinterpret_cast<const char*>(payload.data() + pos),
                    static_cast<std::size_t>(len)
                );
                pos += len;
                break;
            }
            case 4: { // UNICODE_STRING (UTF-16LE)
                std::uint16_t char_count = 0;
                if (!read_u16_le(payload, pos, char_count)) {
                    return std::nullopt;
                }
                const std::size_t byte_len = static_cast<std::size_t>(char_count) * 2u;
                if (byte_len > payload.size() - pos) {
                    return std::nullopt;
                }
                const std::string_view utf16_view(
                    reinterpret_cast<const char*>(payload.data() + pos),
                    byte_len
                );
                entry.type = MapDictValueType::UnicodeString;
                entry.value = lotm::core::utf16_to_utf8(utf16_view, false);
                pos += byte_len;
                break;
            }
            default:
                return std::nullopt;
            }

            entries.push_back(std::move(entry));
        }

        if (bytes_consumed != nullptr) {
            *bytes_consumed = pos - offset;
        }
        return entries;
    }

    std::optional<MapObjectPreview> decode_object_preview(
        const MapChunk& object_chunk,
        const std::unordered_map<std::uint32_t, std::string>& toc_map
    ) {
        const std::span<const std::uint8_t> buf = object_chunk.data;
        std::size_t pos = 0;

        MapObjectPreview obj;
        if (!read_f32_le(buf, pos, obj.x) ||
            !read_f32_le(buf, pos, obj.y) ||
            !read_f32_le(buf, pos, obj.z) ||
            !read_f32_le(buf, pos, obj.angle) ||
            !read_u32_le(buf, pos, obj.road_options)) {
            return std::nullopt;
        }

        std::uint16_t name_len = 0;
        if (!read_u16_le(buf, pos, name_len) || name_len > buf.size() - pos) {
            return std::nullopt;
        }
        obj.type_name.assign(
            reinterpret_cast<const char*>(buf.data() + pos),
            static_cast<std::size_t>(name_len)
        );
        pos += name_len;

        if (pos < buf.size()) {
            if (auto props = decode_dict(buf, toc_map, pos)) {
                obj.properties = std::move(*props);
            }
        }
        return obj;
    }

    std::optional<MapHeightPreview> decode_heightmap_preview(const MapChunk& heightmap_chunk) {
        const std::span<const std::uint8_t> buf = heightmap_chunk.data;
        std::size_t pos = 0;

        MapHeightPreview hm;
        if (!read_u32_le(buf, pos, hm.width) ||
            !read_u32_le(buf, pos, hm.height) ||
            !read_u32_le(buf, pos, hm.border_size)) {
            return std::nullopt;
        }

        // HeightMapData v4+ includes a border-rectangles array before the elevation count
        if (heightmap_chunk.version >= 4) {
            std::uint32_t border_count = 0;
            if (!read_u32_le(buf, pos, border_count)) {
                return std::nullopt;
            }
            const std::size_t border_bytes = static_cast<std::size_t>(border_count) * 8u;
            if (border_bytes > buf.size() - pos) {
                return std::nullopt;
            }
            pos += border_bytes;
        }

        if (!read_u32_le(buf, pos, hm.elevation_count)) {
            return std::nullopt;
        }
        hm.area_cells = hm.width * hm.height;
        hm.remaining_bytes = buf.size() - pos;
        return hm;
    }

} // namespace lotm::map
