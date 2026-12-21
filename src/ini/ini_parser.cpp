/**
 * @file src/ini/ini_parser.cpp
 * @brief Implementation of the structural SAGE .ini and .inc parser and structure recognizer.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include "parser_utils.hpp"
#include "validation_rules.hpp"
#include "ini/parser.hpp"
#include <core/path_utils.hpp>

#include <algorithm>
#include <cstdint>
#include <filesystem>
#include <optional>
#include <span>
#include <stdexcept>
#include <utility>
#include <vector>

namespace lotm::ini {

    namespace {

        static_assert(
            INI_DELIMITER_GROUP_COUNT <= 64,
            "Built-in delimiter group bitmask requires INI_DELIMITER_GROUP_COUNT <= 64."
            );

        struct ParsedBlockHeader {
            std::string property{};
            std::string delimiter{};
            bool has_equals{ false };
            std::vector<std::string> args{};
        };

        struct CodeTokenSpan {
            std::string_view text{};
            std::size_t start{ 0 };
            std::size_t end{ 0 };
        };

        [[nodiscard]] CodeTokenSpan read_code_token(std::string_view code, std::size_t& pos) noexcept {
            const std::size_t len = code.size();
            while (pos < len && detail::is_lex_space(code[pos])) {
                ++pos;
            }
            if (pos >= len) {
                return CodeTokenSpan{ {}, pos, pos };
            }
            const std::size_t start = pos;
            if (code[pos] == '=' || code[pos] == ':') {
                ++pos;
                return CodeTokenSpan{ code.substr(start, 1), start, pos };
            }
            while (pos < len && !detail::is_lex_space(code[pos]) &&
                code[pos] != '=' && code[pos] != ':') {
                ++pos;
            }
            return CodeTokenSpan{ code.substr(start, pos - start), start, pos };
        }

        [[nodiscard]] ParsedBlockHeader build_block_header(
            const LexedLine& lexed,
            const DelimiterRule& rule
        ) {
            ParsedBlockHeader header;
            const std::string_view code = lexed.code_view;
            std::size_t pos = 0;

            if (rule.kind == DelimiterKind::StructuredValue) {
                const CodeTokenSpan prop_tok = read_code_token(code, pos);
                header.property = std::string{ prop_tok.text };

                while (pos < code.size() && detail::is_lex_space(code[pos])) {
                    ++pos;
                }
                if (pos < code.size() && code[pos] == '=') {
                    header.has_equals = true;
                    ++pos;
                }

                std::vector<std::string_view> matched_delim_tokens;
                matched_delim_tokens.reserve(rule.token_count);
                std::size_t matched = 0;
                std::size_t delim_start = std::string_view::npos;
                std::size_t delim_end = 0;
                bool saw_infix_equals = false;

                while (matched < rule.token_count) {
                    const CodeTokenSpan tok = read_code_token(code, pos);
                    if (tok.text.empty()) {
                        break;
                    }
                    if (matched > 0 && tok.text == "=") {
                        saw_infix_equals = true;
                        continue;
                    }
                    if (delim_start == std::string_view::npos) {
                        delim_start = tok.start;
                    }
                    delim_end = tok.end;
                    matched_delim_tokens.push_back(tok.text);
                    ++matched;
                }

                if (!saw_infix_equals && delim_start != std::string_view::npos) {
                    header.delimiter = std::string{ code.substr(delim_start, delim_end - delim_start) };
                }
                else if (!matched_delim_tokens.empty()) {
                    header.delimiter = detail::join_views(matched_delim_tokens);
                }
            }
            else {
                std::vector<std::string_view> matched_delim_tokens;
                matched_delim_tokens.reserve(rule.token_count);
                std::size_t matched = 0;
                std::size_t delim_start = std::string_view::npos;
                std::size_t delim_end = 0;
                bool saw_infix_equals = false;

                while (matched < rule.token_count) {
                    const CodeTokenSpan tok = read_code_token(code, pos);
                    if (tok.text.empty()) {
                        break;
                    }
                    if (matched > 0 && tok.text == "=") {
                        header.has_equals = true;
                        saw_infix_equals = true;
                        continue;
                    }
                    if (delim_start == std::string_view::npos) {
                        delim_start = tok.start;
                    }
                    delim_end = tok.end;
                    matched_delim_tokens.push_back(tok.text);
                    ++matched;
                }

                if (!saw_infix_equals && delim_start != std::string_view::npos) {
                    header.delimiter = std::string{ code.substr(delim_start, delim_end - delim_start) };
                }
                else if (!matched_delim_tokens.empty()) {
                    header.delimiter = detail::join_views(matched_delim_tokens);
                }

                while (pos < code.size() && detail::is_lex_space(code[pos])) {
                    ++pos;
                }
                if (pos < code.size() && code[pos] == '=') {
                    header.has_equals = true;
                    ++pos;
                }
            }

            if (pos < code.size()) {
                const auto arg_views = extract_header_args(code.substr(pos));
                header.args.reserve(arg_views.size());
                for (const std::string_view arg : arg_views) {
                    header.args.emplace_back(arg);
                }
            }

            return header;
        }

        [[nodiscard]] std::optional<std::pair<const DelimiterRule*, std::size_t>> match_with_optional_fallthrough(
            const DelimiterGroup& group,
            std::size_t start_schema_idx,
            std::span<const std::string_view> line_tokens
        ) noexcept {
            std::size_t idx = start_schema_idx;
            while (idx < group.size()) {
                if (const DelimiterRule* rule = match_delimiter_rule(line_tokens, group[idx])) {
                    return std::pair{ rule, idx };
                }
                if (!group.is_optional_level(idx)) {
                    break;
                }
                ++idx;
            }
            return std::nullopt;
        }

        [[nodiscard]] std::pair<std::optional<DelimiterGroup>, int> recognize_structure_from_utf8(
            std::string_view file_path,
            std::string_view content_view
        ) {
            const bool is_ini = detail::ends_with_ci(file_path, ".ini");
            std::pair<std::optional<DelimiterGroup>, int> matched_result{ std::nullopt, 0 };
            LexedLine lexed;

            for_each_line_view(content_view, [&](std::string_view raw_line, std::size_t) -> bool {
                lex_line_into(raw_line, lexed);
                if (lexed.line_tokens.empty()) {
                    return true;
                }

                for (std::size_t group_idx = 0; group_idx < INI_DELIMITER_GROUPS.size(); ++group_idx) {
                    const DelimiterGroup candidate = DelimiterGroup::from_builtin_unchecked(group_idx);
                    for (std::size_t level_idx = 0; level_idx < candidate.size(); ++level_idx) {
                        if (is_ini && level_idx > 0) {
                            break;
                        }
                        if (match_delimiter_rule(lexed.line_tokens, candidate[level_idx]) != nullptr) {
                            matched_result = {
                                candidate,
                                candidate.mandatory_depth_of(level_idx)
                            };
                            return false; // Stop iterating lines
                        }
                    }
                }
                return true;
                });

            return matched_result;
        }

        void dedent_script_content(std::vector<std::string>& lines) {
            std::optional<std::string_view> common_prefix;
            for (const std::string& line : lines) {
                if (line.empty()) {
                    continue;
                }
                std::size_t ws = 0;
                while (ws < line.size() && (line[ws] == ' ' || line[ws] == '\t')) {
                    ++ws;
                }
                const std::string_view leading = std::string_view{ line }.substr(0, ws);
                if (!common_prefix.has_value()) {
                    common_prefix = leading;
                }
                else {
                    const std::size_t max_len = (std::min)(common_prefix->size(), leading.size());
                    std::size_t matched = 0;
                    while (matched < max_len && (*common_prefix)[matched] == leading[matched]) {
                        ++matched;
                    }
                    common_prefix = common_prefix->substr(0, matched);
                }
                if (common_prefix->empty()) {
                    break;
                }
            }

            if (!common_prefix.has_value() || common_prefix->empty()) {
                return;
            }
            const std::size_t strip_len = common_prefix->size();
            for (std::string& line : lines) {
                if (!line.empty() && line.size() >= strip_len) {
                    line.erase(0, strip_len);
                }
            }
        }

    } // namespace

    std::pair<std::optional<DelimiterGroup>, int> recognize_structure(
        std::string_view file_path,
        std::optional<std::string_view> file_content
    ) {
        if (detail::is_supported_config_ext(file_path)) {
            std::optional<detail::MMapFile> mmap;
            std::string transcoded_buffer;
            std::string_view raw_view;
            if (file_content.has_value()) {
                raw_view = *file_content;
            }
            else {
                mmap.emplace(lotm::core::utf8_to_path(file_path));
                raw_view = mmap->view();
            }
            const std::string_view content_view = detail::prepare_utf8_view(raw_view, transcoded_buffer);
            return recognize_structure_from_utf8(file_path, content_view);
        }

        return { std::nullopt, 0 };
    }

    ConstructFile::ConstructFile(
        std::string file_name,
        bool is_strict,
        std::optional<std::string> content,
        std::optional<std::size_t> max_bytes
    )
        : name(std::move(file_name)),
        strict(is_strict),
        file_content(std::move(content)) {
        if (!name.empty()) {
            construct(false, max_bytes);
        }
    }

    ConstructFile::ConstructFile(
        std::string file_name,
        bool is_strict,
        std::span<const uint8_t> buffer,
        std::optional<std::size_t> max_bytes
    )
        : name(std::move(file_name)),
        strict(is_strict) {
        if (!name.empty()) {
            if (!detail::is_supported_config_ext(name)) {
                throw IniParseError("file " + name + " invalid.");
            }
            const std::string_view raw_view(
                buffer.empty() ? "" : reinterpret_cast<const char*>(buffer.data()),
                buffer.size()
            );
            std::string transcoded;
            lotm::core::SourceTextMetadata source_meta{};
            const std::string_view utf8_view = detail::prepare_utf8_view(raw_view, transcoded, nullptr, &source_meta, max_bytes);
            construct_from_utf8_view(utf8_view, false, source_meta);
        }
    }

    void ConstructFile::construct(bool preserve_metadata, std::optional<std::size_t> max_bytes) {
        if (!detail::is_supported_config_ext(name)) {
            throw IniParseError("file " + name + " invalid.");
        }

        if (file_content.has_value()) {
            std::string transcoded;
            lotm::core::SourceTextMetadata source_meta{};
            const std::string_view utf8_view = detail::prepare_utf8_view(*file_content, transcoded, nullptr, &source_meta, max_bytes);
            if (!transcoded.empty()) {
                *file_content = std::move(transcoded);
            }
            else if (utf8_view.size() != file_content->size()) {
                *file_content = std::string{ utf8_view };
            }
            construct_from_utf8_view(*file_content, preserve_metadata, source_meta);
            return;
        }

        const std::filesystem::path fs_path = lotm::core::utf8_to_path(name);
        if (!std::filesystem::is_regular_file(fs_path)) {
            throw IniIoError("INI/INC file not found: " + name);
        }

        detail::MMapFile mmap{ fs_path, max_bytes };
        std::string transcoded;
        lotm::core::SourceTextMetadata source_meta{};
        const std::string_view utf8_view = detail::prepare_utf8_view(mmap.view(), transcoded, nullptr, &source_meta, max_bytes);
        construct_from_utf8_view(utf8_view, preserve_metadata, source_meta);
    }

    void ConstructFile::construct_with_metadata(std::optional<std::size_t> max_bytes) {
        construct(true, max_bytes);
    }

    void ConstructFile::construct_from_utf8_view(
        std::string_view content_view,
        bool preserve_metadata,
        const lotm::core::SourceTextMetadata& source_meta
    ) {
        struct TransientStateGuard {
            ConstructFile& self;
            ~TransientStateGuard() noexcept {
                self.context_stack_.clear();
                self.user_supplied_delimiters_ = false;
            }
        } state_guard{ *this };

        source_encoding = std::string{ lotm::core::encoding_name(source_meta.encoding) };
        source_line_ending = source_meta.line_ending;
        has_bom = source_meta.has_bom;
        has_trailing_newline = source_meta.has_trailing_newline;
        items.clear();
        errors.clear();
        warnings.clear();
        context_stack_.clear();
        user_supplied_delimiters_ = false;

        if (preserve_metadata && !delimiters.empty()) {
            if (start_level < 0) {
                throw IniParseError("start_level cannot be negative.");
            }
            if (!active_group.has_value()) {
                active_group = 0;
            }
            else if (*active_group >= delimiters.size()) {
                throw IniParseError(
                    "Invalid active_group index (" + std::to_string(*active_group) +
                    ") for delimiters list of size " + std::to_string(delimiters.size()) + "."
                );
            }
            user_supplied_delimiters_ = true;
        }
        else {
            delimiters.clear();
            active_group.reset();
            auto [recognized_group, recognized_start] = recognize_structure_from_utf8(name, content_view);
            if (recognized_group.has_value()) {
                delimiters.push_back(std::move(*recognized_group));
                active_group = 0;
                start_level = recognized_start;
            }
            else if (!preserve_metadata) {
                start_level = 0;
            }
        }

        const std::size_t root_schema_level = (active_group.has_value() && *active_group < delimiters.size())
            ? delimiters[*active_group].first_schema_index_for_depth(start_level)
            : 0;
        context_stack_.push_back(ContextFrame{ this, root_schema_level });
        current_level = start_level;

        PendingComment pending_comment;
        LexedLine lex_scratch;
        for_each_line_view(content_view, [&](std::string_view raw_line, std::size_t line_num) {
            parse_line(raw_line, line_num, lex_scratch, pending_comment);
            });

        flush_pending_comment(pending_comment);

        // Finalize relative indentation for any unclosed ScriptNode remaining on the stack at EOF
        for (const ContextFrame& frame : context_stack_) {
            if (auto* script_ptr = std::get_if<ScriptNode*>(&frame.node)) {
                dedent_script_content((*script_ptr)->content);
            }
        }

        if (current_level != start_level) {
            std::string err_msg = "Unexpected EOF in " + name + ": unclosed block(s) remain (current_level " +
                std::to_string(current_level) + " != start_level " + std::to_string(start_level) + ").";
            errors.push_back(err_msg);
            if (strict) {
                throw IniParseError(err_msg);
            }
        }
    }

    void ConstructFile::append_to_active_context(AstNode node) {
        std::visit([&](auto* ptr) {
            using PtrT = std::decay_t<decltype(ptr)>;
            if constexpr (std::is_same_v<PtrT, ConstructFile*> || std::is_same_v<PtrT, ConstructLevel*>) {
                ptr->append(std::move(node));
            }
            }, context_stack_.back().node);
    }

    void ConstructFile::flush_pending_comment(PendingComment& pending_comment) {
        if (!pending_comment.empty()) {
            append_to_active_context(CommentNode{
                std::move(pending_comment.text),
                pending_comment.start_line,
                pending_comment.end_line
                });
            pending_comment.clear();
        }
    }

    template <typename NodeT>
    NodeT* ConstructFile::push_context_node(NodeT&& node, std::size_t next_schema_level, PendingComment& pending_comment) {
        using CleanNodeT = std::decay_t<NodeT>;
        CleanNodeT* pushed_ptr = nullptr;
        std::visit([&](auto* ptr) {
            using PtrT = std::decay_t<decltype(ptr)>;
            if constexpr (std::is_same_v<PtrT, ConstructFile*> || std::is_same_v<PtrT, ConstructLevel*>) {
                ptr->items.emplace_back(std::forward<NodeT>(node));
                pushed_ptr = &std::get<CleanNodeT>(ptr->items.back());
            }
            }, context_stack_.back().node);
        context_stack_.push_back(ContextFrame{ pushed_ptr, next_schema_level });
        pending_comment.clear();
        ++current_level;
        return pushed_ptr;
    }

    void ConstructFile::parse_line(
        std::string_view raw_line,
        std::size_t line_num,
        LexedLine& lexed,
        PendingComment& pending_comment
    ) {
        lex_line_into(raw_line, lexed);

        if (auto* script_ptr = std::get_if<ScriptNode*>(&context_stack_.back().node)) {
            ScriptNode* active_script = *script_ptr;
            if (!lexed.words.empty() && detail::iequals_ascii(lexed.words[0], "endscript")) {
                dedent_script_content(active_script->content);
                active_script->end_token = detail::join_views(lexed.words);
                active_script->end_comment = lexed.comment;
                active_script->source_end_line = line_num;
                context_stack_.pop_back();
                --current_level;
            }
            else {
                active_script->content.emplace_back(lotm::core::rstrip_view(raw_line));
            }
            return;
        }

        if (lexed.words.empty()) {
            if (!lexed.comment.empty()) {
                pending_comment.append(lexed.comment, line_num);
            }
            handle_empty_line(raw_line, pending_comment);
            return;
        }

        if (detail::iequals_ascii(lexed.words[0], "beginscript")) {
            if (detail::is_depth_exceeded(current_level)) {
                throw IniSecurityError(detail::format_depth_exceeded_error(name));
            }

            const auto ident_span = std::span<const std::string_view>{ lexed.words }.subspan(1);

            std::string n{ lexed.words[0] };
            std::string ident = detail::join_views(ident_span);
            validate_sage_bounds(n, ident);

            const std::size_t next_schema_lvl = context_stack_.back().schema_level + 1;
            push_context_node(ScriptNode{
                std::move(n),
                std::move(ident),
                std::move(pending_comment.text),
                lexed.comment,
                "",
                "",
                {},
                line_num,
                0
                }, next_schema_lvl, pending_comment);
            return;
        }

        if (handle_block_start(lexed, line_num, pending_comment)) {
            return;
        }

        // At base level, check other groups in `delimiters` first, then built-in groups (unless user-supplied)
        if (current_level == start_level && !is_ini_end(lexed.words[0]) && !lexed.words[0].starts_with('#')) {
            bool switched = false;
            std::uint64_t tested_builtin_mask = 0;

            if (active_group.has_value() && *active_group < delimiters.size()) {
                if (const auto active_builtin = delimiters[*active_group].schema_index(); active_builtin.has_value()) {
                    tested_builtin_mask |= (std::uint64_t{ 1 } << *active_builtin);
                }
            }

            for (std::size_t idx = 0; idx < delimiters.size(); ++idx) {
                if (active_group.has_value() && idx == *active_group) {
                    continue;
                }
                const DelimiterGroup& candidate = delimiters[idx];
                if (const auto builtin_idx = candidate.schema_index(); builtin_idx.has_value()) {
                    tested_builtin_mask |= (std::uint64_t{ 1 } << *builtin_idx);
                }
                const std::size_t cand_schema_lvl = candidate.first_schema_index_for_depth(start_level);
                if (match_with_optional_fallthrough(candidate, cand_schema_lvl, lexed.line_tokens).has_value()) {
                    active_group = idx;
                    context_stack_.back().schema_level = cand_schema_lvl;
                    switched = true;
                    break;
                }
            }

            if (!switched && !user_supplied_delimiters_) {
                for (std::size_t group_idx = 0; group_idx < INI_DELIMITER_GROUPS.size(); ++group_idx) {
                    if ((tested_builtin_mask & (std::uint64_t{ 1 } << group_idx)) != 0) {
                        continue;
                    }
                    const DelimiterGroup candidate = DelimiterGroup::from_builtin_unchecked(group_idx);
                    const std::size_t cand_schema_lvl = candidate.first_schema_index_for_depth(start_level);
                    if (match_with_optional_fallthrough(candidate, cand_schema_lvl, lexed.line_tokens).has_value()) {
                        delimiters.push_back(candidate);
                        active_group = delimiters.size() - 1;
                        context_stack_.back().schema_level = cand_schema_lvl;
                        switched = true;
                        break;
                    }
                }
            }

            if (switched && handle_block_start(lexed, line_num, pending_comment)) {
                return;
            }
        }

        flush_pending_comment(pending_comment);

        if (handle_block_end(lexed.words, line_num, raw_line, lexed.comment)) {
            return;
        }

        if (handle_directives(lexed.words, lexed.words_signs, lexed.comment, line_num)) {
            return;
        }

        handle_statement(lexed.words_signs, lexed.comment, line_num);
    }

    void ConstructFile::handle_empty_line(std::string_view raw_line, PendingComment& pending_comment) {
        if (!pending_comment.empty() && detail::trim_view(raw_line).empty()) {
            flush_pending_comment(pending_comment);
        }
    }

    bool ConstructFile::handle_block_start(
        const LexedLine& lexed,
        std::size_t line_num,
        PendingComment& pending_comment
    ) {
        if (!active_group.has_value() || *active_group >= delimiters.size()) {
            return false;
        }

        const DelimiterGroup& current_group = delimiters[*active_group];
        const auto match = match_with_optional_fallthrough(
            current_group,
            context_stack_.back().schema_level,
            lexed.line_tokens
        );
        if (!match.has_value()) {
            return false;
        }

        const DelimiterRule* matched_rule = match->first;
        const std::size_t matched_schema_idx = match->second;

        if (detail::is_depth_exceeded(current_level)) {
            throw IniSecurityError(detail::format_depth_exceeded_error(name));
        }

        ParsedBlockHeader header = build_block_header(lexed, *matched_rule);

        const detail::EqualsIssue eq_issue = detail::check_equals_issue(
            header.property,
            matched_rule->expects_equals,
            header.has_equals,
            header.args.size()
        );
        if (eq_issue != detail::EqualsIssue::None) {
            warnings.push_back(detail::format_equals_warning(
                eq_issue, header.property, header.delimiter, name, line_num
            ));
        }

        if (!matched_rule->matches_arity(header.args.size())) {
            warnings.push_back(detail::format_arity_warning(
                header.delimiter, matched_rule->arity, header.args.size(), name, line_num
            ));
        }

        validate_construct_level_bounds(header.property, header.delimiter, header.args);

        push_context_node(ConstructLevel{
            std::move(header.delimiter),
            std::move(header.args),
            std::move(header.property),
            header.has_equals,
            std::move(pending_comment.text),
            lexed.comment,
            "",
            "",
            matched_rule->expects_equals,
            matched_rule->arity,
            line_num,
            0
            }, matched_schema_idx + 1, pending_comment);
        return true;
    }

    bool ConstructFile::handle_block_end(
        std::span<const std::string_view> words,
        std::size_t line_num,
        std::string_view raw_line,
        std::string_view inline_comment
    ) {
        if (!is_ini_end(words[0])) {
            return false;
        }

        --current_level;
        if (current_level < start_level) {
            std::string err_msg = (current_level < 0)
                ? ("Delimiter mismatch: negative level reached at " +
                    name + ":" + std::to_string(line_num) +
                    " on closing keyword '" + std::string{ words[0] } + "': " +
                    std::string{ detail::trim_view(raw_line) })
                : ("Delimiter mismatch: level dropped below start_level (" +
                    std::to_string(start_level) + ") at " +
                    name + ":" + std::to_string(line_num) +
                    " on closing keyword '" + std::string{ words[0] } + "': " +
                    std::string{ detail::trim_view(raw_line) });
            errors.push_back(err_msg);
            if (strict) {
                throw IniParseError(err_msg);
            }
            current_level = start_level;
        }

        std::string end_str = detail::join_views(words);
        if (context_stack_.size() > 1) {
            if (auto* lvl_ptr = std::get_if<ConstructLevel*>(&context_stack_.back().node)) {
                (*lvl_ptr)->end_token = std::move(end_str);
                (*lvl_ptr)->end_comment = std::string{ inline_comment };
                (*lvl_ptr)->source_end_line = line_num;
                context_stack_.pop_back();
                return true;
            }
        }

        append_to_active_context(StatementNode{ std::move(end_str), std::string{ inline_comment }, line_num });
        return true;
    }

    bool ConstructFile::handle_directives(
        std::span<const std::string_view> words,
        std::span<const std::string_view> words_signs,
        std::string_view inline_comment,
        std::size_t line_num
    ) {
        if (words[0] == "#define") {
            std::string def_text = detail::join_views(words_signs);
            append_to_active_context(DefineNode{ std::move(def_text), std::string{ inline_comment }, line_num });
            return true;
        }
        if (words[0] == "#include") {
            const std::string raw_path = words_signs.size() > 1
                ? detail::join_views(words_signs.subspan(1))
                : std::string{};
            append_to_active_context(IncludeNode{ raw_path, std::string{ inline_comment }, line_num });
            return true;
        }
        return false;
    }

    void ConstructFile::handle_statement(
        std::span<const std::string_view> words_signs,
        std::string_view inline_comment,
        std::size_t line_num
    ) {
        append_to_active_context(StatementNode{
            detail::join_views(words_signs),
            std::string{ inline_comment },
            line_num
            });
    }

    std::vector<std::string> scan_file_for_errors(std::string_view file_path) {
        try {
            ConstructFile file_object{ std::string{ file_path }, false };
            return file_object.errors;
        }
        catch (const std::exception& exc) {
            return { "Fatal error while processing " + std::string{ file_path } + ": " + exc.what() };
        }
    }

} // namespace lotm::ini
