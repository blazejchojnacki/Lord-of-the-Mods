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

        [[nodiscard]] constexpr LineEnding resolve_dominant_line_ending(
            std::size_t crlf_count,
            std::size_t lf_only_count
        ) noexcept {
            return (crlf_count > 0 && crlf_count >= lf_only_count)
                ? LineEnding::CrLf
                : LineEnding::Lf;
        }

        [[nodiscard]] bool validate_utf8_and_count_newlines(
            std::string_view sv,
            std::size_t& crlf_count,
            std::size_t& lf_only_count
        ) noexcept {
            crlf_count = 0;
            lf_only_count = 0;
            std::size_t i = 0;
            const std::size_t len = sv.size();
            bool prev_was_cr = false;

            while (i < len) {
                const auto b0 = static_cast<unsigned char>(sv[i]);
                if (b0 <= 0x7F) {
                    if (b0 == '\n') {
                        if (prev_was_cr) {
                            ++crlf_count;
                        }
                        else {
                            ++lf_only_count;
                        }
                        prev_was_cr = false;
                    }
                    else {
                        prev_was_cr = (b0 == '\r');
                    }
                    ++i;
                }
                else {
                    prev_was_cr = false;
                    if (b0 >= 0xC2 && b0 <= 0xDF) {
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
            }
            return true;
        }

        [[nodiscard]] std::string cp1252_to_utf8_impl(
            std::string_view sv,
            std::size_t* crlf_out,
            std::size_t* lf_only_out
        ) {
            std::string out;
            out.reserve(sv.size() + (sv.size() / 4));

            std::size_t crlf_count = 0;
            std::size_t lf_only_count = 0;
            bool prev_was_cr = false;

            for (const char ch : sv) {
                const auto b = static_cast<unsigned char>(ch);
                if (b <= 0x7F) {
                    if (b == '\n') {
                        if (prev_was_cr) {
                            ++crlf_count;
                        }
                        else {
                            ++lf_only_count;
                        }
                        prev_was_cr = false;
                    }
                    else {
                        prev_was_cr = (b == '\r');
                    }
                    out.push_back(ch);
                }
                else {
                    prev_was_cr = false;
                    if (b >= 0xA0) {
                        out.push_back(static_cast<char>(0xC0 | (b >> 6)));
                        out.push_back(static_cast<char>(0x80 | (b & 0x3F)));
                    }
                    else {
                        append_utf8_codepoint(out, CP1252_80_9F_TABLE[b - 0x80]);
                    }
                }
            }

            if (crlf_out != nullptr) {
                *crlf_out = crlf_count;
            }
            if (lf_only_out != nullptr) {
                *lf_only_out = lf_only_count;
            }
            return out;
        }

        [[nodiscard]] std::string utf16_to_utf8_impl(
            std::string_view sv,
            bool big_endian,
            std::size_t* crlf_out,
            std::size_t* lf_only_out
        ) {
            std::string out;
            out.reserve(sv.size());

            std::size_t crlf_count = 0;
            std::size_t lf_only_count = 0;
            bool prev_was_cr = false;

            std::size_t i = 0;
            const std::size_t len = sv.size();
            while (i + 1 < len) {
                const std::uint16_t unit = read_u16(sv, i, big_endian);
                i += 2;

                if (unit >= 0xD800 && unit <= 0xDBFF) {
                    prev_was_cr = false;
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
                    prev_was_cr = false;
                    append_utf8_codepoint(out, 0xFFFDu);
                }
                else {
                    if (unit == '\n') {
                        if (prev_was_cr) {
                            ++crlf_count;
                        }
                        else {
                            ++lf_only_count;
                        }
                        prev_was_cr = false;
                    }
                    else {
                        prev_was_cr = (unit == '\r');
                    }
                    append_utf8_codepoint(out, unit);
                }
            }

            if (i < len) {
                append_utf8_codepoint(out, 0xFFFDu);
            }

            if (crlf_out != nullptr) {
                *crlf_out = crlf_count;
            }
            if (lf_only_out != nullptr) {
                *lf_only_out = lf_only_count;
            }
            return out;
        }

        [[nodiscard]] bool decode_next_utf8(
            std::string_view sv,
            std::size_t& pos,
            std::uint32_t& cp
        ) noexcept {
            const std::size_t len = sv.size();
            if (pos >= len) {
                return false;
            }
            const auto b0 = static_cast<unsigned char>(sv[pos]);
            if (b0 <= 0x7F) {
                cp = b0;
                ++pos;
                return true;
            }
            if (b0 >= 0xC2 && b0 <= 0xDF) {
                if (pos + 1 >= len) {
                    return false;
                }
                const auto b1 = static_cast<unsigned char>(sv[pos + 1]);
                if ((b1 & 0xC0) != 0x80) {
                    return false;
                }
                cp = ((static_cast<std::uint32_t>(b0 & 0x1F) << 6) |
                    static_cast<std::uint32_t>(b1 & 0x3F));
                pos += 2;
                return true;
            }
            if (b0 >= 0xE0 && b0 <= 0xEF) {
                if (pos + 2 >= len) {
                    return false;
                }
                const auto b1 = static_cast<unsigned char>(sv[pos + 1]);
                const auto b2 = static_cast<unsigned char>(sv[pos + 2]);
                if ((b0 == 0xE0 && (b1 < 0xA0 || b1 > 0xBF)) ||
                    (b0 == 0xED && (b1 < 0x80 || b1 > 0x9F)) ||
                    (b1 & 0xC0) != 0x80 ||
                    (b2 & 0xC0) != 0x80) {
                    return false;
                }
                cp = ((static_cast<std::uint32_t>(b0 & 0x0F) << 12) |
                    (static_cast<std::uint32_t>(b1 & 0x3F) << 6) |
                    static_cast<std::uint32_t>(b2 & 0x3F));
                pos += 3;
                return true;
            }
            if (b0 >= 0xF0 && b0 <= 0xF4) {
                if (pos + 3 >= len) {
                    return false;
                }
                const auto b1 = static_cast<unsigned char>(sv[pos + 1]);
                const auto b2 = static_cast<unsigned char>(sv[pos + 2]);
                const auto b3 = static_cast<unsigned char>(sv[pos + 3]);
                if ((b0 == 0xF0 && (b1 < 0x90 || b1 > 0xBF)) ||
                    (b0 == 0xF4 && (b1 < 0x80 || b1 > 0x8F)) ||
                    (b1 & 0xC0) != 0x80 ||
                    (b2 & 0xC0) != 0x80 ||
                    (b3 & 0xC0) != 0x80) {
                    return false;
                }
                cp = ((static_cast<std::uint32_t>(b0 & 0x07) << 18) |
                    (static_cast<std::uint32_t>(b1 & 0x3F) << 12) |
                    (static_cast<std::uint32_t>(b2 & 0x3F) << 6) |
                    static_cast<std::uint32_t>(b3 & 0x3F));
                pos += 4;
                return true;
            }
            return false;
        }

        [[nodiscard]] std::string format_codepoint_hex(std::uint32_t cp) {
            constexpr char HEX[] = "0123456789ABCDEF";
            std::string digits;
            std::uint32_t v = cp;
            do {
                digits.push_back(HEX[v & 0xFu]);
                v >>= 4;
            } while (v != 0);
            while (digits.size() < 4) {
                digits.push_back('0');
            }
            std::string out = "U+";
            for (auto it = digits.rbegin(); it != digits.rend(); ++it) {
                out.push_back(*it);
            }
            return out;
        }

        [[nodiscard]] std::string normalize_line_endings(
            std::string_view text,
            LineEnding target
        ) {
            std::string out;
            out.reserve(target == LineEnding::CrLf ? text.size() + (text.size() / 16) : text.size());
            const std::size_t len = text.size();
            for (std::size_t i = 0; i < len; ++i) {
                const char ch = text[i];
                if (ch == '\r' && i + 1 < len && text[i + 1] == '\n') {
                    if (target == LineEnding::CrLf) {
                        out.append("\r\n");
                    }
                    else {
                        out.push_back('\n');
                    }
                    ++i;
                }
                else if (ch == '\n' && target == LineEnding::CrLf) {
                    out.append("\r\n");
                }
                else {
                    out.push_back(ch);
                }
            }
            return out;
        }

        [[nodiscard]] bool encode_utf8_to_cp1252(
            std::string_view utf8,
            std::string& out,
            std::size_t& bad_offset,
            std::uint32_t& bad_cp,
            bool& invalid_utf8
        ) {
            out.clear();
            out.reserve(utf8.size());
            invalid_utf8 = false;

            std::size_t pos = 0;
            while (pos < utf8.size()) {
                const std::size_t cp_start = pos;
                std::uint32_t cp = 0;
                if (!decode_next_utf8(utf8, pos, cp)) {
                    bad_offset = cp_start;
                    invalid_utf8 = true;
                    return false;
                }
                if (cp <= 0x7F || (cp >= 0xA0 && cp <= 0xFF)) {
                    out.push_back(static_cast<char>(cp));
                    continue;
                }
                bool matched = false;
                if (cp > 0xFF) {
                    for (std::size_t idx = 0; idx < CP1252_80_9F_TABLE.size(); ++idx) {
                        if (CP1252_80_9F_TABLE[idx] == cp) {
                            out.push_back(static_cast<char>(0x80u + idx));
                            matched = true;
                            break;
                        }
                    }
                }
                if (!matched) {
                    bad_offset = cp_start;
                    bad_cp = cp;
                    return false;
                }
            }
            return true;
        }

        void append_u16(std::string& out, std::uint16_t unit, bool big_endian) {
            if (big_endian) {
                out.push_back(static_cast<char>((unit >> 8) & 0xFFu));
                out.push_back(static_cast<char>(unit & 0xFFu));
            }
            else {
                out.push_back(static_cast<char>(unit & 0xFFu));
                out.push_back(static_cast<char>((unit >> 8) & 0xFFu));
            }
        }

        [[nodiscard]] bool encode_utf8_to_utf16(
            std::string_view utf8,
            bool big_endian,
            bool with_bom,
            std::string& out,
            std::size_t& bad_offset
        ) {
            out.clear();
            out.reserve((with_bom ? 2u : 0u) + utf8.size() * 2u);
            if (with_bom) {
                if (big_endian) {
                    out.append("\xFE\xFF", 2);
                }
                else {
                    out.append("\xFF\xFE", 2);
                }
            }

            std::size_t pos = 0;
            while (pos < utf8.size()) {
                const std::size_t cp_start = pos;
                std::uint32_t cp = 0;
                if (!decode_next_utf8(utf8, pos, cp)) {
                    bad_offset = cp_start;
                    return false;
                }
                if (cp <= 0xFFFFu) {
                    append_u16(out, static_cast<std::uint16_t>(cp), big_endian);
                }
                else {
                    const std::uint32_t adjusted = cp - 0x10000u;
                    const auto high = static_cast<std::uint16_t>(0xD800u + (adjusted >> 10));
                    const auto low = static_cast<std::uint16_t>(0xDC00u + (adjusted & 0x3FFu));
                    append_u16(out, high, big_endian);
                    append_u16(out, low, big_endian);
                }
            }
            return true;
        }

    } // namespace

    std::optional<TextEncoding> parse_encoding_name(std::string_view name) noexcept {
        std::size_t start = 0;
        std::size_t end = name.size();
        while (start < end && (name[start] == ' ' || name[start] == '\t' ||
            name[start] == '\r' || name[start] == '\n')) {
            ++start;
        }
        while (end > start && (name[end - 1] == ' ' || name[end - 1] == '\t' ||
            name[end - 1] == '\r' || name[end - 1] == '\n')) {
            --end;
        }

        const std::size_t len = end - start;
        if (len == 0 || len > 12) {
            return std::nullopt;
        }

        std::array<char, 16> buf{};
        for (std::size_t i = 0; i < len; ++i) {
            const char ch = name[start + i];
            if (ch >= 'A' && ch <= 'Z') {
                buf[i] = static_cast<char>(ch + ('a' - 'A'));
            }
            else if (ch == '_') {
                buf[i] = '-';
            }
            else {
                buf[i] = ch;
            }
        }
        const std::string_view canonical{ buf.data(), len };

        if (canonical == "utf-8" || canonical == "utf8") {
            return TextEncoding::Utf8;
        }
        if (canonical == "utf-8-sig" || canonical == "utf8-sig" || canonical == "utf8sig") {
            return TextEncoding::Utf8Sig;
        }
        if (canonical == "cp1252" || canonical == "cp-1252" || canonical == "windows-1252" || canonical == "windows1252") {
            return TextEncoding::Cp1252;
        }
        if (canonical == "utf-16-le" || canonical == "utf-16le" || canonical == "utf16-le" || canonical == "utf16le") {
            return TextEncoding::Utf16Le;
        }
        if (canonical == "utf-16-be" || canonical == "utf-16be" || canonical == "utf16-be" || canonical == "utf16be") {
            return TextEncoding::Utf16Be;
        }
        return std::nullopt;
    }

    std::string cp1252_to_utf8(std::string_view sv) {
        return cp1252_to_utf8_impl(sv, nullptr, nullptr);
    }

    std::string utf16_to_utf8(std::string_view sv, bool big_endian) {
        return utf16_to_utf8_impl(sv, big_endian, nullptr, nullptr);
    }

    std::string_view prepare_utf8_view(
        std::string_view raw_view,
        std::string& transcoded_storage,
        std::size_t max_file_size,
        TextEncoding* detected_encoding,
        SourceTextMetadata* detected_metadata
    ) {
        if (raw_view.size() > max_file_size) {
            throw FileSizeLimitError(
                "Security abort: Buffer size (" + std::to_string(raw_view.size()) +
                ") exceeds maximum allowed size (" + std::to_string(max_file_size) + ")."
            );
        }

        SourceTextMetadata meta{};
        std::size_t crlf_count = 0;
        std::size_t lf_only_count = 0;
        std::string_view result_view;

        // UTF-8 BOM (EF BB BF)
        const std::string_view stripped = strip_utf8_bom(raw_view);
        if (stripped.size() != raw_view.size()) {
            meta.has_bom = true;
            if (validate_utf8_and_count_newlines(stripped, crlf_count, lf_only_count)) {
                meta.encoding = TextEncoding::Utf8Sig;
                result_view = stripped;
            }
            else {
                meta.encoding = TextEncoding::Cp1252;
                transcoded_storage = cp1252_to_utf8_impl(stripped, &crlf_count, &lf_only_count);
                result_view = transcoded_storage;
            }
        }
        else if (raw_view.size() >= 2 &&
            static_cast<unsigned char>(raw_view[0]) == 0xFF &&
            static_cast<unsigned char>(raw_view[1]) == 0xFE) {
            // UTF-16LE BOM (FF FE)
            meta.has_bom = true;
            meta.encoding = TextEncoding::Utf16Le;
            transcoded_storage = utf16_to_utf8_impl(raw_view.substr(2), false, &crlf_count, &lf_only_count);
            result_view = transcoded_storage;
        }
        else if (raw_view.size() >= 2 &&
            static_cast<unsigned char>(raw_view[0]) == 0xFE &&
            static_cast<unsigned char>(raw_view[1]) == 0xFF) {
            // UTF-16BE BOM (FE FF)
            meta.has_bom = true;
            meta.encoding = TextEncoding::Utf16Be;
            transcoded_storage = utf16_to_utf8_impl(raw_view.substr(2), true, &crlf_count, &lf_only_count);
            result_view = transcoded_storage;
        }
        else if (validate_utf8_and_count_newlines(raw_view, crlf_count, lf_only_count)) {
            meta.has_bom = false;
            meta.encoding = TextEncoding::Utf8;
            result_view = raw_view;
        }
        else {
            meta.has_bom = false;
            meta.encoding = TextEncoding::Cp1252;
            transcoded_storage = cp1252_to_utf8_impl(raw_view, &crlf_count, &lf_only_count);
            result_view = transcoded_storage;
        }

        meta.line_ending = resolve_dominant_line_ending(crlf_count, lf_only_count);
        meta.has_trailing_newline = !result_view.empty() && result_view.back() == '\n';

        if (detected_encoding != nullptr) {
            *detected_encoding = meta.encoding;
        }
        if (detected_metadata != nullptr) {
            *detected_metadata = meta;
        }
        return result_view;
    }

    EncodeResult encode_text(
        std::string_view utf8_text,
        const SourceTextMetadata& source_meta,
        std::optional<std::string_view> target_encoding,
        std::optional<LineEnding> target_line_ending,
        bool strict_encoding,
        std::string_view context_name,
        bool normalize_newlines
    ) {
        TextEncoding resolved_encoding = source_meta.encoding;
        if (target_encoding.has_value()) {
            const auto parsed = parse_encoding_name(*target_encoding);
            if (!parsed.has_value()) {
                throw EncodingError(
                    "Unsupported encoding '" + std::string{ *target_encoding } +
                    "' (supported: utf-8, utf-8-sig, cp1252, utf-16-le, utf-16-be)."
                );
            }
            resolved_encoding = *parsed;
        }
        else if (resolved_encoding == TextEncoding::Utf8 && source_meta.has_bom) {
            resolved_encoding = TextEncoding::Utf8Sig;
        }

        const LineEnding resolved_le = target_line_ending.value_or(source_meta.line_ending);
        std::string normalized = normalize_newlines
            ? normalize_line_endings(utf8_text, resolved_le)
            : std::string{ utf8_text };

        const std::string target_note = context_name.empty()
            ? std::string{}
            : (" for '" + std::string{ context_name } + "'");

        switch (resolved_encoding) {
        case TextEncoding::Utf8: {
            if (!is_valid_utf8(normalized)) {
                throw EncodingError("Cannot encode invalid UTF-8 text" + target_note + " using 'utf-8'.");
            }
            return EncodeResult{ std::move(normalized), "utf-8", false, std::nullopt };
        }
        case TextEncoding::Utf8Sig: {
            if (!is_valid_utf8(normalized)) {
                throw EncodingError("Cannot encode invalid UTF-8 text" + target_note + " using 'utf-8-sig'.");
            }
            std::string data;
            data.reserve(3 + normalized.size());
            data.append("\xEF\xBB\xBF", 3);
            data.append(normalized);
            return EncodeResult{ std::move(data), "utf-8-sig", false, std::nullopt };
        }
        case TextEncoding::Cp1252: {
            std::string encoded;
            std::size_t bad_offset = 0;
            std::uint32_t bad_cp = 0;
            bool invalid_utf8 = false;
            if (encode_utf8_to_cp1252(normalized, encoded, bad_offset, bad_cp, invalid_utf8)) {
                return EncodeResult{ std::move(encoded), "cp1252", false, std::nullopt };
            }
            if (invalid_utf8) {
                throw EncodingError(
                    "Cannot encode invalid UTF-8 text" + target_note +
                    " using 'cp1252' at byte offset " + std::to_string(bad_offset) + "."
                );
            }
            const std::string base_msg =
                "Cannot encode text" + target_note + " using 'cp1252' (unencodable character " +
                format_codepoint_hex(bad_cp) + " at byte offset " + std::to_string(bad_offset) + ")";
            if (strict_encoding) {
                throw EncodingError(base_msg + ".");
            }
            return EncodeResult{
                std::move(normalized),
                "utf-8",
                true,
                base_msg + "; falling back to 'utf-8'."
            };
        }
        case TextEncoding::Utf16Le:
        case TextEncoding::Utf16Be: {
            const bool big_endian = (resolved_encoding == TextEncoding::Utf16Be);
            std::string encoded;
            std::size_t bad_offset = 0;
            if (!encode_utf8_to_utf16(normalized, big_endian, true, encoded, bad_offset)) {
                throw EncodingError(
                    "Cannot encode invalid UTF-8 text" + target_note + " using '" +
                    std::string{ encoding_name(resolved_encoding) } + "' at byte offset " +
                    std::to_string(bad_offset) + "."
                );
            }
            return EncodeResult{
                std::move(encoded),
                std::string{ encoding_name(resolved_encoding) },
                false,
                std::nullopt
            };
        }
        }
        return EncodeResult{ std::move(normalized), "utf-8", false, std::nullopt };
    }

} // namespace lotm::core
