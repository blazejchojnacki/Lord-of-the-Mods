/**
 * @file include/ini/diagnostics.hpp
 * @brief Structured AST validation and repair diagnostic types for SAGE .ini and .inc files.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>

namespace lotm::ini {

    inline constexpr std::string_view DIAG_UNCLOSED_BLOCK = "unclosed-block";
    inline constexpr std::string_view DIAG_STRAY_END = "stray-end";
    inline constexpr std::string_view DIAG_DEPTH_EXCEEDED = "depth-exceeded";
    inline constexpr std::string_view DIAG_BOUNDS_EXCEEDED = "bounds-exceeded";
    inline constexpr std::string_view DIAG_INVALID_NESTING = "invalid-nesting";
    inline constexpr std::string_view DIAG_MISSING_EQUALS = "missing-equals";
    inline constexpr std::string_view DIAG_UNEXPECTED_EQUALS = "unexpected-equals";
    inline constexpr std::string_view DIAG_ARITY_MISMATCH = "arity-mismatch";
    inline constexpr std::string_view DIAG_LUA_PREFIX = "lua-";

    /**
     * @brief Severity level for an INI AST validation or repair diagnostic.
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
     * @brief Structured diagnostic produced by ConstructFile::validate() or ConstructFile::repair().
     */
    struct IniDiagnostic {
        std::string message{};
        DiagnosticSeverity severity{ DiagnosticSeverity::Error };
        std::size_t line{ 0 };
        std::size_t column{ 0 };
        std::string code{};

        [[nodiscard]] bool operator==(const IniDiagnostic&) const = default;
    };

} // namespace lotm::ini
