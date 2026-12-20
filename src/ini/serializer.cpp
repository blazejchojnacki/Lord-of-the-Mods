/**
 * @file src/ini/serializer.cpp
 * @brief Implementation of iterative AST serialization and configurable formatting rules for lotm::ini.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include "parser_utils.hpp"
#include "ini/parser.hpp"
#include <core/text_utils.hpp>
#include <lua/formatter.hpp>

#include <algorithm>
#include <cstddef>
#include <span>
#include <string>
#include <string_view>
#include <type_traits>
#include <utility>
#include <vector>

namespace lotm::ini {

    namespace {

        using lotm::core::append_indent;
        using lotm::core::append_indented_text;
        using lotm::core::collapse_triple_newlines;
        using lotm::core::format_comment_block;
        using lotm::core::format_single_comment;

        [[nodiscard]] std::string format_statement_text(std::string_view text, bool normalize_equals) {
            if (!normalize_equals || text.empty()) {
                return std::string{ text };
            }

            bool in_quotes = false;
            std::size_t eq_pos = std::string_view::npos;
            for (std::size_t i = 0; i < text.size(); ++i) {
                const char c = text[i];
                if (c == '\\' && in_quotes && (i + 1) < text.size() && text[i + 1] == '"') {
                    ++i;
                    continue;
                }
                if (c == '"') {
                    in_quotes = !in_quotes;
                }
                else if (!in_quotes && c == '=') {
                    eq_pos = i;
                    break;
                }
            }

            if (eq_pos == std::string_view::npos) {
                return std::string{ text };
            }

            const std::string_view lhs = detail::trim_view(text.substr(0, eq_pos));
            const std::string_view rhs = detail::trim_view(text.substr(eq_pos + 1));

            std::string normalized;
            normalized.reserve(lhs.size() + 3 + rhs.size());
            normalized.append(lhs);
            if (rhs.empty()) {
                normalized.append(" =");
            }
            else {
                normalized.append(" = ");
                normalized.append(rhs);
            }
            return normalized;
        }

        [[nodiscard]] std::string format_header_part(std::string_view part, bool normalize_spacing) {
            if (!normalize_spacing || part.empty()) {
                return std::string{ part };
            }
            return detail::collapse_whitespace(part);
        }

        [[nodiscard]] std::string format_header_arg(std::string_view arg, bool normalize_spacing) {
            if (!normalize_spacing || arg.empty()) {
                return std::string{ arg };
            }
            const std::string_view trimmed = detail::trim_view(arg);
            if (trimmed.empty()) {
                return {};
            }
            std::string out;
            out.reserve(trimmed.size());
            bool in_quotes = false;
            bool in_space = false;
            for (std::size_t i = 0; i < trimmed.size(); ++i) {
                const char c = trimmed[i];
                if (in_quotes) {
                    if (c == '\\' && (i + 1) < trimmed.size() && trimmed[i + 1] == '"') {
                        out.push_back(c);
                        out.push_back(trimmed[i + 1]);
                        ++i;
                        continue;
                    }
                    if (c == '"') {
                        in_quotes = false;
                    }
                    out.push_back(c);
                }
                else if (detail::is_lex_space(c)) {
                    if (!in_space && !out.empty()) {
                        out.push_back(' ');
                        in_space = true;
                    }
                }
                else {
                    if (c == '"') {
                        in_quotes = true;
                    }
                    in_space = false;
                    out.push_back(c);
                }
            }
            return out;
        }

        [[nodiscard]] std::string format_construct_header(
            const ConstructLevel& node,
            const IniFormatOptions& options
        ) {
            const bool emit_equals = options.enforce_equals
                ? (!node.property.empty() || (node.expects_equals && !node.args.empty()))
                : node.has_equals;

            std::string header;
            if (!node.property.empty()) {
                const std::string prop_part = format_header_part(node.property, options.normalize_header_spacing);
                const std::string delim_part = format_header_part(node.delimiter, options.normalize_header_spacing);
                header.append(prop_part);
                if (!delim_part.empty()) {
                    header.append(emit_equals ? " = " : " ");
                    header.append(delim_part);
                }
                else if (emit_equals) {
                    header.append(" =");
                }
            }
            else {
                const std::string delim_part = format_header_part(node.delimiter, options.normalize_header_spacing);
                if (!delim_part.empty()) {
                    header.append(delim_part);
                    if (emit_equals) {
                        header.append(" =");
                    }
                }
            }

            for (const std::string& arg : node.args) {
                const std::string arg_part = format_header_arg(arg, options.normalize_header_spacing);
                if (!arg_part.empty()) {
                    if (!header.empty()) {
                        header.push_back(' ');
                    }
                    header.append(arg_part);
                }
            }
            return header;
        }

        [[nodiscard]] lotm::lua::LuaFormatOptions resolve_lua_options(const IniFormatOptions& options) {
            if (options.lua_options.has_value()) {
                return *options.lua_options;
            }
            lotm::lua::LuaFormatOptions lua_opts;
            lua_opts.indent = options.indent;
            lua_opts.normalize_comments = options.normalize_comments;
            lua_opts.coalesce_blank_lines = options.coalesce_blank_lines;
            lua_opts.allow_ini_comments = true;
            return lua_opts;
        }

        [[nodiscard]] bool script_lines_exceed_max_size(
            const std::vector<std::string>& lines,
            std::size_t& total_bytes_out
        ) noexcept {
            total_bytes_out = 0;
            for (const std::string& line : lines) {
                if (line.size() > lotm::lua::MAX_LUA_SCRIPT_SIZE - total_bytes_out) {
                    return true;
                }
                total_bytes_out += line.size();
                if (1 > lotm::lua::MAX_LUA_SCRIPT_SIZE - total_bytes_out) {
                    return true;
                }
                ++total_bytes_out;
            }
            return false;
        }

        void append_raw_script_lines(
            std::string& output,
            const std::vector<std::string>& lines,
            int inner_level,
            std::string_view indent_unit
        ) {
            for (const std::string& line : lines) {
                if (line.find_first_of("\r\n") == std::string::npos) {
                    const std::string_view trimmed = lotm::core::rstrip_view(line);
                    if (!trimmed.empty()) {
                        append_indent(output, inner_level, indent_unit);
                        output.append(trimmed);
                    }
                    output.push_back('\n');
                }
                else {
                    lotm::core::for_each_line_view(line, [&](std::string_view subline, std::size_t) {
                        const std::string_view trimmed = lotm::core::rstrip_view(subline);
                        if (!trimmed.empty()) {
                            append_indent(output, inner_level, indent_unit);
                            output.append(trimmed);
                        }
                        output.push_back('\n');
                    });
                }
            }
        }

        [[nodiscard]] std::string join_script_lines(
            const std::vector<std::string>& lines,
            std::size_t total_bytes
        ) {
            if (lines.empty()) {
                return {};
            }
            std::string joined;
            joined.reserve(total_bytes);
            for (const std::string& line : lines) {
                joined.append(line);
                joined.push_back('\n');
            }
            return joined;
        }

        [[nodiscard]] std::string format_script_warning(
            std::string_view source_name,
            std::size_t script_source_line,
            const lotm::lua::LuaDiagnostic& diag
        ) {
            std::string msg;
            if (!source_name.empty()) {
                msg.append(source_name);
                msg.push_back(' ');
            }
            msg.append("(BeginScript line ");
            msg.append(std::to_string(diag.line));
            if (script_source_line > 0) {
                msg.append(", file line ");
                msg.append(std::to_string(script_source_line + diag.line));
            }
            msg.append("): [");
            msg.append(diag.code);
            msg.append("] ");
            msg.append(diag.message);
            return msg;
        }

        [[nodiscard]] std::string collapse_triple_newlines_preserving(
            const std::string& text,
            std::span<const std::pair<std::size_t, std::size_t>> protected_spans
        ) {
            if (protected_spans.empty()) {
                return collapse_triple_newlines(text);
            }

            std::string out;
            out.reserve(text.size());
            std::size_t span_idx = 0;
            std::size_t nl_run = 0;

            for (std::size_t i = 0; i < text.size(); ++i) {
                while (span_idx < protected_spans.size() && i >= protected_spans[span_idx].second) {
                    ++span_idx;
                }
                const bool in_protected =
                    (span_idx < protected_spans.size() && i >= protected_spans[span_idx].first);
                const char c = text[i];
                if (in_protected) {
                    out.push_back(c);
                    nl_run = (c == '\n') ? (nl_run + 1) : 0;
                }
                else if (c == '\n') {
                    ++nl_run;
                    if (nl_run <= 2) {
                        out.push_back(c);
                    }
                }
                else {
                    nl_run = 0;
                    out.push_back(c);
                }
            }
            return out;
        }

    } // namespace

    std::string serialize_iterative(
        std::span<const SerializableNodeRef> items,
        int start_level,
        [[maybe_unused]] std::string_view file_type,
        const IniFormatOptions& options,
        std::string_view source_name,
        std::vector<std::string>* warnings_out
    ) {
        std::string output;
        const std::string_view indent_unit = options.indent;
        // Always protect formatted ScriptNode bodies from raw post-hoc newline collapsing so
        // token-aware `format_lua` output (including `[[...]]` multi-line strings) and error fallbacks stay intact.
        const bool protect_script_bodies = options.coalesce_blank_lines && options.format_scripts;
        std::vector<std::pair<std::size_t, std::size_t>> protected_spans;

        std::vector<SerializationFrame> stack;
        stack.reserve(items.size() * 2 + 8);

        for (auto it = items.rbegin(); it != items.rend(); ++it) {
            stack.push_back(SerializationFrame{ *it, start_level, false });
        }

        while (!stack.empty()) {
            const SerializationFrame frame = stack.back();
            stack.pop_back();

            if (frame.is_closing) {
                std::visit([&](const auto* node_ptr) {
                    using NodeT = std::decay_t<decltype(*node_ptr)>;
                    if constexpr (std::is_same_v<NodeT, ConstructLevel>) {
                        if (!node_ptr->end_token.empty()) {
                            const std::string end_tok = (options.normalize_end_tokens && is_ini_end(node_ptr->end_token))
                                ? std::string{ DEFAULT_END }
                            : node_ptr->end_token;
                            const std::string end_cmt = format_single_comment(
                                node_ptr->end_comment, options.normalize_comments
                            );
                            const std::string end_line = detail::combine_text_and_comment(end_tok, end_cmt);
                            append_indent(output, std::max(0, frame.level), indent_unit);
                            output.append(end_line);
                            output.push_back('\n');
                        }
                    }
                    }, frame.node);
                continue;
            }

            std::visit([&](const auto* node_ptr) {
                using NodeT = std::decay_t<decltype(*node_ptr)>;

                if constexpr (std::is_same_v<NodeT, ConstructLevel>) {
                    if (!node_ptr->comment.empty()) {
                        const std::string lead_cmt = format_comment_block(
                            node_ptr->comment, options.normalize_comments
                        );
                        append_indented_text(output, lead_cmt, frame.level, indent_unit);
                    }

                    const std::string header_joined = format_construct_header(*node_ptr, options);

                    if (!header_joined.empty()) {
                        const std::string hdr_cmt = format_single_comment(
                            node_ptr->header_comment, options.normalize_comments
                        );
                        const std::string header_line = detail::combine_text_and_comment(header_joined, hdr_cmt);
                        append_indented_text(output, detail::lstrip_view(header_line), frame.level, indent_unit);
                    }

                    stack.push_back(SerializationFrame{ node_ptr, frame.level, true });
                    const int inner_level = frame.level + 1;
                    for (auto it = node_ptr->items.rbegin(); it != node_ptr->items.rend(); ++it) {
                        stack.push_back(SerializationFrame{ to_serializable_ref(*it), inner_level, false });
                    }
                }
                else if constexpr (std::is_same_v<NodeT, ScriptNode>) {
                    if (!node_ptr->comment.empty()) {
                        const std::string lead_cmt = format_comment_block(
                            node_ptr->comment, options.normalize_comments
                        );
                        append_indented_text(output, lead_cmt, frame.level, indent_unit);
                    }

                    std::string header_base = (options.normalize_header_spacing &&
                        detail::iequals_ascii(node_ptr->name, "beginscript"))
                        ? std::string{ "BeginScript" }
                    : format_header_part(node_ptr->name, options.normalize_header_spacing);
                    const std::string ident_part = format_header_part(
                        node_ptr->identifier, options.normalize_header_spacing
                    );
                    if (!ident_part.empty()) {
                        if (!header_base.empty()) {
                            header_base.push_back(' ');
                        }
                        header_base.append(ident_part);
                    }
                    const std::string hdr_cmt = format_single_comment(
                        node_ptr->header_comment, options.normalize_comments
                    );
                    const std::string header_line = detail::combine_text_and_comment(
                        detail::trim_view(header_base), hdr_cmt
                    );
                    append_indented_text(output, detail::lstrip_view(header_line), frame.level, indent_unit);

                    const int inner_level = std::max(0, frame.level + 1);
                    const std::size_t body_start = output.size();

                    if (options.format_scripts) {
                        if (!node_ptr->content.empty()) {
                            std::size_t total_script_bytes = 0;
                            if (script_lines_exceed_max_size(node_ptr->content, total_script_bytes)) {
                                if (warnings_out != nullptr) {
                                    const lotm::lua::LuaDiagnostic size_diag{
                                        "Security abort: Lua script size exceeds maximum limit (" +
                                            std::to_string(lotm::lua::MAX_LUA_SCRIPT_SIZE) + " bytes)",
                                        lotm::lua::DiagnosticSeverity::Error,
                                        1,
                                        1,
                                        std::string{ lotm::lua::DIAG_SIZE_EXCEEDED }
                                    };
                                    warnings_out->push_back(format_script_warning(
                                        source_name, node_ptr->source_line, size_diag
                                    ));
                                }
                                append_raw_script_lines(output, node_ptr->content, inner_level, indent_unit);
                            }
                            else {
                                const std::string script_src = join_script_lines(node_ptr->content, total_script_bytes);
                                const lotm::lua::LuaFormatOptions lua_opts = resolve_lua_options(options);
                                const lotm::lua::LuaFormatResult formatted = lotm::lua::format_lua(
                                    script_src,
                                    lua_opts,
                                    static_cast<std::size_t>(inner_level)
                                );
                                if (formatted.had_errors && warnings_out != nullptr) {
                                    for (const auto& diag : formatted.diagnostics) {
                                        if (diag.severity == lotm::lua::DiagnosticSeverity::Error) {
                                            warnings_out->push_back(format_script_warning(
                                                source_name, node_ptr->source_line, diag
                                            ));
                                        }
                                    }
                                }
                                output.append(formatted.formatted_text);
                            }
                        }
                    }
                    else {
                        append_raw_script_lines(output, node_ptr->content, inner_level, indent_unit);
                    }

                    if (protect_script_bodies && output.size() > body_start) {
                        protected_spans.emplace_back(body_start, output.size());
                    }

                    if (!node_ptr->end_token.empty()) {
                        const std::string end_tok = (options.normalize_end_tokens &&
                            detail::iequals_ascii(node_ptr->end_token, "endscript"))
                            ? std::string{ "EndScript" }
                        : node_ptr->end_token;
                        const std::string end_cmt = format_single_comment(
                            node_ptr->end_comment, options.normalize_comments
                        );
                        const std::string end_line = detail::combine_text_and_comment(end_tok, end_cmt);
                        append_indent(output, std::max(0, frame.level), indent_unit);
                        output.append(end_line);
                        output.push_back('\n');
                    }
                }
                else if constexpr (std::is_same_v<NodeT, StatementNode>) {
                    const std::string stmt_text = format_statement_text(
                        node_ptr->text, options.normalize_statement_equals
                    );
                    const std::string stmt_cmt = format_single_comment(
                        node_ptr->comment, options.normalize_comments
                    );
                    append_indented_text(
                        output,
                        detail::combine_text_and_comment(stmt_text, stmt_cmt),
                        frame.level,
                        indent_unit
                    );
                }
                else if constexpr (std::is_same_v<NodeT, IncludeNode>) {
                    const std::string directive = "#include " + node_ptr->raw_path;
                    const std::string inc_cmt = format_single_comment(
                        node_ptr->comment, options.normalize_comments
                    );
                    append_indented_text(
                        output,
                        detail::combine_text_and_comment(directive, inc_cmt),
                        frame.level,
                        indent_unit
                    );
                }
                else if constexpr (std::is_same_v<NodeT, DefineNode>) {
                    const std::string directive = node_ptr->text.starts_with("#define")
                        ? node_ptr->text
                        : ("#define " + node_ptr->text);
                    const std::string def_cmt = format_single_comment(
                        node_ptr->comment, options.normalize_comments
                    );
                    append_indented_text(
                        output,
                        detail::combine_text_and_comment(directive, def_cmt),
                        frame.level,
                        indent_unit
                    );
                }
                else if constexpr (std::is_same_v<NodeT, CommentNode>) {
                    const std::string cmt_text = format_comment_block(
                        node_ptr->text, options.normalize_comments
                    );
                    append_indented_text(output, cmt_text, frame.level, indent_unit);
                }
                }, frame.node);
        }

        if (options.coalesce_blank_lines) {
            return collapse_triple_newlines_preserving(output, protected_spans);
        }
        return output;
    }

    std::string ScriptNode::print(
        int level,
        std::string_view file_type,
        const IniFormatOptions& options,
        std::string_view source_name,
        std::vector<std::string>* warnings_out
    ) const {
        const SerializableNodeRef ref{ this };
        return serialize_iterative(
            std::span<const SerializableNodeRef>{&ref, 1},
            level,
            file_type,
            options,
            source_name,
            warnings_out
        );
    }

    std::string ConstructLevel::print(
        int level,
        std::string_view file_type,
        const IniFormatOptions& options,
        std::string_view source_name,
        std::vector<std::string>* warnings_out
    ) const {
        const SerializableNodeRef ref{ this };
        return serialize_iterative(
            std::span<const SerializableNodeRef>{&ref, 1},
            level,
            file_type,
            options,
            source_name,
            warnings_out
        );
    }

    std::string ConstructFile::print(
        const IniFormatOptions& options,
        std::vector<std::string>* warnings_out
    ) const {
        std::string output;

        const std::string_view file_type = name.size() >= 4
            ? std::string_view{ name }.substr(name.size() - 4)
            : std::string_view{ ".ini" };

        const std::size_t item_count = items.size();
        for (std::size_t idx = 0; idx < item_count; ++idx) {
            const auto& item = items[idx];
            const SerializableNodeRef ref = to_serializable_ref(item);
            std::string item_str = serialize_iterative(
                std::span<const SerializableNodeRef>{&ref, 1},
                start_level,
                file_type,
                options,
                name,
                warnings_out
            );
            std::string_view item_view{ item_str };
            if (options.coalesce_blank_lines &&
                !std::holds_alternative<const ScriptNode*>(ref) &&
                output.ends_with("\n\n")) {
                while (!item_view.empty() && item_view.front() == '\n') {
                    item_view.remove_prefix(1);
                }
            }
            output.append(item_view);
            const bool is_last = (idx + 1 == item_count);
            if (!std::holds_alternative<const DefineNode*>(ref) &&
                !(options.preserve_trailing_newline && is_last)) {
                if (!options.coalesce_blank_lines || !output.ends_with("\n\n")) {
                    output.push_back('\n');
                }
            }
        }

        if (options.preserve_trailing_newline && !has_trailing_newline && output.ends_with('\n')) {
            output.pop_back();
        }

        return output;
    }

    lotm::core::EncodeResult ConstructFile::to_bytes(
        const std::optional<IniFormatOptions>& options,
        std::optional<std::string_view> encoding,
        std::optional<lotm::core::LineEnding> line_ending,
        bool strict_encoding,
        bool preserve_trailing_newline,
        std::vector<std::string>* warnings_out
    ) const {
        IniFormatOptions opts = options.value_or(IniFormatOptions{});
        opts.preserve_trailing_newline = preserve_trailing_newline;
        const std::string rendered = print(opts, warnings_out);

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

} // namespace lotm::ini
