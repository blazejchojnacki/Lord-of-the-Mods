/**
 * @file src/lua/formatter.cpp
 * @brief Deterministic idempotent Lua formatter, non-destructive error fallback, and release minifier.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <lua/formatter.hpp>

#include <lua/ast.hpp>
#include <lua/lexer.hpp>

#include <core/string_utils.hpp>
#include <core/text_utils.hpp>

#include <algorithm>
#include <cstddef>
#include <string>
#include <string_view>
#include <vector>

namespace lotm::lua {

    namespace {

        using lotm::core::append_indent;
        using lotm::core::for_each_line_view;
        using lotm::core::is_ascii_space;
        using lotm::core::rstrip_view;

        [[nodiscard]] bool is_word_like(TokenKind kind) noexcept {
            return kind == TokenKind::Identifier ||
                kind == TokenKind::Keyword ||
                kind == TokenKind::Number;
        }

        [[nodiscard]] bool is_expr_ender(const LuaToken& tok) noexcept {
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

        [[nodiscard]] bool is_binary_symbol_op(std::string_view op) noexcept {
            return op == "==" || op == "~=" || op == "<=" || op == ">=" ||
                op == "<" || op == ">" || op == "=" || op == "+" ||
                op == "*" || op == "/" || op == "^" || op == "..";
        }

        [[nodiscard]] std::string format_fallback_raw(
            std::string_view source,
            std::string_view indent_unit,
            std::size_t base_indent_level
        ) {
            if (source.empty()) {
                return {};
            }

            std::string out;
            out.reserve(source.size() + 32);
            for_each_line_view(source, [&](std::string_view raw_line, std::size_t) {
                const std::string_view trimmed_right = rstrip_view(raw_line);
                if (!trimmed_right.empty()) {
                    append_indent(out, static_cast<int>(base_indent_level), indent_unit);
                    out.append(trimmed_right);
                }
                out.push_back('\n');
            });
            return out;
        }

        [[nodiscard]] std::string normalize_comment_text(const LuaToken& tok, bool normalize_comments) {
            if (!normalize_comments || tok.comment_style == CommentStyle::LuaBlock) {
                return std::string{ rstrip_view(tok.text) };
            }

            const std::string_view raw = rstrip_view(tok.text);
            std::size_t prefix_len = 0;
            if (tok.comment_style == CommentStyle::LuaLine) {
                // Preserve banner runs like '---' intact
                if (raw.size() >= 3 && raw[2] == '-') {
                    return std::string{ raw };
                }
                prefix_len = 2;
            }
            else if (tok.comment_style == CommentStyle::IniSlash) {
                if (raw.size() >= 3 && raw[2] == '/') {
                    return std::string{ raw };
                }
                prefix_len = 2;
            }
            else if (tok.comment_style == CommentStyle::IniSemicolon) {
                while (prefix_len < raw.size() && raw[prefix_len] == ';') {
                    ++prefix_len;
                }
            }
            else {
                return std::string{ raw };
            }

            const std::string_view prefix = raw.substr(0, prefix_len);
            std::string_view body = raw.substr(prefix_len);
            while (!body.empty() && is_ascii_space(body.front())) {
                body.remove_prefix(1);
            }
            if (body.empty()) {
                return std::string{ prefix };
            }
            std::string result;
            result.reserve(prefix.size() + 1 + body.size());
            result.append(prefix);
            result.push_back(' ');
            result.append(body);
            return result;
        }

        using TokenLine = std::vector<LuaToken>;

        [[nodiscard]] std::vector<TokenLine> split_into_lines(const std::vector<LuaToken>& tokens) {
            std::vector<TokenLine> lines;
            TokenLine current;
            for (const LuaToken& tok : tokens) {
                if (tok.kind == TokenKind::EndOfFile) {
                    break;
                }
                if (tok.kind == TokenKind::Newline) {
                    lines.push_back(std::move(current));
                    current.clear();
                    continue;
                }
                current.push_back(tok);
            }
            if (!current.empty()) {
                lines.push_back(std::move(current));
            }
            return lines;
        }

        [[nodiscard]] bool has_more_significant_tokens(const TokenLine& line, std::size_t from_idx) noexcept {
            for (std::size_t i = from_idx; i < line.size(); ++i) {
                if (line[i].is_significant()) {
                    return true;
                }
            }
            return false;
        }

        [[nodiscard]] bool has_preceding_significant_tokens(const TokenLine& line) noexcept {
            for (const LuaToken& tok : line) {
                if (tok.is_significant()) {
                    return true;
                }
            }
            return false;
        }

        [[nodiscard]] std::vector<TokenLine> expand_single_line_blocks(const std::vector<TokenLine>& input_lines) {
            std::vector<TokenLine> expanded;
            expanded.reserve(input_lines.size());

            for (const TokenLine& line : input_lines) {
                if (line.empty()) {
                    expanded.emplace_back();
                    continue;
                }

                // Track grouping depth so anonymous functions/tables inside parens aren't broken mid-expression
                int group_depth = 0;
                bool in_func_header_params = false;
                bool expect_func_params = false;
                TokenLine current;

                for (std::size_t i = 0; i < line.size(); ++i) {
                    const LuaToken& tok = line[i];

                    if (group_depth == 0 &&
                        (tok.is_keyword("elseif") || tok.is_keyword("else") ||
                            tok.is_keyword("end") || tok.is_keyword("until"))) {
                        if (has_preceding_significant_tokens(current)) {
                            expanded.push_back(std::move(current));
                            current.clear();
                        }
                    }

                    current.push_back(tok);

                    if (tok.is_punctuation("(") || tok.is_punctuation("{") || tok.is_punctuation("[")) {
                        if (group_depth == 0 && expect_func_params && tok.is_punctuation("(")) {
                            in_func_header_params = true;
                            expect_func_params = false;
                        }
                        ++group_depth;
                    }
                    else if (tok.is_punctuation(")") || tok.is_punctuation("}") || tok.is_punctuation("]")) {
                        if (group_depth > 0) {
                            --group_depth;
                        }
                        if (group_depth == 0 && in_func_header_params && tok.is_punctuation(")")) {
                            in_func_header_params = false;
                            if (has_more_significant_tokens(line, i + 1)) {
                                expanded.push_back(std::move(current));
                                current.clear();
                            }
                        }
                    }
                    else if (group_depth == 0) {
                        if (tok.is_keyword("function")) {
                            expect_func_params = true;
                        }
                        else if (expect_func_params &&
                            tok.kind != TokenKind::Identifier &&
                            !tok.is_operator(".") && !tok.is_operator(":")) {
                            expect_func_params = false;
                        }

                        if ((tok.is_keyword("then") || tok.is_keyword("do") ||
                            tok.is_keyword("else") || tok.is_keyword("repeat")) &&
                            has_more_significant_tokens(line, i + 1)) {
                            expanded.push_back(std::move(current));
                            current.clear();
                        }
                    }
                }

                if (!current.empty()) {
                    expanded.push_back(std::move(current));
                }
            }

            return expanded;
        }

        [[nodiscard]] bool needs_space_normalized(
            const LuaToken& prev,
            const LuaToken& cur,
            const LuaToken* prev_prev
        ) noexcept {
            if (cur.kind == TokenKind::Comment) {
                return true;
            }
            if (prev.kind == TokenKind::Comment) {
                return true;
            }

            // Tight member/call punctuation
            if (cur.is_punctuation(",") || cur.is_punctuation(")") ||
                cur.is_punctuation("]") || cur.is_punctuation(";")) {
                return false;
            }
            if (prev.is_punctuation("(") || prev.is_punctuation("[")) {
                return false;
            }
            if (prev.is_operator(".") || cur.is_operator(".") ||
                prev.is_operator(":") || cur.is_operator(":")) {
                return false;
            }
            if (cur.is_punctuation("(") || cur.is_punctuation("[")) {
                if (prev.kind == TokenKind::Identifier ||
                    prev.is_punctuation(")") || prev.is_punctuation("]") ||
                    prev.is_punctuation("}") || prev.is_keyword("function")) {
                    return false;
                }
                return true;
            }
            if (prev.is_punctuation("{")) {
                return !cur.is_punctuation("}");
            }
            if (cur.is_punctuation("}")) {
                return !prev.is_punctuation("{");
            }
            if (prev.is_punctuation(",") || prev.is_punctuation(";")) {
                return true;
            }

            // Unary '-' and unary '%' stay tight to their operand
            if (prev.is_operator("-")) {
                const bool prev_is_binary = (prev_prev != nullptr && is_expr_ender(*prev_prev));
                return prev_is_binary;
            }
            if (prev.is_operator("%")) {
                const bool prev_is_binary = (prev_prev != nullptr && is_expr_ender(*prev_prev));
                return prev_is_binary;
            }
            if (cur.is_operator("-")) {
                return true;
            }
            if (cur.is_operator("%")) {
                return true;
            }

            if (prev.kind == TokenKind::Operator && is_binary_symbol_op(prev.text)) {
                return true;
            }
            if (cur.kind == TokenKind::Operator && is_binary_symbol_op(cur.text)) {
                return true;
            }

            // All other pairs (keywords, identifiers, numbers, strings, `{`) get a single space
            return true;
        }

        [[nodiscard]] std::string render_token_line(
            const TokenLine& line,
            const LuaFormatOptions& options
        ) {
            std::string out;
            const LuaToken* prev_sig = nullptr;

            for (std::size_t i = 0; i < line.size(); ++i) {
                const LuaToken& tok = line[i];
                if (i > 0) {
                    const LuaToken& prev = line[i - 1];
                    if (options.normalize_operator_spacing) {
                        const LuaToken* before_prev = (i >= 2) ? &line[i - 2] : nullptr;
                        if (needs_space_normalized(prev, tok, before_prev)) {
                            out.push_back(' ');
                        }
                    }
                    else {
                        // Preserve original inter-token gap when on the same original source line
                        if (tok.line == prev.line && tok.byte_offset >= prev.byte_offset + prev.byte_length) {
                            const std::size_t gap = tok.byte_offset - (prev.byte_offset + prev.byte_length);
                            if (gap > 0) {
                                out.append(gap, ' ');
                            }
                        }
                        else {
                            const LuaToken* before_prev = (i >= 2) ? &line[i - 2] : nullptr;
                            if (needs_space_normalized(prev, tok, before_prev)) {
                                out.push_back(' ');
                            }
                        }
                    }
                }

                if (tok.kind == TokenKind::Comment) {
                    out.append(normalize_comment_text(tok, options.normalize_comments));
                }
                else {
                    out.append(tok.text);
                }

                if (tok.is_significant()) {
                    prev_sig = &tok;
                }
                (void)prev_sig;
            }
            return out;
        }

        [[nodiscard]] const LuaToken* first_significant_token(const TokenLine& line) noexcept {
            for (const LuaToken& tok : line) {
                if (tok.is_significant()) {
                    return &tok;
                }
            }
            return nullptr;
        }

        [[nodiscard]] bool minify_needs_space(const LuaToken& prev, const LuaToken& cur) noexcept {
            if (is_word_like(prev.kind) && is_word_like(cur.kind)) {
                return true;
            }
            if (prev.kind == TokenKind::Number && !cur.text.empty() && cur.text[0] == '.') {
                return true;
            }
            if (prev.is_operator("-") && cur.is_operator("-")) {
                return true;
            }
            if (prev.is_punctuation("[") && (cur.is_punctuation("[") || cur.is_operator("="))) {
                return true;
            }
            if ((prev.is_operator(".") || prev.is_operator("..")) &&
                (!cur.text.empty() && (cur.text[0] == '.' || cur.kind == TokenKind::Number))) {
                return true;
            }
            if (prev.is_operator("/") && cur.is_operator("/")) {
                return true;
            }
            return false;
        }

    } // namespace

    LuaFormatResult format_lua(
        std::string_view source,
        const LuaFormatOptions& options,
        std::size_t base_indent_level
    ) {
        LuaFormatResult result;

        if (source.empty()) {
            return result;
        }

        result.diagnostics = validate_lua(source, options.allow_ini_comments, options.dialect);
        for (const auto& diag : result.diagnostics) {
            if (diag.severity == DiagnosticSeverity::Error) {
                result.had_errors = true;
                break;
            }
        }

        if (result.had_errors) {
            result.formatted_text = format_fallback_raw(source, options.indent, base_indent_level);
            return result;
        }

        const LexResult lexed = lex_lua(source, options.allow_ini_comments, options.dialect);
        std::vector<TokenLine> lines = split_into_lines(lexed.tokens);
        if (options.expand_single_line_blocks) {
            lines = expand_single_line_blocks(lines);
        }

        const int base = static_cast<int>(base_indent_level);
        int block_indent = base;
        int group_depth = 0;
        bool expecting_header_closer = false;
        bool prev_was_blank = false;

        std::string out;
        out.reserve(source.size() + 32);

        for (const TokenLine& line : lines) {
            if (line.empty()) {
                if (options.coalesce_blank_lines && prev_was_blank) {
                    continue;
                }
                out.push_back('\n');
                prev_was_blank = true;
                continue;
            }
            prev_was_blank = false;

            const LuaToken* first_sig = first_significant_token(line);

            int line_indent = block_indent;
            bool leading_dedent_applied = false;
            if (first_sig != nullptr) {
                if (first_sig->is_keyword("elseif") || first_sig->is_keyword("else") ||
                    first_sig->is_keyword("end") || first_sig->is_keyword("until")) {
                    line_indent = (std::max)(base, block_indent - 1);
                    leading_dedent_applied = true;
                }
                else if (first_sig->is_punctuation(")") || first_sig->is_punctuation("}") ||
                    first_sig->is_punctuation("]")) {
                    line_indent = (std::max)(base, block_indent + (std::max)(0, group_depth - 1));
                }
                else if (group_depth > 0) {
                    line_indent = block_indent + group_depth;
                }
                else if (expecting_header_closer) {
                    line_indent = block_indent + 1;
                }
            }
            else if (group_depth > 0) {
                line_indent = block_indent + group_depth;
            }

            append_indent(out, line_indent, options.indent);
            out.append(render_token_line(line, options));
            out.push_back('\n');

            // Update block_indent, group_depth, and header continuation state from line tokens
            int delta = 0;
            bool saw_first_sig = false;
            for (const LuaToken& tok : line) {
                if (!tok.is_significant()) {
                    continue;
                }

                if (tok.is_punctuation("(") || tok.is_punctuation("{") || tok.is_punctuation("[")) {
                    ++group_depth;
                }
                else if (tok.is_punctuation(")") || tok.is_punctuation("}") || tok.is_punctuation("]")) {
                    if (group_depth > 0) {
                        --group_depth;
                    }
                }
                else if (tok.kind == TokenKind::Keyword) {
                    if (tok.text == "if" || tok.text == "elseif" || tok.text == "while" || tok.text == "for") {
                        expecting_header_closer = true;
                        if (tok.text == "elseif") {
                            if (!saw_first_sig || !leading_dedent_applied) {
                                --delta;
                            }
                            else {
                                --delta; // `elseif` closes previous branch; `then` reopens
                            }
                        }
                    }
                    else if (tok.text == "then" || tok.text == "do") {
                        expecting_header_closer = false;
                        ++delta;
                    }
                    else if (tok.text == "else") {
                        // `else` dedented on its own line and opens the else body -> net 0 if first token
                        if (!saw_first_sig) {
                            // Leading `else`: line was drawn at block_indent - 1, body stays at block_indent
                        }
                        else {
                            // Inline `else` (when expand_single_line_blocks == false): stays balanced
                        }
                    }
                    else if (tok.text == "repeat" || tok.text == "function") {
                        ++delta;
                    }
                    else if (tok.text == "end" || tok.text == "until") {
                        --delta;
                    }
                }
                saw_first_sig = true;
            }

            block_indent = (std::max)(base, block_indent + delta);
        }

        result.formatted_text = std::move(out);
        return result;
    }

    std::string minify_lua(
        std::string_view source,
        bool allow_ini_comments,
        LuaDialectId dialect
    ) {
        if (source.size() > MAX_LUA_SCRIPT_SIZE) {
            throw LuaSecurityError(
                "Security abort: Lua script size (" + std::to_string(source.size()) +
                " bytes) exceeds maximum limit (" + std::to_string(MAX_LUA_SCRIPT_SIZE) + " bytes)"
            );
        }

        const std::vector<LuaDiagnostic> diags = validate_lua(source, allow_ini_comments, dialect);
        for (const auto& d : diags) {
            if (d.severity == DiagnosticSeverity::Error) {
                if (d.code == DIAG_DEPTH_EXCEEDED) {
                    throw LuaSecurityError(d.message);
                }
                throw LuaParseError(
                    "Cannot minify Lua script with error at line " + std::to_string(d.line) +
                    ", col " + std::to_string(d.column) + ": [" + d.code + "] " + d.message
                );
            }
        }

        const LexResult lexed = lex_lua(source, allow_ini_comments, dialect);
        std::string out;
        out.reserve(source.size());

        const LuaToken* prev = nullptr;
        for (const LuaToken& tok : lexed.tokens) {
            if (!tok.is_significant()) {
                continue;
            }
            if (prev != nullptr) {
                // Prevent cross-line `f()\n(g)()` from merging into an ambiguous chained call
                if (tok.is_punctuation("(") && tok.line > prev->line && is_expr_ender(*prev)) {
                    out.push_back(allow_ini_comments ? '\n' : ';');
                }
                else if (minify_needs_space(*prev, tok)) {
                    out.push_back(' ');
                }
            }
            out.append(tok.text);
            prev = &tok;
        }
        return out;
    }

    std::string LuaDocument::print(const std::optional<LuaFormatOptions>& options) const {
        if (!options.has_value()) {
            return source;
        }
        return format_lua(source, *options).formatted_text;
    }

} // namespace lotm::lua
