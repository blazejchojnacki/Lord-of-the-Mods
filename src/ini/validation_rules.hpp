/**
 * @file src/ini/validation_rules.hpp
 * @brief Single-source-of-truth validation predicates and diagnostic formatters shared by parser, validator, and repairer.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <core/string_utils.hpp>
#include "ini/ast.hpp"
#include "ini/diagnostics.hpp"
#include "ini/schema_rules.hpp"

#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>

namespace lotm::ini::detail {

    /**
     * @brief Classification of '=' usage on a ConstructLevel header.
     */
    enum class EqualsIssue : std::uint8_t {
        None,
        Missing,
        Unexpected
    };

    /**
     * @brief Evaluates canonical '=' usage for a ConstructLevel header.
     */
    [[nodiscard]] constexpr EqualsIssue check_equals_issue(
        std::string_view property,
        bool expects_equals,
        bool has_equals,
        std::size_t arg_count
    ) noexcept {
        if (!property.empty()) {
            return has_equals ? EqualsIssue::None : EqualsIssue::Missing;
        }
        if (expects_equals) {
            if (arg_count > 0 && !has_equals) {
                return EqualsIssue::Missing;
            }
            if (arg_count == 0 && has_equals) {
                return EqualsIssue::Unexpected;
            }
            return EqualsIssue::None;
        }
        return has_equals ? EqualsIssue::Unexpected : EqualsIssue::None;
    }

    /**
     * @brief Checks whether a block nesting depth violates MAX_INI_DEPTH.
     */
    [[nodiscard]] constexpr bool is_depth_exceeded(int depth) noexcept {
        return depth >= static_cast<int>(MAX_INI_DEPTH);
    }

    /**
     * @brief Returns the first whitespace-delimited token of `text`, or empty if blank.
     */
    [[nodiscard]] constexpr std::string_view first_whitespace_token(std::string_view text) noexcept {
        std::size_t pos = 0;
        const std::size_t len = text.size();
        while (pos < len && lotm::core::is_ascii_space(text[pos])) {
            ++pos;
        }
        const std::size_t start = pos;
        while (pos < len && !lotm::core::is_ascii_space(text[pos])) {
            ++pos;
        }
        return text.substr(start, pos - start);
    }

    /**
     * @brief Checks whether a StatementNode starts with a stray SAGE closing keyword ("End").
     */
    [[nodiscard]] constexpr bool is_stray_end_statement(const StatementNode& stmt) noexcept {
        return is_ini_end(first_whitespace_token(stmt.text));
    }

    /**
     * @brief Builds a delimiter specification query string preserving StructuredValue kind when `property` is non-empty.
     */
    [[nodiscard]] inline std::string make_delimiter_query(
        std::string_view property,
        std::string_view delimiter
    ) {
        if (property.empty()) {
            return std::string{ delimiter };
        }
        std::string query;
        query.reserve(delimiter.size() + 2);
        query.append("= ");
        query.append(delimiter);
        return query;
    }

    /**
     * @brief Formats a consistent location suffix (" at <file>:<line>").
     */
    [[nodiscard]] inline std::string format_location_suffix(
        std::string_view file_name,
        std::size_t line_num
    ) {
        std::string out = " at ";
        out.append(file_name.empty() ? std::string_view{ "<memory>" } : file_name);
        out.push_back(':');
        out.append(std::to_string(line_num));
        return out;
    }

    /**
     * @brief Formats the canonical depth-exceeded error message.
     */
    [[nodiscard]] inline std::string format_depth_exceeded_error(std::string_view file_name) {
        return "Security abort: Maximum INI depth (" + std::to_string(MAX_INI_DEPTH) +
            ") exceeded in " + std::string{ file_name.empty() ? std::string_view{ "<memory>" } : file_name } + ".";
    }

    /**
     * @brief Formats the canonical missing/unexpected '=' style warning message.
     */
    [[nodiscard]] inline std::string format_equals_warning(
        EqualsIssue issue,
        std::string_view property,
        std::string_view delimiter,
        std::string_view file_name,
        std::size_t line_num
    ) {
        if (issue == EqualsIssue::Missing) {
            if (!property.empty()) {
                return "Style warning: missing '=' after property '" + std::string{ property } +
                    "' for delimiter '" + std::string{ delimiter } + "'" +
                    format_location_suffix(file_name, line_num);
            }
            return "Style warning: missing '=' after delimiter '" + std::string{ delimiter } + "'" +
                format_location_suffix(file_name, line_num);
        }
        return "Style warning: unexpected '=' after delimiter '" + std::string{ delimiter } + "'" +
            format_location_suffix(file_name, line_num);
    }

    /**
     * @brief Formats the canonical header arity mismatch style warning message.
     */
    [[nodiscard]] inline std::string format_arity_warning(
        std::string_view delimiter,
        Arity expected_arity,
        std::size_t got_count,
        std::string_view file_name,
        std::size_t line_num
    ) {
        return "Style warning: arity mismatch for delimiter '" + std::string{ delimiter } +
            "' (expected " + std::string{ arity_label(expected_arity) } +
            ", got " + std::to_string(got_count) + ")" +
            format_location_suffix(file_name, line_num);
    }

} // namespace lotm::ini::detail
