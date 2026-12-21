/**
 * @file src/map/chunk.cpp
 * @brief Implementation of handle-free CkMp TOC, iterative chunk tree walker, and lossless serializer.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <map/chunk.hpp>
#include <map/exceptions.hpp>
#include <map/limits.hpp>
#include <map/refpack.hpp>

#include <core/endian.hpp>
#include <core/exceptions.hpp>
#include <core/mmap_file.hpp>

#include <algorithm>
#include <bit>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <limits>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace lotm::map {

    namespace {

        static_assert(sizeof(float) == sizeof(std::uint32_t), "IEEE-754 32-bit float required.");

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

        // Known pure-container chunks whose payloads consist solely of nested CkMp chunks.
        [[nodiscard]] bool is_known_pure_container(std::string_view chunk_name) noexcept {
            return chunk_name == "ObjectsList" ||
                chunk_name == "MPPositionList" ||
                chunk_name == "PlayerScriptsList" ||
                chunk_name == "ScriptList" ||
                chunk_name == "OrCondition" ||
                chunk_name == "LibraryMapLists";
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
                if (end - pos < 10u) {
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
            return count > 0u && pos == end;
        }

        struct ChunkParseTask {
            std::vector<MapChunk>* target{ nullptr };
            std::size_t start{ 0 };
            std::size_t end{ 0 };
            std::size_t depth{ 0 };
        };

        struct ChunkSerializeFrame {
            const MapChunk* chunk{ nullptr };
            std::size_t depth{ 0 };
            std::size_t next_child{ 0 };
            std::vector<std::uint8_t> payload{};
        };

        [[nodiscard]] std::uint32_t resolve_chunk_id(
            const MapChunk& chunk,
            const std::unordered_map<std::string, std::uint32_t>& name_to_id
        ) {
            if (chunk.id != 0u) {
                return chunk.id;
            }
            const auto it = name_to_id.find(chunk.name);
            if (it != name_to_id.end()) {
                return it->second;
            }
            throw MapParseError("Chunk '" + chunk.name + "' is not registered in CkMp TOC.");
        }

        void append_serialized_chunk(
            std::vector<std::uint8_t>& target,
            std::uint32_t id,
            std::uint16_t version,
            std::span<const std::uint8_t> payload
        ) {
            if (payload.size() > (std::numeric_limits<std::uint32_t>::max)()) {
                throw MapSecurityError("Serialized CkMp chunk payload exceeds 32-bit size limit.");
            }
            if (target.size() > MAX_MAP_UNCOMPRESSED_SIZE - 10u ||
                payload.size() > MAX_MAP_UNCOMPRESSED_SIZE - 10u - target.size()) {
                throw MapSecurityError(
                    "Serialized CkMp map exceeds maximum limit (" +
                    std::to_string(MAX_MAP_UNCOMPRESSED_SIZE) + " bytes)."
                );
            }
            append_u32_le(target, id);
            append_u16_le(target, version);
            append_u32_le(target, static_cast<std::uint32_t>(payload.size()));
            target.insert(target.end(), payload.begin(), payload.end());
        }

    } // namespace

    MapFile MapFile::from_file(
        const std::filesystem::path& file_path,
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
            return from_bytes(bytes, effective_max_bytes);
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

    MapFile MapFile::from_bytes(
        std::span<const std::uint8_t> raw_bytes,
        std::optional<std::size_t> max_bytes
    ) {
        const std::size_t effective_max_bytes = resolve_map_max_bytes(max_bytes);

        MapFile map_file;
        map_file.compressed_size_ = raw_bytes.size();

        if (is_ear_compressed(raw_bytes)) {
            map_file.was_compressed_ = true;
            map_file.raw_ckmp_ = decompress_ear_refpack(raw_bytes, effective_max_bytes);
        }
        else {
            if (raw_bytes.size() > effective_max_bytes) {
                throw MapSecurityError(
                    "Uncompressed map size (" + std::to_string(raw_bytes.size()) +
                    " bytes) exceeds maximum limit (" + std::to_string(effective_max_bytes) + " bytes)."
                );
            }
            map_file.was_compressed_ = false;
            map_file.raw_ckmp_.assign(raw_bytes.begin(), raw_bytes.end());
        }

        const std::span<const std::uint8_t> buf = map_file.raw_ckmp_;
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
        map_file.toc_.reserve(toc_reserve);
        map_file.id_to_name_.reserve(toc_reserve);
        map_file.name_to_id_.reserve(toc_reserve);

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
            map_file.name_to_id_.emplace(name, id);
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
                if (task.end - cur < 10u) {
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

                const bool pure_container = is_known_pure_container(chunk_name);
                const bool recurse = pure_container &&
                    is_exact_child_chunk_sequence(buf, payload_start, payload_end, map_file.id_to_name_);

                MapChunk chunk;
                chunk.id = id;
                chunk.name = std::move(chunk_name);
                chunk.version = version;
                chunk.offset = chunk_offset;
                chunk.data_size = data_size;
                chunk.is_container = recurse || (pure_container && data_size == 0u);
                if (!recurse) {
                    chunk.data.assign(
                        buf.begin() + static_cast<std::ptrdiff_t>(payload_start),
                        buf.begin() + static_cast<std::ptrdiff_t>(payload_end)
                    );
                }

                task.target->push_back(std::move(chunk));
                if (recurse) {
                    container_indices.push_back(task.target->size() - 1u);
                    container_ranges.emplace_back(payload_start, payload_end);
                }
            }

            // Push container children after task.target stops growing so pointers stay valid
            for (std::size_t i = container_indices.size(); i > 0u; --i) {
                const std::size_t idx = container_indices[i - 1u];
                const auto [c_start, c_end] = container_ranges[i - 1u];
                work_stack.push_back(ChunkParseTask{
                    &((*task.target)[idx].children),
                    c_start,
                    c_end,
                    task.depth + 1u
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

    MapChunk* MapFile::find_chunk(std::string_view chunk_name) noexcept {
        for (auto& chunk : chunks_) {
            if (chunk.name == chunk_name) {
                return &chunk;
            }
        }
        return nullptr;
    }

    std::uint32_t MapFile::ensure_toc_entry(std::string_view name) {
        const std::string key(name);
        const auto it = name_to_id_.find(key);
        if (it != name_to_id_.end()) {
            return it->second;
        }
        if (toc_.size() >= MAX_MAP_TOC_ENTRIES) {
            throw MapSecurityError(
                "CkMp TOC entry count exceeds limit (" + std::to_string(MAX_MAP_TOC_ENTRIES) + ")."
            );
        }
        if (key.size() > 255u) {
            throw MapParseError("CkMp TOC entry name exceeds 255 bytes.");
        }

        std::uint32_t max_id = 0;
        for (const auto& entry : toc_) {
            if (entry.id > max_id) {
                max_id = entry.id;
            }
        }
        if (max_id >= MAX_MAP_TOC_ID) {
            throw MapSecurityError("CkMp TOC ID space exhausted.");
        }

        const std::uint32_t new_id = max_id + 1u;
        toc_.push_back(TocEntry{ new_id, key });
        id_to_name_.emplace(new_id, key);
        name_to_id_.emplace(key, new_id);
        return new_id;
    }

    std::vector<std::uint8_t> MapFile::encode_dict_entries(std::span<const MapDictEntry> entries) {
        return encode_dict(entries, toc_, id_to_name_, name_to_id_);
    }

    std::vector<std::uint8_t> MapFile::serialize_ckmp() const {
        if (toc_.size() > MAX_MAP_TOC_ENTRIES) {
            throw MapSecurityError(
                "CkMp TOC entry count (" + std::to_string(toc_.size()) +
                ") exceeds limit (" + std::to_string(MAX_MAP_TOC_ENTRIES) + ")."
            );
        }

        std::vector<std::uint8_t> out;
        out.reserve((std::min<std::size_t>)(raw_ckmp_.size() + 64u, MAX_MAP_UNCOMPRESSED_SIZE));

        out.insert(out.end(), CKMP_MAGIC.begin(), CKMP_MAGIC.end());
        append_u32_le(out, static_cast<std::uint32_t>(toc_.size()));

        for (const auto& entry : toc_) {
            if (entry.name.size() > 255u) {
                throw MapParseError("CkMp TOC entry name exceeds 255 bytes.");
            }
            out.push_back(static_cast<std::uint8_t>(entry.name.size()));
            out.insert(out.end(), entry.name.begin(), entry.name.end());
            append_u32_le(out, entry.id);
        }

        std::vector<ChunkSerializeFrame> stack;
        for (const auto& top_chunk : chunks_) {
            if (!top_chunk.is_container && top_chunk.children.empty()) {
                append_serialized_chunk(
                    out,
                    resolve_chunk_id(top_chunk, name_to_id_),
                    top_chunk.version,
                    top_chunk.data
                );
                continue;
            }

            stack.push_back(ChunkSerializeFrame{ &top_chunk, 0u, 0u,{} });
            while (!stack.empty()) {
                auto& frame = stack.back();
                if (frame.depth > MAX_MAP_CHUNK_DEPTH) {
                    throw MapSecurityError(
                        "Map chunk nesting depth exceeds maximum limit (" +
                        std::to_string(MAX_MAP_CHUNK_DEPTH) + ")."
                    );
                }

                if (frame.next_child < frame.chunk->children.size()) {
                    const MapChunk& child = frame.chunk->children[frame.next_child++];
                    if (frame.depth + 1u > MAX_MAP_CHUNK_DEPTH) {
                        throw MapSecurityError(
                            "Map chunk nesting depth exceeds maximum limit (" +
                            std::to_string(MAX_MAP_CHUNK_DEPTH) + ")."
                        );
                    }
                    if (!child.is_container && child.children.empty()) {
                        append_serialized_chunk(
                            frame.payload,
                            resolve_chunk_id(child, name_to_id_),
                            child.version,
                            child.data
                        );
                    }
                    else {
                        stack.push_back(ChunkSerializeFrame{ &child, frame.depth + 1u, 0u,{} });
                    }
                }
                else {
                    const MapChunk* completed = frame.chunk;
                    std::vector<std::uint8_t> completed_payload = std::move(frame.payload);
                    stack.pop_back();

                    std::vector<std::uint8_t>& target = stack.empty() ? out : stack.back().payload;
                    append_serialized_chunk(
                        target,
                        resolve_chunk_id(*completed, name_to_id_),
                        completed->version,
                        completed_payload
                    );
                }
            }
        }

        return out;
    }

    std::vector<std::uint8_t> MapFile::to_bytes(bool compressed) const {
        std::vector<std::uint8_t> ckmp = serialize_ckmp();
        if (!compressed) {
            return ckmp;
        }
        return compress_ear_refpack(ckmp);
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
        if (heightmap_chunk.version >= 4u) {
            std::uint32_t border_count = 0;
            if (!read_u32_le(buf, pos, border_count)) {
                return std::nullopt;
            }
            const std::uint64_t border_bytes = static_cast<std::uint64_t>(border_count) * 8ULL;
            if (border_bytes > buf.size() - pos) {
                return std::nullopt;
            }
            pos += static_cast<std::size_t>(border_bytes);
        }

        if (!read_u32_le(buf, pos, hm.elevation_count)) {
            return std::nullopt;
        }
        hm.area_cells = static_cast<std::uint64_t>(hm.width) * static_cast<std::uint64_t>(hm.height);
        hm.remaining_bytes = buf.size() - pos;
        return hm;
    }

} // namespace lotm::map
