/**
 * @file src/lua/refactor.cpp
 * @brief Byte-offset-accurate Lua string argument and identifier symbol renaming utilities.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <lua/formatter.hpp>

#include <lua/ast.hpp>
#include <lua/exceptions.hpp>
#include <lua/lexer.hpp>

#include <core/string_utils.hpp>

#include <algorithm>
#include <cstddef>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace lotm::lua {

    namespace {

        using lotm::core::is_ascii_alpha;
        using lotm::core::is_ascii_digit;

        struct ByteReplacement {
            std::size_t offset{ 0 };
            std::size_t length{ 0 };
            std::string replacement{};
        };

        [[nodiscard]] bool is_valid_identifier(
            std::string_view name,
            const LuaDialectProfile& profile
        ) noexcept {
            if (name.empty()) {
                return false;
            }
            if (!is_ascii_alpha(name[0]) && name[0] != '_') {
                return false;
            }
            for (std::size_t i = 1; i < name.size(); ++i) {
                if (!is_ascii_alpha(name[i]) && !is_ascii_digit(name[i]) && name[i] != '_') {
                    return false;
                }
            }
            return !is_dialect_keyword(profile, name);
        }

        [[nodiscard]] std::string apply_replacements(
            std::string_view source,
            std::vector<ByteReplacement>& edits,
            std::size_t& applied_count
        ) {
            applied_count = 0;
            if (edits.empty()) {
                return std::string{ source };
            }

            std::ranges::sort(edits, [](const ByteReplacement& a, const ByteReplacement& b) {
                return a.offset < b.offset;
            });

            std::string out;
            out.reserve(source.size() + 32);
            std::size_t cursor = 0;

            for (const ByteReplacement& edit : edits) {
                if (edit.offset < cursor || edit.offset + edit.length > source.size()) {
                    continue;
                }
                out.append(source.substr(cursor, edit.offset - cursor));
                out.append(edit.replacement);
                cursor = edit.offset + edit.length;
                ++applied_count;
            }
            out.append(source.substr(cursor));
            return out;
        }

    } // namespace

    std::string rename_string_argument(
        std::string_view source,
        std::span<const std::string_view> function_names,
        std::string_view old_value,
        std::string_view new_value,
        bool allow_ini_comments,
        LuaDialectId dialect,
        std::size_t* replacements_out
    ) {
        if (replacements_out != nullptr) {
            *replacements_out = 0;
        }
        if (source.size() > MAX_LUA_SCRIPT_SIZE) {
            throw LuaSecurityError(
                "Security abort: Lua script size (" + std::to_string(source.size()) +
                " bytes) exceeds maximum limit (" + std::to_string(MAX_LUA_SCRIPT_SIZE) + " bytes)"
            );
        }
        if (source.empty() || function_names.empty() || old_value == new_value) {
            return std::string{ source };
        }

        const LuaDocument doc = LuaParser::parse_string(
            source, "<refactor>", false, allow_ini_comments, dialect
        );

        // Slice and apply replacements strictly against doc.source (whose UTF-8 byte offsets match arg.byte_offset)
        const std::string_view doc_src = doc.source;
        std::vector<ByteReplacement> edits;
        for (const LuaCallSite& call : doc.calls) {
            bool callee_matches = false;
            for (const std::string_view fn_name : function_names) {
                if (call.callee == fn_name) {
                    callee_matches = true;
                    break;
                }
            }
            if (!callee_matches) {
                continue;
            }

            for (const LuaStringArg& arg : call.string_args) {
                if (arg.value != old_value) {
                    continue;
                }
                if (arg.byte_offset + arg.byte_length > doc_src.size()) {
                    continue;
                }
                const std::string_view orig_raw = doc_src.substr(arg.byte_offset, arg.byte_length);
                edits.push_back(ByteReplacement{
                    arg.byte_offset,
                    arg.byte_length,
                    quote_lua_string_like(new_value, orig_raw, arg.style)
                });
            }
        }

        std::size_t applied = 0;
        std::string updated = apply_replacements(doc_src, edits, applied);
        if (replacements_out != nullptr) {
            *replacements_out = applied;
        }
        return updated;
    }

    std::string rename_symbol(
        std::string_view source,
        std::string_view old_name,
        std::string_view new_name,
        bool allow_ini_comments,
        LuaDialectId dialect,
        std::size_t* replacements_out
    ) {
        if (replacements_out != nullptr) {
            *replacements_out = 0;
        }
        if (source.size() > MAX_LUA_SCRIPT_SIZE) {
            throw LuaSecurityError(
                "Security abort: Lua script size (" + std::to_string(source.size()) +
                " bytes) exceeds maximum limit (" + std::to_string(MAX_LUA_SCRIPT_SIZE) + " bytes)"
            );
        }

        const LuaDialectProfile& profile = get_dialect_profile(dialect);
        if (!is_valid_identifier(old_name, profile)) {
            throw LuaParseError("Invalid Lua source symbol identifier: '" + std::string{ old_name } + "'");
        }
        if (!is_valid_identifier(new_name, profile)) {
            throw LuaParseError("Invalid Lua target symbol identifier: '" + std::string{ new_name } + "'");
        }
        if (source.empty() || old_name == new_name) {
            return std::string{ source };
        }

        const LexResult lexed = lex_lua(source, allow_ini_comments, dialect);
        std::vector<const LuaToken*> sig;
        sig.reserve(lexed.tokens.size());
        for (const LuaToken& tok : lexed.tokens) {
            if (tok.is_significant()) {
                sig.push_back(&tok);
            }
        }

        std::vector<char> group_stack;
        std::vector<ByteReplacement> edits;

        for (std::size_t i = 0; i < sig.size(); ++i) {
            const LuaToken& tok = *sig[i];
            const LuaToken* prev_sig = (i > 0) ? sig[i - 1] : nullptr;
            const LuaToken* next_sig = (i + 1 < sig.size()) ? sig[i + 1] : nullptr;

            if (tok.is_punctuation("(") || tok.is_punctuation("{") || tok.is_punctuation("[")) {
                group_stack.push_back(tok.text[0]);
                continue;
            }
            if (tok.is_punctuation(")") || tok.is_punctuation("}") || tok.is_punctuation("]")) {
                if (!group_stack.empty()) {
                    group_stack.pop_back();
                }
                continue;
            }

            if (tok.kind == TokenKind::Identifier && tok.text == old_name) {
                const bool is_member = (prev_sig != nullptr &&
                    (prev_sig->is_operator(".") || prev_sig->is_operator(":")));
                const bool is_table_key = (!group_stack.empty() && group_stack.back() == '{' &&
                    next_sig != nullptr && next_sig->is_operator("=") &&
                    prev_sig != nullptr &&
                    (prev_sig->is_punctuation("{") || prev_sig->is_punctuation(",") || prev_sig->is_punctuation(";")));
                if (!is_member && !is_table_key) {
                    edits.push_back(ByteReplacement{
                        tok.byte_offset,
                        tok.byte_length,
                        std::string{ new_name }
                    });
                }
            }
        }

        std::size_t applied = 0;
        std::string updated = apply_replacements(source, edits, applied);
        if (replacements_out != nullptr) {
            *replacements_out = applied;
        }
        return updated;
    }

} // namespace lotm::lua
