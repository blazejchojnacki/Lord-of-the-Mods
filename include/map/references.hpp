/**
 * @file include/map/references.hpp
 * @brief Fast-path zero-copy reference extraction for EA SAGE .map files.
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
#include <vector>

namespace lotm::map {

    struct MapReferenceSet {
        std::vector<std::string> objects{};
        std::vector<std::string> audio_events{};
        std::vector<std::string> upgrades{};
        std::vector<std::string> sciences{};
        std::vector<std::string> special_powers{};
        std::vector<std::string> terrain_textures{};
        std::vector<std::string> string_keys{};
        std::vector<std::string> waypoint_names{};
        std::vector<std::string> object_names{};
        std::vector<std::string> original_owners{};
    };

    /**
     * @brief Extracts cross-file asset references directly from raw `.map` bytes (`CkMp` or `EAR\0`)
     *        without allocating `MapChunk` trees or decoding heightmap/blend grids.
     *
     * @throws std::invalid_argument If `max_bytes` is 0 or exceeds `MAX_MAP_UNCOMPRESSED_SIZE`.
     * @throws MapSecurityError If size, amplification, TOC, or chunk nesting limits are exceeded.
     * @throws MapParseError If the RefPack stream or CkMp container headers are malformed.
     */
    [[nodiscard]] MapReferenceSet extract_map_references(
        std::span<const std::uint8_t> raw_bytes,
        bool include_terrain = true,
        std::optional<std::size_t> max_bytes = std::nullopt
    );

    /**
     * @brief Memory-maps a `.map` file (releasing the handle immediately) and extracts references.
     *
     * @throws std::invalid_argument If `max_bytes` is 0 or exceeds `MAX_MAP_UNCOMPRESSED_SIZE`.
     * @throws MapIoError If the file cannot be opened or mapped.
     * @throws MapSecurityError If size, amplification, TOC, or chunk nesting limits are exceeded.
     * @throws MapParseError If the RefPack stream or CkMp container headers are malformed.
     */
    [[nodiscard]] MapReferenceSet extract_map_references(
        const std::filesystem::path& file_path,
        bool include_terrain = true,
        std::optional<std::size_t> max_bytes = std::nullopt
    );

} // namespace lotm::map
