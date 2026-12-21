/**
 * @file include/map/limits.hpp
 * @brief Format constants and security bounds for EA SAGE .map parsing and RefPack decompression.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <cstddef>
#include <cstdint>
#include <optional>
#include <stdexcept>
#include <string>
#include <string_view>

namespace lotm::map {

    inline constexpr std::string_view EAR_MAGIC{ "EAR\0", 4 };
    inline constexpr std::string_view CKMP_MAGIC{ "CkMp", 4 };

    inline constexpr std::size_t MAX_MAP_COMPRESSED_SIZE = 128ULL * 1024ULL * 1024ULL;
    inline constexpr std::size_t MAX_MAP_UNCOMPRESSED_SIZE = 256ULL * 1024ULL * 1024ULL;
    inline constexpr std::uint64_t MAX_MAP_AMPLIFICATION_RATIO = 64ULL;
    inline constexpr std::size_t MAX_MAP_AMPLIFICATION_FLOOR = 16ULL * 1024ULL * 1024ULL;
    inline constexpr std::size_t MAX_MAP_CHUNK_DEPTH = 32;
    inline constexpr std::size_t MAX_MAP_TOC_ENTRIES = 65536;
    inline constexpr std::uint32_t MAX_MAP_TOC_ID = 0x00FFFFFFu;

    /**
     * @brief Validates and resolves an optional per-call `max_bytes` ceiling.
     *
     * @throws std::invalid_argument If `max_bytes` is 0 or exceeds `MAX_MAP_UNCOMPRESSED_SIZE`.
     */
    [[nodiscard]] inline std::size_t resolve_map_max_bytes(std::optional<std::size_t> max_bytes) {
        if (!max_bytes.has_value()) {
            return MAX_MAP_UNCOMPRESSED_SIZE;
        }
        if (*max_bytes == 0u || *max_bytes > MAX_MAP_UNCOMPRESSED_SIZE) {
            throw std::invalid_argument(
                "max_bytes (" + std::to_string(*max_bytes) +
                ") must be between 1 and " + std::to_string(MAX_MAP_UNCOMPRESSED_SIZE) + "."
            );
        }
        return *max_bytes;
    }

} // namespace lotm::map
