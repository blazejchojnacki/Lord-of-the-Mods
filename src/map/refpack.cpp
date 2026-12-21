/**
 * @file src/map/refpack.cpp
 * @brief Implementation of bounded EA RefPack (EAR\0) decompression for SAGE .map files.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <map/refpack.hpp>
#include <map/exceptions.hpp>
#include <map/limits.hpp>
#include <core/endian.hpp>

#include <cstddef>
#include <cstdint>
#include <cstring>
#include <string>

namespace lotm::map {

    namespace {

        [[nodiscard]] std::uint32_t read_u32_le(
            std::span<const std::uint8_t> data,
            std::size_t offset
        ) {
            if (offset > data.size() || data.size() - offset < 4) {
                throw MapParseError("Truncated EAR\\0 header.");
            }
            std::uint32_t raw = 0;
            std::memcpy(&raw, data.data() + offset, sizeof(raw));
            return lotm::core::from_little_endian(raw);
        }

        [[nodiscard]] std::uint32_t read_refpack_size_be(
            std::span<const std::uint8_t> data,
            std::size_t& pos,
            bool four_bytes
        ) {
            const std::size_t width = four_bytes ? 4u : 3u;
            if (pos > data.size() || data.size() - pos < width) {
                throw MapParseError("Truncated RefPack size field.");
            }
            std::uint32_t value = 0;
            for (std::size_t i = 0; i < width; ++i) {
                value = (value << 8u) | static_cast<std::uint32_t>(data[pos++]);
            }
            return value;
        }

    } // namespace

    bool is_ear_compressed(std::span<const std::uint8_t> data) noexcept {
        return data.size() >= 8 &&
            data[0] == static_cast<std::uint8_t>('E') &&
            data[1] == static_cast<std::uint8_t>('A') &&
            data[2] == static_cast<std::uint8_t>('R') &&
            data[3] == 0x00u;
    }

    std::vector<std::uint8_t> decompress_ear_refpack(std::span<const std::uint8_t> data) {
        if (data.size() > MAX_MAP_COMPRESSED_SIZE) {
            throw MapSecurityError(
                "Compressed map size (" + std::to_string(data.size()) +
                " bytes) exceeds maximum limit (" + std::to_string(MAX_MAP_COMPRESSED_SIZE) + " bytes)."
            );
        }
        if (!is_ear_compressed(data)) {
            throw MapParseError("Buffer does not start with valid EAR\\0 magic.");
        }

        const std::uint32_t ear_uncompressed_size = read_u32_le(data, 4);
        const std::uint64_t max_amplified =
            static_cast<std::uint64_t>(data.size()) * MAX_MAP_AMPLIFICATION_RATIO;

        if (ear_uncompressed_size > MAX_MAP_UNCOMPRESSED_SIZE) {
            throw MapSecurityError(
                "EAR\\0 uncompressed size (" + std::to_string(ear_uncompressed_size) +
                " bytes) exceeds maximum limit (" + std::to_string(MAX_MAP_UNCOMPRESSED_SIZE) + " bytes)."
            );
        }
        if (static_cast<std::uint64_t>(ear_uncompressed_size) > max_amplified) {
            throw MapSecurityError("Map RefPack amplification threshold exceeded.");
        }

        std::size_t pos = 8;
        if (data.size() - pos < 2) {
            throw MapParseError("Truncated RefPack stream flags.");
        }

        const std::uint8_t flag0 = data[pos++];
        const std::uint8_t flag1 = data[pos++];
        if (flag1 != 0xFBu) {
            throw MapParseError("Unsupported RefPack header signature (expected 0xFB flag byte).");
        }

        const bool four_byte_size = (flag0 & 0x80u) != 0;
        const bool has_compressed_size = (flag0 & 0x01u) != 0;
        if (has_compressed_size) {
            (void)read_refpack_size_be(data, pos, four_byte_size);
        }

        const std::uint32_t uncompressed_size = read_refpack_size_be(data, pos, four_byte_size);
        if (uncompressed_size > MAX_MAP_UNCOMPRESSED_SIZE ||
            static_cast<std::uint64_t>(uncompressed_size) > max_amplified) {
            throw MapSecurityError("RefPack declared uncompressed size exceeds security limits.");
        }
        if (ear_uncompressed_size != 0 && uncompressed_size != ear_uncompressed_size) {
            throw MapParseError(
                "EAR\\0 size (" + std::to_string(ear_uncompressed_size) +
                ") disagrees with RefPack header size (" + std::to_string(uncompressed_size) + ")."
            );
        }

        std::vector<std::uint8_t> out;
        out.reserve(uncompressed_size);

        while (pos < data.size()) {
            const std::uint8_t b0 = data[pos++];
            std::size_t plain_len = 0;
            std::size_t copy_len = 0;
            std::size_t copy_offset = 0;
            bool stop = false;

            if ((b0 & 0x80u) == 0u) {
                if (pos >= data.size()) {
                    throw MapParseError("Truncated 2-byte RefPack command.");
                }
                const std::uint8_t b1 = data[pos++];
                plain_len = b0 & 0x03u;
                copy_len = ((static_cast<std::size_t>(b0 & 0x1Cu)) >> 2u) + 3u;
                copy_offset = ((static_cast<std::size_t>(b0 & 0x60u) << 3u) | b1) + 1u;
            }
            else if ((b0 & 0x40u) == 0u) {
                if (data.size() - pos < 2) {
                    throw MapParseError("Truncated 3-byte RefPack command.");
                }
                const std::uint8_t b1 = data[pos++];
                const std::uint8_t b2 = data[pos++];
                plain_len = (b1 & 0xC0u) >> 6u;
                copy_len = (b0 & 0x3Fu) + 4u;
                copy_offset = ((static_cast<std::size_t>(b1 & 0x3Fu) << 8u) | b2) + 1u;
            }
            else if ((b0 & 0x20u) == 0u) {
                if (data.size() - pos < 3) {
                    throw MapParseError("Truncated 4-byte RefPack command.");
                }
                const std::uint8_t b1 = data[pos++];
                const std::uint8_t b2 = data[pos++];
                const std::uint8_t b3 = data[pos++];
                plain_len = b0 & 0x03u;
                copy_len = ((static_cast<std::size_t>(b0 & 0x0Cu) << 6u) | b3) + 5u;
                copy_offset =
                    ((static_cast<std::size_t>(b0 & 0x10u) << 12u) |
                        (static_cast<std::size_t>(b1) << 8u) | b2) + 1u;
            }
            else if (b0 < 0xFCu) {
                plain_len = (static_cast<std::size_t>(b0 & 0x1Fu) + 1u) * 4u;
            }
            else {
                plain_len = b0 & 0x03u;
                stop = true;
            }

            if (plain_len > 0) {
                if (plain_len > data.size() - pos) {
                    throw MapParseError("RefPack literal run exceeds compressed stream bounds.");
                }
                if (plain_len > static_cast<std::size_t>(uncompressed_size) - out.size()) {
                    throw MapParseError("RefPack literal run exceeds declared uncompressed size.");
                }
                const auto start_it = data.begin() + static_cast<std::ptrdiff_t>(pos);
                const auto end_it = start_it + static_cast<std::ptrdiff_t>(plain_len);
                out.insert(out.end(), start_it, end_it);
                pos += plain_len;
            }

            if (copy_len > 0) {
                if (copy_offset == 0 || copy_offset > out.size()) {
                    throw MapParseError("RefPack back-reference offset exceeds sliding window.");
                }
                if (copy_len > static_cast<std::size_t>(uncompressed_size) - out.size()) {
                    throw MapParseError("RefPack back-reference exceeds declared uncompressed size.");
                }
                const std::size_t src_base = out.size() - copy_offset;
                for (std::size_t i = 0; i < copy_len; ++i) {
                    out.push_back(out[src_base + i]);
                }
            }

            if (stop) {
                break;
            }
        }

        if (out.size() != uncompressed_size) {
            throw MapParseError(
                "RefPack output size (" + std::to_string(out.size()) +
                " bytes) does not match declared size (" + std::to_string(uncompressed_size) + " bytes)."
            );
        }

        return out;
    }

} // namespace lotm::map
