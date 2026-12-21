/**
 * @file include/core/encoding.hpp
 * @brief Text encoding detection, UTF-8/UTF-16 BOM decoding, and Windows-1252 transcoding utilities.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <core/sage_limits.hpp>

#include <cstddef>
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>

namespace lotm::core {

    /**
     * @brief Detected source character encoding for text configuration and localization files.
     */
    enum class TextEncoding : std::uint8_t {
        Utf8,
        Utf8Sig,
        Cp1252,
        Utf16Le,
        Utf16Be
    };

    /**
     * @brief Dominant line ending convention detected in or targeted for text files.
     */
    enum class LineEnding : std::uint8_t {
        Lf,
        CrLf
    };

    /**
     * @brief Source text encoding, BOM, line-ending, and trailing-newline metadata.
     */
    struct SourceTextMetadata {
        TextEncoding encoding{ TextEncoding::Utf8 };
        LineEnding line_ending{ LineEnding::Lf };
        bool has_bom{ false };
        bool has_trailing_newline{ true };

        [[nodiscard]] bool operator==(const SourceTextMetadata&) const = default;
    };

    /**
     * @brief Output of encoding serialized UTF-8 text into raw bytes with optional UTF-8 fallback metadata.
     */
    struct EncodeResult {
        std::string data{};
        std::string encoding{ "utf-8" };
        bool fell_back_to_utf8{ false };
        std::optional<std::string> warning{ std::nullopt };

        [[nodiscard]] bool operator==(const EncodeResult&) const = default;
    };

    /**
     * @brief Returns the canonical Python codec name corresponding to `encoding`.
     */
    [[nodiscard]] constexpr std::string_view encoding_name(TextEncoding encoding) noexcept {
        switch (encoding) {
        case TextEncoding::Utf8:
            return "utf-8";
        case TextEncoding::Utf8Sig:
            return "utf-8-sig";
        case TextEncoding::Cp1252:
            return "cp1252";
        case TextEncoding::Utf16Le:
            return "utf-16-le";
        case TextEncoding::Utf16Be:
            return "utf-16-be";
        }
        return "utf-8";
    }

    /**
     * @brief Returns the literal line-ending string ("\r\n" or "\n") for `ending`.
     */
    [[nodiscard]] constexpr std::string_view line_ending_str(LineEnding ending) noexcept {
        return ending == LineEnding::CrLf ? "\r\n" : "\n";
    }

    /**
     * @brief Parses a supported codec name (case-insensitive) into a TextEncoding enum value.
     */
    [[nodiscard]] std::optional<TextEncoding> parse_encoding_name(std::string_view name) noexcept;

    /**
     * @brief Parses a literal line ending ("\n" or "\r\n") into a LineEnding enum value.
     */
    [[nodiscard]] constexpr std::optional<LineEnding> parse_line_ending(std::string_view ending) noexcept {
        if (ending == "\n") {
            return LineEnding::Lf;
        }
        if (ending == "\r\n") {
            return LineEnding::CrLf;
        }
        return std::nullopt;
    }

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
     * @brief Transcodes a UTF-16LE or UTF-16BE byte view (without leading BOM) into UTF-8.
     */
    [[nodiscard]] std::string utf16_to_utf8(std::string_view sv, bool big_endian);

    /**
     * @brief Ensures a raw file or buffer view is valid UTF-8 within `max_file_size`,
     *        detecting UTF-8, UTF-8-SIG, UTF-16LE/BE (BOM), or legacy Windows-1252,
     *        along with dominant line ending, BOM presence, and trailing newline state.
     *
     * @throws FileSizeLimitError If `raw_view.size()` exceeds `max_file_size`.
     */
    [[nodiscard]] std::string_view prepare_utf8_view(
        std::string_view raw_view,
        std::string& transcoded_storage,
        std::size_t max_file_size = MAX_TEXT_FILE_SIZE,
        TextEncoding* detected_encoding = nullptr,
        SourceTextMetadata* detected_metadata = nullptr
    );

    /**
     * @brief Normalizes line endings in `utf8_text` and encodes into bytes using one of the 5 native codecs.
     *
     * Preserves `source_meta` encoding, BOM, and line ending when overrides are omitted.
     * Passing `target_encoding = "utf-8"` explicitly suppresses any source BOM.
     *
     * @throws EncodingError If `target_encoding` is unsupported, or if `strict_encoding` is true
     *                       and characters cannot be represented in the target codec.
     */
    [[nodiscard]] EncodeResult encode_text(
        std::string_view utf8_text,
        const SourceTextMetadata& source_meta = {},
        std::optional<std::string_view> target_encoding = std::nullopt,
        std::optional<LineEnding> target_line_ending = std::nullopt,
        bool strict_encoding = true,
        std::string_view context_name = "",
        bool normalize_newlines = true
    );

} // namespace lotm::core
