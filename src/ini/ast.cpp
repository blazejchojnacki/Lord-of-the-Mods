/**
 * @file src/ini/ast.cpp
 * @brief Implementation of ConstructLevel, ConstructFile, StrEntry, and StrDocument AST query, search, and mutation methods.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include "ini/parser.hpp"
#include "ini/lexer.hpp"

#include <cstddef>
#include <stdexcept>
#include <type_traits>

namespace lotm::ini {

    namespace {

        [[nodiscard]] constexpr AstNode* as_ast_node(AstNode& item) noexcept {
            return &item;
        }

        [[nodiscard]] constexpr const AstNode* as_ast_node(const AstNode& item) noexcept {
            return &item;
        }

        [[nodiscard]] constexpr AstNode* as_ast_node(RootItem& item) noexcept {
            return std::get_if<AstNode>(&item);
        }

        [[nodiscard]] constexpr const AstNode* as_ast_node(const RootItem& item) noexcept {
            return std::get_if<AstNode>(&item);
        }

        [[nodiscard]] constexpr std::string_view strip_trailing_equals(std::string_view spec) noexcept {
            spec = detail::rstrip_view(spec);
            if (!spec.empty() && spec.back() == '=') {
                spec.remove_suffix(1);
            }
            return spec;
        }

        [[nodiscard]] constexpr std::string_view next_class_token(std::string_view spec, std::size_t& pos) noexcept {
            const std::size_t len = spec.size();
            while (pos < len && detail::is_lex_space(spec[pos])) {
                ++pos;
            }
            if (pos >= len) {
                return {};
            }
            if (spec[pos] == '=') {
                ++pos;
                return "=";
            }
            const std::size_t start = pos;
            while (pos < len && !detail::is_lex_space(spec[pos]) && spec[pos] != '=') {
                ++pos;
            }
            return spec.substr(start, pos - start);
        }

        [[nodiscard]] constexpr bool matches_class_spec(std::string_view node_class, std::string_view query_class) noexcept {
            const std::string_view norm_node = strip_trailing_equals(node_class);
            const std::string_view norm_query = strip_trailing_equals(query_class);

            std::size_t node_pos = 0;
            std::size_t query_pos = 0;
            while (true) {
                const std::string_view node_tok = next_class_token(norm_node, node_pos);
                const std::string_view query_tok = next_class_token(norm_query, query_pos);
                if (node_tok.empty() || query_tok.empty()) {
                    return node_tok.empty() && query_tok.empty();
                }
                if (!detail::iequals_ascii(node_tok, query_tok)) {
                    return false;
                }
            }
        }

        [[nodiscard]] constexpr std::string_view next_word_token(std::string_view sv, std::size_t& pos) noexcept {
            const std::size_t len = sv.size();
            while (pos < len && detail::is_lex_space(sv[pos])) {
                ++pos;
            }
            if (pos >= len) {
                return {};
            }
            const std::size_t start = pos;
            while (pos < len && !detail::is_lex_space(sv[pos])) {
                ++pos;
            }
            return sv.substr(start, pos - start);
        }

        [[nodiscard]] constexpr bool iequals_collapsed_whitespace(std::string_view a, std::string_view b) noexcept {
            std::size_t pos_a = 0;
            std::size_t pos_b = 0;
            while (true) {
                const std::string_view tok_a = next_word_token(a, pos_a);
                const std::string_view tok_b = next_word_token(b, pos_b);
                if (tok_a.empty() || tok_b.empty()) {
                    return tok_a.empty() && tok_b.empty();
                }
                if (!detail::iequals_ascii(tok_a, tok_b)) {
                    return false;
                }
            }
        }

        [[nodiscard]] constexpr bool matches_block_criteria(
            const ConstructLevel& lvl,
            std::string_view block_class,
            std::optional<std::string_view> block_name,
            std::optional<std::string_view> block_identifier
        ) noexcept {
            if (!matches_class_spec(lvl._class, block_class)) {
                return false;
            }
            if (block_name.has_value() &&
                !detail::iequals_ascii(detail::trim_view(lvl.name), detail::trim_view(*block_name))) {
                return false;
            }
            if (block_identifier.has_value() &&
                !iequals_collapsed_whitespace(lvl.identifier, *block_identifier)) {
                return false;
            }
            return true;
        }

        struct ParsedStatementView {
            std::string_view key{};
            std::string_view value{};
            std::size_t key_start{ 0 };
            std::size_t key_end{ 0 };
            std::size_t eq_pos{ std::string_view::npos };
            std::size_t value_start{ std::string_view::npos };
        };

        [[nodiscard]] std::optional<ParsedStatementView> parse_statement_key_value(std::string_view text) noexcept {
            std::size_t pos = 0;
            const std::size_t len = text.size();
            while (pos < len && detail::is_lex_space(text[pos])) {
                ++pos;
            }
            if (pos >= len) {
                return std::nullopt;
            }

            std::size_t k_end = pos;
            while (k_end < len && !detail::is_lex_space(text[k_end]) && text[k_end] != '=') {
                ++k_end;
            }

            ParsedStatementView parsed;
            parsed.key = text.substr(pos, k_end - pos);
            parsed.key_start = pos;
            parsed.key_end = k_end;

            std::size_t sep_pos = k_end;
            while (sep_pos < len && detail::is_lex_space(text[sep_pos])) {
                ++sep_pos;
            }

            if (sep_pos < len && text[sep_pos] == '=') {
                parsed.eq_pos = sep_pos;
                std::size_t v_start = sep_pos + 1;
                while (v_start < len && detail::is_lex_space(text[v_start])) {
                    ++v_start;
                }
                parsed.value_start = v_start;
                parsed.value = detail::rstrip_view(text.substr(v_start));
            }
            else if (sep_pos < len) {
                parsed.value_start = sep_pos;
                parsed.value = detail::rstrip_view(text.substr(sep_pos));
            }
            else {
                parsed.value_start = len;
                parsed.value = std::string_view{};
            }

            return parsed;
        }

        void apply_statement_value(StatementNode& stmt, const ParsedStatementView& parsed, std::string_view new_value) {
            const std::string_view orig = stmt.text;
            if (parsed.eq_pos != std::string_view::npos) {
                if (parsed.value_start < orig.size()) {
                    std::string updated;
                    updated.reserve(parsed.value_start + new_value.size());
                    updated.append(orig.substr(0, parsed.value_start));
                    updated.append(new_value);
                    stmt.text = std::move(updated);
                }
                else {
                    std::string updated{ orig.substr(0, parsed.eq_pos + 1) };
                    if (!new_value.empty()) {
                        if (parsed.eq_pos > parsed.key_end) {
                            updated.push_back(' ');
                        }
                        updated.append(new_value);
                    }
                    stmt.text = std::move(updated);
                }
            }
            else if (parsed.value_start < orig.size()) {
                std::string updated;
                updated.reserve(parsed.value_start + new_value.size());
                updated.append(orig.substr(0, parsed.value_start));
                updated.append(new_value);
                stmt.text = std::move(updated);
            }
            else {
                std::string updated{ parsed.key };
                if (!new_value.empty()) {
                    updated.append(" = ");
                    updated.append(new_value);
                }
                stmt.text = std::move(updated);
            }
        }

        template <typename VecT, typename OnMatchFn>
        void traverse_matching_blocks(
            VecT& items,
            std::string_view block_class,
            std::optional<std::string_view> block_name,
            std::optional<std::string_view> block_identifier,
            bool recursive,
            OnMatchFn&& on_match
        ) {
            using LevelPtr = std::conditional_t<std::is_const_v<VecT>, const ConstructLevel*, ConstructLevel*>;

            if (!recursive) {
                for (auto& item : items) {
                    if (auto* ast = as_ast_node(item)) {
                        if (auto* lvl = std::get_if<ConstructLevel>(ast)) {
                            if (matches_block_criteria(*lvl, block_class, block_name, block_identifier)) {
                                if (!on_match(lvl)) {
                                    return;
                                }
                            }
                        }
                    }
                }
                return;
            }

            std::vector<LevelPtr> stack;
            for (auto it = items.rbegin(); it != items.rend(); ++it) {
                if (auto* ast = as_ast_node(*it)) {
                    if (auto* lvl = std::get_if<ConstructLevel>(ast)) {
                        stack.push_back(lvl);
                    }
                }
            }

            while (!stack.empty()) {
                LevelPtr current = stack.back();
                stack.pop_back();

                if (matches_block_criteria(*current, block_class, block_name, block_identifier)) {
                    if (!on_match(current)) {
                        return;
                    }
                }

                for (auto it = current->items.rbegin(); it != current->items.rend(); ++it) {
                    if (auto* child_lvl = std::get_if<ConstructLevel>(&(*it))) {
                        stack.push_back(child_lvl);
                    }
                }
            }
        }

        template <typename VecT>
        [[nodiscard]] auto find_block_impl(
            VecT& items,
            std::string_view block_class,
            std::optional<std::string_view> block_name,
            std::optional<std::string_view> block_identifier,
            bool recursive
        ) {
            using LevelPtr = std::conditional_t<std::is_const_v<VecT>, const ConstructLevel*, ConstructLevel*>;
            LevelPtr found = nullptr;
            traverse_matching_blocks(items, block_class, block_name, block_identifier, recursive,
                [&](LevelPtr match) noexcept {
                    found = match;
                    return false;
                });
            return found;
        }

        template <typename VecT>
        [[nodiscard]] auto find_all_impl(
            VecT& items,
            std::string_view block_class,
            std::optional<std::string_view> block_name,
            std::optional<std::string_view> block_identifier,
            bool recursive
        ) {
            using LevelPtr = std::conditional_t<std::is_const_v<VecT>, const ConstructLevel*, ConstructLevel*>;
            std::vector<LevelPtr> matches;
            traverse_matching_blocks(items, block_class, block_name, block_identifier, recursive,
                [&](LevelPtr match) {
                    matches.push_back(match);
                    return true;
                });
            return matches;
        }

        template <typename ItemT>
        [[nodiscard]] std::optional<std::string> get_value_impl(
            const StableVector<ItemT>& items,
            std::string_view key
        ) {
            const std::string_view trimmed_key = detail::trim_view(key);
            if (trimmed_key.empty()) {
                return std::nullopt;
            }

            std::optional<std::string> last_match;
            for (const auto& item : items) {
                if (const auto* ast = as_ast_node(item)) {
                    if (const auto* stmt = std::get_if<StatementNode>(ast)) {
                        if (const auto parsed = parse_statement_key_value(stmt->text)) {
                            if (detail::iequals_ascii(parsed->key, trimmed_key)) {
                                last_match = std::string{ parsed->value };
                            }
                        }
                    }
                }
            }
            return last_match;
        }

        template <typename ItemT>
        [[nodiscard]] std::vector<std::string> get_all_values_impl(
            const StableVector<ItemT>& items,
            std::string_view key
        ) {
            std::vector<std::string> values;
            const std::string_view trimmed_key = detail::trim_view(key);
            if (trimmed_key.empty()) {
                return values;
            }

            for (const auto& item : items) {
                if (const auto* ast = as_ast_node(item)) {
                    if (const auto* stmt = std::get_if<StatementNode>(ast)) {
                        if (const auto parsed = parse_statement_key_value(stmt->text)) {
                            if (detail::iequals_ascii(parsed->key, trimmed_key)) {
                                values.emplace_back(parsed->value);
                            }
                        }
                    }
                }
            }
            return values;
        }

        template <typename ItemT>
        void set_value_impl(
            StableVector<ItemT>& items,
            std::string_view key,
            std::string_view value
        ) {
            const std::string_view trimmed_key = detail::trim_view(key);
            if (trimmed_key.empty()) {
                throw std::invalid_argument("Property key cannot be empty.");
            }
            for (const char c : trimmed_key) {
                if (detail::is_lex_space(c) || c == '=' || c == ':' || c == '\r' || c == '\n') {
                    throw std::invalid_argument("Property key contains invalid whitespace or separator characters.");
                }
            }
            for (const char c : value) {
                if (c == '\r' || c == '\n') {
                    throw std::invalid_argument("Property value cannot contain newline characters.");
                }
            }
            validate_sage_bounds(trimmed_key, value);

            StatementNode* target_stmt = nullptr;
            ParsedStatementView target_parsed;

            for (auto& item : items) {
                if (auto* ast = as_ast_node(item)) {
                    if (auto* stmt = std::get_if<StatementNode>(ast)) {
                        if (const auto parsed = parse_statement_key_value(stmt->text)) {
                            if (detail::iequals_ascii(parsed->key, trimmed_key)) {
                                target_stmt = stmt;
                                target_parsed = *parsed;
                            }
                        }
                    }
                }
            }

            if (target_stmt != nullptr) {
                apply_statement_value(*target_stmt, target_parsed, value);
                return;
            }

            std::string new_line{ trimmed_key };
            if (value.empty()) {
                new_line.append(" =");
            }
            else {
                new_line.append(" = ");
                new_line.append(value);
            }
            items.emplace_back(AstNode{ StatementNode{ std::move(new_line), "" } });
        }

        template <typename ItemT>
        [[nodiscard]] bool remove_value_impl(
            StableVector<ItemT>& items,
            std::string_view key,
            bool all_occurrences
        ) {
            const std::string_view trimmed_key = detail::trim_view(key);
            if (trimmed_key.empty()) {
                return false;
            }

            bool removed_any = false;
            for (std::size_t i = items.size(); i > 0; --i) {
                const std::size_t idx = i - 1;
                if (const auto* ast = as_ast_node(items[idx])) {
                    if (const auto* stmt = std::get_if<StatementNode>(ast)) {
                        if (const auto parsed = parse_statement_key_value(stmt->text)) {
                            if (detail::iequals_ascii(parsed->key, trimmed_key)) {
                                items.erase_at(idx);
                                removed_any = true;
                                if (!all_occurrences) {
                                    return true;
                                }
                            }
                        }
                    }
                }
            }
            return removed_any;
        }

        template <typename ItemT>
        [[nodiscard]] bool remove_block_impl(
            StableVector<ItemT>& items,
            std::string_view block_class,
            std::optional<std::string_view> block_name,
            std::optional<std::string_view> block_identifier
        ) {
            for (std::size_t i = 0; i < items.size(); ++i) {
                if (const auto* ast = as_ast_node(items[i])) {
                    if (const auto* lvl = std::get_if<ConstructLevel>(ast)) {
                        if (matches_block_criteria(*lvl, block_class, block_name, block_identifier)) {
                            items.erase_at(i);
                            return true;
                        }
                    }
                }
            }
            return false;
        }

        struct ParsedStrQuery {
            std::string_view category{};
            std::optional<std::string_view> identifier{};
        };

        [[nodiscard]] constexpr std::optional<ParsedStrQuery> parse_str_query(
            std::string_view category_or_key,
            std::optional<std::string_view> identifier,
            bool require_exact_key
        ) noexcept {
            if (identifier.has_value()) {
                const std::string_view cat = detail::trim_view(category_or_key);
                if (cat.empty()) {
                    return std::nullopt;
                }
                return ParsedStrQuery{ cat, detail::trim_view(*identifier) };
            }

            const std::string_view trimmed = detail::trim_view(category_or_key);
            if (trimmed.empty()) {
                return std::nullopt;
            }

            const std::size_t colon_pos = trimmed.find(':');
            if (colon_pos != std::string_view::npos) {
                const std::string_view cat = detail::trim_view(trimmed.substr(0, colon_pos));
                if (cat.empty()) {
                    return std::nullopt;
                }
                const std::string_view ident = detail::trim_view(trimmed.substr(colon_pos + 1));
                return ParsedStrQuery{ cat, ident };
            }

            if (require_exact_key) {
                return ParsedStrQuery{ trimmed, std::string_view{} };
            }
            return ParsedStrQuery{ trimmed, std::nullopt };
        }

        [[nodiscard]] constexpr bool matches_str_entry(
            const StrEntry& entry,
            const ParsedStrQuery& query
        ) noexcept {
            if (!detail::iequals_ascii(detail::trim_view(entry.category), query.category)) {
                return false;
            }
            if (query.identifier.has_value() &&
                !iequals_collapsed_whitespace(entry.identifier, *query.identifier)) {
                return false;
            }
            return true;
        }

        [[nodiscard]] std::string unquote_str_text(std::string_view raw) {
            const std::string_view trimmed = detail::trim_view(raw);
            if (trimmed.size() < 2 || trimmed.front() != '"' || trimmed.back() != '"') {
                return std::string{ trimmed };
            }

            const std::string_view inner = trimmed.substr(1, trimmed.size() - 2);
            std::string out;
            out.reserve(inner.size());
            for (std::size_t i = 0; i < inner.size(); ++i) {
                if (inner[i] == '\\' && (i + 1) < inner.size() && inner[i + 1] == '"') {
                    out.push_back('"');
                    ++i;
                }
                else {
                    out.push_back(inner[i]);
                }
            }
            return out;
        }

        [[nodiscard]] std::string quote_str_text(std::string_view text) {
            for (const char c : text) {
                if (c == '\r' || c == '\n') {
                    throw std::invalid_argument("Localized text cannot contain newline characters.");
                }
            }

            std::string out;
            out.reserve(text.size() + 2);
            out.push_back('"');
            for (const char c : text) {
                if (c == '"') {
                    out.append("\\\"");
                }
                else {
                    out.push_back(c);
                }
            }
            out.push_back('"');
            return out;
        }

        template <typename VecT>
        [[nodiscard]] auto find_str_entry_impl(
            VecT& entries,
            std::string_view category_or_key,
            std::optional<std::string_view> identifier
        ) {
            using EntryPtr = std::conditional_t<std::is_const_v<VecT>, const StrEntry*, StrEntry*>;
            const auto query = parse_str_query(category_or_key, identifier, false);
            if (!query.has_value()) {
                return static_cast<EntryPtr>(nullptr);
            }

            for (auto& item : entries) {
                if (auto* entry = std::get_if<StrEntry>(&item)) {
                    if (matches_str_entry(*entry, *query)) {
                        return entry;
                    }
                }
            }
            return static_cast<EntryPtr>(nullptr);
        }

        template <typename VecT>
        [[nodiscard]] auto find_all_str_entries_impl(
            VecT& entries,
            std::string_view category,
            std::optional<std::string_view> identifier
        ) {
            using EntryPtr = std::conditional_t<std::is_const_v<VecT>, const StrEntry*, StrEntry*>;
            std::vector<EntryPtr> matches;
            const auto query = parse_str_query(category, identifier, false);
            if (!query.has_value()) {
                return matches;
            }

            for (auto& item : entries) {
                if (auto* entry = std::get_if<StrEntry>(&item)) {
                    if (matches_str_entry(*entry, *query)) {
                        matches.push_back(entry);
                    }
                }
            }
            return matches;
        }

    } // namespace

    ConstructLevel* ConstructLevel::find_block(
        std::string_view block_class,
        std::optional<std::string_view> block_name,
        std::optional<std::string_view> block_identifier,
        bool recursive
    ) {
        return find_block_impl(items, block_class, block_name, block_identifier, recursive);
    }

    const ConstructLevel* ConstructLevel::find_block(
        std::string_view block_class,
        std::optional<std::string_view> block_name,
        std::optional<std::string_view> block_identifier,
        bool recursive
    ) const {
        return find_block_impl(items, block_class, block_name, block_identifier, recursive);
    }

    std::vector<ConstructLevel*> ConstructLevel::find_all(
        std::string_view block_class,
        std::optional<std::string_view> block_name,
        std::optional<std::string_view> block_identifier,
        bool recursive
    ) {
        return find_all_impl(items, block_class, block_name, block_identifier, recursive);
    }

    std::vector<const ConstructLevel*> ConstructLevel::find_all(
        std::string_view block_class,
        std::optional<std::string_view> block_name,
        std::optional<std::string_view> block_identifier,
        bool recursive
    ) const {
        return find_all_impl(items, block_class, block_name, block_identifier, recursive);
    }

    std::optional<std::string> ConstructLevel::get_value(std::string_view key) const {
        return get_value_impl(items, key);
    }

    std::vector<std::string> ConstructLevel::get_all_values(std::string_view key) const {
        return get_all_values_impl(items, key);
    }

    void ConstructLevel::set_value(std::string_view key, std::string_view value) {
        set_value_impl(items, key, value);
    }

    bool ConstructLevel::remove_value(std::string_view key, bool all_occurrences) {
        return remove_value_impl(items, key, all_occurrences);
    }

    bool ConstructLevel::remove_block(
        std::string_view block_class,
        std::optional<std::string_view> block_name,
        std::optional<std::string_view> block_identifier
    ) {
        return remove_block_impl(items, block_class, block_name, block_identifier);
    }

    ConstructLevel* ConstructFile::find_block(
        std::string_view block_class,
        std::optional<std::string_view> block_name,
        std::optional<std::string_view> block_identifier,
        bool recursive
    ) {
        return find_block_impl(items, block_class, block_name, block_identifier, recursive);
    }

    const ConstructLevel* ConstructFile::find_block(
        std::string_view block_class,
        std::optional<std::string_view> block_name,
        std::optional<std::string_view> block_identifier,
        bool recursive
    ) const {
        return find_block_impl(items, block_class, block_name, block_identifier, recursive);
    }

    std::vector<ConstructLevel*> ConstructFile::find_all(
        std::string_view block_class,
        std::optional<std::string_view> block_name,
        std::optional<std::string_view> block_identifier,
        bool recursive
    ) {
        return find_all_impl(items, block_class, block_name, block_identifier, recursive);
    }

    std::vector<const ConstructLevel*> ConstructFile::find_all(
        std::string_view block_class,
        std::optional<std::string_view> block_name,
        std::optional<std::string_view> block_identifier,
        bool recursive
    ) const {
        return find_all_impl(items, block_class, block_name, block_identifier, recursive);
    }

    std::optional<std::string> ConstructFile::get_value(std::string_view key) const {
        return get_value_impl(items, key);
    }

    std::vector<std::string> ConstructFile::get_all_values(std::string_view key) const {
        return get_all_values_impl(items, key);
    }

    void ConstructFile::set_value(std::string_view key, std::string_view value) {
        set_value_impl(items, key, value);
    }

    bool ConstructFile::remove_value(std::string_view key, bool all_occurrences) {
        return remove_value_impl(items, key, all_occurrences);
    }

    bool ConstructFile::remove_block(
        std::string_view block_class,
        std::optional<std::string_view> block_name,
        std::optional<std::string_view> block_identifier
    ) {
        return remove_block_impl(items, block_class, block_name, block_identifier);
    }

    std::optional<std::string> StrEntry::get_text() const {
        std::optional<std::string> last_text;
        for (const auto& item : items) {
            if (const auto* stmt = std::get_if<StatementNode>(&item)) {
                last_text = unquote_str_text(stmt->text);
            }
        }
        return last_text;
    }

    void StrEntry::set_text(std::string_view text) {
        std::string quoted = quote_str_text(text);
        StatementNode* target_stmt = nullptr;
        for (auto& item : items) {
            if (auto* stmt = std::get_if<StatementNode>(&item)) {
                target_stmt = stmt;
            }
        }
        if (target_stmt != nullptr) {
            target_stmt->text = std::move(quoted);
            return;
        }
        items.emplace_back(StatementNode{ std::move(quoted), "" });
    }

    StrEntry* StrDocument::find_entry(
        std::string_view category_or_key,
        std::optional<std::string_view> identifier
    ) {
        return find_str_entry_impl(entries, category_or_key, identifier);
    }

    const StrEntry* StrDocument::find_entry(
        std::string_view category_or_key,
        std::optional<std::string_view> identifier
    ) const {
        return find_str_entry_impl(entries, category_or_key, identifier);
    }

    std::vector<StrEntry*> StrDocument::find_all(
        std::string_view category,
        std::optional<std::string_view> identifier
    ) {
        return find_all_str_entries_impl(entries, category, identifier);
    }

    std::vector<const StrEntry*> StrDocument::find_all(
        std::string_view category,
        std::optional<std::string_view> identifier
    ) const {
        return find_all_str_entries_impl(entries, category, identifier);
    }

    std::optional<std::string> StrDocument::get_text(std::string_view key) const {
        const auto query = parse_str_query(key, std::nullopt, true);
        if (!query.has_value()) {
            return std::nullopt;
        }

        const StrEntry* last_match = nullptr;
        for (const auto& item : entries) {
            if (const auto* entry = std::get_if<StrEntry>(&item)) {
                if (matches_str_entry(*entry, *query)) {
                    last_match = entry;
                }
            }
        }
        if (last_match == nullptr) {
            return std::nullopt;
        }
        return last_match->get_text();
    }

    void StrDocument::set_text(std::string_view key, std::string_view text) {
        const auto query = parse_str_query(key, std::nullopt, true);
        if (!query.has_value()) {
            throw std::invalid_argument("Localization key category cannot be empty.");
        }
        for (const char c : query->category) {
            if (detail::is_lex_space(c) || c == '=' || c == ':' || c == '\r' || c == '\n') {
                throw std::invalid_argument("Localization key category contains invalid whitespace or separator characters.");
            }
        }
        const std::string_view ident = query->identifier.value_or(std::string_view{});
        if (ident.empty()) {
            throw std::invalid_argument(
                "Localization key must use 'CATEGORY:Identifier' format with a non-empty identifier."
            );
        }
        for (const char c : ident) {
            if (c == '\r' || c == '\n') {
                throw std::invalid_argument("Localization key identifier cannot contain newline characters.");
            }
        }
        validate_sage_bounds(query->category, ident);
        std::string quoted = quote_str_text(text);

        StrEntry* target_entry = nullptr;
        for (auto& item : entries) {
            if (auto* entry = std::get_if<StrEntry>(&item)) {
                if (matches_str_entry(*entry, *query)) {
                    target_entry = entry;
                }
            }
        }

        if (target_entry != nullptr) {
            StatementNode* target_stmt = nullptr;
            for (auto& child : target_entry->items) {
                if (auto* stmt = std::get_if<StatementNode>(&child)) {
                    target_stmt = stmt;
                }
            }
            if (target_stmt != nullptr) {
                target_stmt->text = std::move(quoted);
            }
            else {
                target_entry->items.emplace_back(StatementNode{ std::move(quoted), "" });
            }
            return;
        }

        StrEntry new_entry{ std::string{ query->category }, std::string{ ident } };
        new_entry.append(StatementNode{ std::move(quoted), "" });
        entries.emplace_back(std::move(new_entry));
    }

    bool StrDocument::remove_entry(
        std::string_view category_or_key,
        std::optional<std::string_view> identifier,
        bool all_occurrences
    ) {
        const auto query = parse_str_query(category_or_key, identifier, false);
        if (!query.has_value()) {
            return false;
        }

        if (!all_occurrences) {
            for (std::size_t i = 0; i < entries.size(); ++i) {
                if (const auto* entry = std::get_if<StrEntry>(&entries[i])) {
                    if (matches_str_entry(*entry, *query)) {
                        entries.erase_at(i);
                        return true;
                    }
                }
            }
            return false;
        }

        bool removed_any = false;
        for (std::size_t i = entries.size(); i > 0; --i) {
            const std::size_t idx = i - 1;
            if (const auto* entry = std::get_if<StrEntry>(&entries[idx])) {
                if (matches_str_entry(*entry, *query)) {
                    entries.erase_at(idx);
                    removed_any = true;
                }
            }
        }
        return removed_any;
    }

} // namespace lotm::ini
