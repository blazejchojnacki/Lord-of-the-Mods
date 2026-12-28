/**
 * @file tests/cpp/map/test_map_terrain.cpp
 * @brief Unit tests for HeightMapData and BlendTileData (v14/v15/v18) decoders, masks, and minimap rendering.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>

#include <core/endian.hpp>
#include <map/chunk.hpp>
#include <map/exceptions.hpp>
#include <map/limits.hpp>
#include <map/terrain.hpp>
#include <map/world.hpp>

#include <cstddef>
#include <cstdint>
#include <cstring>
#include <stdexcept>
#include <string>
#include <string_view>
#include <tuple>
#include <utility>
#include <vector>

using namespace lotm::map;

namespace {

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

    void append_ascii_u16(std::vector<std::uint8_t>& out, std::string_view text) {
        append_u16_le(out, static_cast<std::uint16_t>(text.size()));
        out.insert(out.end(), text.begin(), text.end());
    }

    [[nodiscard]] MapFile make_empty_map() {
        const std::vector<std::uint8_t> raw = { 'C', 'k', 'M', 'p', 0, 0, 0, 0 };
        return MapFile::from_bytes(raw);
    }

    [[nodiscard]] MapChunk make_heightmap_chunk(
        std::uint16_t version,
        std::uint32_t width,
        std::uint32_t height,
        std::uint32_t border_size,
        const std::vector<MapBorderRect>& borders,
        const std::vector<std::uint16_t>& elevations,
        bool as_16bit
    ) {
        MapChunk chunk;
        chunk.name = "HeightMapData";
        chunk.version = version;

        append_u32_le(chunk.data, width);
        append_u32_le(chunk.data, height);
        append_u32_le(chunk.data, border_size);
        if (version >= 4u) {
            append_u32_le(chunk.data, static_cast<std::uint32_t>(borders.size()));
            for (const auto& b : borders) {
                append_u32_le(chunk.data, b.x);
                append_u32_le(chunk.data, b.y);
            }
        }
        append_u32_le(chunk.data, static_cast<std::uint32_t>(elevations.size()));
        if (as_16bit) {
            for (const std::uint16_t e : elevations) {
                append_u16_le(chunk.data, e);
            }
        }
        else {
            for (const std::uint16_t e : elevations) {
                chunk.data.push_back(static_cast<std::uint8_t>(e & 0xFFu));
            }
        }
        chunk.data_size = static_cast<std::uint32_t>(chunk.data.size());
        return chunk;
    }

    [[nodiscard]] MapChunk make_blend_chunk(
        std::uint16_t version,
        std::uint32_t width,
        std::uint32_t height,
        const std::vector<std::uint16_t>& tiles,
        const std::vector<std::uint16_t>& cliffs,
        const std::vector<std::string>& textures,
        std::size_t active_bitfield_plane,
        const std::vector<std::pair<std::uint32_t, std::uint32_t>>& flagged_cells,
        std::uint32_t num_blended_tiles = 1u,
        std::uint32_t num_cliff_info = 1u
    ) {
        const std::size_t n = static_cast<std::size_t>(width) * static_cast<std::size_t>(height);
        const std::size_t row_bytes = (static_cast<std::size_t>(width) + 7u) / 8u;
        const std::size_t bf_bytes = row_bytes * static_cast<std::size_t>(height);
        const std::size_t extra_planes = (version == 18u) ? 7u : 6u;
        const std::size_t bf_count = (version == 14u) ? 4u : ((version == 15u) ? 5u : 6u);

        MapChunk chunk;
        chunk.name = "BlendTileData";
        chunk.version = version;

        append_u32_le(chunk.data, static_cast<std::uint32_t>(n));
        for (std::size_t i = 0; i < n; ++i) {
            append_u16_le(chunk.data, i < tiles.size() ? tiles[i] : std::uint16_t{ 0 });
        }
        // blend_tile_indices and single_edge_blend_indices (zeroed)
        chunk.data.insert(chunk.data.end(), n * 4u, 0u);
        for (std::size_t i = 0; i < n; ++i) {
            append_u16_le(chunk.data, i < cliffs.size() ? cliffs[i] : std::uint16_t{ 0 });
        }
        // extra byte planes
        chunk.data.insert(chunk.data.end(), extra_planes * n, 0u);

        // bitfield planes
        const std::size_t bf_start = chunk.data.size();
        chunk.data.insert(chunk.data.end(), bf_count * bf_bytes, 0u);
        if (active_bitfield_plane < bf_count) {
            const std::size_t plane_off = bf_start + active_bitfield_plane * bf_bytes;
            for (const auto& [cx, cy] : flagged_cells) {
                const std::size_t byte_off =
                    plane_off + static_cast<std::size_t>(cy) * row_bytes + static_cast<std::size_t>(cx >> 3u);
                chunk.data[byte_off] |= static_cast<std::uint8_t>(1u << (cx & 7u));
            }
        }

        const std::uint32_t num_bitmap = static_cast<std::uint32_t>(textures.size()) * 4u;
        append_u32_le(chunk.data, num_bitmap);
        append_u32_le(chunk.data, num_blended_tiles);
        append_u32_le(chunk.data, num_cliff_info);
        append_u32_le(chunk.data, static_cast<std::uint32_t>(textures.size()));

        std::uint32_t first_tile = 0;
        for (const auto& tex : textures) {
            append_u32_le(chunk.data, first_tile);
            append_u32_le(chunk.data, 4u);
            append_u32_le(chunk.data, 2u);
            append_u32_le(chunk.data, 0u);
            append_ascii_u16(chunk.data, tex);
            first_tile += 4u;
        }

        const std::size_t tail_bytes =
            (num_blended_tiles > 0u ? static_cast<std::size_t>(num_blended_tiles - 1u) * 18u : 0u) +
            (num_cliff_info > 0u ? static_cast<std::size_t>(num_cliff_info - 1u) * 38u : 0u) + 8u;
        chunk.data.insert(chunk.data.end(), tail_bytes, 0xA5u);
        chunk.data_size = static_cast<std::uint32_t>(chunk.data.size());
        return chunk;
    }

} // namespace

TEST_CASE("lotm::map decode_heightmap decodes v5 16-bit and legacy v3 8-bit/16-bit grids", "[map][terrain][heightmap]") {
    SECTION("Absent chunks return std::nullopt") {
        const MapFile empty = make_empty_map();
        CHECK_FALSE(decode_heightmap(empty).has_value());
        CHECK_FALSE(decode_blend_tile_data(empty).has_value());
    }

    SECTION("Decodes HeightMapData v5 with border rects, queries, and grayscale/RGBA buffers") {
        const std::vector<std::uint16_t> elevs = {
            0x0100u, 0x0200u, 0x0300u, 0x0400u,
            0x0500u, 0x0600u, 0x0700u, 0x0800u,
            0x0900u, 0x0A00u, 0x0B00u, 0x0C00u,
            0x0D00u, 0x0E00u, 0x0F00u, 0x1000u
        };
        const MapChunk chunk = make_heightmap_chunk(
            5u, 4u, 4u, 1u, { { 2u, 2u },{ 4u, 4u } }, elevs, true
        );

        const MapHeightData hm = decode_heightmap(chunk);
        CHECK(hm.version == 5u);
        CHECK(hm.width == 4u);
        CHECK(hm.height == 4u);
        CHECK(hm.border_size == 1u);
        REQUIRE(hm.borders.size() == 2u);
        CHECK(hm.borders[0].x == 2u);
        CHECK(hm.borders[1].y == 4u);
        CHECK(hm.area_cells() == 16ULL);
        CHECK(hm.bytes_per_sample() == 2u);
        CHECK(hm.playable_width() == 2u);
        CHECK(hm.playable_height() == 2u);
        CHECK(hm.is_16bit);

        CHECK(hm.is_in_border(0u, 0u));
        CHECK(hm.is_in_border(3u, 2u));
        CHECK(hm.is_in_border(4u, 0u));
        CHECK_FALSE(hm.is_in_border(1u, 1u));
        CHECK_FALSE(hm.is_in_border(2u, 2u));

        CHECK(hm.elevation_at(0u, 0u) == 0x0100u);
        CHECK(hm.elevation_at(3u, 3u) == 0x1000u);
        CHECK(hm.min_elevation() == 0x0100u);
        CHECK(hm.max_elevation() == 0x1000u);
        CHECK_THROWS_AS((void)hm.elevation_at(4u, 0u), std::out_of_range);
        CHECK_THROWS_AS((void)hm.elevation_at(0u, 4u), std::out_of_range);

        // Normalized grayscale defaults to north-up (row 3 at top, row 0 at bottom)
        const auto norm_gray = hm.to_grayscale_u8(true);
        REQUIRE(norm_gray.size() == 16u);
        CHECK(norm_gray[12u] == 0u);
        CHECK(norm_gray[3u] == 255u);
        // Raw south-to-north row order (flip_y=false) maps min -> front, max -> back
        const auto norm_gray_raw = hm.to_grayscale_u8(true, false);
        CHECK(norm_gray_raw.front() == 0u);
        CHECK(norm_gray_raw.back() == 255u);

        // Unnormalized 16-bit shifts right by 8
        const auto raw_gray = hm.to_grayscale_u8(false, false);
        CHECK(raw_gray.front() == 0x01u);
        CHECK(raw_gray.back() == 0x10u);

        // RGBA conversion expands grayscale with alpha 255 (flip_y=false for raw row order)
        const auto rgba = hm.to_rgba_u8(true, false);
        REQUIRE(rgba.size() == 64u);
        CHECK(rgba[0] == 0u);
        CHECK(rgba[3] == 255u);
        CHECK(rgba[60] == 255u);
        CHECK(rgba[61] == 255u);
        CHECK(rgba[62] == 255u);
        CHECK(rgba[63] == 255u);
    }

    SECTION("Supports legacy HeightMapData v3 (8-bit and 16-bit), flat grids, and empty helpers") {
        const MapChunk chunk_8 = make_heightmap_chunk(
            3u, 2u, 2u, 0u, {}, { 10u, 10u, 10u, 10u }, false
        );
        const MapHeightData hm_8 = decode_heightmap(chunk_8);
        CHECK_FALSE(hm_8.is_16bit);
        CHECK(hm_8.bytes_per_sample() == 1u);
        CHECK(hm_8.to_grayscale_u8(true) == std::vector<std::uint8_t>{ 0u, 0u, 0u, 0u });
        CHECK(hm_8.to_grayscale_u8(false) == std::vector<std::uint8_t>{ 10u, 10u, 10u, 10u });

        const MapChunk chunk_16 = make_heightmap_chunk(
            3u, 2u, 2u, 2u, {}, { 256u, 512u, 768u, 1024u }, true
        );
        const MapHeightData hm_16 = decode_heightmap(chunk_16);
        CHECK(hm_16.is_16bit);
        CHECK(hm_16.playable_width() == 0u);
        CHECK(hm_16.playable_height() == 0u);
        CHECK(hm_16.is_in_border(0u, 0u));

        // Default-constructed empty MapHeightData helper safety
        MapHeightData empty_hm;
        empty_hm.width = 2u;
        empty_hm.height = 2u;
        CHECK(empty_hm.min_elevation() == 0u);
        CHECK(empty_hm.max_elevation() == 0u);
        CHECK(empty_hm.to_grayscale_u8(true).empty());
        CHECK_THROWS_AS((void)empty_hm.elevation_at(0u, 0u), std::out_of_range);
    }

    SECTION("Rejects malformed, mismatched, and overflowing HeightMapData chunks") {
        MapChunk trunc_hdr;
        trunc_hdr.version = 5u;
        trunc_hdr.data = { 1u, 2u };
        CHECK_THROWS_AS((void)decode_heightmap(trunc_hdr), MapParseError);

        MapChunk trunc_border_cnt;
        trunc_border_cnt.version = 5u;
        append_u32_le(trunc_border_cnt.data, 2u);
        append_u32_le(trunc_border_cnt.data, 2u);
        append_u32_le(trunc_border_cnt.data, 0u);
        CHECK_THROWS_AS((void)decode_heightmap(trunc_border_cnt), MapParseError);

        MapChunk bad_border_rects = trunc_border_cnt;
        append_u32_le(bad_border_rects.data, 99u);
        CHECK_THROWS_AS((void)decode_heightmap(bad_border_rects), MapParseError);

        MapChunk trunc_elev_cnt = trunc_border_cnt;
        append_u32_le(trunc_elev_cnt.data, 0u); // 0 border rects, missing elevation_count
        CHECK_THROWS_AS((void)decode_heightmap(trunc_elev_cnt), MapParseError);

        MapChunk zero_dim = make_heightmap_chunk(5u, 0u, 4u, 0u, {}, {}, true);
        CHECK_THROWS_AS((void)decode_heightmap(zero_dim), MapParseError);

        MapChunk huge_dim;
        huge_dim.version = 3u;
        append_u32_le(huge_dim.data, 100000u);
        append_u32_le(huge_dim.data, 100000u);
        append_u32_le(huge_dim.data, 0u);
        append_u32_le(huge_dim.data, 0u);
        CHECK_THROWS_AS((void)decode_heightmap(huge_dim), MapSecurityError);

        MapChunk wrong_count = make_heightmap_chunk(5u, 2u, 2u, 0u, {}, { 1u, 2u }, true);
        CHECK_THROWS_AS((void)decode_heightmap(wrong_count), MapParseError);

        MapChunk trunc_v5_samples = make_heightmap_chunk(5u, 2u, 2u, 0u, {}, { 1u, 2u, 3u, 4u }, true);
        trunc_v5_samples.data.pop_back();
        CHECK_THROWS_AS((void)decode_heightmap(trunc_v5_samples), MapParseError);

        MapChunk bad_v3_samples = make_heightmap_chunk(3u, 2u, 2u, 0u, {}, { 1u, 2u, 3u, 4u }, false);
        bad_v3_samples.data.push_back(0u);
        CHECK_THROWS_AS((void)decode_heightmap(bad_v3_samples), MapParseError);
    }
}

TEST_CASE("lotm::map decode_blend_tile_data decodes v14/v15/v18, masks, and minimap RGBA", "[map][terrain][blend]") {
    SECTION("Decodes v14, v15, and v18 with non-byte-aligned bitfields, cliff masks, and texture classes") {
        const std::uint32_t w = 10u; // row_bytes = ceil(10/8) = 2
        const std::uint32_t h = 2u;
        const std::vector<std::string> textures = {
            "GrassShire01",
            "SnowCaradhras01",
            "WaterRiver01",
            "CliffErebor01",
            "DirtMordor01",
            "AsphaltType1",
            "CustomMagmaTile"
        };

        std::vector<std::uint16_t> tiles(w * h, 0u);
        for (std::size_t i = 0; i < textures.size(); ++i) {
            // Raw tile index is bitmap_tile << 2; each class owns 4 bitmap tiles (first_tile = i * 4)
            tiles[i] = static_cast<std::uint16_t>((i * 4u + 1u) << 2u);
        }
        // Unmapped tile index for fallback color coverage
        tiles[textures.size()] = static_cast<std::uint16_t>(999u << 2u);

        std::vector<std::uint16_t> cliffs(w * h, 0u);
        cliffs[3] = 5u;

        const std::vector<std::pair<std::uint32_t, std::uint32_t>> flagged = {
            { 0u, 0u },{ 7u, 0u },{ 8u, 0u },{ 9u, 1u }
        };

        for (const auto [ver, expected_extra, expected_bf, pass_plane] : {
            std::tuple<std::uint16_t, std::size_t, std::size_t, std::size_t>{ std::uint16_t{ 14 }, 6u, 4u, 0u },
            std::tuple<std::uint16_t, std::size_t, std::size_t, std::size_t>{ std::uint16_t{ 15 }, 6u, 5u, 0u },
            std::tuple<std::uint16_t, std::size_t, std::size_t, std::size_t>{ std::uint16_t{ 18 }, 7u, 6u, 5u }
            }) {
            const MapChunk bt_chunk = make_blend_chunk(
                ver, w, h, tiles, cliffs, textures, pass_plane, flagged, 3u, 2u
            );
            const MapBlendTileData bt = decode_blend_tile_data(bt_chunk, w, h);

            CHECK(bt.version == ver);
            CHECK(bt.width == w);
            CHECK(bt.height == h);
            CHECK(bt.cell_count == w * h);
            CHECK(bt.extra_byte_planes.size() == expected_extra);
            CHECK(bt.bitfields.size() == expected_bf);
            CHECK(bt.num_blended_tiles == 3u);
            CHECK(bt.num_cliff_info == 2u);
            CHECK(bt.raw_tail.size() == 2u * 18u + 1u * 38u + 8u);
            REQUIRE(bt.texture_classes.size() == textures.size());

            CHECK(bt.raw_tile_index_at(0u, 0u) == 4u);
            CHECK(bt.bitmap_tile_index_at(0u, 0u) == 1u);
            CHECK(bt.texture_name_at(0u, 0u) == "GrassShire01");
            CHECK(bt.texture_name_at(1u, 0u) == "SnowCaradhras01");
            CHECK(bt.texture_name_at(6u, 0u) == "CustomMagmaTile");
            CHECK(bt.texture_name_at(7u, 0u).empty());
            CHECK(bt.cliff_info_at(3u, 0u) == 5u);
            CHECK_THROWS_AS((void)bt.raw_tile_index_at(w, 0u), std::out_of_range);
            CHECK_THROWS_AS((void)bt.bitfield_mask(expected_bf), std::out_of_range);

            const auto cliff_m = bt.cliff_mask();
            REQUIRE(cliff_m.size() == w * h);
            CHECK(cliff_m[3] == 255u);
            CHECK(cliff_m[0] == 0u);

            const auto pass_m = bt.passability_mask();
            REQUIRE(pass_m.size() == w * h);
            CHECK(pass_m[0] == 255u);
            CHECK(pass_m[1] == 0u);
            CHECK(pass_m[7] == 255u);
            CHECK(pass_m[8] == 255u);
            CHECK(pass_m[9] == 0u);
            CHECK(pass_m[19] == 255u);

            // Render unshaded and heightmap-shaded minimaps deterministically (default north-up)
            const auto unshaded = bt.to_minimap_rgba_u8(nullptr);
            REQUIRE(unshaded.size() == w * h * 4u);
            const auto unshaded_raw = bt.to_minimap_rgba_u8(nullptr, false);
            CHECK(unshaded_raw[7u * 4u] == 128u); // unmapped fallback gray (y=0, x=7)
            CHECK(unshaded_raw[7u * 4u + 3u] == 255u);
            CHECK(unshaded[((h - 1u) * w + 7u) * 4u] == 128u); // north-up maps y=0 to bottom row

            MapHeightData slope_hm;
            slope_hm.width = w;
            slope_hm.height = h;
            slope_hm.elevations.resize(w * h, 0u);
            for (std::size_t i = 0; i < slope_hm.elevations.size(); ++i) {
                slope_hm.elevations[i] = static_cast<std::uint16_t>(i * 500u);
            }
            const auto shaded = bt.to_minimap_rgba_u8(&slope_hm);
            REQUIRE(shaded.size() == w * h * 4u);
            CHECK(shaded == bt.to_minimap_rgba_u8(&slope_hm));

            // Flat heightmap (elev_scale == 0.0)
            MapHeightData flat_hm;
            flat_hm.width = w;
            flat_hm.height = h;
            flat_hm.elevations.assign(w * h, 100u);
            CHECK(bt.to_minimap_rgba_u8(&flat_hm) == unshaded);

            // Mismatched heightmap dimensions throw std::invalid_argument
            MapHeightData bad_hm;
            bad_hm.width = w + 1u;
            bad_hm.height = h;
            CHECK_THROWS_AS((void)bt.to_minimap_rgba_u8(&bad_hm), std::invalid_argument);
        }

        // Empty bitfields fallback returns all-zero mask
        MapBlendTileData empty_bf;
        empty_bf.width = 2u;
        empty_bf.height = 2u;
        CHECK(empty_bf.passability_mask() == std::vector<std::uint8_t>{ 0u, 0u, 0u, 0u });
    }

    SECTION("Decodes HeightMapData and BlendTileData directly from MapBuilder BFME2 and BFME1 maps") {
        for (const MapProfile profile : { MapProfile::Bfme2, MapProfile::Bfme1 }) {
            MapBuilder builder(10u, 8u, 1u, profile);
            builder.set_terrain_textures({ "GrassShire01", "RockAmon_Hen01" });
            const MapFile map_file = builder.build();

            const auto hm = decode_heightmap(map_file);
            REQUIRE(hm.has_value());
            CHECK(hm->width == 10u);
            CHECK(hm->height == 8u);
            CHECK(hm->border_size == 1u);

            const auto bt = decode_blend_tile_data(map_file);
            REQUIRE(bt.has_value());
            CHECK(bt->version == (profile == MapProfile::Bfme1 ? 15u : 18u));
            REQUIRE(bt->texture_classes.size() == 2u);
            CHECK(bt->texture_classes[0].name == "GrassShire01");
            CHECK(bt->texture_classes[1].name == "RockAmon_Hen01");
        }
    }

    SECTION("Rejects invalid versions, overflows, truncated headers, and mismatched tails") {
        MapChunk bad_ver;
        bad_ver.version = 16u;
        bad_ver.data.assign(64u, 0u);
        CHECK_THROWS_AS((void)decode_blend_tile_data(bad_ver, 2u, 2u), MapParseError);

        MapChunk valid_v18 = make_blend_chunk(18u, 2u, 2u, {}, {}, { "GrassShire01" }, 5u, {});
        CHECK_THROWS_AS((void)decode_blend_tile_data(valid_v18, 0u, 2u), MapParseError);
        CHECK_THROWS_AS((void)decode_blend_tile_data(valid_v18, 0x40000000u, 0x40000000u), MapParseError);

        MapChunk tiny;
        tiny.version = 18u;
        tiny.data.assign(10u, 0u);
        CHECK_THROWS_AS((void)decode_blend_tile_data(tiny, 2u, 2u), MapParseError);

        // cell_count != width * height
        MapChunk bad_cells = valid_v18;
        bad_cells.data[0] = 99u;
        CHECK_THROWS_AS((void)decode_blend_tile_data(bad_cells, 2u, 2u), MapParseError);

        // Truncated tail (removes 4 bytes from 8-byte sentinel)
        MapChunk bad_tail = valid_v18;
        bad_tail.data.resize(bad_tail.data.size() - 4u);
        CHECK_THROWS_AS((void)decode_blend_tile_data(bad_tail, 2u, 2u), MapParseError);

        // Truncated TextureClass name
        MapChunk trunc_tex = valid_v18;
        trunc_tex.data.resize(trunc_tex.data.size() - 12u);
        CHECK_THROWS_AS((void)decode_blend_tile_data(trunc_tex, 2u, 2u), MapParseError);

        // Forged class_count > MAX_BLEND_TEXTURE_CLASSES
        MapChunk forged_classes = make_blend_chunk(18u, 2u, 2u, {}, {}, {}, 5u, {});
        const std::size_t hdr_off = forged_classes.data.size() - 24u;
        const std::uint32_t huge_classes = lotm::core::to_little_endian(MAX_BLEND_TEXTURE_CLASSES + 1u);
        std::memcpy(forged_classes.data.data() + hdr_off + 12u, &huge_classes, sizeof(huge_classes));
        CHECK_THROWS_AS((void)decode_blend_tile_data(forged_classes, 2u, 2u), MapParseError);

        // Forged num_blended_tiles overflowing tail
        MapChunk forged_blends = make_blend_chunk(18u, 2u, 2u, {}, {}, {}, 5u, {});
        const std::size_t bhdr_off = forged_blends.data.size() - 24u;
        const std::uint32_t huge_blends = lotm::core::to_little_endian(1000u);
        std::memcpy(forged_blends.data.data() + bhdr_off + 4u, &huge_blends, sizeof(huge_blends));
        CHECK_THROWS_AS((void)decode_blend_tile_data(forged_blends, 2u, 2u), MapParseError);

        // Forged num_cliff_info overflowing tail
        MapChunk forged_cliffs = make_blend_chunk(18u, 2u, 2u, {}, {}, {}, 5u, {});
        const std::size_t chdr_off = forged_cliffs.data.size() - 24u;
        const std::uint32_t huge_cliffs = lotm::core::to_little_endian(1000u);
        std::memcpy(forged_cliffs.data.data() + chdr_off + 8u, &huge_cliffs, sizeof(huge_cliffs));
        CHECK_THROWS_AS((void)decode_blend_tile_data(forged_cliffs, 2u, 2u), MapParseError);

        // Overflow-safe TextureClass tile range lookup (32-bit wraparound guard)
        MapBlendTileData wrap_bt;
        wrap_bt.texture_classes.push_back(MapTextureClass{ 0xFFFFFFFEu, 10u, 4u, 0u, "WrapTex" });
        CHECK_FALSE(wrap_bt.texture_class_index_for_tile(static_cast<std::uint16_t>(1u)).has_value());
        CHECK_FALSE(wrap_bt.texture_class_index_for_tile(static_cast<std::uint16_t>(0x3FFCu)).has_value());
    }

    SECTION("Enforces overflow and MAX_MAP_UNCOMPRESSED_SIZE limits on writable terrain dimensions (F3)") {
        MapBlendTileData huge_bt;
        huge_bt.width = 0x10000u;
        huge_bt.height = 0x10000u;
        huge_bt.bitfields.resize(1u);
        CHECK_THROWS_AS((void)huge_bt.bitfield_mask(0u), MapSecurityError);
        CHECK_THROWS_AS((void)huge_bt.passability_mask(), MapSecurityError);
        CHECK_THROWS_AS((void)huge_bt.to_minimap_rgba_u8(nullptr), MapSecurityError);

        MapBlendTileData huge_empty;
        huge_empty.width = 0x10000u;
        huge_empty.height = 0x10000u;
        CHECK_THROWS_AS((void)huge_empty.passability_mask(), MapSecurityError);

        // North-up flip_y=true vs raw south-to-north flip_y=false on 1x2 grid
        MapHeightData two_row;
        two_row.width = 1u;
        two_row.height = 2u;
        two_row.is_16bit = false;
        two_row.elevations = { 10u, 200u }; // y=0 south (10), y=1 north (200)
        CHECK(two_row.to_grayscale_u8(false, true) == std::vector<std::uint8_t>{ 200u, 10u });
        CHECK(two_row.to_grayscale_u8(false, false) == std::vector<std::uint8_t>{ 10u, 200u });
    }
}
