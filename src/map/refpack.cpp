/**
 * @file src/map/refpack.cpp
 * @brief Implementation of bounded EA RefPack (EAR\0) decompression and compression for SAGE .map files.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <map/refpack.hpp>
#include <map/exceptions.hpp>
#include <map/limits.hpp>
#include <core/endian.hpp>

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <limits>
#include <string>
#include <vector>

namespace lotm::map {

    namespace {

        inline constexpr std::size_t REFPACK_WINDOW_SIZE = 131072u; // 128 KiB max 4-byte offset
        inline constexpr std::size_t REFPACK_WINDOW_MASK = REFPACK_WINDOW_SIZE - 1u;
        inline constexpr std::size_t REFPACK_HASH_BITS = 16u;
        inline constexpr std::size_t REFPACK_HASH_SIZE = 1u << REFPACK_HASH_BITS;
        inline constexpr std::size_t REFPACK_MAX_CHAIN = 32u;
        inline constexpr std::size_t REFPACK_MAX_MATCH = 1028u;
        inline constexpr std::uint32_t REFPACK_INVALID_POS = (std::numeric_limits<std::uint32_t>::max)();

        [[nodiscard]] std::uint32_t read_u32_le(
            std::span<const std::uint8_t> data,
            std::size_t offset
        ) {
            if (offset > data.size() || data.size() - offset < 4u) {
                throw MapParseError("Truncated EAR\\0 header.");
            }
            std::uint32_t raw = 0;
            std::memcpy(&raw, data.data() + offset, sizeof(raw));
            return lotm::core::from_little_endian(raw);
        }

        void append_u32_le(std::vector<std::uint8_t>& out, std::uint32_t value) {
            const std::uint32_t le = lotm::core::to_little_endian(value);
            const std::size_t old_size = out.size();
            out.resize(old_size + sizeof(le));
            std::memcpy(out.data() + old_size, &le, sizeof(le));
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

        [[nodiscard]] std::uint32_t hash3(const std::uint8_t* ptr) noexcept {
            const std::uint32_t v =
                (static_cast<std::uint32_t>(ptr[0]) << 16u) |
                (static_cast<std::uint32_t>(ptr[1]) << 8u) |
                static_cast<std::uint32_t>(ptr[2]);
            return ((v * 2654435761u) >> (32u - REFPACK_HASH_BITS)) & (REFPACK_HASH_SIZE - 1u);
        }

        void flush_long_literals(
            std::span<const std::uint8_t> data,
            std::size_t& literal_start,
            std::size_t literal_end,
            std::vector<std::uint8_t>& out
        ) {
            while (literal_end - literal_start >= 4u) {
                const std::size_t avail = literal_end - literal_start;
                const std::size_t blocks = (std::min<std::size_t>)(avail / 4u, 28u);
                const std::size_t chunk_len = blocks * 4u;
                if (out.size() > MAX_MAP_COMPRESSED_SIZE ||
                    chunk_len + 1u > MAX_MAP_COMPRESSED_SIZE - out.size()) {
                    throw MapSecurityError(
                        "Compressed map output exceeds maximum limit (" +
                        std::to_string(MAX_MAP_COMPRESSED_SIZE) + " bytes)."
                    );
                }
                out.push_back(static_cast<std::uint8_t>(0xE0u | (blocks - 1u)));
                const auto first = data.begin() + static_cast<std::ptrdiff_t>(literal_start);
                out.insert(out.end(), first, first + static_cast<std::ptrdiff_t>(chunk_len));
                literal_start += chunk_len;
            }
        }

    } // namespace

    bool is_ear_compressed(std::span<const std::uint8_t> data) noexcept {
        return data.size() >= 4u &&
            data[0] == static_cast<std::uint8_t>('E') &&
            data[1] == static_cast<std::uint8_t>('A') &&
            data[2] == static_cast<std::uint8_t>('R') &&
            data[3] == 0x00u;
    }

    std::vector<std::uint8_t> decompress_ear_refpack(
        std::span<const std::uint8_t> data,
        std::optional<std::size_t> max_bytes
    ) {
        const std::size_t effective_max_bytes = resolve_map_max_bytes(max_bytes);
        const std::size_t max_compressed = (std::min)(effective_max_bytes, MAX_MAP_COMPRESSED_SIZE);

        if (data.size() > max_compressed) {
            throw MapSecurityError(
                "Compressed map size (" + std::to_string(data.size()) +
                " bytes) exceeds maximum limit (" + std::to_string(max_compressed) + " bytes)."
            );
        }
        if (!is_ear_compressed(data)) {
            throw MapParseError("Buffer does not start with valid EAR\\0 magic.");
        }

        const std::uint32_t ear_uncompressed_size = read_u32_le(data, 4u);
        const std::uint64_t max_amplified =
            static_cast<std::uint64_t>(data.size()) * MAX_MAP_AMPLIFICATION_RATIO;

        if (ear_uncompressed_size > effective_max_bytes) {
            throw MapSecurityError(
                "EAR\\0 uncompressed size (" + std::to_string(ear_uncompressed_size) +
                " bytes) exceeds maximum limit (" + std::to_string(effective_max_bytes) + " bytes)."
            );
        }
        if (ear_uncompressed_size > MAX_MAP_AMPLIFICATION_FLOOR &&
            static_cast<std::uint64_t>(ear_uncompressed_size) > max_amplified) {
            throw MapSecurityError("Map RefPack amplification threshold exceeded.");
        }

        std::size_t pos = 8u;
        if (data.size() - pos < 2u) {
            throw MapParseError("Truncated RefPack stream flags.");
        }

        const std::uint8_t flag0 = data[pos++];
        const std::uint8_t flag1 = data[pos++];
        if (flag1 != 0xFBu) {
            throw MapParseError("Unsupported RefPack header signature (expected 0xFB flag byte).");
        }

        const bool four_byte_size = (flag0 & 0x80u) != 0u;
        const bool has_compressed_size = (flag0 & 0x01u) != 0u;
        if (has_compressed_size) {
            (void)read_refpack_size_be(data, pos, four_byte_size);
        }

        const std::uint32_t uncompressed_size = read_refpack_size_be(data, pos, four_byte_size);
        if (uncompressed_size > effective_max_bytes ||
            (uncompressed_size > MAX_MAP_AMPLIFICATION_FLOOR &&
                static_cast<std::uint64_t>(uncompressed_size) > max_amplified)) {
            throw MapSecurityError("RefPack declared uncompressed size exceeds security limits.");
        }
        if (uncompressed_size != ear_uncompressed_size) {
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
                if (data.size() - pos < 2u) {
                    throw MapParseError("Truncated 3-byte RefPack command.");
                }
                const std::uint8_t b1 = data[pos++];
                const std::uint8_t b2 = data[pos++];
                plain_len = (b1 & 0xC0u) >> 6u;
                copy_len = (b0 & 0x3Fu) + 4u;
                copy_offset = ((static_cast<std::size_t>(b1 & 0x3Fu) << 8u) | b2) + 1u;
            }
            else if ((b0 & 0x20u) == 0u) {
                if (data.size() - pos < 3u) {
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

            if (plain_len > 0u) {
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

            if (copy_len > 0u) {
                if (copy_offset == 0u || copy_offset > out.size()) {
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

    std::vector<std::uint8_t> compress_ear_refpack(std::span<const std::uint8_t> data) {
        if (data.size() > MAX_MAP_UNCOMPRESSED_SIZE) {
            throw MapSecurityError(
                "Uncompressed payload size (" + std::to_string(data.size()) +
                " bytes) exceeds maximum limit (" + std::to_string(MAX_MAP_UNCOMPRESSED_SIZE) + " bytes)."
            );
        }

        const auto uncompressed_size = static_cast<std::uint32_t>(data.size());
        const bool four_byte_size = uncompressed_size > 0x00FFFFFFu;

        std::vector<std::uint8_t> out;
        out.reserve((std::min<std::size_t>)(data.size() + 32u, MAX_MAP_COMPRESSED_SIZE));

        out.push_back(static_cast<std::uint8_t>('E'));
        out.push_back(static_cast<std::uint8_t>('A'));
        out.push_back(static_cast<std::uint8_t>('R'));
        out.push_back(0x00u);
        append_u32_le(out, uncompressed_size);

        out.push_back(four_byte_size ? 0x90u : 0x10u);
        out.push_back(0xFBu);
        if (four_byte_size) {
            out.push_back(static_cast<std::uint8_t>((uncompressed_size >> 24u) & 0xFFu));
        }
        out.push_back(static_cast<std::uint8_t>((uncompressed_size >> 16u) & 0xFFu));
        out.push_back(static_cast<std::uint8_t>((uncompressed_size >> 8u) & 0xFFu));
        out.push_back(static_cast<std::uint8_t>(uncompressed_size & 0xFFu));

        if (data.empty()) {
            out.push_back(0xFCu);
            return out;
        }

        std::vector<std::uint32_t> head(REFPACK_HASH_SIZE, REFPACK_INVALID_POS);
        std::vector<std::uint32_t> prev(REFPACK_WINDOW_SIZE, REFPACK_INVALID_POS);

        const std::size_t n = data.size();
        std::size_t literal_start = 0;
        std::size_t pos = 0;

        auto insert_hash = [&](std::size_t index) noexcept {
            if (index + 3u <= n) {
                const std::uint32_t h = hash3(data.data() + index);
                prev[index & REFPACK_WINDOW_MASK] = head[h];
                head[h] = static_cast<std::uint32_t>(index);
            }
            };

        while (pos < n) {
            std::size_t best_len = 0;
            std::size_t best_offset = 0;

            if (pos + 3u <= n) {
                const std::uint32_t h = hash3(data.data() + pos);
                std::uint32_t cand = head[h];
                const std::size_t max_len = (std::min<std::size_t>)(REFPACK_MAX_MATCH, n - pos);
                const std::size_t min_pos = (pos > REFPACK_WINDOW_SIZE) ? (pos - REFPACK_WINDOW_SIZE) : 0u;

                std::size_t chain = 0;
                while (cand != REFPACK_INVALID_POS && cand >= min_pos && chain < REFPACK_MAX_CHAIN) {
                    const std::size_t offset = pos - static_cast<std::size_t>(cand);
                    if (offset > 0u && offset <= REFPACK_WINDOW_SIZE &&
                        data[cand] == data[pos] &&
                        data[cand + 1u] == data[pos + 1u] &&
                        data[cand + 2u] == data[pos + 2u]) {
                        std::size_t len = 3u;
                        while (len < max_len && data[cand + len] == data[pos + len]) {
                            ++len;
                        }

                        const bool encodable =
                            (len >= 5u) ||
                            (len == 4u && offset <= 16384u) ||
                            (len == 3u && offset <= 1024u);

                        if (encodable && len > best_len) {
                            best_len = len;
                            best_offset = offset;
                            if (best_len == max_len) {
                                break;
                            }
                        }
                    }

                    const std::uint32_t next = prev[static_cast<std::size_t>(cand) & REFPACK_WINDOW_MASK];
                    if (next >= cand) {
                        break;
                    }
                    cand = next;
                    ++chain;
                }
            }

            if (best_len >= 3u) {
                flush_long_literals(data, literal_start, pos, out);
                const std::size_t plain_len = pos - literal_start;
                const std::size_t off = best_offset - 1u;

                if (best_len <= 10u && best_offset <= 1024u) {
                    const std::size_t len_bits = best_len - 3u;
                    const auto b0 = static_cast<std::uint8_t>(
                        ((off >> 3u) & 0x60u) | ((len_bits << 2u) & 0x1Cu) | (plain_len & 0x03u)
                        );
                    const auto b1 = static_cast<std::uint8_t>(off & 0xFFu);
                    out.push_back(b0);
                    out.push_back(b1);
                }
                else if (best_len <= 67u && best_offset <= 16384u) {
                    const auto b0 = static_cast<std::uint8_t>(0x80u | ((best_len - 4u) & 0x3Fu));
                    const auto b1 = static_cast<std::uint8_t>(
                        ((plain_len & 0x03u) << 6u) | ((off >> 8u) & 0x3Fu)
                        );
                    const auto b2 = static_cast<std::uint8_t>(off & 0xFFu);
                    out.push_back(b0);
                    out.push_back(b1);
                    out.push_back(b2);
                }
                else {
                    const std::size_t len_bits = best_len - 5u;
                    const auto b0 = static_cast<std::uint8_t>(
                        0xC0u | ((off >> 12u) & 0x10u) | ((len_bits >> 6u) & 0x0Cu) | (plain_len & 0x03u)
                        );
                    const auto b1 = static_cast<std::uint8_t>((off >> 8u) & 0xFFu);
                    const auto b2 = static_cast<std::uint8_t>(off & 0xFFu);
                    const auto b3 = static_cast<std::uint8_t>(len_bits & 0xFFu);
                    out.push_back(b0);
                    out.push_back(b1);
                    out.push_back(b2);
                    out.push_back(b3);
                }

                if (plain_len > 0u) {
                    const auto first = data.begin() + static_cast<std::ptrdiff_t>(literal_start);
                    out.insert(out.end(), first, first + static_cast<std::ptrdiff_t>(plain_len));
                }

                for (std::size_t i = 0; i < best_len; ++i) {
                    insert_hash(pos + i);
                }
                pos += best_len;
                literal_start = pos;
            }
            else {
                insert_hash(pos);
                ++pos;
                if (pos - literal_start >= 112u) {
                    flush_long_literals(data, literal_start, pos, out);
                }
            }

            if (out.size() > MAX_MAP_COMPRESSED_SIZE) {
                throw MapSecurityError(
                    "Compressed map output exceeds maximum limit (" +
                    std::to_string(MAX_MAP_COMPRESSED_SIZE) + " bytes)."
                );
            }
        }

        flush_long_literals(data, literal_start, n, out);
        const std::size_t tail_len = n - literal_start;
        out.push_back(static_cast<std::uint8_t>(0xFCu | (tail_len & 0x03u)));
        if (tail_len > 0u) {
            const auto first = data.begin() + static_cast<std::ptrdiff_t>(literal_start);
            out.insert(out.end(), first, first + static_cast<std::ptrdiff_t>(tail_len));
        }

        if (out.size() > MAX_MAP_COMPRESSED_SIZE) {
            throw MapSecurityError(
                "Compressed map output exceeds maximum limit (" +
                std::to_string(MAX_MAP_COMPRESSED_SIZE) + " bytes)."
            );
        }

        return out;
    }

} // namespace lotm::map
