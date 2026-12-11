/**
 * @file src/lua/linter.cpp
 * @brief Static Lua analyzer checking SAGE API arity, unused/shadowed locals, and unreachable code.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <lua/linter.hpp>

#include <lua/ast.hpp>
#include <lua/lexer.hpp>
#include <lua/sage_api.hpp>

#include <cstddef>
#include <string>
#include <string_view>
#include <unordered_set>
#include <vector>

namespace lotm::lua {

    namespace {

        struct TrackedLocal {
            std::string name{};
            std::size_t line{ 0 };
            std::size_t column{ 0 };
            bool is_param{ false };
            bool used{ false };
        };

        struct LintScope {
            std::vector<TrackedLocal> locals{};
            bool terminated{ false }; // True after `return` or `break` in this block
            bool unreachable_reported{ false };
        };

        [[nodiscard]] bool is_ignored_unused_name(std::string_view name) noexcept {
            return name.empty() || name[0] == '_' || name == "self" || name == "arg";
        }

        [[nodiscard]] bool is_block_closer_token(const LuaToken& tok) noexcept {
            return tok.kind == TokenKind::Keyword &&
                (tok.text == "end" || tok.text == "else" || tok.text == "elseif" || tok.text == "until");
        }

        [[nodiscard]] bool is_statement_start_keyword(const LuaToken& tok) noexcept {
            return tok.kind == TokenKind::Keyword &&
                (tok.text == "local" || tok.text == "if" || tok.text == "while" ||
                    tok.text == "for" || tok.text == "repeat" || tok.text == "do" ||
                    tok.text == "return" || tok.text == "break");
        }

        [[nodiscard]] std::string format_arity_range(std::size_t min_args, std::size_t max_args) {
            if (max_args == SAGE_API_VARIADIC) {
                return "at least " + std::to_string(min_args);
            }
            if (min_args == max_args) {
                return std::to_string(min_args);
            }
            return std::to_string(min_args) + ".." + std::to_string(max_args);
        }

        void check_sage_api_calls(
            const std::vector<LuaToken>& all_tokens,
            const std::vector<std::size_t>& sig,
            const LuaDocument& doc,
            std::vector<LuaDiagnostic>& diagnostics
        ) {
            // Map call start byte_offset -> token index in sig for argument literal inspection
            for (const LuaCallSite& call : doc.calls) {
                const SageApiSpec* spec = find_sage_api_function(call.callee);
                if (spec == nullptr) {
                    continue;
                }

                if (call.arg_count < spec->min_args || call.arg_count > spec->max_args) {
                    diagnostics.push_back(LuaDiagnostic{
                        "SAGE API '" + call.callee + "' expects " +
                            format_arity_range(spec->min_args, spec->max_args) +
                            " argument(s), got " + std::to_string(call.arg_count),
                        DiagnosticSeverity::Warning,
                        call.line,
                        call.column,
                        std::string{ DIAG_SAGE_API_ARITY }
                    });
                    continue;
                }

                if (spec->requires_string_arg && spec->primary_param_index < call.arg_count) {
                    // Check whether the primary argument is a bare numeric literal (definitely wrong type)
                    // while permitting string literals, variables, and expressions.
                    bool has_string_at_idx = false;
                    for (const auto& sarg : call.string_args) {
                        if (sarg.arg_index == spec->primary_param_index) {
                            has_string_at_idx = true;
                            break;
                        }
                    }
                    if (!has_string_at_idx) {
                        // Locate the '(' of this call by byte_offset and inspect the target argument's first token
                        for (std::size_t s = 0; s + 1 < sig.size(); ++s) {
                            const LuaToken& tok = all_tokens[sig[s]];
                            if (tok.byte_offset != call.byte_offset) {
                                continue;
                            }
                            std::size_t open_s = s + 1;
                            while (open_s < sig.size() && !all_tokens[sig[open_s]].is_punctuation("(")) {
                                ++open_s;
                            }
                            if (open_s >= sig.size()) {
                                break;
                            }
                            std::size_t cur = open_s + 1;
                            std::size_t depth = 1;
                            std::size_t arg_idx = 0;
                            std::size_t arg_tokens = 0;
                            const LuaToken* first_tok = nullptr;

                            while (cur < sig.size() && depth > 0) {
                                const LuaToken& atok = all_tokens[sig[cur]];
                                if (atok.is_punctuation("(") || atok.is_punctuation("{") || atok.is_punctuation("[")) {
                                    ++depth;
                                    if (depth == 2 && arg_idx == spec->primary_param_index) {
                                        ++arg_tokens;
                                        first_tok = nullptr;
                                    }
                                }
                                else if (atok.is_punctuation(")") || atok.is_punctuation("}") || atok.is_punctuation("]")) {
                                    --depth;
                                }
                                else if (depth == 1 && atok.is_punctuation(",")) {
                                    if (arg_idx == spec->primary_param_index) {
                                        break;
                                    }
                                    ++arg_idx;
                                    arg_tokens = 0;
                                    first_tok = nullptr;
                                }
                                else if (depth == 1 && arg_idx == spec->primary_param_index) {
                                    ++arg_tokens;
                                    if (arg_tokens == 1) {
                                        first_tok = &atok;
                                    }
                                    else {
                                        first_tok = nullptr;
                                    }
                                }
                                ++cur;
                            }

                            if (arg_tokens == 1 && first_tok != nullptr &&
                                (first_tok->kind == TokenKind::Number || first_tok->is_keyword("nil"))) {
                                diagnostics.push_back(LuaDiagnostic{
                                    "SAGE API '" + call.callee + "' expects a string literal for argument " +
                                        std::to_string(spec->primary_param_index + 1) +
                                        ", got '" + std::string{ first_tok->text } + "'",
                                    DiagnosticSeverity::Warning,
                                    first_tok->line,
                                    first_tok->column,
                                    std::string{ DIAG_SAGE_API_ARG_TYPE }
                                });
                            }
                            break;
                        }
                    }
                }
            }
        }

        void check_scopes_and_reachability(
            const std::vector<LuaToken>& all_tokens,
            const std::vector<std::size_t>& sig,
            const LuaLintOptions& options,
            std::vector<LuaDiagnostic>& diagnostics
        ) {
            std::vector<LintScope> scopes;
            scopes.emplace_back(); // File scope

            auto flush_top_scope = [&]() {
                if (scopes.empty()) {
                    return;
                }
                if (options.check_unused_locals) {
                    for (const TrackedLocal& loc : scopes.back().locals) {
                        if (!loc.used && !is_ignored_unused_name(loc.name)) {
                            diagnostics.push_back(LuaDiagnostic{
                                "Unused local " + std::string(loc.is_param ? "parameter" : "variable") +
                                    " '" + loc.name + "'",
                                DiagnosticSeverity::Warning,
                                loc.line,
                                loc.column,
                                std::string{ DIAG_UNUSED_LOCAL }
                            });
                        }
                    }
                }
                scopes.pop_back();
            };

            auto declare_local = [&](std::string_view name, std::size_t line, std::size_t col, bool is_param) {
                if (scopes.empty() || name.empty()) {
                    return;
                }
                if (options.check_shadowed_locals && !is_ignored_unused_name(name)) {
                    for (auto it = scopes.rbegin(); it != scopes.rend(); ++it) {
                        bool found = false;
                        for (const TrackedLocal& existing : it->locals) {
                            if (existing.name == name) {
                                diagnostics.push_back(LuaDiagnostic{
                                    "Local '" + std::string{ name } + "' shadows an existing local declared at line " +
                                        std::to_string(existing.line),
                                    DiagnosticSeverity::Warning,
                                    line,
                                    col,
                                    std::string{ DIAG_SHADOWED_LOCAL }
                                });
                                found = true;
                                break;
                            }
                        }
                        if (found) {
                            break;
                        }
                    }
                }
                scopes.back().locals.push_back(TrackedLocal{
                    std::string{ name },
                    line,
                    col,
                    is_param,
                    false
                });
            };

            auto mark_used = [&](std::string_view name) {
                for (auto it = scopes.rbegin(); it != scopes.rend(); ++it) {
                    for (auto lit = it->locals.rbegin(); lit != it->locals.rend(); ++lit) {
                        if (lit->name == name) {
                            lit->used = true;
                            return;
                        }
                    }
                }
            };

            std::size_t group_depth = 0;
            bool in_local_decl = false;
            std::size_t local_decl_depth = 0;
            bool in_return_expr = false;
            std::size_t return_line = 0;
            bool in_until_expr = false;
            std::size_t until_line = 0;
            bool in_for_header = false;
            bool for_seen_sep = false;

            const std::size_t n = sig.size();
            for (std::size_t s = 0; s < n; ++s) {
                const LuaToken& tok = all_tokens[sig[s]];
                const LuaToken* prev = (s > 0) ? &all_tokens[sig[s - 1]] : nullptr;
                const LuaToken* next = (s + 1 < n) ? &all_tokens[sig[s + 1]] : nullptr;

                // Flush `repeat ... until <cond>` scope once the `until` condition expression completes
                if (in_until_expr && group_depth == 0) {
                    const bool ends_until =
                        is_block_closer_token(tok) ||
                        tok.is_punctuation(";") ||
                        is_statement_start_keyword(tok) ||
                        (tok.line > until_line && prev != nullptr &&
                            prev->kind != TokenKind::Operator && !prev->is_punctuation(",") &&
                            !prev->is_keyword("and") && !prev->is_keyword("or") && !prev->is_keyword("not"));
                    if (ends_until) {
                        in_until_expr = false;
                        if (scopes.size() > 1) {
                            flush_top_scope();
                        }
                    }
                }

                // End `return <expr...>` when hitting a block closer, semicolon, statement keyword, or new statement line
                if (in_return_expr && group_depth == 0) {
                    if (is_block_closer_token(tok) || tok.is_punctuation(";")) {
                        in_return_expr = false;
                    }
                    else if (is_statement_start_keyword(tok)) {
                        in_return_expr = false;
                    }
                    else if (tok.line > return_line && prev != nullptr &&
                        prev->kind != TokenKind::Operator && !prev->is_punctuation(",") &&
                        !prev->is_keyword("and") && !prev->is_keyword("or") && !prev->is_keyword("not")) {
                        in_return_expr = false;
                    }
                }

                // Report unreachable code after `return` / `break` in current block
                if (options.check_unreachable_code && !scopes.empty() &&
                    scopes.back().terminated && !in_return_expr && group_depth == 0) {
                    if (!is_block_closer_token(tok) && !tok.is_punctuation(";")) {
                        if (!scopes.back().unreachable_reported) {
                            scopes.back().unreachable_reported = true;
                            diagnostics.push_back(LuaDiagnostic{
                                "Unreachable code after 'return' or 'break'",
                                DiagnosticSeverity::Warning,
                                tok.line,
                                tok.column,
                                std::string{ DIAG_UNREACHABLE_CODE }
                            });
                        }
                    }
                }

                // Track grouping depth
                if (tok.is_punctuation("(") || tok.is_punctuation("{") || tok.is_punctuation("[")) {
                    ++group_depth;
                    continue;
                }
                if (tok.is_punctuation(")") || tok.is_punctuation("}") || tok.is_punctuation("]")) {
                    if (group_depth > 0) {
                        --group_depth;
                    }
                    continue;
                }

                // Track `for` header variables
                if (in_for_header) {
                    if (tok.is_keyword("do")) {
                        in_for_header = false;
                        for_seen_sep = false;
                        continue;
                    }
                    if (group_depth == 0 && !for_seen_sep) {
                        if (tok.is_operator("=") || (tok.kind == TokenKind::Identifier && tok.text == "in")) {
                            for_seen_sep = true;
                            continue;
                        }
                        if (tok.kind == TokenKind::Identifier) {
                            declare_local(tok.text, tok.line, tok.column, false);
                            continue;
                        }
                        if (tok.is_punctuation(",")) {
                            continue;
                        }
                    }
                }

                // Track `local a, b` declarations
                if (in_local_decl && group_depth == local_decl_depth) {
                    if (tok.kind == TokenKind::Identifier) {
                        declare_local(tok.text, tok.line, tok.column, false);
                        continue;
                    }
                    if (tok.is_punctuation(",")) {
                        continue;
                    }
                    in_local_decl = false;
                    if (tok.is_operator("=")) {
                        continue;
                    }
                }

                // Keywords
                if (tok.kind == TokenKind::Keyword) {
                    if (tok.text == "local") {
                        in_local_decl = true;
                        local_decl_depth = group_depth;
                        continue;
                    }
                    if (tok.text == "return") {
                        if (!scopes.empty()) {
                            scopes.back().terminated = true;
                        }
                        in_return_expr = true;
                        return_line = tok.line;
                        continue;
                    }
                    if (tok.text == "break") {
                        if (!scopes.empty()) {
                            scopes.back().terminated = true;
                        }
                        continue;
                    }
                    if (tok.text == "then" || tok.text == "repeat") {
                        scopes.emplace_back();
                        continue;
                    }
                    if (tok.text == "for") {
                        scopes.emplace_back();
                        in_for_header = true;
                        for_seen_sep = false;
                        continue;
                    }
                    if (tok.text == "do") {
                        scopes.emplace_back();
                        continue;
                    }
                    if (tok.text == "elseif" || tok.text == "else") {
                        if (scopes.size() > 1) {
                            flush_top_scope();
                        }
                        if (tok.text == "else") {
                            scopes.emplace_back();
                        }
                        continue;
                    }
                    if (tok.text == "end") {
                        if (scopes.size() > 1) {
                            flush_top_scope();
                        }
                        continue;
                    }
                    if (tok.text == "until") {
                        in_until_expr = true;
                        until_line = tok.line;
                        continue;
                    }
                    if (tok.text == "function") {
                        const bool is_local_fn = (prev != nullptr && prev->is_keyword("local"));
                        std::size_t cursor = s + 1;
                        if (cursor < n && all_tokens[sig[cursor]].kind == TokenKind::Identifier) {
                            const LuaToken& name_tok = all_tokens[sig[cursor]];
                            bool dotted = false;
                            ++cursor;
                            while (cursor + 1 < n &&
                                (all_tokens[sig[cursor]].is_operator(".") || all_tokens[sig[cursor]].is_operator(":")) &&
                                all_tokens[sig[cursor + 1]].kind == TokenKind::Identifier) {
                                dotted = true;
                                cursor += 2;
                            }
                            if (is_local_fn && !dotted) {
                                declare_local(name_tok.text, name_tok.line, name_tok.column, false);
                            }
                            else if (!is_local_fn && dotted) {
                                mark_used(name_tok.text);
                            }
                        }

                        scopes.emplace_back();
                        if (cursor < n && all_tokens[sig[cursor]].is_punctuation("(")) {
                            ++cursor;
                            while (cursor < n && !all_tokens[sig[cursor]].is_punctuation(")")) {
                                const LuaToken& ptok = all_tokens[sig[cursor]];
                                if (ptok.kind == TokenKind::Identifier) {
                                    declare_local(ptok.text, ptok.line, ptok.column, true);
                                }
                                else if (!ptok.is_punctuation(",") && !ptok.is_operator("...")) {
                                    break;
                                }
                                ++cursor;
                            }
                            if (cursor < n && all_tokens[sig[cursor]].is_punctuation(")")) {
                                s = cursor;
                            }
                            else {
                                s = cursor - 1;
                            }
                        }
                        else {
                            s = cursor - 1;
                        }
                        continue;
                    }
                    continue;
                }

                // Identifier references mark enclosing locals as used
                if (tok.kind == TokenKind::Identifier) {
                    const bool is_member = (prev != nullptr && (prev->is_operator(".") || prev->is_operator(":")));
                    const bool is_table_key = (group_depth > 0 && next != nullptr && next->is_operator("=") &&
                        prev != nullptr && (prev->is_punctuation("{") || prev->is_punctuation(",") || prev->is_punctuation(";")));
                    if (!is_member && !is_table_key) {
                        mark_used(tok.text);
                    }
                }
            }

            while (!scopes.empty()) {
                flush_top_scope();
            }
        }

    } // namespace

    std::vector<LuaDiagnostic> lint_lua(
        std::string_view source,
        const LuaLintOptions& options
    ) {
        if (source.size() > MAX_LUA_SCRIPT_SIZE) {
            return validate_lua(source, options.allow_ini_comments, options.dialect);
        }

        // Parse non-strict (catching depth security errors cleanly via validate_lua)
        std::vector<LuaDiagnostic> diagnostics = validate_lua(
            source, options.allow_ini_comments, options.dialect
        );

        const LexResult lexed = lex_lua(source, options.allow_ini_comments, options.dialect);
        std::vector<std::size_t> sig;
        sig.reserve(lexed.tokens.size());
        for (std::size_t i = 0; i < lexed.tokens.size(); ++i) {
            if (lexed.tokens[i].is_significant()) {
                sig.push_back(i);
            }
        }

        if (options.check_sage_api) {
            // Only extract calls if depth wasn't exceeded
            bool depth_err = false;
            for (const auto& d : diagnostics) {
                if (d.code == DIAG_DEPTH_EXCEEDED) {
                    depth_err = true;
                    break;
                }
            }
            if (!depth_err) {
                LuaDocument doc = LuaParser::parse_string(
                    source, "<script>", false, options.allow_ini_comments, options.dialect
                );
                check_sage_api_calls(lexed.tokens, sig, doc, diagnostics);
            }
        }

        if (options.check_unused_locals || options.check_shadowed_locals || options.check_unreachable_code) {
            check_scopes_and_reachability(lexed.tokens, sig, options, diagnostics);
        }

        return diagnostics;
    }

} // namespace lotm::lua
