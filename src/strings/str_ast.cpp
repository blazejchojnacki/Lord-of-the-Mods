/**
 * @file src/strings/str_ast.cpp
 * @brief Implementation of StrEntry and StrDocument query, mutation, and pointer-identity removal methods.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <strings/str_ast.hpp>

#include <core/string_utils.hpp>
#include <core/text_utils.hpp>

#include <algorithm>
#include <cstddef>
#include <map>
#include <optional>
#include <stdexcept>
#include <string>
#include <string_view>
#include <type_traits>
#include <vector>

namespace lotm::strings {

    namespace {

        using lotm::core::iequals_ascii;
        using lotm::core::is_ascii_space;
        using lotm::core::matches_wildcard_ci;
        using lotm::core::trim_view;

        [[nodiscard]] constexpr std::string_view next_word_token(std::string_view sv, std::size_t& pos) noexcept {
            const std::size_t len = sv.size();
            while (pos < len && is_ascii_space(sv[pos])) {
                ++pos;
            }
            if (pos >= len) {
                return {};
            }
            const std::size_t start = pos;
            while (pos < len && !is_ascii_space(sv[pos])) {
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
                if (!iequals_ascii(tok_a, tok_b)) {
                    return false;
                }
            }
        }

        [[nodiscard]] constexpr bool has_wildcard_char(std::string_view pattern) noexcept {
            return pattern.find('*') != std::string_view::npos ||
                pattern.find('?') != std::string_view::npos;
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
                const std::string_view cat = trim_view(category_or_key);
                if (cat.empty()) {
                    return std::nullopt;
                }
                return ParsedStrQuery{ cat, trim_view(*identifier) };
            }

            const std::string_view trimmed = trim_view(category_or_key);
            if (trimmed.empty()) {
                return std::nullopt;
            }

            const std::size_t colon_pos = trimmed.find(':');
            if (colon_pos != std::string_view::npos) {
                const std::string_view cat = trim_view(trimmed.substr(0, colon_pos));
                if (cat.empty()) {
                    return std::nullopt;
                }
                const std::string_view ident = trim_view(trimmed.substr(colon_pos + 1));
                return ParsedStrQuery{ cat, ident };
            }

            if (require_exact_key) {
                return ParsedStrQuery{ trimmed, std::string_view{} };
            }
            return ParsedStrQuery{ trimmed, std::nullopt };
        }

        [[nodiscard]] constexpr bool matches_str_entry_wildcard(
            const StrEntry& entry,
            const ParsedStrQuery& query
        ) noexcept {
            const std::string_view entry_cat = trim_view(entry.category);
            if (!matches_wildcard_ci(entry_cat, query.category)) {
                return false;
            }
            if (query.identifier.has_value()) {
                const std::string_view entry_ident = trim_view(entry.identifier);
                if (has_wildcard_char(*query.identifier)) {
                    return matches_wildcard_ci(entry_ident, *query.identifier);
                }
                return iequals_collapsed_whitespace(entry_ident, *query.identifier);
            }
            return true;
        }

        [[nodiscard]] constexpr bool matches_str_entry_exact(
            const StrEntry& entry,
            const ParsedStrQuery& query
        ) noexcept {
            if (!iequals_ascii(trim_view(entry.category), query.category)) {
                return false;
            }
            if (query.identifier.has_value() &&
                !iequals_collapsed_whitespace(entry.identifier, *query.identifier)) {
                return false;
            }
            return true;
        }

        [[nodiscard]] std::string format_query_label(
            std::string_view category_or_key,
            std::optional<std::string_view> identifier
        ) {
            if (identifier.has_value()) {
                return std::string{ trim_view(category_or_key) } + ":" + std::string{ trim_view(*identifier) };
            }
            return std::string{ trim_view(category_or_key) };
        }

        [[nodiscard]] std::string unquote_str_text(std::string_view raw) {
            const std::string_view trimmed = trim_view(raw);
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
        [[nodiscard]] auto find_all_str_entries_impl(
            VecT& entries,
            std::string_view category_or_key,
            std::optional<std::string_view> identifier
        ) {
            using EntryPtr = std::conditional_t<std::is_const_v<VecT>, const StrEntry*, StrEntry*>;
            std::vector<EntryPtr> matches;
            const auto query = parse_str_query(category_or_key, identifier, false);
            if (!query.has_value()) {
                return matches;
            }

            for (auto& item : entries) {
                if (auto* entry = std::get_if<StrEntry>(&item)) {
                    if (matches_str_entry_wildcard(*entry, *query)) {
                        matches.push_back(entry);
                    }
                }
            }
            return matches;
        }

        template <typename VecT>
        [[nodiscard]] auto find_unique_str_entry_impl(
            VecT& entries,
            std::string_view category_or_key,
            std::optional<std::string_view> identifier
        ) {
            using EntryPtr = std::conditional_t<std::is_const_v<VecT>, const StrEntry*, StrEntry*>;
            auto matches = find_all_str_entries_impl(entries, category_or_key, identifier);
            if (matches.empty()) {
                return static_cast<EntryPtr>(nullptr);
            }
            if (matches.size() > 1) {
                throw StrAmbiguousMatchError(
                    "Ambiguous .str lookup for '" + format_query_label(category_or_key, identifier) +
                    "': matched " + std::to_string(matches.size()) + " entries. Use find_all() or narrow the query."
                );
            }
            return matches.front();
        }

        [[nodiscard]] const void* active_entry_address(const StrDocEntry& node) noexcept {
            return std::visit([](const auto& concrete) noexcept -> const void* {
                return static_cast<const void*>(&concrete);
                }, node);
        }

    } // namespace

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
        return find_unique_str_entry_impl(entries, category_or_key, identifier);
    }

    const StrEntry* StrDocument::find_entry(
        std::string_view category_or_key,
        std::optional<std::string_view> identifier
    ) const {
        return find_unique_str_entry_impl(entries, category_or_key, identifier);
    }

    std::vector<StrEntry*> StrDocument::find_all(
        std::string_view category_or_key,
        std::optional<std::string_view> identifier
    ) {
        return find_all_str_entries_impl(entries, category_or_key, identifier);
    }

    std::vector<const StrEntry*> StrDocument::find_all(
        std::string_view category_or_key,
        std::optional<std::string_view> identifier
    ) const {
        return find_all_str_entries_impl(entries, category_or_key, identifier);
    }

    std::optional<std::string> StrDocument::get_text(std::string_view key) const {
        const auto query = parse_str_query(key, std::nullopt, true);
        if (!query.has_value()) {
            return std::nullopt;
        }

        const StrEntry* last_match = nullptr;
        for (const auto& item : entries) {
            if (const auto* entry = std::get_if<StrEntry>(&item)) {
                if (matches_str_entry_exact(*entry, *query)) {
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
            if (is_ascii_space(c) || c == '=' || c == ':' || c == '\r' || c == '\n') {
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
        validate_str_bounds(query->category, ident);
        std::string quoted = quote_str_text(text);

        StrEntry* target_entry = nullptr;
        for (auto& item : entries) {
            if (auto* entry = std::get_if<StrEntry>(&item)) {
                if (matches_str_entry_exact(*entry, *query)) {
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

    bool StrDocument::remove(const StrEntry& target) {
        const void* ptr = static_cast<const void*>(&target);
        return remove_by_ptrs(std::span<const void* const>{ &ptr, 1 }) > 0;
    }

    bool StrDocument::remove(const CommentNode& target) {
        const void* ptr = static_cast<const void*>(&target);
        return remove_by_ptrs(std::span<const void* const>{ &ptr, 1 }) > 0;
    }

    bool StrDocument::remove(const StatementNode& target) {
        const void* ptr = static_cast<const void*>(&target);
        return remove_by_ptrs(std::span<const void* const>{ &ptr, 1 }) > 0;
    }

    std::size_t StrDocument::remove(std::span<const StrEntry* const> targets) {
        if (targets.empty()) {
            return 0;
        }
        std::vector<const void*> raw_ptrs;
        raw_ptrs.reserve(targets.size());
        for (const StrEntry* ptr : targets) {
            if (ptr != nullptr) {
                raw_ptrs.push_back(static_cast<const void*>(ptr));
            }
        }
        return remove_by_ptrs(raw_ptrs);
    }

    std::size_t StrDocument::remove_by_ptrs(std::span<const void* const> targets) {
        if (targets.empty()) {
            return 0;
        }

        std::size_t removed_count = 0;
        for (std::size_t i = entries.size(); i > 0; --i) {
            const std::size_t idx = i - 1;
            const void* addr = active_entry_address(entries[idx]);
            if (std::ranges::find(targets, addr) != targets.end()) {
                entries.erase_at(idx);
                ++removed_count;
            }
        }
        return removed_count;
    }

    void StrEntry::update(
        std::optional<std::string> new_category,
        std::optional<std::string> new_identifier,
        std::optional<std::string> new_comment,
        std::optional<std::string> new_header_comment,
        std::optional<std::string> new_end_token,
        std::optional<std::string> new_end_comment
    ) {
        const std::string_view eff_cat = new_category.has_value()
            ? std::string_view{ *new_category }
            : std::string_view{ category };
        const std::string_view eff_ident = new_identifier.has_value()
            ? std::string_view{ *new_identifier }
            : std::string_view{ identifier };
        validate_str_bounds(eff_cat, eff_ident);

        if (new_category.has_value()) {
            category = std::move(*new_category);
        }
        if (new_identifier.has_value()) {
            identifier = std::move(*new_identifier);
        }
        if (new_comment.has_value()) {
            comment = std::move(*new_comment);
        }
        if (new_header_comment.has_value()) {
            header_comment = std::move(*new_header_comment);
        }
        if (new_end_token.has_value()) {
            end_token = std::move(*new_end_token);
        }
        if (new_end_comment.has_value()) {
            end_comment = std::move(*new_end_comment);
        }
    }

    std::map<std::string, std::vector<std::size_t>> StrDocument::find_duplicates() const {
        std::map<std::string, std::vector<std::size_t>> grouped;
        for (std::size_t idx = 0; idx < entries.size(); ++idx) {
            const auto* entry = std::get_if<StrEntry>(&entries[idx]);
            if (entry == nullptr) {
                continue;
            }
            const std::string_view cat = trim_view(entry->category);
            const std::string ident = lotm::core::collapse_whitespace(entry->identifier);
            std::string key;
            key.reserve(cat.size() + 1 + ident.size());
            for (const char ch : cat) {
                key.push_back(static_cast<char>(
                    (ch >= 'A' && ch <= 'Z') ? (ch + ('a' - 'A')) : ch
                ));
            }
            if (!ident.empty()) {
                key.push_back(':');
                for (const char ch : ident) {
                    key.push_back(static_cast<char>(
                        (ch >= 'A' && ch <= 'Z') ? (ch + ('a' - 'A')) : ch
                    ));
                }
            }
            grouped[std::move(key)].push_back(idx);
        }

        std::map<std::string, std::vector<std::size_t>> duplicates;
        for (auto& [key, indices] : grouped) {
            if (indices.size() > 1) {
                duplicates.emplace(key, std::move(indices));
            }
        }
        return duplicates;
    }

    std::vector<StrDiagnostic> StrDocument::validate() const {
        std::vector<StrDiagnostic> diagnostics;
        const std::string loc_prefix = name.empty() ? std::string{} : (" in " + name);

        for (const auto& item : entries) {
            std::visit([&](const auto& node) {
                using NodeT = std::decay_t<decltype(node)>;
                if constexpr (std::is_same_v<NodeT, StatementNode>) {
                    const std::string_view trimmed = trim_view(node.text);
                    std::size_t first_end = 0;
                    while (first_end < trimmed.size() && !is_ascii_space(trimmed[first_end])) {
                        ++first_end;
                    }
                    const std::string_view first_tok = trimmed.substr(0, first_end);
                    if (!first_tok.empty() && lotm::core::is_end_keyword(first_tok)) {
                        diagnostics.push_back(StrDiagnostic{
                            "Unexpected closing keyword '" + std::string{ first_tok } +
                                "' outside entry" + loc_prefix,
                            DiagnosticSeverity::Error,
                            node.source_line,
                            1,
                            "stray-end"
                        });
                    }
                    else {
                        diagnostics.push_back(StrDiagnostic{
                            "Unexpected statement outside entry" + loc_prefix + ": " + node.text,
                            DiagnosticSeverity::Error,
                            node.source_line,
                            1,
                            "orphan-statement"
                        });
                    }
                }
                else if constexpr (std::is_same_v<NodeT, StrEntry>) {
                    const std::string label = node.identifier.empty()
                        ? node.category
                        : (node.category + ":" + node.identifier);
                    const std::string_view end_trimmed = trim_view(node.end_token);
                    std::size_t end_tok_len = 0;
                    while (end_tok_len < end_trimmed.size() && !is_ascii_space(end_trimmed[end_tok_len])) {
                        ++end_tok_len;
                    }
                    const std::string_view end_first = end_trimmed.substr(0, end_tok_len);
                    if (end_first.empty() || !lotm::core::is_end_keyword(end_first) ||
                        (node.source_line > 0 && node.source_end_line == 0)) {
                        diagnostics.push_back(StrDiagnostic{
                            "Unclosed .str entry '" + label + "'" + loc_prefix,
                            DiagnosticSeverity::Error,
                            node.source_line,
                            1,
                            "unclosed-entry"
                        });
                    }
                    if (trim_view(node.category).empty() || trim_view(node.identifier).empty()) {
                        diagnostics.push_back(StrDiagnostic{
                            "Invalid .str entry header '" + label + "': missing category or identifier" + loc_prefix,
                            DiagnosticSeverity::Error,
                            node.source_line,
                            1,
                            "missing-identifier"
                        });
                    }
                    if (node.category.size() > SAGE_MAX_BLOCK_NAME_LEN ||
                        node.identifier.size() > SAGE_MAX_IDENTIFIER_LEN) {
                        diagnostics.push_back(StrDiagnostic{
                            "Entry '" + label + "' exceeds legacy 32-bit SAGE buffer limits" + loc_prefix,
                            DiagnosticSeverity::Error,
                            node.source_line,
                            1,
                            "bounds-exceeded"
                        });
                    }
                }
            }, item);
        }

        const auto duplicates = find_duplicates();
        for (const auto& [canonical_key, indices] : duplicates) {
            const std::size_t first_idx = indices.front();
            for (std::size_t k = 1; k < indices.size(); ++k) {
                const std::size_t dup_idx = indices[k];
                const auto& dup_entry = std::get<StrEntry>(entries[dup_idx]);
                const std::string label = dup_entry.identifier.empty()
                    ? dup_entry.category
                    : (dup_entry.category + ":" + dup_entry.identifier);
                diagnostics.push_back(StrDiagnostic{
                    "Duplicate .str key '" + label + "' (canonical '" + canonical_key +
                        "', first defined at entry index " + std::to_string(first_idx) + ")" + loc_prefix,
                    DiagnosticSeverity::Warning,
                    dup_entry.source_line,
                    1,
                    "duplicate-key"
                });
            }
        }

        return diagnostics;
    }

} // namespace lotm::strings
