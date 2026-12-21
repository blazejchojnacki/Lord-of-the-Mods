/**
 * @file include/map/chunk.hpp
 * @brief Generic CkMp TOC, versioned chunk tree, lossless serialization, and exploratory decoders.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <map/dict.hpp>

#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

namespace lotm::map {

    struct MapChunk {
        std::uint32_t id{ 0 };
        std::string name{};
        std::uint16_t version{ 0 };
        std::size_t offset{ 0 };
        std::uint32_t data_size{ 0 };
        bool is_container{ false };
        std::vector<std::uint8_t> data{};
        std::vector<MapChunk> children{};
    };

    struct MapObjectPreview {
        float x{ 0.0f };
        float y{ 0.0f };
        float z{ 0.0f };
        float angle{ 0.0f };
        std::uint32_t road_options{ 0 };
        std::string type_name{};
        std::vector<MapDictEntry> properties{};
    };

    struct MapHeightPreview {
        std::uint32_t width{ 0 };
        std::uint32_t height{ 0 };
        std::uint32_t border_size{ 0 };
        std::uint64_t area_cells{ 0 };
        std::uint32_t elevation_count{ 0 };
        std::size_t remaining_bytes{ 0 };
    };

    class MapFile {
    public:
        [[nodiscard]] static MapFile from_file(
            const std::filesystem::path& file_path,
            std::optional<std::size_t> max_bytes = std::nullopt
        );
        [[nodiscard]] static MapFile from_bytes(
            std::span<const std::uint8_t> raw_bytes,
            std::optional<std::size_t> max_bytes = std::nullopt
        );

        [[nodiscard]] bool was_compressed() const noexcept { return was_compressed_; }
        [[nodiscard]] std::size_t compressed_size() const noexcept { return compressed_size_; }
        [[nodiscard]] std::size_t uncompressed_size() const noexcept { return raw_ckmp_.size(); }
        [[nodiscard]] std::span<const std::uint8_t> raw_ckmp_bytes() const noexcept { return raw_ckmp_; }

        [[nodiscard]] const std::vector<TocEntry>& toc() const noexcept { return toc_; }
        [[nodiscard]] const std::unordered_map<std::uint32_t, std::string>& toc_map() const noexcept {
            return id_to_name_;
        }
        [[nodiscard]] const std::unordered_map<std::string, std::uint32_t>& name_to_id() const noexcept {
            return name_to_id_;
        }
        [[nodiscard]] const std::vector<MapChunk>& chunks() const noexcept { return chunks_; }
        [[nodiscard]] std::vector<MapChunk>& chunks() noexcept { return chunks_; }

        [[nodiscard]] const MapChunk* find_chunk(std::string_view chunk_name) const noexcept;
        [[nodiscard]] MapChunk* find_chunk(std::string_view chunk_name) noexcept;

        /**
         * @brief Returns the existing TOC ID for `name` or allocates `max_id + 1`.
         *
         * @throws MapParseError If `name` exceeds 255 bytes.
         * @throws MapSecurityError If TOC entry count or 24-bit ID limits are exceeded.
         */
        [[nodiscard]] std::uint32_t ensure_toc_entry(std::string_view name);

        /**
         * @brief Encodes `entries` into a SAGE binary Dict using and extending this map's TOC.
         */
        [[nodiscard]] std::vector<std::uint8_t> encode_dict_entries(
            std::span<const MapDictEntry> entries
        );

        /**
         * @brief Serializes the TOC and chunk tree into an uncompressed `"CkMp"` byte buffer,
         *        preserving existing TOC IDs verbatim and raw payloads for leaf/mixed chunks.
         */
        [[nodiscard]] std::vector<std::uint8_t> serialize_ckmp() const;

        /**
         * @brief Serializes the map to raw `"CkMp"` bytes or `EAR\0` RefPack-compressed bytes.
         */
        [[nodiscard]] std::vector<std::uint8_t> to_bytes(bool compressed = false) const;

    private:
        bool was_compressed_{ false };
        std::size_t compressed_size_{ 0 };
        std::vector<std::uint8_t> raw_ckmp_{};
        std::vector<TocEntry> toc_{};
        std::unordered_map<std::uint32_t, std::string> id_to_name_{};
        std::unordered_map<std::string, std::uint32_t> name_to_id_{};
        std::vector<MapChunk> chunks_{};
    };

    /**
     * @brief Decodes basic placement coordinates, template name, and property Dict from an `Object` chunk.
     */
    [[nodiscard]] std::optional<MapObjectPreview> decode_object_preview(
        const MapChunk& object_chunk,
        const std::unordered_map<std::uint32_t, std::string>& toc_map
    );

    /**
     * @brief Decodes dimension header metadata from a `HeightMapData` chunk.
     */
    [[nodiscard]] std::optional<MapHeightPreview> decode_heightmap_preview(
        const MapChunk& heightmap_chunk
    );

} // namespace lotm::map
