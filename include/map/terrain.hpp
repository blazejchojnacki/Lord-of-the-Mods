/**
 * @file include/map/terrain.hpp
 * @brief EA SAGE HeightMapData and BlendTileData (v14/v15/v18) decoders and pixel-buffer helpers.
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
#include <string>
#include <string_view>
#include <vector>

namespace lotm::map {

    inline constexpr std::uint32_t MAX_BLEND_TEXTURE_CLASSES = 4096u;

    struct MapBorderRect {
        std::uint32_t x{ 0 };
        std::uint32_t y{ 0 };
    };

    struct MapHeightData {
        std::uint16_t version{ 5 };
        std::uint32_t width{ 0 };
        std::uint32_t height{ 0 };
        std::uint32_t border_size{ 0 };
        std::vector<MapBorderRect> borders{};
        std::uint32_t elevation_count{ 0 };
        bool is_16bit{ true };
        std::vector<std::uint16_t> elevations{};

        [[nodiscard]] std::uint64_t area_cells() const noexcept;
        [[nodiscard]] std::size_t bytes_per_sample() const noexcept;
        [[nodiscard]] std::uint32_t playable_width() const noexcept;
        [[nodiscard]] std::uint32_t playable_height() const noexcept;
        [[nodiscard]] bool is_in_border(std::uint32_t x, std::uint32_t y) const noexcept;
        [[nodiscard]] std::uint16_t elevation_at(std::uint32_t x, std::uint32_t y) const;
        [[nodiscard]] std::uint16_t min_elevation() const noexcept;
        [[nodiscard]] std::uint16_t max_elevation() const noexcept;

        /**
         * @brief Converts elevations to a flat 8-bit grayscale buffer (`width * height` bytes).
         *        SAGE stores heightmap rows south-to-north (`y = 0` is south); when `flip_y` is
         *        true (default), rows are emitted north-up (top row first) for image export.
         *        When `normalize` is true, linearly maps `[min, max]` to `[0, 255]` (`0` if flat).
         *        Otherwise shifts 16-bit samples right by 8 bits (or passes 8-bit values directly).
         */
        [[nodiscard]] std::vector<std::uint8_t> to_grayscale_u8(
            bool normalize = true,
            bool flip_y = true
        ) const;

        /**
         * @brief Converts elevations to a flat opaque RGBA pixel buffer (`width * height * 4` bytes).
         *        Emits rows north-up when `flip_y` is true (default), or raw south-to-north otherwise.
         *
         * @throws MapSecurityError If output buffer exceeds `MAX_MAP_UNCOMPRESSED_SIZE`.
         */
        [[nodiscard]] std::vector<std::uint8_t> to_rgba_u8(
            bool normalize = true,
            bool flip_y = true
        ) const;
    };

    struct MapTextureClass {
        std::uint32_t first_tile{ 0 };
        std::uint32_t num_tiles{ 0 };
        std::uint32_t tile_width{ 0 };
        std::uint32_t unknown{ 0 };
        std::string name{};
    };

    struct MapBlendTileData {
        std::uint16_t version{ 18 };
        std::uint32_t width{ 0 };
        std::uint32_t height{ 0 };
        std::uint32_t cell_count{ 0 };
        std::vector<std::uint16_t> tile_indices{};
        std::vector<std::uint16_t> blend_tile_indices{};
        std::vector<std::uint16_t> single_edge_blend_indices{};
        std::vector<std::uint16_t> cliff_info_indices{};
        std::vector<std::vector<std::uint8_t>> extra_byte_planes{}; // 6 planes in v14/v15, 7 in v18
        std::vector<std::vector<std::uint8_t>> bitfields{};         // 4 in v14, 5 in v15, 6 in v18
        std::uint32_t num_bitmap_tiles{ 0 };
        std::uint32_t num_blended_tiles{ 0 };
        std::uint32_t num_cliff_info{ 0 };
        std::vector<MapTextureClass> texture_classes{};
        std::vector<std::uint8_t> raw_tail{}; // Blend/cliff records + 8-byte sentinel tail

        [[nodiscard]] std::uint16_t raw_tile_index_at(std::uint32_t x, std::uint32_t y) const;
        [[nodiscard]] std::uint16_t bitmap_tile_index_at(std::uint32_t x, std::uint32_t y) const;
        [[nodiscard]] std::uint16_t cliff_info_at(std::uint32_t x, std::uint32_t y) const;
        [[nodiscard]] std::optional<std::size_t> texture_class_index_for_tile(
            std::uint16_t raw_tile_index
        ) const noexcept;
        [[nodiscard]] std::optional<std::size_t> texture_class_index_at(
            std::uint32_t x,
            std::uint32_t y
        ) const;
        [[nodiscard]] std::string_view texture_name_at(std::uint32_t x, std::uint32_t y) const;

        /**
         * @brief Unpacks bitfield plane `plane_index` (row stride `ceil(width / 8)`, LSB-first)
         *        into a flat `width * height` mask (`0` or `255`).
         *
         * @throws std::out_of_range If `plane_index >= bitfields.size()`.
         * @throws MapSecurityError If `width * height` overflows or exceeds `MAX_MAP_UNCOMPRESSED_SIZE`.
         */
        [[nodiscard]] std::vector<std::uint8_t> bitfield_mask(std::size_t plane_index) const;

        /**
         * @brief Returns a flat `width * height` cliff mask (`255` where `cliff_info_indices[i] != 0`).
         */
        [[nodiscard]] std::vector<std::uint8_t> cliff_mask() const;

        /**
         * @brief Returns a flat `width * height` mask from the empirically active bitfield plane
         *        observed in BFME1/BFME2 corpora (`bitfields[0]` for v14/v15, `bitfields[5]` for v18).
         *
         * @throws MapSecurityError If `width * height` overflows or exceeds `MAX_MAP_UNCOMPRESSED_SIZE`.
         */
        [[nodiscard]] std::vector<std::uint8_t> passability_mask() const;

        /**
         * @brief Renders a deterministic RGBA minimap (`width * height * 4` bytes) from texture
         *        classes, cliff markers, and optional heightmap slope shading.
         *        SAGE stores terrain rows south-to-north (`y = 0` is south); when `flip_y` is
         *        true (default), rows are emitted north-up (top row first) for image export.
         *
         * @throws std::invalid_argument If `heightmap` is non-null with mismatched dimensions.
         * @throws MapSecurityError If `width * height * 4` overflows or exceeds `MAX_MAP_UNCOMPRESSED_SIZE`.
         */
        [[nodiscard]] std::vector<std::uint8_t> to_minimap_rgba_u8(
            const MapHeightData* heightmap = nullptr,
            bool flip_y = true
        ) const;
    };

    /**
     * @brief Decodes a `HeightMapData` chunk (16-bit LE for v4+/v5; 8-bit fallback for <v4).
     *
     * @throws MapParseError If dimensions, border rects, or elevation bytes are truncated or inconsistent.
     * @throws MapSecurityError If decoded cell count exceeds `MAX_MAP_UNCOMPRESSED_SIZE`.
     */
    [[nodiscard]] MapHeightData decode_heightmap(const MapChunk& heightmap_chunk);

    /**
     * @brief Decodes the top-level `HeightMapData` chunk from `map_file`, or `std::nullopt` if absent.
     *
     * @throws MapParseError If the chunk is malformed.
     * @throws MapSecurityError If decoded cell count exceeds `MAX_MAP_UNCOMPRESSED_SIZE`.
     */
    [[nodiscard]] std::optional<MapHeightData> decode_heightmap(const MapFile& map_file);

    /**
     * @brief Decodes a `BlendTileData` chunk (`v14`, `v15`, or `v18`) using map dimensions.
     *
     * @throws MapParseError If version is unsupported, dimensions overflow/mismatch, or payload is truncated.
     */
    [[nodiscard]] MapBlendTileData decode_blend_tile_data(
        const MapChunk& blend_chunk,
        std::uint32_t width,
        std::uint32_t height
    );

    /**
     * @brief Decodes the top-level `BlendTileData` chunk using `HeightMapData` dimensions,
     *        or `std::nullopt` if either chunk is absent.
     *
     * @throws MapParseError If either chunk is malformed or dimensions mismatch.
     * @throws MapSecurityError If `HeightMapData` cell count exceeds `MAX_MAP_UNCOMPRESSED_SIZE`.
     */
    [[nodiscard]] std::optional<MapBlendTileData> decode_blend_tile_data(const MapFile& map_file);

} // namespace lotm::map
