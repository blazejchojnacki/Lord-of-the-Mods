/**
 * @file src/lua/lexer.cpp
 * @brief Implementation of the zero-copy dialect-aware Lua and SAGE INI-comment lexer.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <lua/lexer.hpp>

#include <core/string_utils.hpp>

#include <cstddef>
#include <optional>
#include <string>
#include <string_view>

namespace lotm::lua {

    namespace {

        using lotm::core::is_ascii_alpha;
        using lotm::core::is_ascii_digit;

        [[nodiscard]] constexpr bool is_ident_start(char c) noexcept {
            return is_ascii_alpha(c) || c == '_';
        }

        [[nodiscard]] constexpr bool is_ident_char(char c) noexcept {
            return is_ascii_alpha(c) || is_ascii_digit(c) || c == '_';
        }

        [[nodiscard]] constexpr bool is_hex_digit(char c) noexcept {
            return is_ascii_digit(c) ||
                (c >= 'a' && c <= 'f') ||
                (c >= 'A' && c <= 'F');
        }

        [[nodiscard]] constexpr bool is_horizontal_space(char c) noexcept {
            return c == ' ' || c == '\t' || c == '\v' || c == '\f';
        }

        [[nodiscard]] std::optional<std::size_t> match_long_bracket_open(
            std::string_view source,
            std::size_t pos
        ) noexcept {
            const std::size_t len = source.size();
            if (pos + 1 >= len || source[pos] != '[') {
                return std::nullopt;
            }
            std::size_t eq_count = 0;
            std::size_t cursor = pos + 1;
            while (cursor < len && source[cursor] == '=') {
                ++eq_count;
                ++cursor;
            }
            if (cursor < len && source[cursor] == '[') {
                return eq_count;
            }
            return std::nullopt;
        }

        [[nodiscard]] bool match_long_bracket_close(
            std::string_view source,
            std::size_t pos,
            std::size_t eq_count
        ) noexcept {
            const std::size_t len = source.size();
            if (pos + eq_count + 1 >= len || source[pos] != ']') {
                return false;
            }
            for (std::size_t i = 0; i < eq_count; ++i) {
                if (source[pos + 1 + i] != '=') {
                    return false;
                }
            }
            return source[pos + 1 + eq_count] == ']';
        }

        struct LongBracketScan {
            std::size_t end_pos{ 0 };
            bool terminated{ false };
        };

        [[nodiscard]] LongBracketScan scan_long_bracket_body(
            std::string_view source,
            std::size_t open_pos,
            std::size_t eq_count,
            bool allow_nested,
            std::size_t& line,
            std::size_t& col
        ) noexcept {
            const std::size_t len = source.size();
            const std::size_t delim_len = eq_count + 2;
            std::size_t pos = open_pos + delim_len;
            col += delim_len;

            std::size_t depth = 1;
            while (pos < len) {
                if (allow_nested && eq_count == 0 &&
                    pos + 1 < len && source[pos] == '[' && source[pos + 1] == '[') {
                    ++depth;
                    pos += 2;
                    col += 2;
                    continue;
                }
                if (match_long_bracket_close(source, pos, eq_count)) {
                    pos += delim_len;
                    col += delim_len;
                    --depth;
                    if (depth == 0) {
                        return LongBracketScan{ pos, true };
                    }
                    continue;
                }

                const char c = source[pos];
                if (c == '\r') {
                    if (pos + 1 < len && source[pos + 1] == '\n') {
                        pos += 2;
                    }
                    else {
                        ++pos;
                    }
                    ++line;
                    col = 1;
                }
                else if (c == '\n') {
                    ++pos;
                    ++line;
                    col = 1;
                }
                else {
                    ++pos;
                    ++col;
                }
            }

            return LongBracketScan{ pos, false };
        }

        [[nodiscard]] std::size_t scan_to_line_end(
            std::string_view source,
            std::size_t pos,
            std::size_t& col
        ) noexcept {
            const std::size_t len = source.size();
            while (pos < len && source[pos] != '\r' && source[pos] != '\n') {
                ++pos;
                ++col;
            }
            return pos;
        }

        [[nodiscard]] bool is_safe_for_long_bracket(
            std::string_view value,
            std::size_t eq_count
        ) {
            if (!value.empty() && (value.front() == '\n' || value.front() == '\r')) {
                return false;
            }
            std::string close_delim = "]";
            close_delim.append(eq_count, '=');
            close_delim.push_back(']');
            // Check concatenated boundary to reject both embedded `]]` and trailing `]` / `]=*` suffixes
            std::string probe;
            probe.reserve(value.size() + close_delim.size());
            probe.append(value);
            probe.append(close_delim);
            if (probe.find(close_delim) != value.size()) {
                return false;
            }
            if (eq_count == 0 && value.find("[[") != std::string_view::npos) {
                return false;
            }
            return true;
        }

    } // namespace

    LexResult lex_lua(
        std::string_view source,
        bool allow_ini_comments,
        LuaDialectId dialect
    ) {
        const LuaDialectProfile& profile = get_dialect_profile(dialect);
        LexResult result;
        result.tokens.reserve(source.size() / 4 + 8);

        const std::size_t len = source.size();
        std::size_t pos = 0;
        std::size_t line = 1;
        std::size_t col = 1;

        while (pos < len) {
            const char c = source[pos];

            if (is_horizontal_space(c)) {
                ++pos;
                ++col;
                continue;
            }

            if (c == '\r' || c == '\n') {
                const std::size_t start = pos;
                const std::size_t start_line = line;
                const std::size_t start_col = col;
                if (c == '\r' && pos + 1 < len && source[pos + 1] == '\n') {
                    pos += 2;
                }
                else {
                    ++pos;
                }
                result.tokens.push_back(LuaToken{
                    TokenKind::Newline,
                    source.substr(start, pos - start),
                    start_line,
                    start_col,
                    start,
                    pos - start,
                    CommentStyle::None,
                    StringStyle::None,
                    false
                });
                ++line;
                col = 1;
                continue;
            }

            // Lua comments: -- or --[[...]] / --[=[...]=]
            if (c == '-' && pos + 1 < len && source[pos + 1] == '-') {
                const std::size_t start = pos;
                const std::size_t start_line = line;
                const std::size_t start_col = col;
                pos += 2;
                col += 2;

                if (const auto eq_count = match_long_bracket_open(source, pos)) {
                    const bool nested = (*eq_count == 0 && profile.supports_nested_long_strings);
                    const LongBracketScan scan = scan_long_bracket_body(
                        source, pos, *eq_count, nested, line, col
                    );
                    pos = scan.end_pos;

                    bool compat_err = false;
                    if (!profile.supports_block_comments) {
                        compat_err = true;
                        result.diagnostics.push_back(LuaDiagnostic{
                            "Block comments ('--[[...]]') are not supported in " +
                                std::string{ profile.display_name },
                            DiagnosticSeverity::Error,
                            start_line,
                            start_col,
                            std::string{ DIAG_COMPAT_BLOCK_COMMENT }
                        });
                    }
                    else if (*eq_count > 0 && !profile.supports_eq_long_brackets) {
                        compat_err = true;
                        result.diagnostics.push_back(LuaDiagnostic{
                            "Long bracket comments with '=' are not supported in " +
                                std::string{ profile.display_name },
                            DiagnosticSeverity::Error,
                            start_line,
                            start_col,
                            std::string{ DIAG_COMPAT_LONG_BRACKET }
                        });
                    }

                    if (!scan.terminated) {
                        result.diagnostics.push_back(LuaDiagnostic{
                            "Unterminated block comment",
                            DiagnosticSeverity::Error,
                            start_line,
                            start_col,
                            std::string{ DIAG_UNTERMINATED_COMMENT }
                        });
                    }

                    result.tokens.push_back(LuaToken{
                        TokenKind::Comment,
                        source.substr(start, pos - start),
                        start_line,
                        start_col,
                        start,
                        pos - start,
                        CommentStyle::LuaBlock,
                        StringStyle::None,
                        compat_err
                    });
                }
                else {
                    pos = scan_to_line_end(source, pos, col);
                    result.tokens.push_back(LuaToken{
                        TokenKind::Comment,
                        source.substr(start, pos - start),
                        start_line,
                        start_col,
                        start,
                        pos - start,
                        CommentStyle::LuaLine,
                        StringStyle::None,
                        false
                    });
                }
                continue;
            }

            // Optional SAGE INI comments inside BeginScript: ';' and '//' (preserving URL '://')
            if (allow_ini_comments && c == ';') {
                const std::size_t start = pos;
                const std::size_t start_line = line;
                const std::size_t start_col = col;
                pos = scan_to_line_end(source, pos, col);
                result.tokens.push_back(LuaToken{
                    TokenKind::Comment,
                    source.substr(start, pos - start),
                    start_line,
                    start_col,
                    start,
                    pos - start,
                    CommentStyle::IniSemicolon,
                    StringStyle::None,
                    false
                });
                continue;
            }

            if (c == '/' && pos + 1 < len && source[pos + 1] == '/') {
                const std::size_t start = pos;
                const std::size_t start_line = line;
                const std::size_t start_col = col;
                if (allow_ini_comments) {
                    const bool preceded_by_colon = (pos > 0 && source[pos - 1] == ':');
                    if (!preceded_by_colon) {
                        pos = scan_to_line_end(source, pos, col);
                        result.tokens.push_back(LuaToken{
                            TokenKind::Comment,
                            source.substr(start, pos - start),
                            start_line,
                            start_col,
                            start,
                            pos - start,
                            CommentStyle::IniSlash,
                            StringStyle::None,
                            false
                        });
                        continue;
                    }
                }
                else {
                    pos += 2;
                    col += 2;
                    bool compat_err = false;
                    if (!profile.supports_floor_div) {
                        compat_err = true;
                        result.diagnostics.push_back(LuaDiagnostic{
                            "'//' is not supported in " + std::string{ profile.display_name } +
                                " (enable INI comments for '//' comments or use '--')",
                            DiagnosticSeverity::Error,
                            start_line,
                            start_col,
                            std::string{ DIAG_COMPAT_FLOOR_DIV }
                        });
                    }
                    result.tokens.push_back(LuaToken{
                        TokenKind::Operator,
                        source.substr(start, 2),
                        start_line,
                        start_col,
                        start,
                        2,
                        CommentStyle::None,
                        StringStyle::None,
                        compat_err
                    });
                    continue;
                }
            }

            // Quoted string literals: "..." or '...'
            if (c == '"' || c == '\'') {
                const char quote = c;
                const std::size_t start = pos;
                const std::size_t start_line = line;
                const std::size_t start_col = col;
                ++pos;
                ++col;

                bool terminated = false;
                while (pos < len) {
                    const char sc = source[pos];
                    if (sc == '\\') {
                        ++pos;
                        ++col;
                        if (pos < len) {
                            if (source[pos] == '\r') {
                                if (pos + 1 < len && source[pos + 1] == '\n') {
                                    pos += 2;
                                }
                                else {
                                    ++pos;
                                }
                                ++line;
                                col = 1;
                            }
                            else if (source[pos] == '\n') {
                                ++pos;
                                ++line;
                                col = 1;
                            }
                            else {
                                ++pos;
                                ++col;
                            }
                        }
                        continue;
                    }
                    if (sc == quote) {
                        ++pos;
                        ++col;
                        terminated = true;
                        break;
                    }
                    if (sc == '\r' || sc == '\n') {
                        break;
                    }
                    ++pos;
                    ++col;
                }

                if (!terminated) {
                    result.diagnostics.push_back(LuaDiagnostic{
                        "Unterminated string literal",
                        DiagnosticSeverity::Error,
                        start_line,
                        start_col,
                        std::string{ DIAG_UNTERMINATED_STRING }
                    });
                }

                result.tokens.push_back(LuaToken{
                    TokenKind::String,
                    source.substr(start, pos - start),
                    start_line,
                    start_col,
                    start,
                    pos - start,
                    CommentStyle::None,
                    quote == '"' ? StringStyle::DoubleQuote : StringStyle::SingleQuote,
                    false
                });
                continue;
            }

            // Long-bracket string literals: [[...]] or [=[...]=]
            if (c == '[') {
                if (const auto eq_count = match_long_bracket_open(source, pos)) {
                    const std::size_t start = pos;
                    const std::size_t start_line = line;
                    const std::size_t start_col = col;
                    const bool nested = (*eq_count == 0 && profile.supports_nested_long_strings);
                    const LongBracketScan scan = scan_long_bracket_body(
                        source, pos, *eq_count, nested, line, col
                    );
                    pos = scan.end_pos;

                    bool compat_err = false;
                    if (*eq_count > 0 && !profile.supports_eq_long_brackets) {
                        compat_err = true;
                        result.diagnostics.push_back(LuaDiagnostic{
                            "Long bracket strings with '=' ('[=[...]=]') are not supported in " +
                                std::string{ profile.display_name },
                            DiagnosticSeverity::Error,
                            start_line,
                            start_col,
                            std::string{ DIAG_COMPAT_LONG_BRACKET }
                        });
                    }

                    if (!scan.terminated) {
                        result.diagnostics.push_back(LuaDiagnostic{
                            "Unterminated long bracket string literal",
                            DiagnosticSeverity::Error,
                            start_line,
                            start_col,
                            std::string{ DIAG_UNTERMINATED_STRING }
                        });
                    }

                    result.tokens.push_back(LuaToken{
                        TokenKind::String,
                        source.substr(start, pos - start),
                        start_line,
                        start_col,
                        start,
                        pos - start,
                        CommentStyle::None,
                        *eq_count == 0 ? StringStyle::LongBracket : StringStyle::EqLongBracket,
                        compat_err
                    });
                    continue;
                }
            }

            // Numbers: decimal floats/ints (plus strict rejection of hex 0x and malformed suffixes)
            if (is_ascii_digit(c) || (c == '.' && pos + 1 < len && is_ascii_digit(source[pos + 1]))) {
                const std::size_t start = pos;
                const std::size_t start_line = line;
                const std::size_t start_col = col;
                bool compat_err = false;
                bool malformed = false;

                if (c == '0' && pos + 1 < len && (source[pos + 1] == 'x' || source[pos + 1] == 'X')) {
                    pos += 2;
                    col += 2;
                    const std::size_t hex_start = pos;
                    while (pos < len && is_hex_digit(source[pos])) {
                        ++pos;
                        ++col;
                    }
                    const bool has_hex_digits = (pos > hex_start);
                    if (pos < len && is_ident_char(source[pos])) {
                        while (pos < len && is_ident_char(source[pos])) {
                            ++pos;
                            ++col;
                        }
                        malformed = true;
                    }
                    if (!profile.supports_hex_literals) {
                        compat_err = true;
                        result.diagnostics.push_back(LuaDiagnostic{
                            "Hexadecimal numeric literals ('0x...') are not supported in " +
                                std::string{ profile.display_name },
                            DiagnosticSeverity::Error,
                            start_line,
                            start_col,
                            std::string{ DIAG_COMPAT_HEX_LITERAL }
                        });
                    }
                    else if (!has_hex_digits || malformed) {
                        result.diagnostics.push_back(LuaDiagnostic{
                            "Malformed hexadecimal number '" + std::string{ source.substr(start, pos - start) } + "'",
                            DiagnosticSeverity::Error,
                            start_line,
                            start_col,
                            std::string{ DIAG_INVALID_NUMBER }
                        });
                    }
                }
                else {
                    bool has_dot = false;
                    if (c == '.') {
                        has_dot = true;
                        ++pos;
                        ++col;
                    }
                    while (pos < len && is_ascii_digit(source[pos])) {
                        ++pos;
                        ++col;
                    }
                    if (!has_dot && pos < len && source[pos] == '.' &&
                        (pos + 1 >= len || source[pos + 1] != '.')) {
                        ++pos;
                        ++col;
                        while (pos < len && is_ascii_digit(source[pos])) {
                            ++pos;
                            ++col;
                        }
                    }
                    if (pos < len && (source[pos] == 'e' || source[pos] == 'E')) {
                        ++pos;
                        ++col;
                        if (pos < len && (source[pos] == '+' || source[pos] == '-')) {
                            ++pos;
                            ++col;
                        }
                        const std::size_t exp_digits_start = pos;
                        while (pos < len && is_ascii_digit(source[pos])) {
                            ++pos;
                            ++col;
                        }
                        if (pos == exp_digits_start) {
                            malformed = true;
                        }
                    }
                    if (pos < len && is_ident_start(source[pos])) {
                        while (pos < len && is_ident_char(source[pos])) {
                            ++pos;
                            ++col;
                        }
                        malformed = true;
                    }
                    if (malformed) {
                        result.diagnostics.push_back(LuaDiagnostic{
                            "Malformed number '" + std::string{ source.substr(start, pos - start) } + "'",
                            DiagnosticSeverity::Error,
                            start_line,
                            start_col,
                            std::string{ DIAG_INVALID_NUMBER }
                        });
                    }
                }

                result.tokens.push_back(LuaToken{
                    TokenKind::Number,
                    source.substr(start, pos - start),
                    start_line,
                    start_col,
                    start,
                    pos - start,
                    CommentStyle::None,
                    StringStyle::None,
                    compat_err
                });
                continue;
            }

            // Identifiers and dialect keywords
            if (is_ident_start(c)) {
                const std::size_t start = pos;
                const std::size_t start_line = line;
                const std::size_t start_col = col;
                ++pos;
                ++col;
                while (pos < len && is_ident_char(source[pos])) {
                    ++pos;
                    ++col;
                }
                const std::string_view word = source.substr(start, pos - start);
                const TokenKind kind = is_dialect_keyword(profile, word)
                    ? TokenKind::Keyword
                    : TokenKind::Identifier;
                result.tokens.push_back(LuaToken{
                    kind,
                    word,
                    start_line,
                    start_col,
                    start,
                    pos - start,
                    CommentStyle::None,
                    StringStyle::None,
                    false
                });
                continue;
            }

            // Multi-character operators
            const std::size_t start = pos;
            const std::size_t start_line = line;
            const std::size_t start_col = col;

            if (c == '.' && pos + 2 < len && source[pos + 1] == '.' && source[pos + 2] == '.') {
                pos += 3;
                col += 3;
                result.tokens.push_back(LuaToken{
                    TokenKind::Operator,
                    source.substr(start, 3),
                    start_line,
                    start_col,
                    start,
                    3,
                    CommentStyle::None,
                    StringStyle::None,
                    false
                });
                continue;
            }

            if (pos + 1 < len) {
                const char next = source[pos + 1];
                const bool is_std_two =
                    (c == '.' && next == '.') ||
                    (c == '=' && next == '=') ||
                    (c == '~' && next == '=') ||
                    (c == '<' && next == '=') ||
                    (c == '>' && next == '=');
                if (is_std_two) {
                    pos += 2;
                    col += 2;
                    result.tokens.push_back(LuaToken{
                        TokenKind::Operator,
                        source.substr(start, 2),
                        start_line,
                        start_col,
                        start,
                        2,
                        CommentStyle::None,
                        StringStyle::None,
                        false
                    });
                    continue;
                }

                if (c == ':' && next == ':') {
                    pos += 2;
                    col += 2;
                    bool compat_err = false;
                    if (!profile.supports_goto) {
                        compat_err = true;
                        result.diagnostics.push_back(LuaDiagnostic{
                            "Label syntax ('::label::') is not supported in " +
                                std::string{ profile.display_name },
                            DiagnosticSeverity::Error,
                            start_line,
                            start_col,
                            std::string{ DIAG_COMPAT_GOTO }
                        });
                    }
                    result.tokens.push_back(LuaToken{
                        TokenKind::Operator,
                        source.substr(start, 2),
                        start_line,
                        start_col,
                        start,
                        2,
                        CommentStyle::None,
                        StringStyle::None,
                        compat_err
                    });
                    continue;
                }

                if ((c == '!' && next == '=') ||
                    (c == '&' && next == '&') ||
                    (c == '|' && next == '|')) {
                    pos += 2;
                    col += 2;
                    const std::string_view op = source.substr(start, 2);
                    const std::string_view replacement = (c == '!') ? "~=" : (c == '&' ? "and" : "or");
                    result.diagnostics.push_back(LuaDiagnostic{
                        "Non-Lua C-style operator '" + std::string{ op } + "' (use '" +
                            std::string{ replacement } + "')",
                        DiagnosticSeverity::Error,
                        start_line,
                        start_col,
                        std::string{ DIAG_COMPAT_C_OPERATOR }
                    });
                    result.tokens.push_back(LuaToken{
                        TokenKind::Operator,
                        op,
                        start_line,
                        start_col,
                        start,
                        2,
                        CommentStyle::None,
                        StringStyle::None,
                        true
                    });
                    continue;
                }
            }

            // Single-character operators
            if (c == '+' || c == '-' || c == '*' || c == '/' || c == '^' ||
                c == '%' || c == '#' || c == '<' || c == '>' || c == '=' ||
                c == '.' || c == ':') {
                ++pos;
                ++col;
                bool compat_err = false;
                if (c == '#' && !profile.supports_length_operator) {
                    compat_err = true;
                    result.diagnostics.push_back(LuaDiagnostic{
                        "Length operator ('#') is not supported in " +
                            std::string{ profile.display_name },
                        DiagnosticSeverity::Error,
                        start_line,
                        start_col,
                        std::string{ DIAG_COMPAT_LENGTH_OP }
                    });
                }
                result.tokens.push_back(LuaToken{
                    TokenKind::Operator,
                    source.substr(start, 1),
                    start_line,
                    start_col,
                    start,
                    1,
                    CommentStyle::None,
                    StringStyle::None,
                    compat_err
                });
                continue;
            }

            // Punctuation
            if (c == '(' || c == ')' || c == '{' || c == '}' ||
                c == '[' || c == ']' || c == ',' || c == ';') {
                ++pos;
                ++col;
                result.tokens.push_back(LuaToken{
                    TokenKind::Punctuation,
                    source.substr(start, 1),
                    start_line,
                    start_col,
                    start,
                    1,
                    CommentStyle::None,
                    StringStyle::None,
                    false
                });
                continue;
            }

            // Illegal / unrecognised character
            ++pos;
            ++col;
            result.diagnostics.push_back(LuaDiagnostic{
                "Unexpected character '" + std::string(1, c) + "'",
                DiagnosticSeverity::Error,
                start_line,
                start_col,
                std::string{ DIAG_ILLEGAL_CHAR }
            });
            result.tokens.push_back(LuaToken{
                TokenKind::Unknown,
                source.substr(start, 1),
                start_line,
                start_col,
                start,
                1,
                CommentStyle::None,
                StringStyle::None,
                false
            });
        }

        result.tokens.push_back(LuaToken{
            TokenKind::EndOfFile,
            {},
            line,
            col,
            len,
            0,
            CommentStyle::None,
            StringStyle::None,
            false
        });

        return result;
    }

    std::string unquote_lua_string(std::string_view raw, StringStyle style) {
        if (style == StringStyle::DoubleQuote || style == StringStyle::SingleQuote) {
            if (raw.size() < 2) {
                return std::string{ raw };
            }
            const char quote = raw.front();
            const std::size_t end = (raw.back() == quote) ? (raw.size() - 1) : raw.size();
            std::string out;
            out.reserve(end - 1);
            for (std::size_t i = 1; i < end; ++i) {
                if (raw[i] == '\\' && i + 1 < end) {
                    const char esc = raw[++i];
                    if (is_ascii_digit(esc)) {
                        int code = esc - '0';
                        for (int digits = 1; digits < 3 && i + 1 < end && is_ascii_digit(raw[i + 1]); ++digits) {
                            code = code * 10 + (raw[++i] - '0');
                        }
                        out.push_back(static_cast<char>(code & 0xFF));
                        continue;
                    }
                    switch (esc) {
                    case 'a': out.push_back('\a'); break;
                    case 'b': out.push_back('\b'); break;
                    case 'f': out.push_back('\f'); break;
                    case 'n': out.push_back('\n'); break;
                    case 'r': out.push_back('\r'); break;
                    case 't': out.push_back('\t'); break;
                    case 'v': out.push_back('\v'); break;
                    case '\\': out.push_back('\\'); break;
                    case '"': out.push_back('"'); break;
                    case '\'': out.push_back('\''); break;
                    default: out.push_back(esc); break;
                    }
                }
                else {
                    out.push_back(raw[i]);
                }
            }
            return out;
        }

        if (style == StringStyle::LongBracket || style == StringStyle::EqLongBracket) {
            const auto eq_opt = match_long_bracket_open(raw, 0);
            if (!eq_opt.has_value()) {
                return std::string{ raw };
            }
            const std::size_t delim_len = *eq_opt + 2;
            if (raw.size() < delim_len) {
                return {};
            }
            std::size_t content_start = delim_len;
            if (content_start < raw.size() && raw[content_start] == '\r') {
                ++content_start;
                if (content_start < raw.size() && raw[content_start] == '\n') {
                    ++content_start;
                }
            }
            else if (content_start < raw.size() && raw[content_start] == '\n') {
                ++content_start;
            }
            std::size_t content_end = raw.size();
            if (raw.size() >= content_start + delim_len &&
                match_long_bracket_close(raw, raw.size() - delim_len, *eq_opt)) {
                content_end = raw.size() - delim_len;
            }
            return std::string{ raw.substr(content_start, content_end - content_start) };
        }

        return std::string{ raw };
    }

    std::string quote_lua_string_like(
        std::string_view value,
        std::string_view original_raw,
        StringStyle style
    ) {
        if (style == StringStyle::LongBracket || style == StringStyle::EqLongBracket) {
            const auto eq_opt = match_long_bracket_open(original_raw, 0);
            const std::size_t eq_count = eq_opt.value_or(0);
            if (is_safe_for_long_bracket(value, eq_count)) {
                std::string open = "[";
                open.append(eq_count, '=');
                open.push_back('[');
                std::string close = "]";
                close.append(eq_count, '=');
                close.push_back(']');
                return open + std::string{ value } + close;
            }
            // Fall back safely to double-quoted string when value would corrupt long brackets
            style = StringStyle::DoubleQuote;
        }

        const char quote = (style == StringStyle::SingleQuote) ? '\'' : '"';
        std::string out;
        out.reserve(value.size() + 2);
        out.push_back(quote);
        for (const char c : value) {
            switch (c) {
            case '\\': out.append("\\\\"); break;
            case '\a': out.append("\\a"); break;
            case '\b': out.append("\\b"); break;
            case '\f': out.append("\\f"); break;
            case '\n': out.append("\\n"); break;
            case '\r': out.append("\\r"); break;
            case '\t': out.append("\\t"); break;
            case '\v': out.append("\\v"); break;
            default:
                if (c == quote) {
                    out.push_back('\\');
                }
                out.push_back(c);
                break;
            }
        }
        out.push_back(quote);
        return out;
    }

} // namespace lotm::lua
