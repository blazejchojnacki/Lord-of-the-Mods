/**
 * @file include/lua/formatter.hpp
 * @brief Deterministic idempotent Lua formatter, release minifier, and byte-offset refactoring APIs.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <lua/dialect.hpp>
#include <lua/options.hpp>

#include <cstddef>
#include <span>
#include <string>
#include <string_view>

namespace lotm::lua {

    /**
     * @brief Formats a Lua script deterministically and idempotently according to `options`.
     *
     * Never throws on lexical, structural, or dialect-compatibility errors: instead sets
     * `LuaFormatResult::had_errors = true`, populates `diagnostics`, and falls back
     * non-destructively to raw lines indented at `base_indent_level`.
     */
    [[nodiscard]] LuaFormatResult format_lua(
        std::string_view source,
        const LuaFormatOptions& options = {},
        std::size_t base_indent_level = 0
    );

    /**
     * @brief Strips comments and non-semantic whitespace for compact release archive packing.
     *
     * @throws LuaSecurityError If `source` exceeds `MAX_LUA_SCRIPT_SIZE` or `MAX_LUA_DEPTH`.
     * @throws LuaParseError If `source` contains lexical, structural, or dialect-compatibility errors.
     */
    [[nodiscard]] std::string minify_lua(
        std::string_view source,
        bool allow_ini_comments = false,
        LuaDialectId dialect = DEFAULT_LUA_DIALECT
    );

    /**
     * @brief Replaces matching string literal arguments passed to any function in `function_names`
     *        using exact lexer byte offsets while preserving quote style, comments, and unrelated strings.
     */
    [[nodiscard]] std::string rename_string_argument(
        std::string_view source,
        std::span<const std::string_view> function_names,
        std::string_view old_value,
        std::string_view new_value,
        bool allow_ini_comments = false,
        LuaDialectId dialect = DEFAULT_LUA_DIALECT,
        std::size_t* replacements_out = nullptr
    );

    /**
     * @brief Renames identifier symbol tokens (`old_name` -> `new_name`) using exact lexer byte offsets
     *        without modifying keywords, comments, string literals, or `.field` / `:method` member names.
     *
     * @throws LuaParseError If `old_name` or `new_name` is not a valid non-keyword identifier in `dialect`.
     */
    [[nodiscard]] std::string rename_symbol(
        std::string_view source,
        std::string_view old_name,
        std::string_view new_name,
        bool allow_ini_comments = false,
        LuaDialectId dialect = DEFAULT_LUA_DIALECT,
        std::size_t* replacements_out = nullptr
    );

} // namespace lotm::lua

