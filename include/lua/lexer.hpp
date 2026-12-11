/**
 * @file include/lua/lexer.hpp
 * @brief Zero-copy dialect-aware Lua and SAGE INI-comment lexer with exact byte-offset tracking.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <lua/dialect.hpp>
#include <lua/options.hpp>

#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>
#include <vector>

namespace lotm::lua {

    /**
     * @brief Lexical category for a token produced by lex_lua().
     */
    enum class TokenKind : std::uint8_t {
        Newline,
        Identifier,
        Keyword,
        Number,
        String,
        Operator,
        Punctuation,
        Comment,
        Unknown,
        EndOfFile
    };

    /**
     * @brief Sub-classification for Comment tokens.
     */
    enum class CommentStyle : std::uint8_t {
        None,
        LuaLine,
        LuaBlock,
        IniSemicolon,
        IniSlash
    };

    /**
     * @brief Sub-classification for String literal tokens.
     */
    enum class StringStyle : std::uint8_t {
        None,
        DoubleQuote,
        SingleQuote,
        LongBracket,
        EqLongBracket
    };

    /**
     * @brief Non-owning zero-copy token sliced directly from UTF-8 source text.
     */
    struct LuaToken {
        TokenKind kind{ TokenKind::EndOfFile };
        std::string_view text{};
        std::size_t line{ 1 };
        std::size_t column{ 1 };
        std::size_t byte_offset{ 0 };
        std::size_t byte_length{ 0 };
        CommentStyle comment_style{ CommentStyle::None };
        StringStyle string_style{ StringStyle::None };
        bool is_compat_error{ false };

        [[nodiscard]] bool is_keyword(std::string_view kw) const noexcept {
            return kind == TokenKind::Keyword && text == kw;
        }

        [[nodiscard]] bool is_operator(std::string_view op) const noexcept {
            return kind == TokenKind::Operator && text == op;
        }

        [[nodiscard]] bool is_punctuation(std::string_view punct) const noexcept {
            return kind == TokenKind::Punctuation && text == punct;
        }

        [[nodiscard]] bool is_significant() const noexcept {
            return kind != TokenKind::Newline &&
                kind != TokenKind::Comment &&
                kind != TokenKind::EndOfFile;
        }
    };

    /**
     * @brief Result of lexing a Lua source buffer, including lexical and dialect diagnostics.
     */
    struct LexResult {
        std::vector<LuaToken> tokens{};
        std::vector<LuaDiagnostic> diagnostics{};
    };

    /**
     * @brief Tokenizes a UTF-8 Lua buffer zero-copy according to the active dialect profile.
     */
    [[nodiscard]] LexResult lex_lua(
        std::string_view source,
        bool allow_ini_comments = false,
        LuaDialectId dialect = DEFAULT_LUA_DIALECT
    );

    /**
     * @brief Decodes a raw Lua string literal token into its unquoted string value.
     */
    [[nodiscard]] std::string unquote_lua_string(std::string_view raw, StringStyle style);

    /**
     * @brief Re-quotes a replacement string preserving the original Lua literal delimiter style.
     */
    [[nodiscard]] std::string quote_lua_string_like(std::string_view value, std::string_view original_raw, StringStyle style);

} // namespace lotm::lua

