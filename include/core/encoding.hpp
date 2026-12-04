/**
 * @file include/core/encoding.hpp
 * @brief UTF-8 BOM stripping, single-pass UTF-8 validation, and Windows-1252 transcoding utilities.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <core/sage_limits.hpp>

#include <cstddef>
#include <string>
#include <string_view>

namespace lotm::core {

    /**
     * @brief Strips a leading UTF-8 Byte Order Mark (EF BB BF) if present.
     */
    [[nodiscard]] constexpr std::string_view strip_utf8_bom(std::string_view sv) noexcept {
        if (sv.size() >= 3 &&
            static_cast<unsigned char>(sv[0]) == 0xEF &&
            static_cast<unsigned char>(sv[1]) == 0xBB &&
            static_cast<unsigned char>(sv[2]) == 0xBF) {
            return sv.substr(3);
        }
        return sv;
    }

    /**
     * @brief Validates whether a byte view is well-formed UTF-8 in a single zero-allocation pass.
     */
    [[nodiscard]] constexpr bool is_valid_utf8(std::string_view sv) noexcept {
        std::size_t i = 0;
        const std::size_t len = sv.size();

        while (i < len) {
            const auto b0 = static_cast<unsigned char>(sv[i]);
            if (b0 <= 0x7F) {
                ++i;
            }
            else if (b0 >= 0xC2 && b0 <= 0xDF) {
                if (i + 1 >= len) {
                    return false;
                }
                const auto b1 = static_cast<unsigned char>(sv[i + 1]);
                if ((b1 & 0xC0) != 0x80) {
                    return false;
                }
                i += 2;
            }
            else if (b0 >= 0xE0 && b0 <= 0xEF) {
                if (i + 2 >= len) {
                    return false;
                }
                const auto b1 = static_cast<unsigned char>(sv[i + 1]);
                const auto b2 = static_cast<unsigned char>(sv[i + 2]);
                if ((b0 == 0xE0 && (b1 < 0xA0 || b1 > 0xBF)) ||
                    (b0 == 0xED && (b1 < 0x80 || b1 > 0x9F)) ||
                    (b1 & 0xC0) != 0x80 ||
                    (b2 & 0xC0) != 0x80) {
                    return false;
                }
                i += 3;
            }
            else if (b0 >= 0xF0 && b0 <= 0xF4) {
                if (i + 3 >= len) {
                    return false;
                }
                const auto b1 = static_cast<unsigned char>(sv[i + 1]);
                const auto b2 = static_cast<unsigned char>(sv[i + 2]);
                const auto b3 = static_cast<unsigned char>(sv[i + 3]);
                if ((b0 == 0xF0 && (b1 < 0x90 || b1 > 0xBF)) ||
                    (b0 == 0xF4 && (b1 < 0x80 || b1 > 0x8F)) ||
                    (b1 & 0xC0) != 0x80 ||
                    (b2 & 0xC0) != 0x80 ||
                    (b3 & 0xC0) != 0x80) {
                    return false;
                }
                i += 4;
            }
            else {
                return false;
            }
        }
        return true;
    }

    /**
     * @brief Transcodes a Windows-1252 / Latin-1 byte view into a valid UTF-8 std::string.
     */
    [[nodiscard]] std::string cp1252_to_utf8(std::string_view sv);

    /**
     * @brief Ensures a raw file or buffer view is valid UTF-8 within `max_file_size`,
     *        stripping any UTF-8 BOM and transcoding legacy Windows-1252 if necessary.
     *
     * @throws FileSizeLimitError If `raw_view.size()` exceeds `max_file_size`.
     */
    [[nodiscard]] std::string_view prepare_utf8_view(
        std::string_view raw_view,
        std::string& transcoded_storage,
        std::size_t max_file_size = MAX_TEXT_FILE_SIZE
    );

} // namespace lotm::core
