/**
 * @file include/map/chunk.hpp
 * @brief Generic CkMp TOC, versioned chunk tree, and exploratory Dict/Object/HeightMap decoders.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <optional>
#include <span>
#include <string>
#include <unordered_map>
#include <variant>
#include <vector>

namespace lotm::map {

    struct TocEntry {
        std::uint32_t id{ 0 };
        std::string name{};
    };

    struct MapChunk {
        std::uint32_t id{ 0 };
        std::string name{};
        std::uint16_t version{ 0 };
        std::size_t offset{ 0 };
        std::uint32_t data_size{ 0 };
        std::vector<std::uint8_t> data{};
        std::vector<MapChunk> children{};
    };

    enum class MapDictValueType : std::uint8_t {
        Bool = 0,
        Int = 1,
        Real = 2,
        AsciiString = 3,
        UnicodeString = 4
    };

    using MapDictValue = std::variant<bool, std::int32_t, float, std::string>;

    struct MapDictEntry {
        std::uint32_t key_id{ 0 };
        std::string key_name{};
        MapDictValueType type{ MapDictValueType::Bool };
        MapDictValue value{ false };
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
        std::uint32_t area_cells{ 0 };
        std::uint32_t elevation_count{ 0 };
        std::size_t remaining_bytes{ 0 };
    };

    class MapFile {
    public:
        [[nodiscard]] static MapFile from_file(const std::filesystem::path& file_path);
        [[nodiscard]] static MapFile from_bytes(std::span<const std::uint8_t> raw_bytes);

        [[nodiscard]] bool was_compressed() const noexcept { return was_compressed_; }
        [[nodiscard]] std::size_t compressed_size() const noexcept { return compressed_size_; }
        [[nodiscard]] std::size_t uncompressed_size() const noexcept { return raw_ckmp_.size(); }
        [[nodiscard]] std::span<const std::uint8_t> raw_ckmp_bytes() const noexcept { return raw_ckmp_; }

        [[nodiscard]] const std::vector<TocEntry>& toc() const noexcept { return toc_; }
        [[nodiscard]] const std::unordered_map<std::uint32_t, std::string>& toc_map() const noexcept {
            return id_to_name_;
        }
        [[nodiscard]] const std::vector<MapChunk>& chunks() const noexcept { return chunks_; }

        [[nodiscard]] const MapChunk* find_chunk(std::string_view chunk_name) const noexcept;

    private:
        bool was_compressed_{ false };
        std::size_t compressed_size_{ 0 };
        std::vector<std::uint8_t> raw_ckmp_{};
        std::vector<TocEntry> toc_{};
        std::unordered_map<std::uint32_t, std::string> id_to_name_{};
        std::vector<MapChunk> chunks_{};
    };

    /**
     * @brief Decodes a SAGE binary Dict starting at `offset` in `payload`.
     *        Returns std::nullopt if payload is truncated or contains unknown type tags.
     */
    [[nodiscard]] std::optional<std::vector<MapDictEntry>> decode_dict(
        std::span<const std::uint8_t> payload,
        const std::unordered_map<std::uint32_t, std::string>& toc_map,
        std::size_t offset = 0,
        std::size_t* bytes_consumed = nullptr
    );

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
