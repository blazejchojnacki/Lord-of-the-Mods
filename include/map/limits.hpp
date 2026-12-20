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
#include <string_view>

namespace lotm::map {

    inline constexpr std::string_view EAR_MAGIC{ "EAR\0", 4 };
    inline constexpr std::string_view CKMP_MAGIC{ "CkMp", 4 };

    inline constexpr std::size_t MAX_MAP_COMPRESSED_SIZE = 128ULL * 1024ULL * 1024ULL;
    inline constexpr std::size_t MAX_MAP_UNCOMPRESSED_SIZE = 256ULL * 1024ULL * 1024ULL;
    inline constexpr std::uint64_t MAX_MAP_AMPLIFICATION_RATIO = 64ULL;
    inline constexpr std::size_t MAX_MAP_CHUNK_DEPTH = 32;
    inline constexpr std::size_t MAX_MAP_TOC_ENTRIES = 65536;

} // namespace lotm::map
