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
                (tok.text == "nil" || tok.text == "true" || tok.text == "false")) {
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
            if (cur.kind == TokenKind::Comment || prev.kind == TokenKind::Comment) {
                return true;
            }

            // Prevent `- -x` from collapsing into `--x` line comment
            if (prev.is_operator("-") && cur.is_operator("-")) {
                return true;
            }
            // Prevent `t[ [[key]] ]` or `t[ [=[k]=] ]` from collapsing into `t[[[key]]]`
            if (prev.is_punctuation("[") && !cur.text.empty() &&
                (cur.text[0] == '[' || cur.text[0] == '=')) {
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
                return (prev_prev != nullptr && is_expr_ender(*prev_prev));
            }
            if (prev.is_operator("%")) {
                return (prev_prev != nullptr && is_expr_ender(*prev_prev));
            }
            if (cur.is_operator("-") || cur.is_operator("%")) {
                return true;
            }

            if (prev.kind == TokenKind::Operator && is_binary_symbol_op(prev.text)) {
                return true;
            }
            if (cur.kind == TokenKind::Operator && is_binary_symbol_op(cur.text)) {
                return true;
            }

            return true;
        }

        [[nodiscard]] std::string render_token_line(
            const TokenLine& line,
            const LuaFormatOptions& options
        ) {
            std::string out;

            for (std::size_t i = 0; i < line.size(); ++i) {
                const LuaToken& tok = line[i];
                if (i > 0) {
                    const LuaToken& prev = line[i - 1];
                    const LuaToken* before_prev = (i >= 2) ? &line[i - 2] : nullptr;
                    if (options.normalize_operator_spacing) {
                        if (needs_space_normalized(prev, tok, before_prev)) {
                            out.push_back(' ');
                        }
                    }
                    else {
                        if (tok.byte_offset >= prev.byte_offset + prev.byte_length) {
                            const std::size_t gap = tok.byte_offset - (prev.byte_offset + prev.byte_length);
                            if (gap > 0) {
                                out.append(gap, ' ');
                            }
                        }
                        else if (needs_space_normalized(prev, tok, before_prev)) {
                            out.push_back(' ');
                        }
                    }
                }

                if (tok.kind == TokenKind::Comment) {
                    out.append(normalize_comment_text(tok, options.normalize_comments));
                }
                else {
                    out.append(tok.text);
                }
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
            if (prev.is_punctuation("[") && !cur.text.empty() &&
                (cur.text[0] == '[' || cur.text[0] == '=')) {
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

        enum class IndentFrameKind : std::uint8_t {
            BlockHeader, // `if` / `elseif` / `while` / `for` awaiting `then` / `do`
            BlockBody,   // `then` / `do` / `repeat` / `function`
            Group        // `(` / `{` / `[`
        };

        struct IndentFrame {
            IndentFrameKind kind{ IndentFrameKind::BlockBody };
            int weight{ 1 };
            std::size_t opened_on_line{ 0 };
        };

        [[nodiscard]] int sum_indent_weights(const std::vector<IndentFrame>& stack) noexcept {
            int total = 0;
            for (const IndentFrame& frame : stack) {
                total += frame.weight;
            }
            return total;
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
        std::vector<IndentFrame> indent_stack;
        bool prev_was_blank = false;

        std::string out;
        out.reserve(source.size() + 32);

        for (std::size_t line_idx = 0; line_idx < lines.size(); ++line_idx) {
            const TokenLine& line = lines[line_idx];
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
            int line_indent = base + sum_indent_weights(indent_stack);

            // Compute leading dedent when a line begins with a closing keyword or delimiter
            if (first_sig != nullptr) {
                if (first_sig->is_keyword("elseif") || first_sig->is_keyword("else") ||
                    first_sig->is_keyword("end") || first_sig->is_keyword("until")) {
                    for (auto it = indent_stack.rbegin(); it != indent_stack.rend(); ++it) {
                        if (it->kind == IndentFrameKind::BlockBody || it->kind == IndentFrameKind::BlockHeader) {
                            line_indent = (std::max)(base, line_indent - it->weight);
                            break;
                        }
                    }
                }
                else if (first_sig->is_punctuation(")") || first_sig->is_punctuation("}") ||
                    first_sig->is_punctuation("]")) {
                    for (auto it = indent_stack.rbegin(); it != indent_stack.rend(); ++it) {
                        if (it->kind == IndentFrameKind::Group) {
                            line_indent = (std::max)(base, line_indent - it->weight);
                            break;
                        }
                    }
                }
            }

            append_indent(out, line_indent, options.indent);
            out.append(render_token_line(line, options));
            out.push_back('\n');

            // Update unified indent stack across all significant tokens on this line
            for (const LuaToken& tok : line) {
                if (!tok.is_significant()) {
                    continue;
                }

                if (tok.is_punctuation("(") || tok.is_punctuation("{") || tok.is_punctuation("[")) {
                    indent_stack.push_back(IndentFrame{ IndentFrameKind::Group, 1, line_idx });
                }
                else if (tok.is_punctuation(")") || tok.is_punctuation("}") || tok.is_punctuation("]")) {
                    for (std::size_t k = indent_stack.size(); k > 0; --k) {
                        if (indent_stack[k - 1].kind == IndentFrameKind::Group) {
                            indent_stack.erase(indent_stack.begin() + static_cast<std::ptrdiff_t>(k - 1));
                            break;
                        }
                    }
                }
                else if (tok.kind == TokenKind::Keyword) {
                    if (tok.text == "if" || tok.text == "while" || tok.text == "for") {
                        indent_stack.push_back(IndentFrame{ IndentFrameKind::BlockHeader, 1, line_idx });
                    }
                    else if (tok.text == "elseif") {
                        // Replace top BlockBody with BlockHeader awaiting `then`
                        for (std::size_t k = indent_stack.size(); k > 0; --k) {
                            if (indent_stack[k - 1].kind == IndentFrameKind::BlockBody) {
                                indent_stack[k - 1].kind = IndentFrameKind::BlockHeader;
                                indent_stack[k - 1].opened_on_line = line_idx;
                                break;
                            }
                        }
                    }
                    else if (tok.text == "then" || tok.text == "do") {
                        bool transitioned = false;
                        for (std::size_t k = indent_stack.size(); k > 0; --k) {
                            if (indent_stack[k - 1].kind == IndentFrameKind::BlockHeader) {
                                indent_stack[k - 1].kind = IndentFrameKind::BlockBody;
                                indent_stack[k - 1].opened_on_line = line_idx;
                                transitioned = true;
                                break;
                            }
                        }
                        if (!transitioned && tok.text == "do") {
                            indent_stack.push_back(IndentFrame{ IndentFrameKind::BlockBody, 1, line_idx });
                        }
                    }
                    else if (tok.text == "repeat" || tok.text == "function") {
                        // Avoid double-indenting `foo(function()` when `(` and `function` open on the same line
                        for (std::size_t k = indent_stack.size(); k > 0; --k) {
                            if (indent_stack[k - 1].kind == IndentFrameKind::Group &&
                                indent_stack[k - 1].opened_on_line == line_idx) {
                                indent_stack[k - 1].weight = 0;
                            }
                        }
                        indent_stack.push_back(IndentFrame{ IndentFrameKind::BlockBody, 1, line_idx });
                    }
                    else if (tok.text == "end" || tok.text == "until") {
                        for (std::size_t k = indent_stack.size(); k > 0; --k) {
                            if (indent_stack[k - 1].kind == IndentFrameKind::BlockBody ||
                                indent_stack[k - 1].kind == IndentFrameKind::BlockHeader) {
                                indent_stack.erase(indent_stack.begin() + static_cast<std::ptrdiff_t>(k - 1));
                                break;
                            }
                        }
                    }
                }
            }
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
                if (d.code == DIAG_DEPTH_EXCEEDED || d.code == DIAG_SIZE_EXCEEDED) {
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
                // Prevent cross-line `f()\n(g)()` or `x = 1\n%cb()` from merging ambiguously
                if (tok.line > prev->line && is_expr_ender(*prev) &&
                    (tok.is_punctuation("(") || tok.is_operator("%"))) {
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

    lotm::core::EncodeResult LuaDocument::to_bytes(
        const std::optional<LuaFormatOptions>& options,
        std::optional<std::string_view> encoding,
        std::optional<lotm::core::LineEnding> line_ending,
        bool strict_encoding,
        bool preserve_trailing_newline
    ) const {
        std::string rendered = print(options);
        if (options.has_value() && preserve_trailing_newline && !has_trailing_newline && rendered.ends_with('\n')) {
            rendered.pop_back();
        }

        lotm::core::SourceTextMetadata meta{};
        meta.encoding = lotm::core::parse_encoding_name(source_encoding).value_or(lotm::core::TextEncoding::Utf8);
        meta.line_ending = source_line_ending;
        meta.has_bom = has_bom;
        meta.has_trailing_newline = has_trailing_newline;

        return lotm::core::encode_text(
            rendered,
            meta,
            encoding,
            line_ending,
            strict_encoding,
            name
        );
    }

} // namespace lotm::lua
