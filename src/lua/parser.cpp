/**
 * @file src/lua/parser.cpp
 * @brief Iterative stack-based structural Lua parser, symbol extractor, and dialect validator.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <lua/ast.hpp>

#include <core/encoding.hpp>
#include <core/exceptions.hpp>
#include <core/mmap_file.hpp>
#include <core/path_utils.hpp>
#include <core/string_utils.hpp>

#include <cstddef>
#include <filesystem>
#include <optional>
#include <string>
#include <string_view>
#include <unordered_set>
#include <utility>
#include <vector>

namespace lotm::lua {

    namespace {

        using lotm::core::ends_with_ci;
        using lotm::core::utf8_to_path;

        enum class BlockKind : std::uint8_t {
            If,
            ElseIf,
            Else,
            While,
            For,
            Repeat,
            Function,
            Do
        };

        enum class HeaderState : std::uint8_t {
            None,
            ExpectThen,
            ExpectDo,
            ExpectForHeader
        };

        struct BlockFrame {
            BlockKind kind{ BlockKind::Do };
            HeaderState header_state{ HeaderState::None };
            bool has_cond_tokens{ false };
            std::size_t open_line{ 1 };
            std::size_t open_col{ 1 };
            std::size_t group_depth_at_open{ 0 };
            std::optional<std::size_t> function_index{};
            // For-loop header tracking
            bool for_seen_eq{ false };
            bool for_seen_in{ false };
            std::size_t for_var_count{ 0 };
            bool for_has_rhs_tokens{ false };
            bool for_rhs_has_call{ false };
        };

        struct GroupFrame {
            char open_char{ '(' };
            std::size_t line{ 1 };
            std::size_t col{ 1 };
            bool is_func_param_list{ false };
        };

        [[nodiscard]] constexpr const char* block_kind_name(BlockKind kind) noexcept {
            switch (kind) {
            case BlockKind::If: return "if";
            case BlockKind::ElseIf: return "elseif";
            case BlockKind::Else: return "else";
            case BlockKind::While: return "while";
            case BlockKind::For: return "for";
            case BlockKind::Repeat: return "repeat";
            case BlockKind::Function: return "function";
            case BlockKind::Do: return "do";
            }
            return "block";
        }

        [[nodiscard]] constexpr char matching_opener(char closer) noexcept {
            switch (closer) {
            case ')': return '(';
            case '}': return '{';
            case ']': return '[';
            default: return '\0';
            }
        }

        [[nodiscard]] constexpr bool ends_expression(const LuaToken& tok) noexcept {
            if (tok.kind == TokenKind::Identifier ||
                tok.kind == TokenKind::Number ||
                tok.kind == TokenKind::String) {
                return true;
            }
            if (tok.kind == TokenKind::Keyword &&
                (tok.text == "nil" || tok.text == "true" || tok.text == "false" || tok.text == "end")) {
                return true;
            }
            if (tok.kind == TokenKind::Punctuation &&
                (tok.text == ")" || tok.text == "]" || tok.text == "}")) {
                return true;
            }
            return false;
        }

        [[nodiscard]] bool is_local_in_scopes(
            const std::vector<std::vector<std::string>>& scopes,
            std::string_view name
        ) noexcept {
            for (auto it = scopes.rbegin(); it != scopes.rend(); ++it) {
                for (const std::string& local_name : *it) {
                    if (local_name == name) {
                        return true;
                    }
                }
            }
            return false;
        }

        struct ParseStateResult {
            bool depth_exceeded{ false };
        };

        [[nodiscard]] ParseStateResult analyze_tokens_into_document(
            const std::vector<LuaToken>& all_tokens,
            LuaDocument& doc
        ) {
            const LuaDialectProfile& profile = get_dialect_profile(doc.dialect);
            ParseStateResult state_result;

            std::vector<std::size_t> sig;
            sig.reserve(all_tokens.size());
            for (std::size_t i = 0; i < all_tokens.size(); ++i) {
                if (all_tokens[i].is_significant()) {
                    sig.push_back(i);
                }
            }

            std::vector<BlockFrame> block_stack;
            std::vector<GroupFrame> group_stack;
            std::vector<std::vector<std::string>> local_scopes;
            local_scopes.emplace_back(); // File-level scope

            std::unordered_set<std::string> seen_globals;

            auto record_depth_exceeded = [&](std::size_t line, std::size_t col) {
                state_result.depth_exceeded = true;
                doc.diagnostics.push_back(LuaDiagnostic{
                    "Security abort: Lua nesting depth exceeds maximum limit (" +
                        std::to_string(MAX_LUA_DEPTH) + ")",
                    DiagnosticSeverity::Error,
                    line,
                    col,
                    std::string{ DIAG_DEPTH_EXCEEDED }
                });
            };

            auto push_block = [&](BlockFrame frame) -> bool {
                if (block_stack.size() + group_stack.size() >= MAX_LUA_DEPTH) {
                    record_depth_exceeded(frame.open_line, frame.open_col);
                    return false;
                }
                block_stack.push_back(std::move(frame));
                local_scopes.emplace_back();
                return true;
            };

            auto pop_block = [&]() {
                if (!block_stack.empty()) {
                    block_stack.pop_back();
                }
                if (local_scopes.size() > 1) {
                    local_scopes.pop_back();
                }
            };

            auto push_group = [&](GroupFrame frame) -> bool {
                if (block_stack.size() + group_stack.size() >= MAX_LUA_DEPTH) {
                    record_depth_exceeded(frame.line, frame.col);
                    return false;
                }
                group_stack.push_back(frame);
                return true;
            };

            auto add_local = [&](std::string_view name, std::size_t line, std::size_t col, bool is_param) {
                if (name.empty()) {
                    return;
                }
                local_scopes.back().emplace_back(name);
                doc.locals.push_back(LuaLocalInfo{
                    std::string{ name },
                    line,
                    col,
                    local_scopes.size() - 1,
                    is_param
                });
            };

            auto finalize_pending_header_error = [&](BlockFrame& frame, std::size_t line, std::size_t col) {
                if (frame.header_state == HeaderState::ExpectThen) {
                    doc.diagnostics.push_back(LuaDiagnostic{
                        "Missing 'then' for '" + std::string{ block_kind_name(frame.kind) } + "' block",
                        DiagnosticSeverity::Error,
                        line,
                        col,
                        std::string{ DIAG_MISSING_THEN }
                    });
                    frame.header_state = HeaderState::None;
                }
                else if (frame.header_state == HeaderState::ExpectDo ||
                    frame.header_state == HeaderState::ExpectForHeader) {
                    doc.diagnostics.push_back(LuaDiagnostic{
                        "Missing 'do' for '" + std::string{ block_kind_name(frame.kind) } + "' block",
                        DiagnosticSeverity::Error,
                        line,
                        col,
                        std::string{ DIAG_MISSING_DO }
                    });
                    frame.header_state = HeaderState::None;
                }
            };

            // Track local declaration list state: `local a, b = ...`
            bool in_local_decl = false;
            std::size_t local_decl_group_depth = 0;

            // Track indices of identifiers already consumed as function declaration names or call callees
            std::size_t skip_until_sig = 0;

            const std::size_t n = sig.size();
            for (std::size_t s = 0; s < n; ++s) {
                const LuaToken& tok = all_tokens[sig[s]];
                const LuaToken* prev = (s > 0) ? &all_tokens[sig[s - 1]] : nullptr;
                const LuaToken* next = (s + 1 < n) ? &all_tokens[sig[s + 1]] : nullptr;

                // Update header token tracking for active if/elseif/while/for header
                if (!block_stack.empty() && group_stack.size() >= block_stack.back().group_depth_at_open) {
                    BlockFrame& top = block_stack.back();
                    if (top.header_state == HeaderState::ExpectThen &&
                        !tok.is_keyword("then") && !tok.is_keyword("else") &&
                        !tok.is_keyword("elseif") && !tok.is_keyword("end")) {
                        top.has_cond_tokens = true;
                    }
                    else if (top.header_state == HeaderState::ExpectDo &&
                        !tok.is_keyword("do") && !tok.is_keyword("end")) {
                        top.has_cond_tokens = true;
                    }
                    else if (top.header_state == HeaderState::ExpectForHeader &&
                        !tok.is_keyword("do") && !tok.is_keyword("end")) {
                        if (group_stack.size() == top.group_depth_at_open) {
                            if (tok.is_operator("=") && !top.for_seen_in) {
                                top.for_seen_eq = true;
                            }
                            else if (tok.kind == TokenKind::Identifier && tok.text == "in" && !top.for_seen_eq) {
                                top.for_seen_in = true;
                            }
                            else if (!top.for_seen_eq && !top.for_seen_in && tok.kind == TokenKind::Identifier) {
                                ++top.for_var_count;
                                add_local(tok.text, tok.line, tok.column, false);
                            }
                            else if (top.for_seen_in) {
                                top.for_has_rhs_tokens = true;
                                if (tok.kind == TokenKind::Identifier && next != nullptr &&
                                    (next->is_punctuation("(") || next->kind == TokenKind::String || next->is_punctuation("{"))) {
                                    top.for_rhs_has_call = true;
                                }
                            }
                            else if (top.for_seen_eq) {
                                top.for_has_rhs_tokens = true;
                            }
                        }
                    }
                }

                // Exit `local a, b` declaration list on '=' or any non-ident/non-comma token
                if (in_local_decl && group_stack.size() == local_decl_group_depth) {
                    if (tok.kind == TokenKind::Identifier) {
                        add_local(tok.text, tok.line, tok.column, false);
                        continue;
                    }
                    if (tok.is_punctuation(",")) {
                        continue;
                    }
                    if (tok.is_keyword("function")) {
                        // `local function foo(...)` handled below
                        in_local_decl = false;
                    }
                    else {
                        in_local_decl = false;
                    }
                }

                // Grouping openers & closers
                if (tok.kind == TokenKind::Punctuation &&
                    (tok.text == "(" || tok.text == "{" || tok.text == "[")) {
                    push_group(GroupFrame{ tok.text[0], tok.line, tok.column, false });
                    continue;
                }

                if (tok.kind == TokenKind::Punctuation &&
                    (tok.text == ")" || tok.text == "}" || tok.text == "]")) {
                    const char expected = matching_opener(tok.text[0]);
                    if (group_stack.empty()) {
                        doc.diagnostics.push_back(LuaDiagnostic{
                            "Unexpected closing delimiter '" + std::string{ tok.text } + "'",
                            DiagnosticSeverity::Error,
                            tok.line,
                            tok.column,
                            std::string{ DIAG_UNMATCHED_GROUPING }
                        });
                    }
                    else if (group_stack.back().open_char != expected) {
                        doc.diagnostics.push_back(LuaDiagnostic{
                            "Mismatched closing delimiter '" + std::string{ tok.text } +
                                "' (expected closing for '" + std::string(1, group_stack.back().open_char) + "')",
                            DiagnosticSeverity::Error,
                            tok.line,
                            tok.column,
                            std::string{ DIAG_UNMATCHED_GROUPING }
                        });
                    }
                    else {
                        group_stack.pop_back();
                    }
                    continue;
                }

                // Dialect check: '%' binary modulo vs Lua 4.0 unary '%ident' upvalue
                if (tok.is_operator("%")) {
                    const bool is_binary = (prev != nullptr && ends_expression(*prev));
                    if (is_binary) {
                        if (!profile.supports_modulo_operator) {
                            doc.diagnostics.push_back(LuaDiagnostic{
                                "Binary modulo operator ('%') is not supported in " +
                                    std::string{ profile.display_name },
                                DiagnosticSeverity::Error,
                                tok.line,
                                tok.column,
                                std::string{ DIAG_COMPAT_MODULO_OP }
                            });
                        }
                    }
                    else if (next != nullptr && next->kind == TokenKind::Identifier) {
                        if (!profile.supports_upvalue_percent) {
                            doc.diagnostics.push_back(LuaDiagnostic{
                                "Upvalue prefix ('%ident') is not supported in " +
                                    std::string{ profile.display_name },
                                DiagnosticSeverity::Error,
                                tok.line,
                                tok.column,
                                std::string{ DIAG_COMPAT_UPVALUE_PERCENT }
                            });
                        }
                    }
                    else if (!profile.supports_modulo_operator) {
                        doc.diagnostics.push_back(LuaDiagnostic{
                            "Operator '%' is not supported in " +
                                std::string{ profile.display_name },
                            DiagnosticSeverity::Error,
                            tok.line,
                            tok.column,
                            std::string{ DIAG_COMPAT_MODULO_OP }
                        });
                    }
                    continue;
                }

                // Dialect check: '...' outside function parameter list
                if (tok.is_operator("...")) {
                    const bool in_param_list = (!group_stack.empty() && group_stack.back().is_func_param_list);
                    if (!in_param_list && !profile.supports_vararg_expr) {
                        doc.diagnostics.push_back(LuaDiagnostic{
                            "Vararg expression ('...') inside function body is not supported in " +
                                std::string{ profile.display_name } + " (use implicit 'arg' table)",
                            DiagnosticSeverity::Error,
                            tok.line,
                            tok.column,
                            std::string{ DIAG_COMPAT_VARARG_EXPR }
                        });
                    }
                    continue;
                }

                // Keywords governing block structure
                if (tok.kind == TokenKind::Keyword) {
                    if (tok.text == "local") {
                        in_local_decl = true;
                        local_decl_group_depth = group_stack.size();
                        continue;
                    }
                    if (tok.text == "if") {
                        push_block(BlockFrame{
                            BlockKind::If,
                            HeaderState::ExpectThen,
                            false,
                            tok.line,
                            tok.column,
                            group_stack.size(),
                            std::nullopt
                        });
                        continue;
                    }
                    if (tok.text == "elseif") {
                        if (block_stack.empty() ||
                            (block_stack.back().kind != BlockKind::If && block_stack.back().kind != BlockKind::ElseIf)) {
                            doc.diagnostics.push_back(LuaDiagnostic{
                                "Unexpected 'elseif' outside 'if' block",
                                DiagnosticSeverity::Error,
                                tok.line,
                                tok.column,
                                std::string{ DIAG_UNEXPECTED_CLOSER }
                            });
                        }
                        else {
                            finalize_pending_header_error(block_stack.back(), tok.line, tok.column);
                            pop_block();
                            push_block(BlockFrame{
                                BlockKind::ElseIf,
                                HeaderState::ExpectThen,
                                false,
                                tok.line,
                                tok.column,
                                group_stack.size(),
                                std::nullopt
                            });
                        }
                        continue;
                    }
                    if (tok.text == "else") {
                        if (block_stack.empty() ||
                            (block_stack.back().kind != BlockKind::If && block_stack.back().kind != BlockKind::ElseIf)) {
                            doc.diagnostics.push_back(LuaDiagnostic{
                                "Unexpected 'else' outside 'if' block",
                                DiagnosticSeverity::Error,
                                tok.line,
                                tok.column,
                                std::string{ DIAG_UNEXPECTED_CLOSER }
                            });
                        }
                        else {
                            finalize_pending_header_error(block_stack.back(), tok.line, tok.column);
                            pop_block();
                            push_block(BlockFrame{
                                BlockKind::Else,
                                HeaderState::None,
                                true,
                                tok.line,
                                tok.column,
                                group_stack.size(),
                                std::nullopt
                            });
                        }
                        continue;
                    }
                    if (tok.text == "then") {
                        if (!block_stack.empty() && block_stack.back().header_state == HeaderState::ExpectThen) {
                            if (!block_stack.back().has_cond_tokens) {
                                doc.diagnostics.push_back(LuaDiagnostic{
                                    "Empty condition before 'then'",
                                    DiagnosticSeverity::Error,
                                    tok.line,
                                    tok.column,
                                    std::string{ DIAG_EMPTY_CONDITION }
                                });
                            }
                            block_stack.back().header_state = HeaderState::None;
                        }
                        else {
                            doc.diagnostics.push_back(LuaDiagnostic{
                                "Unexpected 'then' without matching 'if' or 'elseif'",
                                DiagnosticSeverity::Error,
                                tok.line,
                                tok.column,
                                std::string{ DIAG_UNEXPECTED_CLOSER }
                            });
                        }
                        continue;
                    }
                    if (tok.text == "while") {
                        push_block(BlockFrame{
                            BlockKind::While,
                            HeaderState::ExpectDo,
                            false,
                            tok.line,
                            tok.column,
                            group_stack.size(),
                            std::nullopt
                        });
                        continue;
                    }
                    if (tok.text == "for") {
                        push_block(BlockFrame{
                            BlockKind::For,
                            HeaderState::ExpectForHeader,
                            false,
                            tok.line,
                            tok.column,
                            group_stack.size(),
                            std::nullopt
                        });
                        continue;
                    }
                    if (tok.text == "do") {
                        if (!block_stack.empty() && block_stack.back().header_state == HeaderState::ExpectDo) {
                            if (!block_stack.back().has_cond_tokens) {
                                doc.diagnostics.push_back(LuaDiagnostic{
                                    "Empty condition before 'do'",
                                    DiagnosticSeverity::Error,
                                    tok.line,
                                    tok.column,
                                    std::string{ DIAG_EMPTY_CONDITION }
                                });
                            }
                            block_stack.back().header_state = HeaderState::None;
                        }
                        else if (!block_stack.empty() && block_stack.back().header_state == HeaderState::ExpectForHeader) {
                            BlockFrame& top = block_stack.back();
                            if (top.for_var_count == 0 || (!top.for_seen_eq && !top.for_seen_in) || !top.for_has_rhs_tokens) {
                                doc.diagnostics.push_back(LuaDiagnostic{
                                    "Incomplete 'for' header before 'do'",
                                    DiagnosticSeverity::Error,
                                    tok.line,
                                    tok.column,
                                    std::string{ DIAG_EMPTY_CONDITION }
                                });
                            }
                            else if (top.for_seen_in) {
                                const bool is_generic = top.for_rhs_has_call || top.for_var_count != 2;
                                if (is_generic && !profile.supports_generic_for) {
                                    doc.diagnostics.push_back(LuaDiagnostic{
                                        "Generic iterator 'for' loop is not supported in " +
                                            std::string{ profile.display_name } + " (use 'for k, v in tbl do')",
                                        DiagnosticSeverity::Error,
                                        top.open_line,
                                        top.open_col,
                                        std::string{ DIAG_COMPAT_GENERIC_FOR }
                                    });
                                }
                                else if (!is_generic && !profile.supports_table_for) {
                                    doc.diagnostics.push_back(LuaDiagnostic{
                                        "Lua 4.0 table 'for k, v in tbl do' loop is not supported in " +
                                            std::string{ profile.display_name },
                                        DiagnosticSeverity::Error,
                                        top.open_line,
                                        top.open_col,
                                        std::string{ DIAG_COMPAT_TABLE_FOR }
                                    });
                                }
                            }
                            top.header_state = HeaderState::None;
                        }
                        else {
                            push_block(BlockFrame{
                                BlockKind::Do,
                                HeaderState::None,
                                true,
                                tok.line,
                                tok.column,
                                group_stack.size(),
                                std::nullopt
                            });
                        }
                        continue;
                    }
                    if (tok.text == "repeat") {
                        push_block(BlockFrame{
                            BlockKind::Repeat,
                            HeaderState::None,
                            true,
                            tok.line,
                            tok.column,
                            group_stack.size(),
                            std::nullopt
                        });
                        continue;
                    }
                    if (tok.text == "until") {
                        if (block_stack.empty() || block_stack.back().kind != BlockKind::Repeat) {
                            doc.diagnostics.push_back(LuaDiagnostic{
                                "Unexpected 'until' without matching 'repeat'",
                                DiagnosticSeverity::Error,
                                tok.line,
                                tok.column,
                                std::string{ DIAG_UNEXPECTED_CLOSER }
                            });
                        }
                        else {
                            pop_block();
                        }
                        continue;
                    }
                    if (tok.text == "function") {
                        const bool is_local_fn = (prev != nullptr && prev->is_keyword("local"));
                        LuaFunctionInfo fn_info;
                        fn_info.is_local = is_local_fn;
                        fn_info.start_line = tok.line;

                        std::size_t cursor = s + 1;
                        if (cursor < n && all_tokens[sig[cursor]].kind == TokenKind::Identifier) {
                            fn_info.name = std::string{ all_tokens[sig[cursor]].text };
                            const std::size_t name_line = all_tokens[sig[cursor]].line;
                            const std::size_t name_col = all_tokens[sig[cursor]].column;
                            ++cursor;
                            while (cursor + 1 < n &&
                                (all_tokens[sig[cursor]].is_operator(".") || all_tokens[sig[cursor]].is_operator(":")) &&
                                all_tokens[sig[cursor + 1]].kind == TokenKind::Identifier) {
                                fn_info.name.append(all_tokens[sig[cursor]].text);
                                fn_info.name.append(all_tokens[sig[cursor + 1]].text);
                                cursor += 2;
                            }
                            if (is_local_fn && fn_info.name.find('.') == std::string::npos &&
                                fn_info.name.find(':') == std::string::npos) {
                                add_local(fn_info.name, name_line, name_col, false);
                            }
                        }

                        const std::size_t fn_idx = doc.functions.size();
                        doc.functions.push_back(fn_info);

                        const bool pushed = push_block(BlockFrame{
                            BlockKind::Function,
                            HeaderState::None,
                            true,
                            tok.line,
                            tok.column,
                            group_stack.size(),
                            fn_idx
                        });

                        // Parse parameter list `(...)` directly so `...` inside params is distinguished
                        if (cursor < n && all_tokens[sig[cursor]].is_punctuation("(")) {
                            const LuaToken& open_p = all_tokens[sig[cursor]];
                            const bool p_pushed = push_group(GroupFrame{ '(', open_p.line, open_p.column, true });
                            ++cursor;
                            while (cursor < n && !all_tokens[sig[cursor]].is_punctuation(")")) {
                                const LuaToken& ptok = all_tokens[sig[cursor]];
                                if (ptok.kind == TokenKind::Identifier) {
                                    doc.functions[fn_idx].params.emplace_back(ptok.text);
                                    if (pushed) {
                                        add_local(ptok.text, ptok.line, ptok.column, true);
                                    }
                                }
                                else if (ptok.is_operator("...")) {
                                    doc.functions[fn_idx].is_vararg = true;
                                }
                                else if (!ptok.is_punctuation(",")) {
                                    break;
                                }
                                ++cursor;
                            }
                            if (cursor < n && all_tokens[sig[cursor]].is_punctuation(")")) {
                                if (p_pushed && !group_stack.empty()) {
                                    group_stack.pop_back();
                                }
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
                    if (tok.text == "end") {
                        if (block_stack.empty() || block_stack.back().kind == BlockKind::Repeat) {
                            doc.diagnostics.push_back(LuaDiagnostic{
                                "Unexpected 'end' without matching block opener",
                                DiagnosticSeverity::Error,
                                tok.line,
                                tok.column,
                                std::string{ DIAG_UNEXPECTED_CLOSER }
                            });
                        }
                        else {
                            finalize_pending_header_error(block_stack.back(), tok.line, tok.column);
                            if (block_stack.back().kind == BlockKind::Function &&
                                block_stack.back().function_index.has_value()) {
                                doc.functions[*block_stack.back().function_index].end_line = tok.line;
                            }
                            pop_block();
                        }
                        continue;
                    }
                    continue;
                }

                // Dialect check: `goto <label>` in dialects without goto (Lua 4.0)
                if (tok.kind == TokenKind::Identifier && tok.text == "goto" && !profile.supports_goto) {
                    const bool is_member = (prev != nullptr && (prev->is_operator(".") || prev->is_operator(":")));
                    if (!is_member && next != nullptr && next->kind == TokenKind::Identifier &&
                        next->line == tok.line) {
                        doc.diagnostics.push_back(LuaDiagnostic{
                            "'goto' statement is not supported in " +
                                std::string{ profile.display_name },
                            DiagnosticSeverity::Error,
                            tok.line,
                            tok.column,
                            std::string{ DIAG_COMPAT_GOTO }
                        });
                        continue;
                    }
                }

                // Call-site extraction & global reference collection for identifiers
                if (tok.kind == TokenKind::Identifier) {
                    const bool is_member = (prev != nullptr && (prev->is_operator(".") || prev->is_operator(":")));
                    const bool is_table_key = (!group_stack.empty() && group_stack.back().open_char == '{' &&
                        next != nullptr && next->is_operator("="));

                    // Skip `in` inside a `for` header
                    const bool is_for_in_kw = (!block_stack.empty() &&
                        block_stack.back().header_state == HeaderState::ExpectForHeader &&
                        tok.text == "in");

                    if (!is_member && !is_table_key && !is_for_in_kw &&
                        !is_local_in_scopes(local_scopes, tok.text)) {
                        std::string global_name{ tok.text };
                        if (seen_globals.insert(global_name).second) {
                            doc.globals.push_back(std::move(global_name));
                        }
                    }

                    // Extract call sites starting from head identifier (not after '.' or ':')
                    if (!is_member && s >= skip_until_sig) {
                        std::string callee{ tok.text };
                        std::size_t end_sig = s;
                        while (end_sig + 2 < n &&
                            (all_tokens[sig[end_sig + 1]].is_operator(".") ||
                                all_tokens[sig[end_sig + 1]].is_operator(":")) &&
                            all_tokens[sig[end_sig + 2]].kind == TokenKind::Identifier) {
                            callee.append(all_tokens[sig[end_sig + 1]].text);
                            callee.append(all_tokens[sig[end_sig + 2]].text);
                            end_sig += 2;
                        }

                        if (end_sig + 1 < n) {
                            const LuaToken& after = all_tokens[sig[end_sig + 1]];
                            if (after.is_punctuation("(")) {
                                LuaCallSite call;
                                call.callee = std::move(callee);
                                call.line = tok.line;
                                call.column = tok.column;
                                call.byte_offset = tok.byte_offset;

                                // Scan argument list balanced to matching ')'
                                std::size_t depth = 1;
                                std::size_t cur = end_sig + 2;
                                std::size_t arg_index = 0;
                                std::size_t arg_token_count = 0;
                                const LuaToken* sole_string = nullptr;
                                bool has_any_arg_tokens = false;

                                auto flush_arg = [&]() {
                                    if (arg_token_count == 1 && sole_string != nullptr) {
                                        call.string_args.push_back(LuaStringArg{
                                            arg_index,
                                            unquote_lua_string(sole_string->text, sole_string->string_style),
                                            sole_string->line,
                                            sole_string->column,
                                            sole_string->byte_offset,
                                            sole_string->byte_length,
                                            sole_string->string_style
                                        });
                                    }
                                };

                                while (cur < n && depth > 0) {
                                    const LuaToken& atok = all_tokens[sig[cur]];
                                    if (atok.is_punctuation("(") || atok.is_punctuation("{") || atok.is_punctuation("[")) {
                                        ++depth;
                                        if (depth == 2) {
                                            ++arg_token_count;
                                            has_any_arg_tokens = true;
                                            sole_string = nullptr;
                                        }
                                    }
                                    else if (atok.is_punctuation(")") || atok.is_punctuation("}") || atok.is_punctuation("]")) {
                                        --depth;
                                        if (depth == 0) {
                                            if (has_any_arg_tokens || arg_index > 0) {
                                                flush_arg();
                                                call.arg_count = arg_index + 1;
                                            }
                                            call.byte_length = (atok.byte_offset + atok.byte_length) - tok.byte_offset;
                                            break;
                                        }
                                    }
                                    else if (depth == 1 && atok.is_punctuation(",")) {
                                        flush_arg();
                                        ++arg_index;
                                        arg_token_count = 0;
                                        sole_string = nullptr;
                                    }
                                    else if (depth == 1) {
                                        ++arg_token_count;
                                        has_any_arg_tokens = true;
                                        if (arg_token_count == 1 && atok.kind == TokenKind::String) {
                                            sole_string = &atok;
                                        }
                                        else {
                                            sole_string = nullptr;
                                        }
                                    }
                                    ++cur;
                                }

                                if (depth > 0) {
                                    // Unterminated call paren; record best-effort span
                                    call.byte_length = (after.byte_offset + after.byte_length) - tok.byte_offset;
                                    if (has_any_arg_tokens || arg_index > 0) {
                                        flush_arg();
                                        call.arg_count = arg_index + 1;
                                    }
                                }
                                doc.calls.push_back(std::move(call));
                                skip_until_sig = end_sig + 1;
                            }
                            else if (after.kind == TokenKind::String) {
                                LuaCallSite call;
                                call.callee = std::move(callee);
                                call.arg_count = 1;
                                call.line = tok.line;
                                call.column = tok.column;
                                call.byte_offset = tok.byte_offset;
                                call.byte_length = (after.byte_offset + after.byte_length) - tok.byte_offset;
                                call.string_args.push_back(LuaStringArg{
                                    0,
                                    unquote_lua_string(after.text, after.string_style),
                                    after.line,
                                    after.column,
                                    after.byte_offset,
                                    after.byte_length,
                                    after.string_style
                                });
                                doc.calls.push_back(std::move(call));
                                skip_until_sig = end_sig + 1;
                            }
                            else if (after.is_punctuation("{")) {
                                LuaCallSite call;
                                call.callee = std::move(callee);
                                call.arg_count = 1;
                                call.line = tok.line;
                                call.column = tok.column;
                                call.byte_offset = tok.byte_offset;
                                call.byte_length = (after.byte_offset + after.byte_length) - tok.byte_offset;
                                doc.calls.push_back(std::move(call));
                                skip_until_sig = end_sig + 1;
                            }
                        }
                    }
                }
            }

            // Report any unclosed grouping delimiters at EOF
            for (auto it = group_stack.rbegin(); it != group_stack.rend(); ++it) {
                doc.diagnostics.push_back(LuaDiagnostic{
                    "Unclosed delimiter '" + std::string(1, it->open_char) + "' at EOF",
                    DiagnosticSeverity::Error,
                    it->line,
                    it->col,
                    std::string{ DIAG_UNMATCHED_GROUPING }
                });
            }

            // Report any unclosed blocks at EOF
            for (auto it = block_stack.rbegin(); it != block_stack.rend(); ++it) {
                if (it->header_state == HeaderState::ExpectThen) {
                    doc.diagnostics.push_back(LuaDiagnostic{
                        "Missing 'then' for '" + std::string{ block_kind_name(it->kind) } + "' block",
                        DiagnosticSeverity::Error,
                        it->open_line,
                        it->open_col,
                        std::string{ DIAG_MISSING_THEN }
                    });
                }
                else if (it->header_state == HeaderState::ExpectDo ||
                    it->header_state == HeaderState::ExpectForHeader) {
                    doc.diagnostics.push_back(LuaDiagnostic{
                        "Missing 'do' for '" + std::string{ block_kind_name(it->kind) } + "' block",
                        DiagnosticSeverity::Error,
                        it->open_line,
                        it->open_col,
                        std::string{ DIAG_MISSING_DO }
                    });
                }
                doc.diagnostics.push_back(LuaDiagnostic{
                    "Unclosed '" + std::string{ block_kind_name(it->kind) } + "' block at EOF",
                    DiagnosticSeverity::Error,
                    it->open_line,
                    it->open_col,
                    std::string{ DIAG_UNCLOSED_BLOCK }
                });
            }

            return state_result;
        }

        [[nodiscard]] LuaDocument build_document_from_utf8(
            std::string_view source_name,
            std::string_view utf8_source,
            lotm::core::TextEncoding detected_encoding,
            bool strict,
            bool allow_ini_comments,
            LuaDialectId dialect
        ) {
            LuaDocument doc;
            doc.name = std::string{ source_name };
            doc.source = std::string{ utf8_source };
            doc.source_encoding = std::string{ lotm::core::encoding_name(detected_encoding) };
            doc.dialect = dialect;
            doc.allow_ini_comments = allow_ini_comments;

            const LexResult lexed = lex_lua(doc.source, allow_ini_comments, dialect);
            doc.diagnostics = lexed.diagnostics;

            const ParseStateResult state = analyze_tokens_into_document(lexed.tokens, doc);
            if (state.depth_exceeded) {
                throw LuaSecurityError(
                    "Security abort: Lua nesting depth exceeds maximum limit (" +
                    std::to_string(MAX_LUA_DEPTH) + ") in " + doc.name
                );
            }

            if (strict && doc.has_errors()) {
                for (const auto& diag : doc.diagnostics) {
                    if (diag.severity == DiagnosticSeverity::Error) {
                        throw LuaParseError(
                            doc.name + ":" + std::to_string(diag.line) + ":" +
                            std::to_string(diag.column) + ": [" + diag.code + "] " + diag.message
                        );
                    }
                }
            }

            return doc;
        }

    } // namespace

    void LuaDocument::reparse(bool strict) {
        functions.clear();
        calls.clear();
        locals.clear();
        globals.clear();
        diagnostics.clear();

        if (source.size() > MAX_LUA_SCRIPT_SIZE) {
            throw LuaSecurityError(
                "Security abort: Lua script size (" + std::to_string(source.size()) +
                " bytes) exceeds maximum limit (" + std::to_string(MAX_LUA_SCRIPT_SIZE) + " bytes)"
            );
        }

        const LexResult lexed = lex_lua(source, allow_ini_comments, dialect);
        diagnostics = lexed.diagnostics;
        const ParseStateResult state = analyze_tokens_into_document(lexed.tokens, *this);
        if (state.depth_exceeded) {
            throw LuaSecurityError(
                "Security abort: Lua nesting depth exceeds maximum limit (" +
                std::to_string(MAX_LUA_DEPTH) + ") in " + name
            );
        }

        if (strict && has_errors()) {
            for (const auto& diag : diagnostics) {
                if (diag.severity == DiagnosticSeverity::Error) {
                    throw LuaParseError(
                        name + ":" + std::to_string(diag.line) + ":" +
                        std::to_string(diag.column) + ": [" + diag.code + "] " + diag.message
                    );
                }
            }
        }
    }

    void LuaDocument::set_source(std::string new_source, bool strict) {
        source = std::move(new_source);
        reparse(strict);
    }

    LuaDocument LuaParser::parse_file(
        std::string_view file_path,
        bool strict,
        std::optional<std::string_view> file_content,
        bool allow_ini_comments,
        LuaDialectId dialect
    ) {
        if (!ends_with_ci(file_path, ".lua")) {
            throw LuaParseError("Invalid .lua file path or extension: " + std::string{ file_path });
        }

        std::optional<lotm::core::MMapFile> mmap;
        std::string_view raw_view;
        if (file_content.has_value()) {
            raw_view = *file_content;
        }
        else {
            const std::filesystem::path fs_path = utf8_to_path(file_path);
            if (!std::filesystem::is_regular_file(fs_path)) {
                throw LuaIoError("Lua script file not found: " + std::string{ file_path });
            }
            try {
                mmap.emplace(fs_path, MAX_LUA_SCRIPT_SIZE);
            }
            catch (const lotm::core::FileSizeLimitError& err) {
                throw LuaSecurityError(err.what());
            }
            catch (const lotm::core::IoError& err) {
                throw LuaIoError(err.what());
            }
            raw_view = mmap->view();
        }

        std::string transcoded;
        std::string_view utf8_view;
        lotm::core::TextEncoding detected = lotm::core::TextEncoding::Utf8;
        try {
            utf8_view = lotm::core::prepare_utf8_view(
                raw_view, transcoded, MAX_LUA_SCRIPT_SIZE, &detected
            );
        }
        catch (const lotm::core::FileSizeLimitError& err) {
            throw LuaSecurityError(err.what());
        }

        return build_document_from_utf8(file_path, utf8_view, detected, strict, allow_ini_comments, dialect);
    }

    LuaDocument LuaParser::parse_buffer(
        std::string_view file_path,
        std::span<const std::uint8_t> buffer,
        bool strict,
        bool allow_ini_comments,
        LuaDialectId dialect
    ) {
        const std::string_view raw_view(
            buffer.empty() ? "" : reinterpret_cast<const char*>(buffer.data()),
            buffer.size()
        );
        return parse_file(file_path, strict, raw_view, allow_ini_comments, dialect);
    }

    LuaDocument LuaParser::parse_string(
        std::string_view source,
        std::string_view source_name,
        bool strict,
        bool allow_ini_comments,
        LuaDialectId dialect
    ) {
        std::string transcoded;
        std::string_view utf8_view;
        lotm::core::TextEncoding detected = lotm::core::TextEncoding::Utf8;
        try {
            utf8_view = lotm::core::prepare_utf8_view(
                source, transcoded, MAX_LUA_SCRIPT_SIZE, &detected
            );
        }
        catch (const lotm::core::FileSizeLimitError& err) {
            throw LuaSecurityError(err.what());
        }

        return build_document_from_utf8(source_name, utf8_view, detected, strict, allow_ini_comments, dialect);
    }

    std::vector<LuaDiagnostic> validate_lua(
        std::string_view source,
        bool allow_ini_comments,
        LuaDialectId dialect
    ) {
        if (source.size() > MAX_LUA_SCRIPT_SIZE) {
            return {
                LuaDiagnostic{
                    "Security abort: Lua script size (" + std::to_string(source.size()) +
                        " bytes) exceeds maximum limit (" + std::to_string(MAX_LUA_SCRIPT_SIZE) + " bytes)",
                    DiagnosticSeverity::Error,
                    1,
                    1,
                    std::string{ DIAG_DEPTH_EXCEEDED }
                }
            };
        }

        LuaDocument doc;
        doc.name = "<script>";
        doc.dialect = dialect;
        doc.allow_ini_comments = allow_ini_comments;

        const LexResult lexed = lex_lua(source, allow_ini_comments, dialect);
        doc.diagnostics = lexed.diagnostics;
        (void)analyze_tokens_into_document(lexed.tokens, doc);
        return doc.diagnostics;
    }

} // namespace lotm::lua
