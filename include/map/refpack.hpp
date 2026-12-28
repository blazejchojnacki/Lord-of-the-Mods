/**
 * @file include/map/refpack.hpp
 * @brief EA RefPack (EAR\0) detection, bounded decompression, and compression helpers.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <vector>

namespace lotm::map {

    /**
     * @brief Returns true if `data` begins with the 4-byte EA RefPack wrapper magic `"EAR\0"`.
     */
    [[nodiscard]] bool is_ear_compressed(std::span<const std::uint8_t> data) noexcept;

    /**
     * @brief Decompresses an `EAR\0`-wrapped EA RefPack payload with pre-flight size,
     *        amplification ratio (with 16 MiB floor), and sliding-window bounds checks.
     *
     * @throws std::invalid_argument If `max_bytes` is 0 or exceeds `MAX_MAP_UNCOMPRESSED_SIZE`.
     * @throws MapSecurityError If compressed/uncompressed size or amplification ratio exceeds limits.
     * @throws MapParseError If headers, opcodes, or back-references are malformed or truncated.
     */
    [[nodiscard]] std::vector<std::uint8_t> decompress_ear_refpack(
        std::span<const std::uint8_t> data,
        std::optional<std::size_t> max_bytes = std::nullopt
    );

    /**
     * @brief Compresses raw bytes into an `EAR\0`-wrapped EA RefPack stream with exact roundtrip fidelity.
     *
     * @throws MapSecurityError If uncompressed input exceeds `MAX_MAP_UNCOMPRESSED_SIZE`
     *                          or compressed output exceeds `MAX_MAP_COMPRESSED_SIZE`.
     */
    [[nodiscard]] std::vector<std::uint8_t> compress_ear_refpack(
        std::span<const std::uint8_t> data
    );

} // namespace lotm::map
