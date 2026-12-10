/**
 * @file include/ini/lexer.hpp
 * @brief Zero-copy std::string_view line tokenizer and buffer line iterator for lotm::ini.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <core/string_utils.hpp>
#include <core/text_utils.hpp>

#include <cstddef>
#include <string>
#include <string_view>
#include <vector>

namespace lotm::ini {

    /**
     * @brief Zero-copy tokenized representation of a single line from the shared lexer.
     *
     * All token vectors hold non-owning `std::string_view` slices into the source line buffer
     * (or static `"="` / `":"` literals), avoiding per-token heap allocations and separator mutations.
     */
    struct LexedLine {
        std::string_view code_view{};
        std::vector<std::string_view> words{};
        std::vector<std::string_view> words_signs{};
        std::vector<std::string_view> line_tokens{};
        std::string comment{};
    };

    namespace detail {

        using lotm::core::lstrip_view;
        using lotm::core::rstrip_view;
        using lotm::core::trim_view;
        using lotm::core::iequals_ascii;
        using lotm::core::collapse_whitespace;
        using lotm::core::find_comment_start;

        [[nodiscard]] constexpr bool is_lex_space(char c) noexcept {
            return lotm::core::is_ascii_space(c);
        }

    } // namespace detail

    using lotm::core::for_each_line_view;

    /**
     * @brief Populates an existing LexedLine from a raw line view, reusing vector capacities across lines.
     */
    inline void lex_line_into(std::string_view raw_line, LexedLine& out) {
        out.code_view = {};
        out.words.clear();
        out.words_signs.clear();
        out.line_tokens.clear();
        out.comment.clear();

        const std::size_t comment_index = detail::find_comment_start(raw_line);

        std::string_view code_part = raw_line;
        if (comment_index != std::string_view::npos) {
            code_part = raw_line.substr(0, comment_index);
            out.comment = detail::collapse_whitespace(raw_line.substr(comment_index));
        }
        out.code_view = code_part;

        const std::size_t len = code_part.size();

        // Populate words_signs (whitespace-delimited slices)
        {
            std::size_t pos = 0;
            while (pos < len) {
                while (pos < len && detail::is_lex_space(code_part[pos])) {
                    ++pos;
                }
                if (pos >= len) {
                    break;
                }
                const std::size_t start = pos;
                while (pos < len && !detail::is_lex_space(code_part[pos])) {
                    ++pos;
                }
                out.words_signs.push_back(code_part.substr(start, pos - start));
            }
        }

        // Populate words and line_tokens in a single zero-copy pass without mutating '=' or ':'
        {
            std::size_t pos = 0;
            while (pos < len) {
                while (pos < len && detail::is_lex_space(code_part[pos])) {
                    ++pos;
                }
                if (pos >= len) {
                    break;
                }

                if (code_part[pos] == '=') {
                    out.line_tokens.push_back("=");
                    ++pos;
                }
                else if (code_part[pos] == ':') {
                    out.line_tokens.push_back(":");
                    ++pos;
                }
                else {
                    const std::size_t start = pos;
                    while (pos < len && !detail::is_lex_space(code_part[pos]) &&
                        code_part[pos] != '=' && code_part[pos] != ':') {
                        ++pos;
                    }
                    const std::string_view token = code_part.substr(start, pos - start);
                    out.words.push_back(token);
                    out.line_tokens.push_back(token);
                }
            }
        }
    }

    /**
     * @brief Tokenizes a single line into a LexedLine structure using zero-copy string_view slices.
     */
    [[nodiscard]] inline LexedLine lex_line(std::string_view raw_line) {
        LexedLine result;
        lex_line_into(raw_line, result);
        return result;
    }

    /**
     * @brief Splits a header argument tail into zero-copy tokens, keeping double-quoted strings intact.
     *
     * Quoted literals (e.g. `"Courier New"`) and escaped quotes (`\"`) remain intact as a single
     * token with surrounding quotes preserved for lossless roundtrip serialization.
     */
    inline void extract_header_args_into(
        std::string_view tail,
        std::vector<std::string_view>& out
    ) {
        out.clear();
        const std::size_t len = tail.size();
        std::size_t pos = 0;

        while (pos < len) {
            while (pos < len && detail::is_lex_space(tail[pos])) {
                ++pos;
            }
            if (pos >= len) {
                break;
            }

            const std::size_t start = pos;
            bool in_quotes = false;
            while (pos < len) {
                const char c = tail[pos];
                if (in_quotes) {
                    if (c == '\\' && (pos + 1) < len && tail[pos + 1] == '"') {
                        pos += 2;
                        continue;
                    }
                    if (c == '"') {
                        in_quotes = false;
                    }
                    ++pos;
                }
                else {
                    if (detail::is_lex_space(c)) {
                        break;
                    }
                    if (c == '"') {
                        in_quotes = true;
                    }
                    ++pos;
                }
            }
            out.push_back(tail.substr(start, pos - start));
        }
    }

    /**
     * @brief Convenience overload returning quote-aware zero-copy header argument slices.
     */
    [[nodiscard]] inline std::vector<std::string_view> extract_header_args(std::string_view tail) {
        std::vector<std::string_view> result;
        extract_header_args_into(tail, result);
        return result;
    }

} // namespace lotm::ini
