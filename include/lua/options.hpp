/**
 * @file include/lua/options.hpp
 * @brief Formatting options, diagnostic records, result structs, and security limits for lotm::lua.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <lua/dialect.hpp>

#include <core/sage_limits.hpp>

#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace lotm::lua {

    inline constexpr std::string_view LEVEL_INDENT = "    ";
    inline constexpr std::size_t MAX_LUA_DEPTH = 32;
    inline constexpr std::size_t MAX_LUA_SCRIPT_SIZE = lotm::core::MAX_TEXT_FILE_SIZE;

    // Lexical and structural error diagnostic codes
    inline constexpr std::string_view DIAG_UNTERMINATED_STRING = "unterminated-string";
    inline constexpr std::string_view DIAG_UNTERMINATED_COMMENT = "unterminated-comment";
    inline constexpr std::string_view DIAG_INVALID_NUMBER = "invalid-number";
    inline constexpr std::string_view DIAG_ILLEGAL_CHAR = "illegal-character";
    inline constexpr std::string_view DIAG_UNCLOSED_BLOCK = "unclosed-block";
    inline constexpr std::string_view DIAG_UNEXPECTED_CLOSER = "unexpected-closer";
    inline constexpr std::string_view DIAG_MISSING_THEN = "missing-then";
    inline constexpr std::string_view DIAG_MISSING_DO = "missing-do";
    inline constexpr std::string_view DIAG_MISSING_PARAMS = "missing-params";
    inline constexpr std::string_view DIAG_INVALID_VARARG = "invalid-vararg";
    inline constexpr std::string_view DIAG_UNMATCHED_GROUPING = "unmatched-grouping";
    inline constexpr std::string_view DIAG_EMPTY_CONDITION = "empty-condition";
    inline constexpr std::string_view DIAG_DEPTH_EXCEEDED = "depth-exceeded";
    inline constexpr std::string_view DIAG_SIZE_EXCEEDED = "size-exceeded";

    // Strict dialect compatibility error diagnostic codes
    inline constexpr std::string_view DIAG_COMPAT_BLOCK_COMMENT = "compat-block-comment";
    inline constexpr std::string_view DIAG_COMPAT_LONG_BRACKET = "compat-long-bracket";
    inline constexpr std::string_view DIAG_COMPAT_LENGTH_OP = "compat-length-operator";
    inline constexpr std::string_view DIAG_COMPAT_MODULO_OP = "compat-modulo-operator";
    inline constexpr std::string_view DIAG_COMPAT_VARARG_EXPR = "compat-vararg-expression";
    inline constexpr std::string_view DIAG_COMPAT_GENERIC_FOR = "compat-generic-for";
    inline constexpr std::string_view DIAG_COMPAT_TABLE_FOR = "compat-table-for";
    inline constexpr std::string_view DIAG_COMPAT_UPVALUE_PERCENT = "compat-upvalue-percent";
    inline constexpr std::string_view DIAG_COMPAT_LOCAL_FUNCTION = "compat-local-function";
    inline constexpr std::string_view DIAG_COMPAT_HEX_LITERAL = "compat-hex-literal";
    inline constexpr std::string_view DIAG_COMPAT_FLOOR_DIV = "compat-floor-division";
    inline constexpr std::string_view DIAG_COMPAT_GOTO = "compat-goto";
    inline constexpr std::string_view DIAG_COMPAT_C_OPERATOR = "compat-c-operator";

    // Static linting and SAGE API warning diagnostic codes
    inline constexpr std::string_view DIAG_SAGE_API_ARITY = "sage-api-arity";
    inline constexpr std::string_view DIAG_SAGE_API_ARG_TYPE = "sage-api-arg-type";
    inline constexpr std::string_view DIAG_UNUSED_LOCAL = "unused-local";
    inline constexpr std::string_view DIAG_SHADOWED_LOCAL = "shadowed-local";
    inline constexpr std::string_view DIAG_UNREACHABLE_CODE = "unreachable-code";
    inline constexpr std::string_view DIAG_UNKNOWN_GLOBAL = "unknown-global";

    /**
     * @brief Severity level for a Lua validation, compatibility, or linting diagnostic.
     */
    enum class DiagnosticSeverity : std::uint8_t {
        Error,
        Warning
    };

    /**
     * @brief Returns the canonical lowercase label for a DiagnosticSeverity value.
     */
    [[nodiscard]] constexpr std::string_view diagnostic_severity_label(DiagnosticSeverity severity) noexcept {
        switch (severity) {
        case DiagnosticSeverity::Error:
            return "error";
        case DiagnosticSeverity::Warning:
            return "warning";
        }
        return "error";
    }

    /**
     * @brief Structured diagnostic record with 1-based line and column coordinates.
     */
    struct LuaDiagnostic {
        std::string message{};
        DiagnosticSeverity severity{ DiagnosticSeverity::Error };
        std::size_t line{ 0 };
        std::size_t column{ 0 };
        std::string code{};

        [[nodiscard]] bool operator==(const LuaDiagnostic&) const = default;
    };

    /**
     * @brief Configurable formatting rules for SAGE Lua script serialisation.
     */
    struct LuaFormatOptions {
        std::string indent{ LEVEL_INDENT };
        bool expand_single_line_blocks{ true };
        bool normalize_operator_spacing{ true };
        bool normalize_comments{ false };
        bool coalesce_blank_lines{ false };
        bool allow_ini_comments{ false };
        LuaDialectId dialect{ DEFAULT_LUA_DIALECT };

        /**
         * @brief Returns a preset enabling all Lua style normalisation rules.
         */
        [[nodiscard]] static LuaFormatOptions canonical(
            std::string indent_unit = std::string{ LEVEL_INDENT },
            bool allow_ini = false,
            LuaDialectId target_dialect = DEFAULT_LUA_DIALECT
        ) {
            return LuaFormatOptions{
                std::move(indent_unit),
                true,
                true,
                true,
                true,
                allow_ini,
                target_dialect
            };
        }

        [[nodiscard]] bool operator==(const LuaFormatOptions&) const = default;
    };

    /**
     * @brief Output of deterministic Lua formatting including non-destructive error fallback status.
     */
    struct LuaFormatResult {
        std::string formatted_text{};
        std::vector<LuaDiagnostic> diagnostics{};
        bool had_errors{ false };

        [[nodiscard]] bool operator==(const LuaFormatResult&) const = default;
    };

} // namespace lotm::lua
