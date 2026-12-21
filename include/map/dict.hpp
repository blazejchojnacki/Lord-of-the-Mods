/**
 * @file include/map/dict.hpp
 * @brief EA SAGE binary Dict types, decoder, and lossless encoder.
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
#include <string>
#include <string_view>
#include <unordered_map>
#include <variant>
#include <vector>

namespace lotm::map {

    struct TocEntry {
        std::uint32_t id{ 0 };
        std::string name{};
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
     * @brief Encodes `entries` into SAGE binary Dict format, registering any missing
     *        key names into `toc` / `id_to_name` / `name_to_id` while preserving existing IDs.
     *
     * @throws MapParseError On variant/type mismatch, invalid UTF-8, or 16-bit length overflow.
     * @throws MapSecurityError If TOC entry count or 24-bit key ID limits are exceeded.
     */
    [[nodiscard]] std::vector<std::uint8_t> encode_dict(
        std::span<const MapDictEntry> entries,
        std::vector<TocEntry>& toc,
        std::unordered_map<std::uint32_t, std::string>& id_to_name,
        std::unordered_map<std::string, std::uint32_t>& name_to_id
    );

    /**
     * @brief Encodes `entries` into SAGE binary Dict format using an existing read-only `name_to_id` map.
     *
     * @throws MapParseError If a key name cannot be resolved (and `key_id == 0`), variant/type mismatches, or bounds overflow.
     * @throws MapSecurityError If a key ID exceeds the 24-bit SAGE packed key limit.
     */
    [[nodiscard]] std::vector<std::uint8_t> encode_dict(
        std::span<const MapDictEntry> entries,
        const std::unordered_map<std::string, std::uint32_t>& name_to_id
    );

} // namespace lotm::map
