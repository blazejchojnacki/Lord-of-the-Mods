/**
 * @file include/core/text_utils.hpp
 * @brief Shared zero-copy line iteration, quote/URL-aware comment scanning, and serialization formatting helpers.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <core/string_utils.hpp>

#include <algorithm>
#include <cstddef>
#include <span>
#include <string>
#include <string_view>
#include <type_traits>

namespace lotm::core {

    /**
     * @brief Checks case-insensitively whether a token matches the SAGE block closing keyword ("End").
     */
    [[nodiscard]] constexpr bool is_end_keyword(std::string_view token) noexcept {
        return iequals_ascii(token, "end");
    }

    /**
     * @brief Collapses consecutive ASCII whitespace runs into single spaces and trims ends.
     */
    [[nodiscard]] inline std::string collapse_whitespace(std::string_view sv) {
        std::string result;
        result.reserve(sv.size());

        std::size_t pos = 0;
        const std::size_t len = sv.size();
        while (pos < len) {
            while (pos < len && is_ascii_space(sv[pos])) {
                ++pos;
            }
            if (pos >= len) {
                break;
            }
            const std::size_t start = pos;
            while (pos < len && !is_ascii_space(sv[pos])) {
                ++pos;
            }
            if (!result.empty()) {
                result.push_back(' ');
            }
            result.append(sv.substr(start, pos - start));
        }
        return result;
    }

    /**
     * @brief Finds the starting index of a comment (';' or '//') outside of double quotes
     *        while ignoring escaped quotes ('\"') and '//' immediately preceded by ':' (such as 'http://').
     */
    [[nodiscard]] constexpr std::size_t find_comment_start(std::string_view raw_line) noexcept {
        bool in_quotes = false;
        const std::size_t len = raw_line.size();

        for (std::size_t i = 0; i < len; ++i) {
            const char c = raw_line[i];
            if (c == '\\' && in_quotes && (i + 1) < len && raw_line[i + 1] == '"') {
                ++i;
                continue;
            }
            if (c == '"') {
                in_quotes = !in_quotes;
            }
            else if (!in_quotes) {
                if (c == ';') {
                    return i;
                }
                if (c == '/' && (i + 1) < len && raw_line[i + 1] == '/') {
                    if (i == 0 || raw_line[i - 1] != ':') {
                        return i;
                    }
                }
            }
        }
        return std::string_view::npos;
    }

    /**
     * @brief Iterates over lines in a contiguous buffer matching Python's `splitlines()` behavior without allocating line strings.
     */
    template <typename Callback>
    inline void for_each_line_view(std::string_view content, Callback&& callback) {
        std::size_t pos = 0;
        std::size_t line_num = 1;
        const std::size_t len = content.size();

        while (pos < len) {
            std::size_t idx = pos;
            while (idx < len && content[idx] != '\n' && content[idx] != '\r') {
                ++idx;
            }

            const std::string_view line = content.substr(pos, idx - pos);
            if constexpr (std::is_invocable_r_v<bool, Callback, std::string_view, std::size_t>) {
                if (!callback(line, line_num)) {
                    return;
                }
            }
            else {
                callback(line, line_num);
            }

            ++line_num;
            if (idx < len) {
                if (content[idx] == '\r' && (idx + 1) < len && content[idx + 1] == '\n') {
                    pos = idx + 2;
                }
                else {
                    pos = idx + 1;
                }
            }
            else {
                pos = len;
            }
        }
    }

    /**
     * @brief Joins a span of string_views into a single string separated by `sep`.
     */
    [[nodiscard]] inline std::string join_views(
        std::span<const std::string_view> tokens,
        std::string_view sep = " "
    ) {
        if (tokens.empty()) {
            return {};
        }
        std::size_t total_len = sep.size() * (tokens.size() - 1);
        for (const auto tok : tokens) {
            total_len += tok.size();
        }
        std::string result;
        result.reserve(total_len);
        for (std::size_t i = 0; i < tokens.size(); ++i) {
            if (i > 0) {
                result.append(sep);
            }
            result.append(tokens[i]);
        }
        return result;
    }

    /**
     * @brief Combines a code text segment and an optional inline comment with a single space.
     */
    [[nodiscard]] inline std::string combine_text_and_comment(
        std::string_view text,
        std::string_view comment
    ) {
        if (!text.empty() && !comment.empty()) {
            std::string combined;
            combined.reserve(text.size() + 1 + comment.size());
            combined.append(text);
            combined.push_back(' ');
            combined.append(comment);
            return combined;
        }
        if (!text.empty()) {
            return std::string{ text };
        }
        return std::string{ comment };
    }

    /**
     * @brief Appends `level` copies of `indent_unit` onto `out`.
     */
    inline void append_indent(std::string& out, int level, std::string_view indent_unit) {
        for (int i = 0; i < level; ++i) {
            out.append(indent_unit);
        }
    }

    /**
     * @brief Appends single-line or multi-line text onto `out` indented at `level` with trailing '\n'.
     */
    inline void append_indented_text(
        std::string& out,
        std::string_view text,
        int level,
        std::string_view indent_unit
    ) {
        const int safe_level = std::max(0, level);
        if (text.find('\n') != std::string_view::npos) {
            std::size_t pos = 0;
            while (pos <= text.size()) {
                const std::size_t next_nl = text.find('\n', pos);
                const std::string_view slice = (next_nl == std::string_view::npos)
                    ? text.substr(pos)
                    : text.substr(pos, next_nl - pos);

                append_indent(out, safe_level, indent_unit);
                out.append(lstrip_view(slice));
                out.push_back('\n');

                if (next_nl == std::string_view::npos) {
                    break;
                }
                pos = next_nl + 1;
            }
            return;
        }

        append_indent(out, safe_level, indent_unit);
        out.append(text);
        out.push_back('\n');
    }

    /**
     * @brief Normalizes a single SAGE comment line ('//' or ';') to canonical '; ' when requested.
     */
    [[nodiscard]] inline std::string format_single_comment(
        std::string_view raw,
        bool normalize_comments
    ) {
        if (!normalize_comments || raw.empty()) {
            return std::string{ raw };
        }

        const std::string_view trimmed = trim_view(raw);
        if (trimmed.empty()) {
            return {};
        }

        std::string_view body;
        if (trimmed.starts_with("//")) {
            body = lstrip_view(trimmed.substr(2));
        }
        else if (trimmed.starts_with(';')) {
            body = lstrip_view(trimmed.substr(1));
        }
        else {
            return std::string{ trimmed };
        }

        if (body.empty()) {
            return ";";
        }

        std::string out;
        out.reserve(2 + body.size());
        out.append("; ");
        out.append(body);
        return out;
    }

    /**
     * @brief Normalizes a single-line or multi-line comment block when `normalize_comments` is enabled.
     */
    [[nodiscard]] inline std::string format_comment_block(
        std::string_view raw,
        bool normalize_comments
    ) {
        if (!normalize_comments || raw.empty()) {
            return std::string{ raw };
        }
        if (raw.find('\n') == std::string_view::npos) {
            return format_single_comment(raw, true);
        }

        std::string result;
        result.reserve(raw.size() + 8);
        std::size_t pos = 0;
        while (pos <= raw.size()) {
            const std::size_t next_nl = raw.find('\n', pos);
            const std::string_view line = (next_nl == std::string_view::npos)
                ? raw.substr(pos)
                : raw.substr(pos, next_nl - pos);

            if (pos > 0) {
                result.push_back('\n');
            }
            result.append(format_single_comment(line, true));

            if (next_nl == std::string_view::npos) {
                break;
            }
            pos = next_nl + 1;
        }
        return result;
    }

    /**
     * @brief Collapses runs of 3+ consecutive newlines down to 2 newlines (a single blank line).
     */
    [[nodiscard]] inline std::string collapse_triple_newlines(std::string_view input) {
        std::string out;
        out.reserve(input.size());
        std::size_t consecutive_nl = 0;
        for (const char c : input) {
            if (c == '\n') {
                ++consecutive_nl;
                if (consecutive_nl <= 2) {
                    out.push_back(c);
                }
            }
            else {
                consecutive_nl = 0;
                out.push_back(c);
            }
        }
        return out;
    }

} // namespace lotm::core
