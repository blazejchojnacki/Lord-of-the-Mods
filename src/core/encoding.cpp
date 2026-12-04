/**
 * @file src/core/encoding.cpp
 * @brief Implementation of Windows-1252 transcoding and bounded UTF-8 buffer normalization.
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
                const std::uint16_t cp = CP1252_80_9F_TABLE[b - 0x80];
                if (cp <= 0x07FF) {
                    out.push_back(static_cast<char>(0xC0 | (cp >> 6)));
                    out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
                }
                else {
                    out.push_back(static_cast<char>(0xE0 | (cp >> 12)));
                    out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
                    out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
                }
            }
        }
        return out;
    }

    std::string_view prepare_utf8_view(
        std::string_view raw_view,
        std::string& transcoded_storage,
        std::size_t max_file_size
    ) {
        if (raw_view.size() > max_file_size) {
            throw FileSizeLimitError(
                "Security abort: Buffer size (" + std::to_string(raw_view.size()) +
                ") exceeds maximum allowed size (" + std::to_string(max_file_size) + ")."
            );
        }
        const std::string_view stripped = strip_utf8_bom(raw_view);
        if (is_valid_utf8(stripped)) {
            return stripped;
        }
        transcoded_storage = cp1252_to_utf8(stripped);
        return transcoded_storage;
    }

} // namespace lotm::core
