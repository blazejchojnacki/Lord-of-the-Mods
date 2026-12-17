/**
 * @file include/lua/ast.hpp
 * @brief Lightweight structural Lua AST, symbol records, mutable LuaDocument, and iterative parser API.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <core/encoding.hpp>
#include <lua/dialect.hpp>
#include <lua/exceptions.hpp>
#include <lua/lexer.hpp>
#include <lua/options.hpp>

#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace lotm::lua {

    /**
     * @brief Captured string literal argument inside a Lua function call.
     */
    struct LuaStringArg {
        std::size_t arg_index{ 0 };
        std::string value{};
        std::size_t line{ 0 };
        std::size_t column{ 0 };
        std::size_t byte_offset{ 0 };
        std::size_t byte_length{ 0 };
        StringStyle style{ StringStyle::DoubleQuote };

        [[nodiscard]] bool operator==(const LuaStringArg&) const = default;
    };

    /**
     * @brief Extracted function call site with argument count and string literal arguments.
     */
    struct LuaCallSite {
        std::string callee{};
        std::vector<LuaStringArg> string_args{};
        std::size_t arg_count{ 0 };
        std::size_t line{ 0 };
        std::size_t column{ 0 };
        std::size_t byte_offset{ 0 };
        std::size_t byte_length{ 0 };

        [[nodiscard]] bool operator==(const LuaCallSite&) const = default;
    };

    /**
     * @brief Extracted Lua function declaration metadata.
     */
    struct LuaFunctionInfo {
        std::string name{};
        std::vector<std::string> params{};
        bool is_local{ false };
        bool is_vararg{ false };
        std::size_t start_line{ 0 };
        std::size_t end_line{ 0 };

        [[nodiscard]] bool operator==(const LuaFunctionInfo&) const = default;
    };

    /**
     * @brief Extracted local variable, parameter, or loop-variable declaration.
     */
    struct LuaLocalInfo {
        std::string name{};
        std::size_t line{ 0 };
        std::size_t column{ 0 };
        std::size_t scope_depth{ 0 };
        bool is_param{ false };

        [[nodiscard]] bool operator==(const LuaLocalInfo&) const = default;
    };

    /**
     * @brief Parsed structural representation of a standalone .lua file or embedded BeginScript block.
     *
     * Retains the script's UTF-8 source text and detected source encoding alongside extracted
     * functions, call sites, locals, globals, and diagnostics so callers (such as ArchiveEditor)
     * can inspect, mutate, clone, and serialize Lua documents cleanly.
     */
    struct LuaDocument {
        std::string name{};
        std::string source{};
        std::string source_encoding{ "utf-8" };
        lotm::core::LineEnding source_line_ending{ lotm::core::LineEnding::Lf };
        bool has_bom{ false };
        bool has_trailing_newline{ true };
        LuaDialectId dialect{ DEFAULT_LUA_DIALECT };
        bool allow_ini_comments{ false };
        std::vector<LuaFunctionInfo> functions{};
        std::vector<LuaCallSite> calls{};
        std::vector<LuaLocalInfo> locals{};
        std::vector<std::string> globals{};
        std::vector<LuaDiagnostic> diagnostics{};

        [[nodiscard]] bool has_errors() const noexcept {
            for (const auto& diag : diagnostics) {
                if (diag.severity == DiagnosticSeverity::Error) {
                    return true;
                }
            }
            return false;
        }

        [[nodiscard]] LuaDocument clone() const {
            return *this;
        }

        /**
         * @brief Replaces `source` and re-extracts structural metadata and diagnostics.
         */
        void set_source(std::string new_source, bool strict = false);

        /**
         * @brief Re-parses the current `source` to refresh functions, calls, locals, globals, and diagnostics.
         */
        void reparse(bool strict = false);

        /**
         * @brief Returns `source` verbatim when `options` is omitted, or formats using `options`.
         */
        [[nodiscard]] std::string print(const std::optional<LuaFormatOptions>& options = std::nullopt) const;

        /**
         * @brief Serializes and encodes the Lua document into raw bytes preserving source encoding, BOM, and line endings.
         */
        [[nodiscard]] lotm::core::EncodeResult to_bytes(
            const std::optional<LuaFormatOptions>& options = std::nullopt,
            std::optional<std::string_view> encoding = std::nullopt,
            std::optional<lotm::core::LineEnding> line_ending = std::nullopt,
            bool strict_encoding = true,
            bool preserve_trailing_newline = true
        ) const;

        [[nodiscard]] bool operator==(const LuaDocument&) const = default;
    };

    /**
     * @brief Iterative zero-copy parser for SAGE Lua files, memory buffers, and inline scripts.
     */
    class LuaParser {
    public:
        [[nodiscard]] static LuaDocument parse_file(
            std::string_view file_path,
            bool strict = false,
            std::optional<std::string_view> file_content = std::nullopt,
            bool allow_ini_comments = false,
            LuaDialectId dialect = DEFAULT_LUA_DIALECT,
            std::optional<std::size_t> max_bytes = std::nullopt
        );

        [[nodiscard]] static LuaDocument parse_buffer(
            std::string_view file_path,
            std::span<const std::uint8_t> buffer,
            bool strict = false,
            bool allow_ini_comments = false,
            LuaDialectId dialect = DEFAULT_LUA_DIALECT,
            std::optional<std::size_t> max_bytes = std::nullopt
        );

        [[nodiscard]] static LuaDocument parse_string(
            std::string_view source,
            std::string_view source_name = "<script>",
            bool strict = false,
            bool allow_ini_comments = true,
            LuaDialectId dialect = DEFAULT_LUA_DIALECT
        );
    };

    /**
     * @brief Validates Lua lexical, structural, and dialect-compatibility rules without throwing on syntax errors.
     */
    [[nodiscard]] std::vector<LuaDiagnostic> validate_lua(
        std::string_view source,
        bool allow_ini_comments = false,
        LuaDialectId dialect = DEFAULT_LUA_DIALECT
    );

} // namespace lotm::lua
