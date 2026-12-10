/**
 * @file src/core/encoding.cpp
 * @brief Implementation of UTF-16LE/BE, Windows-1252 transcoding, and bounded UTF-8 buffer normalization.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <core/encoding.hpp>
#include <core/exceptions.hpp>

#include <array>
#include <cstdint>
#include <string>
#include <string_view>

namespace lotm::core {

    namespace {

        // Windows-1252 code page mapping for bytes 0x80..0x9F to Unicode code points.
        inline constexpr std::array<std::uint16_t, 32> CP1252_80_9F_TABLE = {
            0x20AC, 0x0081, 0x201A, 0x0192, 0x201E, 0x2026, 0x2020, 0x2021,
            0x02C6, 0x2030, 0x0160, 0x2039, 0x0152, 0x008D, 0x017D, 0x008F,
            0x0090, 0x2018, 0x2019, 0x201C, 0x201D, 0x2022, 0x2013, 0x2014,
            0x02DC, 0x2122, 0x0161, 0x203A, 0x0153, 0x009D, 0x017E, 0x0178
        };

        void append_utf8_codepoint(std::string& out, std::uint32_t cp) {
            if (cp <= 0x7F) {
                out.push_back(static_cast<char>(cp));
            }
            else if (cp <= 0x07FF) {
                out.push_back(static_cast<char>(0xC0 | (cp >> 6)));
                out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
            }
            else if (cp <= 0xFFFF) {
                out.push_back(static_cast<char>(0xE0 | (cp >> 12)));
                out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
                out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
            }
            else {
                out.push_back(static_cast<char>(0xF0 | (cp >> 18)));
                out.push_back(static_cast<char>(0x80 | ((cp >> 12) & 0x3F)));
                out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
                out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
            }
        }

        [[nodiscard]] constexpr std::uint16_t read_u16(
            std::string_view sv,
            std::size_t offset,
            bool big_endian
        ) noexcept {
            const auto b0 = static_cast<std::uint16_t>(static_cast<unsigned char>(sv[offset]));
            const auto b1 = static_cast<std::uint16_t>(static_cast<unsigned char>(sv[offset + 1]));
            return big_endian
                ? static_cast<std::uint16_t>((b0 << 8) | b1)
                : static_cast<std::uint16_t>(b0 | (b1 << 8));
        }

    } // namespace

    std::string cp1252_to_utf8(std::string_view sv) {
        std::string out;
        out.reserve(sv.size() + (sv.size() / 4));

        for (const char ch : sv) {
            const auto b = static_cast<unsigned char>(ch);
            if (b <= 0x7F) {
                out.push_back(ch);
            }
            else if (b >= 0xA0) {
                out.push_back(static_cast<char>(0xC0 | (b >> 6)));
                out.push_back(static_cast<char>(0x80 | (b & 0x3F)));
            }
            else {
                append_utf8_codepoint(out, CP1252_80_9F_TABLE[b - 0x80]);
            }
        }
        return out;
    }

    std::string utf16_to_utf8(std::string_view sv, bool big_endian) {
        std::string out;
        out.reserve(sv.size());

        std::size_t i = 0;
        const std::size_t len = sv.size();
        while (i + 1 < len) {
            const std::uint16_t unit = read_u16(sv, i, big_endian);
            i += 2;

            if (unit >= 0xD800 && unit <= 0xDBFF) {
                if (i + 1 < len) {
                    const std::uint16_t low = read_u16(sv, i, big_endian);
                    if (low >= 0xDC00 && low <= 0xDFFF) {
                        i += 2;
                        const std::uint32_t cp = 0x10000u +
                            ((static_cast<std::uint32_t>(unit - 0xD800u) << 10) |
                                static_cast<std::uint32_t>(low - 0xDC00u));
                        append_utf8_codepoint(out, cp);
                        continue;
                    }
                }
                append_utf8_codepoint(out, 0xFFFDu);
            }
            else if (unit >= 0xDC00 && unit <= 0xDFFF) {
                append_utf8_codepoint(out, 0xFFFDu);
            }
            else {
                append_utf8_codepoint(out, unit);
            }
        }

        if (i < len) {
            append_utf8_codepoint(out, 0xFFFDu);
        }
        return out;
    }

    std::string_view prepare_utf8_view(
        std::string_view raw_view,
        std::string& transcoded_storage,
        std::size_t max_file_size,
        TextEncoding* detected_encoding
    ) {
        if (raw_view.size() > max_file_size) {
            throw FileSizeLimitError(
                "Security abort: Buffer size (" + std::to_string(raw_view.size()) +
                ") exceeds maximum allowed size (" + std::to_string(max_file_size) + ")."
            );
        }

        // UTF-8 BOM (EF BB BF)
        const std::string_view stripped = strip_utf8_bom(raw_view);
        if (stripped.size() != raw_view.size()) {
            if (is_valid_utf8(stripped)) {
                if (detected_encoding != nullptr) {
                    *detected_encoding = TextEncoding::Utf8Sig;
                }
                return stripped;
            }
            if (detected_encoding != nullptr) {
                *detected_encoding = TextEncoding::Cp1252;
            }
            transcoded_storage = cp1252_to_utf8(stripped);
            return transcoded_storage;
        }

        // UTF-16LE BOM (FF FE) and UTF-16BE BOM (FE FF)
        if (raw_view.size() >= 2) {
            const auto b0 = static_cast<unsigned char>(raw_view[0]);
            const auto b1 = static_cast<unsigned char>(raw_view[1]);
            if (b0 == 0xFF && b1 == 0xFE) {
                if (detected_encoding != nullptr) {
                    *detected_encoding = TextEncoding::Utf16Le;
                }
                transcoded_storage = utf16_to_utf8(raw_view.substr(2), false);
                return transcoded_storage;
            }
            if (b0 == 0xFE && b1 == 0xFF) {
                if (detected_encoding != nullptr) {
                    *detected_encoding = TextEncoding::Utf16Be;
                }
                transcoded_storage = utf16_to_utf8(raw_view.substr(2), true);
                return transcoded_storage;
            }
        }

        if (is_valid_utf8(raw_view)) {
            if (detected_encoding != nullptr) {
                *detected_encoding = TextEncoding::Utf8;
            }
            return raw_view;
        }

        if (detected_encoding != nullptr) {
            *detected_encoding = TextEncoding::Cp1252;
        }
        transcoded_storage = cp1252_to_utf8(raw_view);
        return transcoded_storage;
    }

} // namespace lotm::core
