/**
 * @file include/map/refpack.hpp
 * @brief EA RefPack (EAR\0) detection and bounded decompression helpers.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <cstdint>
#include <span>
#include <vector>

namespace lotm::map {

    /**
     * @brief Returns true if `data` begins with the 4-byte EA RefPack wrapper magic `"EAR\0"`.
     */
    [[nodiscard]] bool is_ear_compressed(std::span<const std::uint8_t> data) noexcept;

    /**
     * @brief Decompresses an `EAR\0`-wrapped EA RefPack payload with pre-flight size,
     *        amplification ratio, and sliding-window bounds checks.
     *
     * @throws MapSecurityError If compressed/uncompressed size or amplification ratio exceeds limits.
     * @throws MapParseError If headers, opcodes, or back-references are malformed or truncated.
     */
    [[nodiscard]] std::vector<std::uint8_t> decompress_ear_refpack(
        std::span<const std::uint8_t> data
    );

} // namespace lotm::map
