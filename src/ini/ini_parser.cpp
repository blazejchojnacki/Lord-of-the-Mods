/**
 * @file src/ini/ini_parser.cpp
 * @brief Implementation of the structural SAGE.ini and .inc parser and structure recognizer.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include "parser_utils.hpp"
#include "ini/parser.hpp"
#include <core/path_utils.hpp>

#include <algorithm>
#include <cstdint>
#include <filesystem>
#include <optional>
#include <span>
#include <stdexcept>
#include <utility>

namespace lotm::ini {

    namespace {

        static_assert(
            INI_DELIMITER_GROUP_COUNT <= 64,
            "Built-in delimiter group bitmask requires INI_DELIMITER_GROUP_COUNT <= 64."
            );

        struct ParsedBlockHeader {
            std::string class_token{};
            std::string canonical_class{};
            std::string name{};
            std::string identifier{};
            bool missing_equals{ false };
        };

        [[nodiscard]] bool has_expected_equals(
            std::span<const std::string_view> line_tokens,
            const DelimiterRule& rule
        ) noexcept {
            const std::size_t target_word_pos = rule.expects_equals ? rule.equals_after_word : rule.word_count;
            std::size_t matched_words = 0;
            for (const auto tok : line_tokens) {
                if (tok == "=") {
                    if (matched_words == target_word_pos) {
                        return true;
                    }
                    continue;
                }
                if (tok == ":") {
                    continue;
                }
                ++matched_words;
                if (matched_words > target_word_pos) {
                    return false;
                }
            }
            return false;
        }

        [[nodiscard]] std::string format_class_tokens_with_equals(
            std::span<const std::string_view> class_words,
            std::size_t eq_pos
        ) {
            const std::size_t clamped_pos = std::min(eq_pos, class_words.size());
            std::string out = detail::join_views(class_words.subspan(0, clamped_pos));
            out.append(" =");
            if (clamped_pos < class_words.size()) {
                out.push_back(' ');
                out.append(detail::join_views(class_words.subspan(clamped_pos)));
            }
            return out;
        }

        [[nodiscard]] ParsedBlockHeader build_block_header(
            std::span<const std::string_view> words,
            std::span<const std::string_view> line_tokens,
            const DelimiterRule& rule,
            bool split_name_and_ident
        ) {
            ParsedBlockHeader header;
            const bool saw_equals = has_expected_equals(line_tokens, rule);
            header.missing_equals = rule.expects_equals && !saw_equals;

            if (rule.kind == DelimiterKind::StructuredValue) {
                const std::size_t key_words = std::min<std::size_t>(1, words.size());
                const std::size_t val_word_count = std::min(rule.word_count, words.size() - key_words);
                const std::size_t ident_offset = key_words + val_word_count;

                if (key_words > 0) {
                    header.canonical_class = std::string{ words[0] } + " =";
                    header.class_token = saw_equals ? header.canonical_class : std::string{ words[0] };
                }

                header.name = detail::join_views(words.subspan(key_words, val_word_count));
                if (ident_offset < words.size()) {
                    header.identifier = detail::join_views(words.subspan(ident_offset));
                }
                return header;
            }

            const std::size_t class_word_count = std::min(rule.word_count, words.size());
            const auto class_words = words.subspan(0, class_word_count);
            const auto remaining_words = words.subspan(class_word_count);

            if (remaining_words.size() >= 2 && split_name_and_ident) {
                header.name = std::string{ remaining_words[0] };
                header.identifier = detail::join_views(remaining_words.subspan(1));
            }
            else if (!remaining_words.empty()) {
                header.name = detail::join_views(remaining_words);
            }

            const bool has_only_word_tokens = (rule.word_count == rule.token_count);
            if (class_words.empty() || (!header.missing_equals && !has_only_word_tokens)) {
                header.class_token = std::string{ rule.raw };
            }
            else if (saw_equals && !header.missing_equals) {
                const std::size_t eq_pos = rule.expects_equals ? rule.equals_after_word : class_word_count;
                header.class_token = format_class_tokens_with_equals(class_words, eq_pos);
            }
            else {
                header.class_token = detail::join_views(class_words);
            }

            if (rule.expects_equals) {
                header.canonical_class = std::string{ rule.raw };
            }
            else if (saw_equals && !header.class_token.ends_with('=')) {
                header.canonical_class = header.class_token + " =";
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

    } // namespace

    std::pair<std::optional<DelimiterGroup>, int> recognize_structure(
        std::string_view file_path,
        std::optional<std::string_view> file_content
    ) {
        if (detail::ends_with_ci(file_path, ".str")) {
            return { DelimiterGroup::from_str_schema(), 0 };
        }

        if (detail::ends_with_ci(file_path, ".ini") || detail::ends_with_ci(file_path, ".inc")) {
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
        std::optional<std::string> content
    )
        : name(std::move(file_name)),
        strict(is_strict),
        file_content(std::move(content)) {
        if (!name.empty()) {
            construct();
        }
    }

    ConstructFile::ConstructFile(
        std::string file_name,
        bool is_strict,
        std::span<const uint8_t> buffer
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
            const std::string_view utf8_view = detail::prepare_utf8_view(raw_view, transcoded);
            construct_from_utf8_view(utf8_view, false);
        }
    }

    void ConstructFile::construct(bool preserve_metadata) {
        const std::filesystem::path fs_path = lotm::core::utf8_to_path(name);
        if (!detail::is_supported_config_ext(name) ||
            (!file_content.has_value() && !std::filesystem::is_regular_file(fs_path))) {
            throw IniParseError("file " + name + " invalid.");
        }

        if (file_content.has_value()) {
            std::string transcoded;
            const std::string_view utf8_view = detail::prepare_utf8_view(*file_content, transcoded);
            if (!transcoded.empty()) {
                *file_content = std::move(transcoded);
            }
            else if (utf8_view.size() != file_content->size()) {
                *file_content = std::string{ utf8_view };
            }
            construct_from_utf8_view(*file_content, preserve_metadata);
            return;
        }

        detail::MMapFile mmap{ fs_path };
        std::string transcoded;
        const std::string_view utf8_view = detail::prepare_utf8_view(mmap.view(), transcoded);
        construct_from_utf8_view(utf8_view, preserve_metadata);
    }

    void ConstructFile::construct_with_metadata() {
        construct(true);
    }

    void ConstructFile::construct_from_utf8_view(std::string_view content_view, bool preserve_metadata) {
        struct TransientStateGuard {
            ConstructFile& self;
            ~TransientStateGuard() noexcept {
                self.context_stack_.clear();
                self.user_supplied_delimiters_ = false;
            }
        } state_guard{ *this };

        items.clear();
        errors.clear();
        warnings.clear();
        context_stack_.clear();
        user_supplied_delimiters_ = false;

        if (detail::ends_with_ci(name, ".str")) {
            StrDocument str_doc = StrParser::parse_file(name, strict, content_view);

            if (!preserve_metadata || delimiters.empty()) {
                delimiters.clear();
                delimiters.push_back(DelimiterGroup::from_str_schema());
                active_group = 0;
                start_level = 0;
            }
            else if (!active_group.has_value()) {
                active_group = 0;
            }
            else if (*active_group >= delimiters.size()) {
                throw IniParseError(
                    "Invalid active_group index (" + std::to_string(*active_group) +
                    ") for delimiters list of size " + std::to_string(delimiters.size()) + "."
                );
            }

            items.reserve(str_doc.entries.size());
            for (auto& entry : str_doc.entries) {
                std::visit([&](auto&& concrete) {
                    using T = std::decay_t<decltype(concrete)>;
                    if constexpr (std::is_same_v<T, StrEntry>) {
                        items.emplace_back(std::move(concrete));
                    }
                    else {
                        items.emplace_back(AstNode{ std::move(concrete) });
                    }
                    }, std::move(entry));
            }
            errors = std::move(str_doc.errors);
            return;
        }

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

        std::string last_comment;
        LexedLine lex_scratch;
        for_each_line_view(content_view, [&](std::string_view raw_line, std::size_t line_num) {
            parse_line(raw_line, line_num, lex_scratch, last_comment);
            });

        if (!last_comment.empty()) {
            append_to_active_context(CommentNode{ std::move(last_comment) });
            last_comment.clear();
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
            if constexpr (std::is_same_v<PtrT, ConstructFile*>) {
                ptr->append(std::move(node));
            }
            else if constexpr (std::is_same_v<PtrT, ConstructLevel*>) {
                ptr->append(std::move(node));
            }
            }, context_stack_.back().node);
    }

    template <typename NodeT>
    NodeT* ConstructFile::push_context_node(NodeT&& node, std::size_t next_schema_level, std::string& last_comment) {
        using CleanNodeT = std::decay_t<NodeT>;
        CleanNodeT* pushed_ptr = nullptr;
        std::visit([&](auto* ptr) {
            using PtrT = std::decay_t<decltype(ptr)>;
            if constexpr (std::is_same_v<PtrT, ConstructFile*>) {
                ptr->items.emplace_back(AstNode{ std::forward<NodeT>(node) });
                pushed_ptr = &std::get<CleanNodeT>(std::get<AstNode>(ptr->items.back()));
            }
            else if constexpr (std::is_same_v<PtrT, ConstructLevel*>) {
                ptr->items.emplace_back(std::forward<NodeT>(node));
                pushed_ptr = &std::get<CleanNodeT>(ptr->items.back());
            }
            }, context_stack_.back().node);
        context_stack_.push_back(ContextFrame{ pushed_ptr, next_schema_level });
        last_comment.clear();
        ++current_level;
        return pushed_ptr;
    }

    void ConstructFile::parse_line(
        std::string_view raw_line,
        std::size_t line_num,
        LexedLine& lexed,
        std::string& last_comment
    ) {
        lex_line_into(raw_line, lexed);

        if (auto* script_ptr = std::get_if<ScriptNode*>(&context_stack_.back().node)) {
            ScriptNode* active_script = *script_ptr;
            if (!lexed.words.empty() && detail::iequals_ascii(lexed.words[0], "endscript")) {
                active_script->end_token = detail::join_views(lexed.words);
                active_script->end_comment = lexed.comment;
                context_stack_.pop_back();
                --current_level;
            }
            else {
                active_script->content.emplace_back(detail::trim_view(raw_line));
            }
            return;
        }

        if (lexed.words.empty()) {
            if (!lexed.comment.empty()) {
                if (!last_comment.empty()) {
                    last_comment.push_back('\n');
                }
                last_comment.append(lexed.comment);
            }
            handle_empty_line(raw_line, last_comment);
            return;
        }

        if (detail::iequals_ascii(lexed.words[0], "beginscript")) {
            if (current_level >= static_cast<int>(MAX_INI_DEPTH)) {
                throw IniParseError(
                    "Security abort: Maximum INI depth (" + std::to_string(MAX_INI_DEPTH) +
                    ") exceeded in " + name + "."
                );
            }

            const auto ident_span = std::span<const std::string_view>{ lexed.words }.subspan(1);

            std::string n{ lexed.words[0] };
            std::string ident = detail::join_views(ident_span);
            validate_sage_bounds(n, ident);

            const std::size_t next_schema_lvl = context_stack_.back().schema_level + 1;
            push_context_node(ScriptNode{
                std::move(n),
                std::move(ident),
                std::move(last_comment),
                lexed.comment,
                "EndScript",
                "",
                {}
                }, next_schema_lvl, last_comment);
            return;
        }

        if (handle_block_start(lexed.words, lexed.line_tokens, lexed.comment, line_num, last_comment)) {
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

            if (switched && handle_block_start(lexed.words, lexed.line_tokens, lexed.comment, line_num, last_comment)) {
                return;
            }
        }

        if (!last_comment.empty()) {
            append_to_active_context(CommentNode{ std::move(last_comment) });
            last_comment.clear();
        }

        if (handle_block_end(lexed.words, line_num, raw_line, lexed.comment)) {
            return;
        }

        if (handle_directives(lexed.words, lexed.words_signs, lexed.comment)) {
            return;
        }

        handle_statement(lexed.words_signs, lexed.comment);
    }

    void ConstructFile::handle_empty_line(std::string_view raw_line, std::string& last_comment) {
        if (!last_comment.empty() && detail::trim_view(raw_line).empty()) {
            append_to_active_context(CommentNode{ std::move(last_comment) });
            last_comment.clear();
        }
    }

    bool ConstructFile::handle_block_start(
        std::span<const std::string_view> words,
        std::span<const std::string_view> line_tokens,
        std::string_view inline_comment,
        std::size_t line_num,
        std::string& last_comment
    ) {
        if (!active_group.has_value() || *active_group >= delimiters.size()) {
            return false;
        }

        const DelimiterGroup& current_group = delimiters[*active_group];
        const auto match = match_with_optional_fallthrough(
            current_group,
            context_stack_.back().schema_level,
            line_tokens
        );
        if (!match.has_value()) {
            return false;
        }

        const DelimiterRule* matched_rule = match->first;
        const std::size_t matched_schema_idx = match->second;

        if (current_level >= static_cast<int>(MAX_INI_DEPTH)) {
            throw IniParseError(
                "Security abort: Maximum INI depth (" + std::to_string(MAX_INI_DEPTH) +
                ") exceeded in " + name + "."
            );
        }

        const bool split_name_and_ident =
            detail::ends_with_ci(name, ".ini") || detail::ends_with_ci(name, ".inc");
        ParsedBlockHeader header = build_block_header(
            words,
            line_tokens,
            *matched_rule,
            split_name_and_ident
        );

        if (header.missing_equals) {
            warnings.push_back(
                "Style warning: missing '=' after delimiter '" + header.class_token + "' at " +
                name + ":" + std::to_string(line_num)
            );
        }

        validate_sage_bounds(header.name, header.identifier, header.class_token);

        push_context_node(ConstructLevel{
            std::move(header.class_token),
            std::move(header.name),
            std::move(header.identifier),
            std::move(last_comment),
            std::string{ inline_comment },
            "",
            "",
            std::move(header.canonical_class),
            header.missing_equals
            }, matched_schema_idx + 1, last_comment);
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
                context_stack_.pop_back();
                return true;
            }
        }

        append_to_active_context(StatementNode{ std::move(end_str), std::string{ inline_comment } });
        return true;
    }

    bool ConstructFile::handle_directives(
        std::span<const std::string_view> words,
        std::span<const std::string_view> words_signs,
        std::string_view inline_comment
    ) {
        if (words[0] == "#define") {
            std::string def_text = detail::join_views(words_signs);
            append_to_active_context(DefineNode{ std::move(def_text), std::string{ inline_comment } });
            return true;
        }
        if (words[0] == "#include") {
            const std::string raw_path = words_signs.size() > 1
                ? detail::join_views(words_signs.subspan(1))
                : std::string{};
            append_to_active_context(IncludeNode{ raw_path, std::string{ inline_comment } });
            return true;
        }
        return false;
    }

    void ConstructFile::handle_statement(
        std::span<const std::string_view> words_signs,
        std::string_view inline_comment
    ) {
        append_to_active_context(StatementNode{ detail::join_views(words_signs), std::string{ inline_comment } });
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
