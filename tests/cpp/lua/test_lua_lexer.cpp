/**
 * @file tests/cpp/lua/test_lua_lexer.cpp
 * @brief Unit tests for the Lua dialect registry, zero-copy lexer, string quoting, and Lua 4.0 compatibility checks.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>

#include <lua/dialect.hpp>
#include <lua/exceptions.hpp>
#include <lua/lexer.hpp>
#include <lua/options.hpp>

#include <algorithm>
#include <array>
#include <cstdint>
#include <string>
#include <string_view>
#include <vector>

using namespace lotm::lua;

namespace {

    [[nodiscard]] std::vector<LuaToken> significant_tokens(const LexResult& lexed) {
        std::vector<LuaToken> out;
        for (const auto& tok : lexed.tokens) {
            if (tok.is_significant()) {
                out.push_back(tok);
            }
        }
        return out;
    }

    [[nodiscard]] bool has_diag_code(const std::vector<LuaDiagnostic>& diags, std::string_view code) {
        return std::ranges::any_of(diags, [&](const LuaDiagnostic& d) { return d.code == code; });
    }

} // namespace

TEST_CASE("Lua dialect registry and options helpers", "[lua][dialect][options]") {
    SECTION("registered_dialects and get_dialect_profile expose Lua 4.0 profile") {
        const auto dialects = registered_dialects();
        REQUIRE(dialects.size() == 1);
        REQUIRE(dialects[0] != nullptr);
        REQUIRE(dialects[0]->id == LuaDialectId::Lua40);
        REQUIRE(dialects[0]->version == "4.0");

        const LuaDialectProfile& prof = get_dialect_profile(LuaDialectId::Lua40);
        REQUIRE(prof.id == LuaDialectId::Lua40);
        REQUIRE_FALSE(prof.supports_block_comments);
        REQUIRE(prof.supports_nested_long_strings);
        REQUIRE_FALSE(prof.supports_eq_long_brackets);
        REQUIRE_FALSE(prof.supports_length_operator);
        REQUIRE_FALSE(prof.supports_modulo_operator);
        REQUIRE(prof.supports_upvalue_percent);
        REQUIRE(prof.supports_vararg_param);
        REQUIRE_FALSE(prof.supports_vararg_expr);
        REQUIRE(prof.supports_table_for);
        REQUIRE_FALSE(prof.supports_generic_for);
        REQUIRE_FALSE(prof.supports_goto);
        REQUIRE_FALSE(prof.supports_boolean_keywords);

        // Unknown enum value falls back safely to LUA_40_PROFILE
        const LuaDialectProfile& fallback = get_dialect_profile(static_cast<LuaDialectId>(255));
        REQUIRE(fallback.id == LuaDialectId::Lua40);
    }

    SECTION("parse_dialect_id resolves version, aliases, and trims whitespace") {
        REQUIRE(parse_dialect_id("4.0") == LuaDialectId::Lua40);
        REQUIRE(parse_dialect_id("  4.0.1 \t") == LuaDialectId::Lua40);
        REQUIRE(parse_dialect_id("LUA40") == LuaDialectId::Lua40);
        REQUIRE(parse_dialect_id("bfme") == LuaDialectId::Lua40);
        REQUIRE(parse_dialect_id("BFME2") == LuaDialectId::Lua40);
        REQUIRE(parse_dialect_id("RotWK") == LuaDialectId::Lua40);

        REQUIRE_FALSE(parse_dialect_id("").has_value());
        REQUIRE_FALSE(parse_dialect_id("   \t\r\n  ").has_value());
        REQUIRE_FALSE(parse_dialect_id("5.1").has_value());
        REQUIRE_FALSE(parse_dialect_id("lua54").has_value());
    }

    SECTION("require_dialect_id returns valid id and throws LuaParseError on unknown") {
        REQUIRE(require_dialect_id("bfme2") == LuaDialectId::Lua40);
        REQUIRE(require_dialect_id("4.0") == LuaDialectId::Lua40);
        REQUIRE_THROWS_AS(require_dialect_id("5.4"), LuaParseError);
        REQUIRE_THROWS_AS(require_dialect_id(""), LuaParseError);
    }

    SECTION("is_dialect_keyword matches exact Lua 4.0 reserved set") {
        const LuaDialectProfile& prof = get_dialect_profile(LuaDialectId::Lua40);
        const std::array<std::string_view, 19> kws = {
            "and", "break", "do", "else", "elseif", "end",
            "for", "function", "if", "in", "local", "nil",
            "not", "or", "repeat", "return", "then", "until", "while"
        };
        for (const std::string_view kw : kws) {
            REQUIRE(is_dialect_keyword(prof, kw));
        }
        REQUIRE_FALSE(is_dialect_keyword(prof, "true"));
        REQUIRE_FALSE(is_dialect_keyword(prof, "false"));
        REQUIRE_FALSE(is_dialect_keyword(prof, "goto"));
        REQUIRE_FALSE(is_dialect_keyword(prof, "IF"));
        REQUIRE_FALSE(is_dialect_keyword(prof, ""));
    }

    SECTION("diagnostic_severity_label and LuaFormatOptions::canonical") {
        REQUIRE(diagnostic_severity_label(DiagnosticSeverity::Error) == "error");
        REQUIRE(diagnostic_severity_label(DiagnosticSeverity::Warning) == "warning");
        REQUIRE(diagnostic_severity_label(static_cast<DiagnosticSeverity>(99)) == "error");

        const LuaFormatOptions canon = LuaFormatOptions::canonical();
        REQUIRE(canon.indent == LEVEL_INDENT);
        REQUIRE(canon.expand_single_line_blocks);
        REQUIRE(canon.normalize_operator_spacing);
        REQUIRE(canon.normalize_comments);
        REQUIRE(canon.coalesce_blank_lines);
        REQUIRE_FALSE(canon.allow_ini_comments);
        REQUIRE(canon.dialect == LuaDialectId::Lua40);

        const LuaFormatOptions custom = LuaFormatOptions::canonical("\t", true, LuaDialectId::Lua40);
        REQUIRE(custom.indent == "\t");
        REQUIRE(custom.allow_ini_comments);
        REQUIRE(canon != custom);
    }
}

TEST_CASE("Lua lexer tokenizes keywords, identifiers, numbers, operators, and punctuation", "[lua][lexer]") {
    SECTION("Lua 4.0 keywords and non-keyword identifiers true/false") {
        const std::string src =
            "and break do else elseif end for function if in local nil not or repeat return then until while "
            "true false _ident123 CamelCase";
        const LexResult lexed = lex_lua(src);
        REQUIRE(lexed.diagnostics.empty());

        const auto toks = significant_tokens(lexed);
        REQUIRE(toks.size() == 23);
        for (std::size_t i = 0; i < 19; ++i) {
            REQUIRE(toks[i].kind == TokenKind::Keyword);
            REQUIRE(toks[i].is_keyword(toks[i].text));
        }
        for (std::size_t i = 19; i < 23; ++i) {
            REQUIRE(toks[i].kind == TokenKind::Identifier);
            REQUIRE_FALSE(toks[i].is_keyword("true"));
        }
        REQUIRE(toks[19].text == "true");
        REQUIRE(toks[20].text == "false");
        REQUIRE(toks[21].text == "_ident123");
        REQUIRE(toks[22].text == "CamelCase");
    }

    SECTION("Numeric literals including leading dot, scientific notation, invalid numbers, and hex rejection") {
        const std::string src = "0 42 3.14 1. .5 1e3 1e-3 1E+2 .25E2 1..2";
        const LexResult lexed = lex_lua(src);
        REQUIRE(lexed.diagnostics.empty());

        const auto toks = significant_tokens(lexed);
        REQUIRE(toks.size() == 12);
        REQUIRE(toks[0].kind == TokenKind::Number);
        REQUIRE(toks[0].text == "0");
        REQUIRE(toks[1].text == "42");
        REQUIRE(toks[2].text == "3.14");
        REQUIRE(toks[3].text == "1.");
        REQUIRE(toks[4].text == ".5");
        REQUIRE(toks[5].text == "1e3");
        REQUIRE(toks[6].text == "1e-3");
        REQUIRE(toks[7].text == "1E+2");
        REQUIRE(toks[8].text == ".25E2");

        // `1..2` must split into Number `1`, Operator `..`, Number `2`
        REQUIRE(toks[9].kind == TokenKind::Number);
        REQUIRE(toks[9].text == "1");
        REQUIRE(toks[10].is_operator(".."));
        REQUIRE(toks[11].kind == TokenKind::Number);
        REQUIRE(toks[11].text == "2");

        // Malformed exponents and trailing identifier characters trigger DIAG_INVALID_NUMBER
        REQUIRE(has_diag_code(lex_lua("1e+").diagnostics, DIAG_INVALID_NUMBER));
        REQUIRE(has_diag_code(lex_lua("1e").diagnostics, DIAG_INVALID_NUMBER));
        REQUIRE(has_diag_code(lex_lua("1E-x").diagnostics, DIAG_INVALID_NUMBER));
        REQUIRE(has_diag_code(lex_lua("123abc").diagnostics, DIAG_INVALID_NUMBER));

        // Lua 5.1+ hex literals are rejected in Lua 4.0
        const LexResult hex_res = lex_lua("local h = 0xFF");
        REQUIRE(has_diag_code(hex_res.diagnostics, DIAG_COMPAT_HEX_LITERAL));
        const LexResult hex_bad = lex_lua("local h = 0X");
        REQUIRE(has_diag_code(hex_bad.diagnostics, DIAG_COMPAT_HEX_LITERAL));
    }

    SECTION("All standard operators and punctuation") {
        const std::string src = "... .. == ~= <= >= < > = + - * / ^ % . : ( ) { } [ ] , ;";
        const LexResult lexed = lex_lua(src, false);
        REQUIRE(lexed.diagnostics.empty());

        const auto toks = significant_tokens(lexed);
        REQUIRE(toks.size() == 25);
        for (std::size_t i = 0; i < 17; ++i) {
            REQUIRE(toks[i].kind == TokenKind::Operator);
            REQUIRE(toks[i].is_operator(toks[i].text));
        }
        for (std::size_t i = 17; i < 25; ++i) {
            REQUIRE(toks[i].kind == TokenKind::Punctuation);
            REQUIRE(toks[i].is_punctuation(toks[i].text));
        }
        REQUIRE(toks[0].text == "...");
        REQUIRE(toks[1].text == "..");
        REQUIRE(toks[24].text == ";");
    }
}

TEST_CASE("Lua lexer handles strings, nested long brackets, and quoting helpers", "[lua][lexer][strings]") {
    SECTION("Double-quoted and single-quoted strings with escapes and line continuations") {
        const std::string src =
            "\"hello \\\"world\\\" \\\\ \\n \\r \\t \\x\" "
            "'it\\'s ok' "
            "\"line1\\\nline2\\\r\nline3\\\rline4\"";
        const LexResult lexed = lex_lua(src);
        REQUIRE(lexed.diagnostics.empty());

        const auto toks = significant_tokens(lexed);
        REQUIRE(toks.size() == 3);
        REQUIRE(toks[0].kind == TokenKind::String);
        REQUIRE(toks[0].string_style == StringStyle::DoubleQuote);
        REQUIRE(toks[1].kind == TokenKind::String);
        REQUIRE(toks[1].string_style == StringStyle::SingleQuote);
        REQUIRE(toks[2].kind == TokenKind::String);
        REQUIRE(toks[2].string_style == StringStyle::DoubleQuote);
        // After 3 escaped line breaks inside toks[2], EOF should be on line 4
        REQUIRE(lexed.tokens.back().kind == TokenKind::EndOfFile);
        REQUIRE(lexed.tokens.back().line == 4);
    }

    SECTION("Nested Lua 4.0 long-bracket strings with CRLF, CR, and LF") {
        const std::string src = "[[ outer\r\n [[ inner\r ]] \n ]a outer ]]";
        const LexResult lexed = lex_lua(src);
        REQUIRE(lexed.diagnostics.empty());

        const auto toks = significant_tokens(lexed);
        REQUIRE(toks.size() == 1);
        REQUIRE(toks[0].kind == TokenKind::String);
        REQUIRE(toks[0].string_style == StringStyle::LongBracket);
        REQUIRE(toks[0].text == src);
        REQUIRE(lexed.tokens.back().line == 4);
    }

    SECTION("unquote_lua_string and quote_lua_string_like cover all StringStyle variants") {
        REQUIRE(unquote_lua_string("\"a\\nb\\rc\\td\\\\e\\\"f\\'g\\z\"", StringStyle::DoubleQuote) ==
            "a\nb\rc\td\\e\"f'gz");
        REQUIRE(unquote_lua_string("\"\\a\\b\\f\\v\\065\\9\"", StringStyle::DoubleQuote) ==
            std::string("\a\b\f\vA\t", 6));
        REQUIRE(unquote_lua_string("'it\\'s'", StringStyle::SingleQuote) == "it's");
        REQUIRE(unquote_lua_string("\"", StringStyle::DoubleQuote) == "\"");
        REQUIRE(unquote_lua_string("\"unterminated", StringStyle::DoubleQuote) == "unterminated");

        REQUIRE(unquote_lua_string("[[hello]]", StringStyle::LongBracket) == "hello");
        REQUIRE(unquote_lua_string("[[\nhello]]", StringStyle::LongBracket) == "hello");
        REQUIRE(unquote_lua_string("[[\r\nhello]]", StringStyle::LongBracket) == "hello");
        REQUIRE(unquote_lua_string("[[\rhello]]", StringStyle::LongBracket) == "hello");
        REQUIRE(unquote_lua_string("[[unterminated", StringStyle::LongBracket) == "unterminated");
        REQUIRE(unquote_lua_string("not_bracket", StringStyle::LongBracket) == "not_bracket");
        REQUIRE(unquote_lua_string("[=[hello]=]", StringStyle::EqLongBracket) == "hello");
        REQUIRE(unquote_lua_string("raw", StringStyle::None) == "raw");

        REQUIRE(quote_lua_string_like("a\"b\\c\nd\re\tf\ag\bh\fi\vj", "\"orig\"", StringStyle::DoubleQuote) ==
            "\"a\\\"b\\\\c\\nd\\re\\tf\\ag\\bh\\fi\\vj\"");
        REQUIRE(quote_lua_string_like("it's \"fine\"", "'orig'", StringStyle::SingleQuote) ==
            "'it\\'s \"fine\"'");
        REQUIRE(quote_lua_string_like("hello", "[[orig]]", StringStyle::LongBracket) == "[[hello]]");
        REQUIRE(quote_lua_string_like("hello", "[==[orig]==]", StringStyle::EqLongBracket) == "[==[hello]==]");
        REQUIRE(quote_lua_string_like("hello", "plain", StringStyle::LongBracket) == "[[hello]]");

        // Unsafe long-bracket payloads (including trailing `]` / `]=` boundary suffixes) fall back safely
        REQUIRE(quote_lua_string_like("a]]b", "[[orig]]", StringStyle::LongBracket) == "\"a]]b\"");
        REQUIRE(quote_lua_string_like("a[[b", "[[orig]]", StringStyle::LongBracket) == "\"a[[b\"");
        REQUIRE(quote_lua_string_like("abc]", "[[orig]]", StringStyle::LongBracket) == "\"abc]\"");
        REQUIRE(quote_lua_string_like("abc]=", "[=[orig]=]", StringStyle::EqLongBracket) == "\"abc]=\"");
        REQUIRE(quote_lua_string_like("\nleading", "[[orig]]", StringStyle::LongBracket) == "\"\\nleading\"");
        REQUIRE(quote_lua_string_like("\rleading", "[[orig]]", StringStyle::LongBracket) == "\"\\rleading\"");
    }
}

TEST_CASE("Lua lexer comments and optional SAGE INI comment modes", "[lua][lexer][comments]") {
    SECTION("Lua -- line comments and --[= non-bracket fallback") {
        const std::string src = "-- standard comment\n--[= not a block comment\nx = 1";
        const LexResult lexed = lex_lua(src);
        REQUIRE(lexed.diagnostics.empty());

        std::vector<LuaToken> comments;
        for (const auto& t : lexed.tokens) {
            if (t.kind == TokenKind::Comment) {
                comments.push_back(t);
            }
        }
        REQUIRE(comments.size() == 2);
        REQUIRE(comments[0].comment_style == CommentStyle::LuaLine);
        REQUIRE(comments[0].text == "-- standard comment");
        REQUIRE(comments[1].comment_style == CommentStyle::LuaLine);
        REQUIRE(comments[1].text == "--[= not a block comment");
    }

    SECTION("SAGE INI ; and // comments toggle with allow_ini_comments and preserve URL ://") {
        const std::string src =
            "; semi comment\n"
            "// slash comment\n"
            "x = 1; trailing semi\n"
            "url = http://example.com // inline slash\n";

        const LexResult with_ini = lex_lua(src, true);
        REQUIRE(with_ini.diagnostics.empty());

        std::vector<LuaToken> ini_comments;
        for (const auto& t : with_ini.tokens) {
            if (t.kind == TokenKind::Comment) {
                ini_comments.push_back(t);
            }
        }
        REQUIRE(ini_comments.size() == 4);
        REQUIRE(ini_comments[0].comment_style == CommentStyle::IniSemicolon);
        REQUIRE(ini_comments[1].comment_style == CommentStyle::IniSlash);
        REQUIRE(ini_comments[2].comment_style == CommentStyle::IniSemicolon);
        REQUIRE(ini_comments[3].comment_style == CommentStyle::IniSlash);
        REQUIRE(ini_comments[3].text == "// inline slash");

        // Verify `http://example.com` was NOT truncated at `://`
        const auto sig = significant_tokens(with_ini);
        bool saw_example = false;
        for (const auto& t : sig) {
            if (t.text == "example") {
                saw_example = true;
            }
        }
        REQUIRE(saw_example);

        // With allow_ini_comments = false, `;` is punctuation and `//` is flagged as Lua 5.3+ floor division
        const LexResult no_ini = lex_lua("x = 1; y = a / / b", false);
        REQUIRE(no_ini.diagnostics.empty());
        const auto sig_no_ini = significant_tokens(no_ini);
        REQUIRE(sig_no_ini[3].is_punctuation(";"));
        REQUIRE(sig_no_ini[7].is_operator("/"));
        REQUIRE(sig_no_ini[8].is_operator("/"));

        const LexResult floor_div = lex_lua("local q = a // b", false);
        REQUIRE(has_diag_code(floor_div.diagnostics, DIAG_COMPAT_FLOOR_DIV));
    }
}

TEST_CASE("Lua lexer enforces strict Lua 4.0 compatibility and lexical errors", "[lua][lexer][compat][errors]") {
    SECTION("Block comments --[[...]] and --[=[...]=] trigger compat-block-comment and unterminated-comment") {
        const LexResult closed = lex_lua("--[[ block\ncomment ]]\nx = 1");
        REQUIRE(has_diag_code(closed.diagnostics, DIAG_COMPAT_BLOCK_COMMENT));
        REQUIRE_FALSE(has_diag_code(closed.diagnostics, DIAG_UNTERMINATED_COMMENT));
        REQUIRE(closed.tokens[0].comment_style == CommentStyle::LuaBlock);
        REQUIRE(closed.tokens[0].is_compat_error);

        const LexResult eq_block = lex_lua("--[==[ inner ]=] still comment ]==]");
        REQUIRE(has_diag_code(eq_block.diagnostics, DIAG_COMPAT_BLOCK_COMMENT));
        REQUIRE_FALSE(has_diag_code(eq_block.diagnostics, DIAG_UNTERMINATED_COMMENT));

        const LexResult unterminated = lex_lua("--[[ never closes");
        REQUIRE(has_diag_code(unterminated.diagnostics, DIAG_COMPAT_BLOCK_COMMENT));
        REQUIRE(has_diag_code(unterminated.diagnostics, DIAG_UNTERMINATED_COMMENT));
    }

    SECTION("Long brackets with = ([=[...]=]) trigger compat-long-bracket and unterminated-string") {
        const LexResult closed = lex_lua("local s = [==[ body ]=] ]=x ]==]");
        REQUIRE(has_diag_code(closed.diagnostics, DIAG_COMPAT_LONG_BRACKET));
        REQUIRE_FALSE(has_diag_code(closed.diagnostics, DIAG_UNTERMINATED_STRING));
        const auto sig = significant_tokens(closed);
        REQUIRE(sig[3].kind == TokenKind::String);
        REQUIRE(sig[3].string_style == StringStyle::EqLongBracket);
        REQUIRE(sig[3].is_compat_error);

        const LexResult unterminated = lex_lua("local s = [=[ never closes");
        REQUIRE(has_diag_code(unterminated.diagnostics, DIAG_COMPAT_LONG_BRACKET));
        REQUIRE(has_diag_code(unterminated.diagnostics, DIAG_UNTERMINATED_STRING));
    }

    SECTION("Length operator #, goto labels ::, and C-style operators != && ||") {
        const LexResult len_op = lex_lua("local n = #tbl");
        REQUIRE(has_diag_code(len_op.diagnostics, DIAG_COMPAT_LENGTH_OP));

        const LexResult label = lex_lua("::done::");
        REQUIRE(label.diagnostics.size() == 2);
        REQUIRE(label.diagnostics[0].code == DIAG_COMPAT_GOTO);
        REQUIRE(label.diagnostics[1].code == DIAG_COMPAT_GOTO);

        const LexResult c_ops = lex_lua("if a != b && c || d then end");
        REQUIRE(c_ops.diagnostics.size() == 3);
        REQUIRE(c_ops.diagnostics[0].code == DIAG_COMPAT_C_OPERATOR);
        REQUIRE(c_ops.diagnostics[0].message.find("~=") != std::string::npos);
        REQUIRE(c_ops.diagnostics[1].code == DIAG_COMPAT_C_OPERATOR);
        REQUIRE(c_ops.diagnostics[1].message.find("and") != std::string::npos);
        REQUIRE(c_ops.diagnostics[2].code == DIAG_COMPAT_C_OPERATOR);
        REQUIRE(c_ops.diagnostics[2].message.find("or") != std::string::npos);
    }

    SECTION("Unterminated strings and illegal characters") {
        const LexResult u_dbl = lex_lua("local s = \"unterminated\nx = 1");
        REQUIRE(has_diag_code(u_dbl.diagnostics, DIAG_UNTERMINATED_STRING));

        const LexResult u_cr = lex_lua("local s = \"unterminated\rx = 1");
        REQUIRE(has_diag_code(u_cr.diagnostics, DIAG_UNTERMINATED_STRING));

        const LexResult u_sgl = lex_lua("local s = 'unterminated\\");
        REQUIRE(has_diag_code(u_sgl.diagnostics, DIAG_UNTERMINATED_STRING));

        const LexResult u_long = lex_lua("local s = [[unterminated");
        REQUIRE(has_diag_code(u_long.diagnostics, DIAG_UNTERMINATED_STRING));

        // Trailing '[' at EOF and '--[' at EOF exercise match_long_bracket_open boundary
        const LexResult eof_bracket = lex_lua("[");
        REQUIRE(eof_bracket.diagnostics.empty());
        REQUIRE(significant_tokens(eof_bracket).size() == 1);
        REQUIRE(significant_tokens(eof_bracket)[0].is_punctuation("["));

        const LexResult eof_comment_bracket = lex_lua("--[");
        REQUIRE(eof_comment_bracket.diagnostics.empty());
        REQUIRE(eof_comment_bracket.tokens[0].comment_style == CommentStyle::LuaLine);

        const LexResult illegal = lex_lua("x = @ $ ! & | ~");
        REQUIRE(illegal.diagnostics.size() == 6);
        for (const auto& d : illegal.diagnostics) {
            REQUIRE(d.code == DIAG_ILLEGAL_CHAR);
        }
        const auto sig = significant_tokens(illegal);
        REQUIRE(sig[2].kind == TokenKind::Unknown);
        REQUIRE(sig[2].text == "@");
    }
}

TEST_CASE("Lua lexer tracks exact 1-based line, column, byte_offset, and byte_length", "[lua][lexer][offsets]") {
    SECTION("LF line endings and horizontal whitespace") {
        const std::string src = "  local\t\vx = 1\ny = 2\rz = 3";
        const LexResult lexed = lex_lua(src);
        REQUIRE(lexed.diagnostics.empty());

        const auto toks = significant_tokens(lexed);
        REQUIRE(toks.size() == 10);

        // `local`: offset 2, len 5, line 1, col 3
        REQUIRE(toks[0].text == "local");
        REQUIRE(toks[0].line == 1);
        REQUIRE(toks[0].column == 3);
        REQUIRE(toks[0].byte_offset == 2);
        REQUIRE(toks[0].byte_length == 5);

        // `y`: line 2, col 1
        REQUIRE(toks[4].text == "y");
        REQUIRE(toks[4].line == 2);
        REQUIRE(toks[4].column == 1);
        REQUIRE(src.substr(toks[4].byte_offset, toks[4].byte_length) == "y");

        // `z`: line 3, col 1 (after standalone CR)
        REQUIRE(toks[7].text == "z");
        REQUIRE(toks[7].line == 3);
        REQUIRE(toks[7].column == 1);
        REQUIRE(src.substr(toks[7].byte_offset, toks[7].byte_length) == "z");
    }

    SECTION("CRLF line endings preserve exact byte offsets") {
        const std::string src = "a = 1\r\n  b = \"hi\"\r\n";
        const LexResult lexed = lex_lua(src);
        REQUIRE(lexed.diagnostics.empty());

        const auto toks = significant_tokens(lexed);
        REQUIRE(toks.size() == 6);

        REQUIRE(toks[3].text == "b");
        REQUIRE(toks[3].line == 2);
        REQUIRE(toks[3].column == 3);
        REQUIRE(toks[3].byte_offset == 9);
        REQUIRE(toks[3].byte_length == 1);
        REQUIRE(src.substr(toks[3].byte_offset, toks[3].byte_length) == "b");

        REQUIRE(toks[5].text == "\"hi\"");
        REQUIRE(toks[5].line == 2);
        REQUIRE(toks[5].column == 7);
        REQUIRE(toks[5].byte_offset == 13);
        REQUIRE(toks[5].byte_length == 4);
        REQUIRE(src.substr(toks[5].byte_offset, toks[5].byte_length) == "\"hi\"");
    }
}
