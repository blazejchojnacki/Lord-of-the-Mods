/**
 * @file src/map/terrain.cpp
 * @brief Implementation of SAGE HeightMapData and BlendTileData (v14/v15/v18) decoders and renderers.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <map/terrain.hpp>
#include <map/exceptions.hpp>
#include <map/limits.hpp>

#include <core/endian.hpp>

#include <algorithm>
#include <array>
#include <cctype>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <span>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace lotm::map {

    namespace {

        struct BlendLayout {
            std::uint64_t bytes_per_cell{ 0 };
            std::size_t extra_byte_planes{ 0 };
            std::size_t bitfield_count{ 0 };
        };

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

        [[nodiscard]] std::size_t checked_cell_index(
            std::uint32_t x,
            std::uint32_t y,
            std::uint32_t width,
            std::uint32_t height,
            std::size_t vec_size
        ) {
            if (x >= width || y >= height) {
                throw std::out_of_range("Terrain coordinate is out of map bounds.");
            }
            const std::size_t idx =
                static_cast<std::size_t>(y) * static_cast<std::size_t>(width) +
                static_cast<std::size_t>(x);
            if (idx >= vec_size) {
                throw std::out_of_range("Terrain buffer does not cover requested coordinate.");
            }
            return idx;
        }

        [[nodiscard]] std::size_t checked_grid_cells(
            std::uint32_t width,
            std::uint32_t height,
            std::size_t bytes_per_pixel
        ) {
            const std::uint64_t w = static_cast<std::uint64_t>(width);
            const std::uint64_t h = static_cast<std::uint64_t>(height);
            if (w == 0ULL || h == 0ULL) {
                return 0u;
            }
            const std::uint64_t max_cells =
                static_cast<std::uint64_t>(MAX_MAP_UNCOMPRESSED_SIZE) / bytes_per_pixel;
            if (w > max_cells / h) {
                throw MapSecurityError(
                    "Terrain output buffer dimensions exceed MAX_MAP_UNCOMPRESSED_SIZE."
                );
            }
            return static_cast<std::size_t>(w * h);
        }

        [[nodiscard]] std::vector<std::uint16_t> read_u16_plane(
            std::span<const std::uint8_t> buf,
            std::size_t& pos,
            std::size_t count
        ) {
            std::vector<std::uint16_t> plane(count, 0u);
            for (std::size_t i = 0; i < count; ++i) {
                std::uint16_t raw = 0;
                std::memcpy(&raw, buf.data() + pos, sizeof(raw));
                pos += 2u;
                plane[i] = lotm::core::from_little_endian(raw);
            }
            return plane;
        }

        [[nodiscard]] std::optional<BlendLayout> blend_layout_for_version(std::uint16_t version) noexcept {
            if (version == 14u) {
                return BlendLayout{ 14ULL, 6u, 4u };
            }
            if (version == 15u) {
                return BlendLayout{ 14ULL, 6u, 5u };
            }
            if (version == 18u) {
                return BlendLayout{ 15ULL, 7u, 6u };
            }
            return std::nullopt;
        }

        [[nodiscard]] bool contains_icase(std::string_view haystack, std::string_view needle_lower) noexcept {
            if (needle_lower.empty() || needle_lower.size() > haystack.size()) {
                return false;
            }
            const std::size_t limit = haystack.size() - needle_lower.size();
            for (std::size_t i = 0; i <= limit; ++i) {
                bool match = true;
                for (std::size_t j = 0; j < needle_lower.size(); ++j) {
                    const auto ch = static_cast<unsigned char>(haystack[i + j]);
                    if (static_cast<char>(std::tolower(ch)) != needle_lower[j]) {
                        match = false;
                        break;
                    }
                }
                if (match) {
                    return true;
                }
            }
            return false;
        }

        [[nodiscard]] std::array<std::uint8_t, 3> palette_color_for_texture(std::string_view name) noexcept {
            if (contains_icase(name, "snow") || contains_icase(name, "ice")) {
                return { 215u, 224u, 232u };
            }
            if (contains_icase(name, "water") || contains_icase(name, "river")) {
                return { 54u, 106u, 152u };
            }
            if (contains_icase(name, "grass") || contains_icase(name, "shrub") || contains_icase(name, "moss")) {
                return { 76u, 122u, 62u };
            }
            if (contains_icase(name, "cliff") || contains_icase(name, "rock") || contains_icase(name, "stone")) {
                return { 112u, 110u, 106u };
            }
            if (contains_icase(name, "dirt") || contains_icase(name, "mud") || contains_icase(name, "sand")) {
                return { 134u, 110u, 78u };
            }
            if (contains_icase(name, "asphalt") || contains_icase(name, "road") || contains_icase(name, "parking")) {
                return { 90u, 90u, 94u };
            }

            std::uint32_t hash = 2166136261u;
            for (const char ch : name) {
                hash ^= static_cast<std::uint8_t>(ch);
                hash *= 16777619u;
            }
            return {
                static_cast<std::uint8_t>(64u + (hash & 0x7Fu)),
                static_cast<std::uint8_t>(64u + ((hash >> 8u) & 0x7Fu)),
                static_cast<std::uint8_t>(64u + ((hash >> 16u) & 0x7Fu))
            };
        }

        [[nodiscard]] std::uint8_t clamp_u8(double value) noexcept {
            if (value <= 0.0) {
                return 0u;
            }
            if (value >= 255.0) {
                return 255u;
            }
            return static_cast<std::uint8_t>(value + 0.5);
        }

    } // namespace

    std::uint64_t MapHeightData::area_cells() const noexcept {
        return static_cast<std::uint64_t>(width) * static_cast<std::uint64_t>(height);
    }

    std::size_t MapHeightData::bytes_per_sample() const noexcept {
        return is_16bit ? 2u : 1u;
    }

    std::uint32_t MapHeightData::playable_width() const noexcept {
        const std::uint64_t margin = static_cast<std::uint64_t>(border_size) * 2ULL;
        return (margin < width) ? static_cast<std::uint32_t>(width - margin) : 0u;
    }

    std::uint32_t MapHeightData::playable_height() const noexcept {
        const std::uint64_t margin = static_cast<std::uint64_t>(border_size) * 2ULL;
        return (margin < height) ? static_cast<std::uint32_t>(height - margin) : 0u;
    }

    bool MapHeightData::is_in_border(std::uint32_t x, std::uint32_t y) const noexcept {
        if (x >= width || y >= height || border_size >= width || border_size >= height) {
            return true;
        }
        return x < border_size ||
            y < border_size ||
            x >= (width - border_size) ||
            y >= (height - border_size);
    }

    std::uint16_t MapHeightData::elevation_at(std::uint32_t x, std::uint32_t y) const {
        return elevations[checked_cell_index(x, y, width, height, elevations.size())];
    }

    std::uint16_t MapHeightData::min_elevation() const noexcept {
        if (elevations.empty()) {
            return 0u;
        }
        return *std::ranges::min_element(elevations);
    }

    std::uint16_t MapHeightData::max_elevation() const noexcept {
        if (elevations.empty()) {
            return 0u;
        }
        return *std::ranges::max_element(elevations);
    }

    std::vector<std::uint8_t> MapHeightData::to_grayscale_u8(bool normalize, bool flip_y) const {
        std::vector<std::uint8_t> gray;
        gray.resize(elevations.size(), 0u);
        if (elevations.empty()) {
            return gray;
        }

        const bool do_flip = flip_y &&
            width > 0u &&
            height > 1u &&
            static_cast<std::uint64_t>(width) * static_cast<std::uint64_t>(height) == elevations.size();

        auto write_sample = [&](std::size_t idx, std::uint8_t val) noexcept {
            if (do_flip) {
                const std::size_t y = idx / static_cast<std::size_t>(width);
                const std::size_t x = idx % static_cast<std::size_t>(width);
                const std::size_t dst_y = static_cast<std::size_t>(height) - 1u - y;
                gray[dst_y * static_cast<std::size_t>(width) + x] = val;
            }
            else {
                gray[idx] = val;
            }
            };

        if (!normalize) {
            for (std::size_t i = 0; i < elevations.size(); ++i) {
                const std::uint8_t val = is_16bit
                    ? static_cast<std::uint8_t>(elevations[i] >> 8u)
                    : static_cast<std::uint8_t>(elevations[i] & 0xFFu);
                write_sample(i, val);
            }
            return gray;
        }

        const auto [min_it, max_it] = std::ranges::minmax_element(elevations);
        const std::uint32_t min_val = *min_it;
        const std::uint32_t span = static_cast<std::uint32_t>(*max_it) - min_val;
        if (span == 0u) {
            return gray;
        }

        for (std::size_t i = 0; i < elevations.size(); ++i) {
            const std::uint32_t scaled =
                ((static_cast<std::uint32_t>(elevations[i]) - min_val) * 255u) / span;
            write_sample(i, static_cast<std::uint8_t>(scaled));
        }
        return gray;
    }

    std::vector<std::uint8_t> MapHeightData::to_rgba_u8(bool normalize, bool flip_y) const {
        if (elevations.size() > MAX_MAP_UNCOMPRESSED_SIZE / 4u) {
            throw MapSecurityError(
                "Heightmap RGBA output buffer exceeds MAX_MAP_UNCOMPRESSED_SIZE."
            );
        }
        const auto gray = to_grayscale_u8(normalize, flip_y);
        std::vector<std::uint8_t> rgba;
        rgba.resize(gray.size() * 4u, 255u);
        for (std::size_t i = 0; i < gray.size(); ++i) {
            const std::uint8_t v = gray[i];
            const std::size_t px = i * 4u;
            rgba[px] = v;
            rgba[px + 1u] = v;
            rgba[px + 2u] = v;
            rgba[px + 3u] = 255u;
        }
        return rgba;
    }

    std::uint16_t MapBlendTileData::raw_tile_index_at(std::uint32_t x, std::uint32_t y) const {
        return tile_indices[checked_cell_index(x, y, width, height, tile_indices.size())];
    }

    std::uint16_t MapBlendTileData::bitmap_tile_index_at(std::uint32_t x, std::uint32_t y) const {
        return static_cast<std::uint16_t>(raw_tile_index_at(x, y) >> 2u);
    }

    std::uint16_t MapBlendTileData::cliff_info_at(std::uint32_t x, std::uint32_t y) const {
        return cliff_info_indices[checked_cell_index(x, y, width, height, cliff_info_indices.size())];
    }

    std::optional<std::size_t> MapBlendTileData::texture_class_index_for_tile(
        std::uint16_t raw_tile_index
    ) const noexcept {
        const std::uint32_t bitmap_tile = static_cast<std::uint32_t>(raw_tile_index >> 2u);
        for (std::size_t i = 0; i < texture_classes.size(); ++i) {
            const auto& tc = texture_classes[i];
            if (bitmap_tile >= tc.first_tile && bitmap_tile - tc.first_tile < tc.num_tiles) {
                return i;
            }
        }
        return std::nullopt;
    }

    std::optional<std::size_t> MapBlendTileData::texture_class_index_at(
        std::uint32_t x,
        std::uint32_t y
    ) const {
        return texture_class_index_for_tile(raw_tile_index_at(x, y));
    }

    std::string_view MapBlendTileData::texture_name_at(std::uint32_t x, std::uint32_t y) const {
        const auto idx = texture_class_index_at(x, y);
        if (!idx.has_value()) {
            return {};
        }
        return texture_classes[*idx].name;
    }

    std::vector<std::uint8_t> MapBlendTileData::bitfield_mask(std::size_t plane_index) const {
        if (plane_index >= bitfields.size()) {
            throw std::out_of_range("BlendTileData bitfield plane index is out of range.");
        }
        const auto& plane = bitfields[plane_index];
        const std::size_t row_bytes = (static_cast<std::size_t>(width) + 7u) / 8u;
        const std::size_t cells = checked_grid_cells(width, height, 1u);
        std::vector<std::uint8_t> mask(cells, 0u);

        for (std::uint32_t y = 0; y < height; ++y) {
            const std::size_t row_off = static_cast<std::size_t>(y) * row_bytes;
            const std::size_t px_row = static_cast<std::size_t>(y) * static_cast<std::size_t>(width);
            for (std::uint32_t x = 0; x < width; ++x) {
                const std::size_t byte_idx = row_off + static_cast<std::size_t>(x >> 3u);
                if (byte_idx < plane.size() && ((plane[byte_idx] >> (x & 7u)) & 1u) != 0u) {
                    mask[px_row + x] = 255u;
                }
            }
        }
        return mask;
    }

    std::vector<std::uint8_t> MapBlendTileData::cliff_mask() const {
        std::vector<std::uint8_t> mask(cliff_info_indices.size(), 0u);
        for (std::size_t i = 0; i < cliff_info_indices.size(); ++i) {
            if (cliff_info_indices[i] != 0u) {
                mask[i] = 255u;
            }
        }
        return mask;
    }

    std::vector<std::uint8_t> MapBlendTileData::passability_mask() const {
        if (bitfields.empty()) {
            const std::size_t cells = checked_grid_cells(width, height, 1u);
            return std::vector<std::uint8_t>(cells, 0u);
        }
        const std::size_t plane_idx = (version >= 18u && bitfields.size() > 5u) ? 5u : 0u;
        return bitfield_mask(plane_idx);
    }

    std::vector<std::uint8_t> MapBlendTileData::to_minimap_rgba_u8(
        const MapHeightData* heightmap,
        bool flip_y
    ) const {
        if (heightmap != nullptr && (heightmap->width != width || heightmap->height != height)) {
            throw std::invalid_argument("Heightmap dimensions must match BlendTileData dimensions.");
        }

        const std::size_t cells = checked_grid_cells(width, height, 4u);
        std::vector<std::uint8_t> rgba(cells * 4u, 255u);

        std::vector<std::array<std::uint8_t, 3>> class_colors;
        class_colors.reserve(texture_classes.size());
        for (const auto& tc : texture_classes) {
            class_colors.push_back(palette_color_for_texture(tc.name));
        }

        const bool use_shading = (heightmap != nullptr) &&
            (heightmap->elevations.size() == cells) &&
            width > 0u && height > 0u;

        double elev_scale = 0.0;
        if (use_shading) {
            const double span = static_cast<double>(heightmap->max_elevation()) -
                static_cast<double>(heightmap->min_elevation());
            elev_scale = (span > 0.0) ? (1.5 / span) : 0.0;
        }

        for (std::uint32_t y = 0; y < height; ++y) {
            const std::size_t row = static_cast<std::size_t>(y) * static_cast<std::size_t>(width);
            for (std::uint32_t x = 0; x < width; ++x) {
                const std::size_t idx = row + x;
                std::array<std::uint8_t, 3> rgb{ 128u, 128u, 128u };
                if (idx < tile_indices.size()) {
                    if (const auto cls_idx = texture_class_index_for_tile(tile_indices[idx])) {
                        rgb = class_colors[*cls_idx];
                    }
                }

                double shade = 1.0;
                if (idx < cliff_info_indices.size() && cliff_info_indices[idx] != 0u) {
                    shade *= 0.72;
                }
                if (use_shading && elev_scale > 0.0) {
                    const std::uint32_t x0 = (x > 0u) ? (x - 1u) : x;
                    const std::uint32_t x1 = (x + 1u < width) ? (x + 1u) : x;
                    const std::uint32_t y0 = (y > 0u) ? (y - 1u) : y;
                    const std::uint32_t y1 = (y + 1u < height) ? (y + 1u) : y;
                    const double dx =
                        static_cast<double>(heightmap->elevations[row + x1]) -
                        static_cast<double>(heightmap->elevations[row + x0]);
                    const double dy =
                        static_cast<double>(heightmap->elevations[static_cast<std::size_t>(y1) * width + x]) -
                        static_cast<double>(heightmap->elevations[static_cast<std::size_t>(y0) * width + x]);
                    const double slope_light = 1.0 + (dy - dx) * elev_scale * 12.0;
                    shade *= std::clamp(slope_light, 0.55, 1.35);
                }

                const std::uint32_t dst_y = flip_y ? (height - 1u - y) : y;
                const std::size_t px =
                    (static_cast<std::size_t>(dst_y) * static_cast<std::size_t>(width) + x) * 4u;
                rgba[px] = clamp_u8(static_cast<double>(rgb[0]) * shade);
                rgba[px + 1u] = clamp_u8(static_cast<double>(rgb[1]) * shade);
                rgba[px + 2u] = clamp_u8(static_cast<double>(rgb[2]) * shade);
                rgba[px + 3u] = 255u;
            }
        }
        return rgba;
    }

    MapHeightData decode_heightmap(const MapChunk& heightmap_chunk) {
        const std::span<const std::uint8_t> buf(heightmap_chunk.data);
        std::size_t pos = 0;

        MapHeightData hm;
        hm.version = heightmap_chunk.version;
        if (!read_u32_le(buf, pos, hm.width) ||
            !read_u32_le(buf, pos, hm.height) ||
            !read_u32_le(buf, pos, hm.border_size)) {
            throw MapParseError("Truncated HeightMapData header.");
        }

        if (heightmap_chunk.version >= 4u) {
            std::uint32_t border_count = 0;
            if (!read_u32_le(buf, pos, border_count)) {
                throw MapParseError("Truncated HeightMapData border rectangle count.");
            }
            const std::uint64_t rem = static_cast<std::uint64_t>(buf.size() - pos);
            if (static_cast<std::uint64_t>(border_count) > rem / 8ULL) {
                throw MapParseError("HeightMapData border rectangles exceed payload bounds.");
            }
            hm.borders.reserve(border_count);
            for (std::uint32_t i = 0; i < border_count; ++i) {
                MapBorderRect rect;
                (void)read_u32_le(buf, pos, rect.x);
                (void)read_u32_le(buf, pos, rect.y);
                hm.borders.push_back(rect);
            }
        }

        if (!read_u32_le(buf, pos, hm.elevation_count)) {
            throw MapParseError("Truncated HeightMapData elevation count.");
        }

        const std::uint64_t cells = hm.area_cells();
        if (hm.width == 0u || hm.height == 0u) {
            throw MapParseError("HeightMapData dimensions must be non-zero.");
        }
        if (cells > MAX_MAP_UNCOMPRESSED_SIZE) {
            throw MapSecurityError("HeightMapData cell count exceeds maximum map size limit.");
        }
        if (static_cast<std::uint64_t>(hm.elevation_count) != cells) {
            throw MapParseError("HeightMapData elevation_count does not match width * height.");
        }

        const std::uint64_t rem = static_cast<std::uint64_t>(buf.size() - pos);
        if (heightmap_chunk.version >= 4u) {
            if (cells > rem / 2ULL || cells * 2ULL != rem) {
                throw MapParseError("HeightMapData 16-bit elevation payload size mismatch.");
            }
            hm.is_16bit = true;
            hm.elevations = read_u16_plane(buf, pos, static_cast<std::size_t>(cells));
        }
        else if (cells == rem) {
            hm.is_16bit = false;
            hm.elevations.resize(static_cast<std::size_t>(cells), 0u);
            for (std::size_t i = 0; i < hm.elevations.size(); ++i) {
                hm.elevations[i] = buf[pos++];
            }
        }
        else if (cells <= rem / 2ULL && cells * 2ULL == rem) {
            hm.is_16bit = true;
            hm.elevations = read_u16_plane(buf, pos, static_cast<std::size_t>(cells));
        }
        else {
            throw MapParseError("HeightMapData elevation payload size mismatch.");
        }

        return hm;
    }

    std::optional<MapHeightData> decode_heightmap(const MapFile& map_file) {
        const auto* chunk = map_file.find_chunk("HeightMapData");
        if (chunk == nullptr) {
            return std::nullopt;
        }
        return decode_heightmap(*chunk);
    }

    MapBlendTileData decode_blend_tile_data(
        const MapChunk& blend_chunk,
        std::uint32_t width,
        std::uint32_t height
    ) {
        const auto layout = blend_layout_for_version(blend_chunk.version);
        if (!layout.has_value()) {
            throw MapParseError(
                "Unsupported BlendTileData chunk version: " + std::to_string(blend_chunk.version) + "."
            );
        }
        if (width == 0u || height == 0u) {
            throw MapParseError("BlendTileData dimensions must be non-zero.");
        }

        const std::span<const std::uint8_t> data(blend_chunk.data);
        if (data.size() < 20u) {
            throw MapParseError("Truncated BlendTileData chunk.");
        }

        const std::uint64_t w = static_cast<std::uint64_t>(width);
        const std::uint64_t h = static_cast<std::uint64_t>(height);
        const std::uint64_t max_body = static_cast<std::uint64_t>(data.size() - 20u);
        if (w > (max_body / layout->bytes_per_cell) / h) {
            throw MapParseError("BlendTileData dimensions overflow payload size.");
        }
        const std::uint64_t cells = w * h;
        const std::uint64_t cell_bytes = cells * layout->bytes_per_cell;
        const std::uint64_t row_bits = (w + 7ULL) / 8ULL;
        const std::uint64_t rem_after_cells = max_body - cell_bytes;
        if (row_bits > rem_after_cells / h) {
            throw MapParseError("BlendTileData bitfield dimensions overflow payload size.");
        }
        const std::uint64_t bitfield_bytes = row_bits * h;
        if (bitfield_bytes > rem_after_cells / layout->bitfield_count) {
            throw MapParseError("BlendTileData bitfield planes exceed payload size.");
        }

        std::size_t pos = 0;
        MapBlendTileData bt;
        bt.version = blend_chunk.version;
        bt.width = width;
        bt.height = height;
        (void)read_u32_le(data, pos, bt.cell_count);
        if (static_cast<std::uint64_t>(bt.cell_count) != cells) {
            throw MapParseError("BlendTileData cell_count does not match width * height.");
        }

        const auto n = static_cast<std::size_t>(cells);
        bt.tile_indices = read_u16_plane(data, pos, n);
        bt.blend_tile_indices = read_u16_plane(data, pos, n);
        bt.single_edge_blend_indices = read_u16_plane(data, pos, n);
        bt.cliff_info_indices = read_u16_plane(data, pos, n);

        bt.extra_byte_planes.resize(layout->extra_byte_planes);
        for (std::size_t p = 0; p < layout->extra_byte_planes; ++p) {
            const auto first = data.begin() + static_cast<std::ptrdiff_t>(pos);
            bt.extra_byte_planes[p].assign(first, first + static_cast<std::ptrdiff_t>(n));
            pos += n;
        }

        const auto bf_len = static_cast<std::size_t>(bitfield_bytes);
        bt.bitfields.resize(layout->bitfield_count);
        for (std::size_t b = 0; b < layout->bitfield_count; ++b) {
            const auto first = data.begin() + static_cast<std::ptrdiff_t>(pos);
            bt.bitfields[b].assign(first, first + static_cast<std::ptrdiff_t>(bf_len));
            pos += bf_len;
        }

        std::uint32_t class_count = 0;
        if (!read_u32_le(data, pos, bt.num_bitmap_tiles) ||
            !read_u32_le(data, pos, bt.num_blended_tiles) ||
            !read_u32_le(data, pos, bt.num_cliff_info) ||
            !read_u32_le(data, pos, class_count)) {
            throw MapParseError("Truncated BlendTileData texture table header.");
        }
        if (class_count > MAX_BLEND_TEXTURE_CLASSES) {
            throw MapParseError("BlendTileData texture class count exceeds safety limit.");
        }

        bt.texture_classes.reserve((std::min<std::size_t>)(class_count, (data.size() - pos) / 18u));
        for (std::uint32_t i = 0; i < class_count; ++i) {
            MapTextureClass tc;
            if (!read_u32_le(data, pos, tc.first_tile) ||
                !read_u32_le(data, pos, tc.num_tiles) ||
                !read_u32_le(data, pos, tc.tile_width) ||
                !read_u32_le(data, pos, tc.unknown) ||
                !read_ascii_u16(data, pos, tc.name)) {
                throw MapParseError("Truncated BlendTileData TextureClass entry.");
            }
            bt.texture_classes.push_back(std::move(tc));
        }

        const std::uint64_t blend_records = (bt.num_blended_tiles > 0u)
            ? static_cast<std::uint64_t>(bt.num_blended_tiles - 1u)
            : 0ULL;
        const std::uint64_t cliff_records = (bt.num_cliff_info > 0u)
            ? static_cast<std::uint64_t>(bt.num_cliff_info - 1u)
            : 0ULL;
        const std::uint64_t actual_tail = static_cast<std::uint64_t>(data.size() - pos);
        if (blend_records > actual_tail / 18ULL) {
            throw MapParseError("BlendTileData blend description tail exceeds payload bounds.");
        }
        const std::uint64_t after_blends = actual_tail - blend_records * 18ULL;
        if (cliff_records > after_blends / 38ULL) {
            throw MapParseError("BlendTileData cliff record tail exceeds payload bounds.");
        }
        const std::uint64_t after_cliffs = after_blends - cliff_records * 38ULL;
        if (after_cliffs != 8ULL) {
            throw MapParseError("BlendTileData tail size does not match declared record counts.");
        }

        bt.raw_tail.assign(data.begin() + static_cast<std::ptrdiff_t>(pos), data.end());
        return bt;
    }

    std::optional<MapBlendTileData> decode_blend_tile_data(const MapFile& map_file) {
        const auto* hm_chunk = map_file.find_chunk("HeightMapData");
        const auto* bt_chunk = map_file.find_chunk("BlendTileData");
        if (hm_chunk == nullptr || bt_chunk == nullptr) {
            return std::nullopt;
        }
        const MapHeightData hm = decode_heightmap(*hm_chunk);
        return decode_blend_tile_data(*bt_chunk, hm.width, hm.height);
    }

} // namespace lotm::map
