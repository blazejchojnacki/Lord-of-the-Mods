/**
 * @file src/map/dict.cpp
 * @brief Implementation of SAGE binary Dict decoding and BOM-less UTF-16LE encoding.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <map/dict.hpp>
#include <map/exceptions.hpp>
#include <map/limits.hpp>

#include <core/encoding.hpp>
#include <core/endian.hpp>

#include <algorithm>
#include <bit>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <limits>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace lotm::map {

    namespace {

        static_assert(sizeof(float) == sizeof(std::uint32_t), "IEEE-754 32-bit float required.");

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

        [[nodiscard]] bool read_i32_le(
            std::span<const std::uint8_t> buf,
            std::size_t& pos,
            std::int32_t& out
        ) noexcept {
            std::uint32_t u = 0;
            if (!read_u32_le(buf, pos, u)) {
                return false;
            }
            out = static_cast<std::int32_t>(u);
            return true;
        }

        [[nodiscard]] bool read_f32_le(
            std::span<const std::uint8_t> buf,
            std::size_t& pos,
            float& out
        ) noexcept {
            std::uint32_t bits = 0;
            if (!read_u32_le(buf, pos, bits)) {
                return false;
            }
            out = std::bit_cast<float>(bits);
            return true;
        }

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

        [[nodiscard]] std::vector<std::uint16_t> utf8_to_utf16_units(std::string_view utf8) {
            if (!lotm::core::is_valid_utf8(utf8)) {
                throw MapParseError("Invalid UTF-8 sequence in UnicodeString Dict entry.");
            }

            std::vector<std::uint16_t> units;
            units.reserve(utf8.size());

            std::size_t i = 0;
            const std::size_t n = utf8.size();
            while (i < n) {
                const auto b0 = static_cast<std::uint8_t>(utf8[i]);
                if (b0 <= 0x7Fu) {
                    units.push_back(static_cast<std::uint16_t>(b0));
                    ++i;
                }
                else if (b0 <= 0xDFu) {
                    const auto b1 = static_cast<std::uint8_t>(utf8[i + 1u]);
                    const std::uint32_t cp =
                        ((static_cast<std::uint32_t>(b0 & 0x1Fu)) << 6u) |
                        static_cast<std::uint32_t>(b1 & 0x3Fu);
                    units.push_back(static_cast<std::uint16_t>(cp));
                    i += 2u;
                }
                else if (b0 <= 0xEFu) {
                    const auto b1 = static_cast<std::uint8_t>(utf8[i + 1u]);
                    const auto b2 = static_cast<std::uint8_t>(utf8[i + 2u]);
                    const std::uint32_t cp =
                        ((static_cast<std::uint32_t>(b0 & 0x0Fu)) << 12u) |
                        ((static_cast<std::uint32_t>(b1 & 0x3Fu)) << 6u) |
                        static_cast<std::uint32_t>(b2 & 0x3Fu);
                    units.push_back(static_cast<std::uint16_t>(cp));
                    i += 3u;
                }
                else {
                    const auto b1 = static_cast<std::uint8_t>(utf8[i + 1u]);
                    const auto b2 = static_cast<std::uint8_t>(utf8[i + 2u]);
                    const auto b3 = static_cast<std::uint8_t>(utf8[i + 3u]);
                    const std::uint32_t cp =
                        ((static_cast<std::uint32_t>(b0 & 0x07u)) << 18u) |
                        ((static_cast<std::uint32_t>(b1 & 0x3Fu)) << 12u) |
                        ((static_cast<std::uint32_t>(b2 & 0x3Fu)) << 6u) |
                        static_cast<std::uint32_t>(b3 & 0x3Fu);
                    const std::uint32_t adjusted = cp - 0x10000u;
                    units.push_back(static_cast<std::uint16_t>(0xD800u | (adjusted >> 10u)));
                    units.push_back(static_cast<std::uint16_t>(0xDC00u | (adjusted & 0x3FFu)));
                    i += 4u;
                }
            }
            return units;
        }

        void encode_dict_value(const MapDictEntry& entry, std::uint32_t key_id, std::vector<std::uint8_t>& out) {
            if (key_id > MAX_MAP_TOC_ID) {
                throw MapSecurityError(
                    "Dict key TOC ID (" + std::to_string(key_id) + ") exceeds 24-bit SAGE limit."
                );
            }

            const std::uint32_t packed_key =
                (key_id << 8u) | static_cast<std::uint32_t>(entry.type);
            append_u32_le(out, packed_key);

            switch (entry.type) {
            case MapDictValueType::Bool: {
                const auto* val = std::get_if<bool>(&entry.value);
                if (val == nullptr) {
                    throw MapParseError("Dict entry type Bool requires bool value.");
                }
                out.push_back(*val ? 1u : 0u);
                break;
            }
            case MapDictValueType::Int: {
                const auto* val = std::get_if<std::int32_t>(&entry.value);
                if (val == nullptr) {
                    throw MapParseError("Dict entry type Int requires int32_t value.");
                }
                append_u32_le(out, static_cast<std::uint32_t>(*val));
                break;
            }
            case MapDictValueType::Real: {
                const auto* val = std::get_if<float>(&entry.value);
                if (val == nullptr) {
                    throw MapParseError("Dict entry type Real requires float value.");
                }
                append_u32_le(out, std::bit_cast<std::uint32_t>(*val));
                break;
            }
            case MapDictValueType::AsciiString: {
                const auto* val = std::get_if<std::string>(&entry.value);
                if (val == nullptr) {
                    throw MapParseError("Dict entry type AsciiString requires std::string value.");
                }
                if (val->size() > (std::numeric_limits<std::uint16_t>::max)()) {
                    throw MapParseError("Dict AsciiString exceeds 65535 bytes.");
                }
                append_u16_le(out, static_cast<std::uint16_t>(val->size()));
                out.insert(out.end(), val->begin(), val->end());
                break;
            }
            case MapDictValueType::UnicodeString: {
                const auto* val = std::get_if<std::string>(&entry.value);
                if (val == nullptr) {
                    throw MapParseError("Dict entry type UnicodeString requires std::string value.");
                }
                const auto units = utf8_to_utf16_units(*val);
                if (units.size() > (std::numeric_limits<std::uint16_t>::max)()) {
                    throw MapParseError("Dict UnicodeString exceeds 65535 UTF-16 code units.");
                }
                append_u16_le(out, static_cast<std::uint16_t>(units.size()));
                for (const std::uint16_t u : units) {
                    append_u16_le(out, u);
                }
                break;
            }
            default:
                throw MapParseError("Unsupported MapDictValueType.");
            }
        }

    } // namespace

    std::optional<std::vector<MapDictEntry>> decode_dict(
        std::span<const std::uint8_t> payload,
        const std::unordered_map<std::uint32_t, std::string>& toc_map,
        std::size_t offset,
        std::size_t* bytes_consumed
    ) {
        if (offset > payload.size()) {
            return std::nullopt;
        }
        std::size_t pos = offset;
        std::uint16_t pair_count = 0;
        if (!read_u16_le(payload, pos, pair_count)) {
            return std::nullopt;
        }

        std::vector<MapDictEntry> entries;
        entries.reserve((std::min<std::size_t>)(pair_count, (payload.size() - pos) / 5u));

        for (std::uint16_t i = 0; i < pair_count; ++i) {
            std::uint32_t packed_key = 0;
            if (!read_u32_le(payload, pos, packed_key)) {
                return std::nullopt;
            }

            const std::uint8_t raw_type = static_cast<std::uint8_t>(packed_key & 0xFFu);
            const std::uint32_t key_id = packed_key >> 8u;
            const auto key_it = toc_map.find(key_id);
            std::string key_name = (key_it != toc_map.end())
                ? key_it->second
                : ("<unknown_id_" + std::to_string(key_id) + ">");

            MapDictEntry entry;
            entry.key_id = key_id;
            entry.key_name = std::move(key_name);

            switch (raw_type) {
            case 0: { // BOOL
                if (pos >= payload.size()) {
                    return std::nullopt;
                }
                entry.type = MapDictValueType::Bool;
                entry.value = (payload[pos++] != 0u);
                break;
            }
            case 1: { // INT
                std::int32_t val = 0;
                if (!read_i32_le(payload, pos, val)) {
                    return std::nullopt;
                }
                entry.type = MapDictValueType::Int;
                entry.value = val;
                break;
            }
            case 2: { // REAL
                float val = 0.0f;
                if (!read_f32_le(payload, pos, val)) {
                    return std::nullopt;
                }
                entry.type = MapDictValueType::Real;
                entry.value = val;
                break;
            }
            case 3: { // ASCII_STRING
                std::uint16_t len = 0;
                if (!read_u16_le(payload, pos, len) || len > payload.size() - pos) {
                    return std::nullopt;
                }
                entry.type = MapDictValueType::AsciiString;
                entry.value = std::string(
                    reinterpret_cast<const char*>(payload.data() + pos),
                    static_cast<std::size_t>(len)
                );
                pos += len;
                break;
            }
            case 4: { // UNICODE_STRING (UTF-16LE)
                std::uint16_t char_count = 0;
                if (!read_u16_le(payload, pos, char_count)) {
                    return std::nullopt;
                }
                const std::size_t byte_len = static_cast<std::size_t>(char_count) * 2u;
                if (byte_len > payload.size() - pos) {
                    return std::nullopt;
                }
                const std::string_view utf16_view(
                    reinterpret_cast<const char*>(payload.data() + pos),
                    byte_len
                );
                entry.type = MapDictValueType::UnicodeString;
                entry.value = lotm::core::utf16_to_utf8(utf16_view, false);
                pos += byte_len;
                break;
            }
            default:
                return std::nullopt;
            }

            entries.push_back(std::move(entry));
        }

        if (bytes_consumed != nullptr) {
            *bytes_consumed = pos - offset;
        }
        return entries;
    }

    std::vector<std::uint8_t> encode_dict(
        std::span<const MapDictEntry> entries,
        std::vector<TocEntry>& toc,
        std::unordered_map<std::uint32_t, std::string>& id_to_name,
        std::unordered_map<std::string, std::uint32_t>& name_to_id
    ) {
        if (entries.size() > (std::numeric_limits<std::uint16_t>::max)()) {
            throw MapParseError("Dict entry count exceeds 65535.");
        }

        std::uint32_t max_id = 0;
        for (const auto& t : toc) {
            if (t.id > max_id) {
                max_id = t.id;
            }
        }

        std::vector<TocEntry> pending_toc;
        std::unordered_map<std::uint32_t, std::string> pending_id_to_name;
        std::unordered_map<std::string, std::uint32_t> pending_name_to_id;

        std::vector<std::uint8_t> out;
        out.reserve(2u + entries.size() * 12u);
        append_u16_le(out, static_cast<std::uint16_t>(entries.size()));

        for (const auto& entry : entries) {
            std::uint32_t key_id = entry.key_id;
            if (!entry.key_name.empty()) {
                const auto it = name_to_id.find(entry.key_name);
                const auto pending_it = pending_name_to_id.find(entry.key_name);
                if (it != name_to_id.end()) {
                    key_id = it->second;
                }
                else if (pending_it != pending_name_to_id.end()) {
                    key_id = pending_it->second;
                }
                else {
                    if (toc.size() + pending_toc.size() >= MAX_MAP_TOC_ENTRIES) {
                        throw MapSecurityError(
                            "CkMp TOC entry count exceeds limit (" +
                            std::to_string(MAX_MAP_TOC_ENTRIES) + ")."
                        );
                    }
                    if (entry.key_name.size() > 255u) {
                        throw MapParseError("TOC key name exceeds 255 bytes.");
                    }
                    if (key_id > MAX_MAP_TOC_ID) {
                        throw MapSecurityError("CkMp TOC key ID exceeds 24-bit limit.");
                    }
                    if (key_id == 0u || id_to_name.contains(key_id) || pending_id_to_name.contains(key_id)) {
                        if (max_id >= MAX_MAP_TOC_ID) {
                            throw MapSecurityError("CkMp TOC ID space exhausted.");
                        }
                        key_id = ++max_id;
                    }
                    else if (key_id > max_id) {
                        max_id = key_id;
                    }
                    pending_toc.push_back(TocEntry{ key_id, entry.key_name });
                    pending_id_to_name.emplace(key_id, entry.key_name);
                    pending_name_to_id.emplace(entry.key_name, key_id);
                }
            }
            encode_dict_value(entry, key_id, out);
        }

        if (!pending_toc.empty()) {
            toc.reserve(toc.size() + pending_toc.size());
            id_to_name.reserve(id_to_name.size() + pending_toc.size());
            name_to_id.reserve(name_to_id.size() + pending_toc.size());
            for (auto& new_entry : pending_toc) {
                id_to_name.emplace(new_entry.id, new_entry.name);
                name_to_id.emplace(new_entry.name, new_entry.id);
                toc.push_back(std::move(new_entry));
            }
        }

        return out;
    }

    std::vector<std::uint8_t> encode_dict(
        std::span<const MapDictEntry> entries,
        const std::unordered_map<std::string, std::uint32_t>& name_to_id
    ) {
        if (entries.size() > (std::numeric_limits<std::uint16_t>::max)()) {
            throw MapParseError("Dict entry count exceeds 65535.");
        }

        std::vector<std::uint8_t> out;
        out.reserve(2u + entries.size() * 12u);
        append_u16_le(out, static_cast<std::uint16_t>(entries.size()));

        for (const auto& entry : entries) {
            std::uint32_t key_id = entry.key_id;
            if (!entry.key_name.empty()) {
                const auto it = name_to_id.find(entry.key_name);
                if (it != name_to_id.end()) {
                    key_id = it->second;
                }
                else if (key_id == 0u) {
                    throw MapParseError("Unknown TOC key name in Dict: '" + entry.key_name + "'.");
                }
            }
            encode_dict_value(entry, key_id, out);
        }

        return out;
    }

} // namespace lotm::map
