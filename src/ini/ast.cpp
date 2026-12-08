/**
 * @file src/ini/ast.cpp
 * @brief Implementation of ConstructLevel and ConstructFile AST query, search, removal, and move methods.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include "ini/parser.hpp"
#include "ini/lexer.hpp"

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <stdexcept>
#include <type_traits>
#include <utility>
#include <vector>

namespace lotm::ini {

    namespace {

        using detail::ParsedStatementView;
        using detail::parse_statement_key_value;

        [[nodiscard]] constexpr std::string_view normalize_delimiter_pattern(std::string_view spec) noexcept {
            spec = detail::trim_view(spec);
            while (!spec.empty() && (spec.front() == '=' || detail::is_lex_space(spec.front()))) {
                spec.remove_prefix(1);
            }
            while (!spec.empty() && (spec.back() == '=' || detail::is_lex_space(spec.back()))) {
                spec.remove_suffix(1);
            }
            return spec;
        }

        [[nodiscard]] bool matches_unordered_args(
            const std::vector<std::string>& args,
            std::span<const std::string_view> patterns
        ) {
            if (patterns.empty()) {
                return true;
            }
            if (patterns.size() > args.size()) {
                return false;
            }

            const std::size_t p_count = patterns.size();
            const std::size_t a_count = args.size();
            std::vector<int> match_arg(a_count, -1);
            std::vector<std::uint8_t> visited(a_count, 0);

            auto try_augment = [&](auto&& self_dfs, std::size_t p_idx) -> bool {
                const std::string_view pat = detail::trim_view(patterns[p_idx]);
                for (std::size_t a_idx = 0; a_idx < a_count; ++a_idx) {
                    if (visited[a_idx] != 0) {
                        continue;
                    }
                    if (!lotm::core::matches_wildcard_ci(args[a_idx], pat)) {
                        continue;
                    }
                    visited[a_idx] = 1;
                    if (match_arg[a_idx] == -1 ||
                        self_dfs(self_dfs, static_cast<std::size_t>(match_arg[a_idx]))) {
                        match_arg[a_idx] = static_cast<int>(p_idx);
                        return true;
                    }
                }
                return false;
            };

            for (std::size_t p = 0; p < p_count; ++p) {
                std::ranges::fill(visited, std::uint8_t{ 0 });
                if (!try_augment(try_augment, p)) {
                    return false;
                }
            }
            return true;
        }

        [[nodiscard]] bool matches_block_criteria(
            const ConstructLevel& lvl,
            std::string_view normalized_delimiter_pattern,
            std::span<const std::string_view> args_patterns,
            std::optional<std::string_view> target_property
        ) {
            if (normalized_delimiter_pattern.empty()) {
                return false;
            }
            if (!lotm::core::matches_wildcard_ci(lvl.delimiter, normalized_delimiter_pattern)) {
                return false;
            }
            if (target_property.has_value() &&
                !lotm::core::matches_wildcard_ci(lvl.property, detail::trim_view(*target_property))) {
                return false;
            }
            return matches_unordered_args(lvl.args, args_patterns);
        }

        [[nodiscard]] std::string format_block_query_label(
            std::string_view target_delimiter,
            std::span<const std::string_view> args_patterns,
            std::optional<std::string_view> target_property
        ) {
            std::string label;
            if (target_property.has_value()) {
                label.append(detail::trim_view(*target_property));
                label.append(" = ");
            }
            label.append(detail::trim_view(target_delimiter));
            for (const std::string_view pat : args_patterns) {
                label.push_back(' ');
                label.append(detail::trim_view(pat));
            }
            return label;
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
            std::string_view target_delimiter,
            std::span<const std::string_view> args_patterns,
            std::optional<std::string_view> target_property,
            bool recursive,
            OnMatchFn&& on_match
        ) {
            using LevelPtr = std::conditional_t<std::is_const_v<VecT>, const ConstructLevel*, ConstructLevel*>;
            const std::string_view norm_delim = normalize_delimiter_pattern(target_delimiter);
            if (norm_delim.empty()) {
                return;
            }

            if (!recursive) {
                for (auto& item : items) {
                    if (auto* lvl = std::get_if<ConstructLevel>(&item)) {
                        if (matches_block_criteria(*lvl, norm_delim, args_patterns, target_property)) {
                            if (!on_match(lvl)) {
                                return;
                            }
                        }
                    }
                }
                return;
            }

            std::vector<LevelPtr> stack;
            for (auto it = items.rbegin(); it != items.rend(); ++it) {
                if (auto* lvl = std::get_if<ConstructLevel>(&(*it))) {
                    stack.push_back(lvl);
                }
            }

            while (!stack.empty()) {
                LevelPtr current = stack.back();
                stack.pop_back();

                if (matches_block_criteria(*current, norm_delim, args_patterns, target_property)) {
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
        [[nodiscard]] auto find_all_impl(
            VecT& items,
            std::string_view target_delimiter,
            std::span<const std::string_view> args_patterns,
            std::optional<std::string_view> target_property,
            bool recursive
        ) {
            using LevelPtr = std::conditional_t<std::is_const_v<VecT>, const ConstructLevel*, ConstructLevel*>;
            std::vector<LevelPtr> matches;
            traverse_matching_blocks(items, target_delimiter, args_patterns, target_property, recursive,
                [&](LevelPtr match) {
                    matches.push_back(match);
                    return true;
                });
            return matches;
        }

        template <typename VecT>
        [[nodiscard]] auto find_block_impl(
            VecT& items,
            std::string_view target_delimiter,
            std::span<const std::string_view> args_patterns,
            std::optional<std::string_view> target_property,
            bool recursive
        ) {
            using LevelPtr = std::conditional_t<std::is_const_v<VecT>, const ConstructLevel*, ConstructLevel*>;
            auto matches = find_all_impl(items, target_delimiter, args_patterns, target_property, recursive);
            if (matches.empty()) {
                return static_cast<LevelPtr>(nullptr);
            }
            if (matches.size() > 1) {
                throw IniAmbiguousMatchError(
                    "Ambiguous INI block lookup for '" +
                    format_block_query_label(target_delimiter, args_patterns, target_property) +
                    "': matched " + std::to_string(matches.size()) +
                    " blocks. Use find_all() or narrow the query."
                );
            }
            return matches.front();
        }

        [[nodiscard]] std::optional<std::string> get_value_impl(
            const StableVector<AstNode>& items,
            std::string_view key
        ) {
            const std::string_view trimmed_key = detail::trim_view(key);
            if (trimmed_key.empty()) {
                return std::nullopt;
            }

            std::optional<std::string> last_match;
            for (const auto& item : items) {
                if (const auto* stmt = std::get_if<StatementNode>(&item)) {
                    if (const auto parsed = parse_statement_key_value(stmt->text)) {
                        if (detail::iequals_ascii(parsed->key, trimmed_key)) {
                            last_match = std::string{ parsed->value };
                        }
                    }
                }
            }
            return last_match;
        }

        [[nodiscard]] std::vector<std::string> get_all_values_impl(
            const StableVector<AstNode>& items,
            std::string_view key
        ) {
            std::vector<std::string> values;
            const std::string_view trimmed_key = detail::trim_view(key);
            if (trimmed_key.empty()) {
                return values;
            }

            for (const auto& item : items) {
                if (const auto* stmt = std::get_if<StatementNode>(&item)) {
                    if (const auto parsed = parse_statement_key_value(stmt->text)) {
                        if (detail::iequals_ascii(parsed->key, trimmed_key)) {
                            values.emplace_back(parsed->value);
                        }
                    }
                }
            }
            return values;
        }

        void set_value_impl(
            StableVector<AstNode>& items,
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
                if (auto* stmt = std::get_if<StatementNode>(&item)) {
                    if (const auto parsed = parse_statement_key_value(stmt->text)) {
                        if (detail::iequals_ascii(parsed->key, trimmed_key)) {
                            target_stmt = stmt;
                            target_parsed = *parsed;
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
            items.emplace_back(StatementNode{ std::move(new_line), "" });
        }

        [[nodiscard]] bool remove_value_impl(
            StableVector<AstNode>& items,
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
                if (const auto* stmt = std::get_if<StatementNode>(&items[idx])) {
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
            return removed_any;
        }

        [[nodiscard]] const void* active_node_address(const AstNode& node) noexcept {
            return std::visit([](const auto& concrete) noexcept -> const void* {
                return static_cast<const void*>(&concrete);
                }, node);
        }

        [[nodiscard]] std::size_t remove_by_ptrs_impl(
            StableVector<AstNode>& root_items,
            std::span<const void* const> targets
        ) {
            if (targets.empty()) {
                return 0;
            }

            std::vector<const void*> remaining;
            remaining.reserve(targets.size());
            for (const void* ptr : targets) {
                if (ptr != nullptr && std::ranges::find(remaining, ptr) == remaining.end()) {
                    remaining.push_back(ptr);
                }
            }
            if (remaining.empty()) {
                return 0;
            }

            std::size_t removed_count = 0;
            std::vector<StableVector<AstNode>*> stack;
            stack.push_back(&root_items);

            while (!stack.empty() && !remaining.empty()) {
                StableVector<AstNode>* current = stack.back();
                stack.pop_back();

                for (std::size_t i = current->size(); i > 0; --i) {
                    const std::size_t idx = i - 1;
                    const void* addr = active_node_address((*current)[idx]);
                    const auto found_it = std::ranges::find(remaining, addr);
                    if (found_it != remaining.end()) {
                        current->erase_at(idx);
                        remaining.erase(found_it);
                        ++removed_count;
                        if (remaining.empty()) {
                            break;
                        }
                    }
                    else if (auto* child_lvl = std::get_if<ConstructLevel>(&(*current)[idx])) {
                        stack.push_back(&child_lvl->items);
                    }
                }
            }

            return removed_count;
        }

        [[nodiscard]] std::size_t remove_level_ptrs_impl(
            StableVector<AstNode>& root_items,
            std::span<const ConstructLevel* const> targets
        ) {
            if (targets.empty()) {
                return 0;
            }
            std::vector<const void*> raw_ptrs;
            raw_ptrs.reserve(targets.size());
            for (const ConstructLevel* ptr : targets) {
                if (ptr != nullptr) {
                    raw_ptrs.push_back(static_cast<const void*>(ptr));
                }
            }
            return remove_by_ptrs_impl(root_items, raw_ptrs);
        }

        struct LocatedNode {
            StableVector<AstNode>* owner{ nullptr };
            std::size_t index{ 0 };
            const ConstructLevel* as_level{ nullptr };
        };

        [[nodiscard]] std::optional<LocatedNode> locate_node_in_subtree(
            StableVector<AstNode>& root_items,
            const void* node_ptr
        ) noexcept {
            if (node_ptr == nullptr) {
                return std::nullopt;
            }

            std::vector<StableVector<AstNode>*> stack;
            stack.push_back(&root_items);

            while (!stack.empty()) {
                StableVector<AstNode>* current = stack.back();
                stack.pop_back();

                for (std::size_t i = 0; i < current->size(); ++i) {
                    AstNode& item = (*current)[i];
                    if (active_node_address(item) == node_ptr) {
                        return LocatedNode{
                            current,
                            i,
                            std::get_if<ConstructLevel>(&item)
                        };
                    }
                    if (auto* child_lvl = std::get_if<ConstructLevel>(&item)) {
                        stack.push_back(&child_lvl->items);
                    }
                }
            }

            return std::nullopt;
        }

        [[nodiscard]] bool is_same_or_descendant_level(
            const ConstructLevel* ancestor,
            const ConstructLevel* candidate
        ) noexcept {
            if (ancestor == nullptr || candidate == nullptr) {
                return false;
            }
            if (ancestor == candidate) {
                return true;
            }

            std::vector<const ConstructLevel*> stack;
            stack.push_back(ancestor);
            while (!stack.empty()) {
                const ConstructLevel* current = stack.back();
                stack.pop_back();
                for (const auto& item : current->items) {
                    if (const auto* child = std::get_if<ConstructLevel>(&item)) {
                        if (child == candidate) {
                            return true;
                        }
                        stack.push_back(child);
                    }
                }
            }
            return false;
        }

        bool move_to_impl(
            StableVector<AstNode>& source_root,
            const void* node_ptr,
            StableVector<AstNode>& dest_items,
            const ConstructLevel* dest_level,
            std::size_t index
        ) {
            const auto located = locate_node_in_subtree(source_root, node_ptr);
            if (!located.has_value()) {
                throw std::invalid_argument("Node does not belong to this container.");
            }

            if (located->as_level != nullptr &&
                is_same_or_descendant_level(located->as_level, dest_level)) {
                throw std::invalid_argument(
                    "Cannot move a ConstructLevel into itself or one of its descendants."
                );
            }

            std::size_t target_idx = std::min(index, dest_items.size());
            if (located->owner == &dest_items) {
                if (located->index < target_idx) {
                    --target_idx;
                }
                if (located->index == target_idx) {
                    return true;
                }
            }

            dest_items.reserve(dest_items.size() + 1);
            std::unique_ptr<AstNode> extracted = located->owner->extract_ptr_at(located->index);
            dest_items.insert_ptr_at(target_idx, std::move(extracted));
            return true;
        }

    } // namespace

    ConstructLevel* ConstructLevel::find_block(
        std::string_view target_delimiter,
        std::span<const std::string_view> args_patterns,
        std::optional<std::string_view> target_property,
        bool recursive
    ) {
        return find_block_impl(items, target_delimiter, args_patterns, target_property, recursive);
    }

    const ConstructLevel* ConstructLevel::find_block(
        std::string_view target_delimiter,
        std::span<const std::string_view> args_patterns,
        std::optional<std::string_view> target_property,
        bool recursive
    ) const {
        return find_block_impl(items, target_delimiter, args_patterns, target_property, recursive);
    }

    std::vector<ConstructLevel*> ConstructLevel::find_all(
        std::string_view target_delimiter,
        std::span<const std::string_view> args_patterns,
        std::optional<std::string_view> target_property,
        bool recursive
    ) {
        return find_all_impl(items, target_delimiter, args_patterns, target_property, recursive);
    }

    std::vector<const ConstructLevel*> ConstructLevel::find_all(
        std::string_view target_delimiter,
        std::span<const std::string_view> args_patterns,
        std::optional<std::string_view> target_property,
        bool recursive
    ) const {
        return find_all_impl(items, target_delimiter, args_patterns, target_property, recursive);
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

    bool ConstructLevel::remove(const CommentNode& target) {
        const void* ptr = static_cast<const void*>(&target);
        return remove_by_ptrs_impl(items, std::span<const void* const>{ &ptr, 1 }) > 0;
    }

    bool ConstructLevel::remove(const StatementNode& target) {
        const void* ptr = static_cast<const void*>(&target);
        return remove_by_ptrs_impl(items, std::span<const void* const>{ &ptr, 1 }) > 0;
    }

    bool ConstructLevel::remove(const IncludeNode& target) {
        const void* ptr = static_cast<const void*>(&target);
        return remove_by_ptrs_impl(items, std::span<const void* const>{ &ptr, 1 }) > 0;
    }

    bool ConstructLevel::remove(const DefineNode& target) {
        const void* ptr = static_cast<const void*>(&target);
        return remove_by_ptrs_impl(items, std::span<const void* const>{ &ptr, 1 }) > 0;
    }

    bool ConstructLevel::remove(const ScriptNode& target) {
        const void* ptr = static_cast<const void*>(&target);
        return remove_by_ptrs_impl(items, std::span<const void* const>{ &ptr, 1 }) > 0;
    }

    bool ConstructLevel::remove(const ConstructLevel& target) {
        const void* ptr = static_cast<const void*>(&target);
        return remove_by_ptrs_impl(items, std::span<const void* const>{ &ptr, 1 }) > 0;
    }

    std::size_t ConstructLevel::remove(std::span<const ConstructLevel* const> targets) {
        return remove_level_ptrs_impl(items, targets);
    }

    std::size_t ConstructLevel::remove_by_ptrs(std::span<const void* const> targets) {
        return remove_by_ptrs_impl(items, targets);
    }

    bool ConstructLevel::move_to(const void* node_ptr, ConstructFile& destination, std::size_t index) {
        return move_to_impl(items, node_ptr, destination.items, nullptr, index);
    }

    bool ConstructLevel::move_to(const void* node_ptr, ConstructLevel& destination, std::size_t index) {
        return move_to_impl(items, node_ptr, destination.items, &destination, index);
    }

    ConstructLevel* ConstructFile::find_block(
        std::string_view target_delimiter,
        std::span<const std::string_view> args_patterns,
        std::optional<std::string_view> target_property,
        bool recursive
    ) {
        return find_block_impl(items, target_delimiter, args_patterns, target_property, recursive);
    }

    const ConstructLevel* ConstructFile::find_block(
        std::string_view target_delimiter,
        std::span<const std::string_view> args_patterns,
        std::optional<std::string_view> target_property,
        bool recursive
    ) const {
        return find_block_impl(items, target_delimiter, args_patterns, target_property, recursive);
    }

    std::vector<ConstructLevel*> ConstructFile::find_all(
        std::string_view target_delimiter,
        std::span<const std::string_view> args_patterns,
        std::optional<std::string_view> target_property,
        bool recursive
    ) {
        return find_all_impl(items, target_delimiter, args_patterns, target_property, recursive);
    }

    std::vector<const ConstructLevel*> ConstructFile::find_all(
        std::string_view target_delimiter,
        std::span<const std::string_view> args_patterns,
        std::optional<std::string_view> target_property,
        bool recursive
    ) const {
        return find_all_impl(items, target_delimiter, args_patterns, target_property, recursive);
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

    bool ConstructFile::remove(const CommentNode& target) {
        const void* ptr = static_cast<const void*>(&target);
        return remove_by_ptrs_impl(items, std::span<const void* const>{ &ptr, 1 }) > 0;
    }

    bool ConstructFile::remove(const StatementNode& target) {
        const void* ptr = static_cast<const void*>(&target);
        return remove_by_ptrs_impl(items, std::span<const void* const>{ &ptr, 1 }) > 0;
    }

    bool ConstructFile::remove(const IncludeNode& target) {
        const void* ptr = static_cast<const void*>(&target);
        return remove_by_ptrs_impl(items, std::span<const void* const>{ &ptr, 1 }) > 0;
    }

    bool ConstructFile::remove(const DefineNode& target) {
        const void* ptr = static_cast<const void*>(&target);
        return remove_by_ptrs_impl(items, std::span<const void* const>{ &ptr, 1 }) > 0;
    }

    bool ConstructFile::remove(const ScriptNode& target) {
        const void* ptr = static_cast<const void*>(&target);
        return remove_by_ptrs_impl(items, std::span<const void* const>{ &ptr, 1 }) > 0;
    }

    bool ConstructFile::remove(const ConstructLevel& target) {
        const void* ptr = static_cast<const void*>(&target);
        return remove_by_ptrs_impl(items, std::span<const void* const>{ &ptr, 1 }) > 0;
    }

    std::size_t ConstructFile::remove(std::span<const ConstructLevel* const> targets) {
        return remove_level_ptrs_impl(items, targets);
    }

    std::size_t ConstructFile::remove_by_ptrs(std::span<const void* const> targets) {
        return remove_by_ptrs_impl(items, targets);
    }

    bool ConstructFile::move_to(const void* node_ptr, ConstructFile& destination, std::size_t index) {
        return move_to_impl(items, node_ptr, destination.items, nullptr, index);
    }

    bool ConstructFile::move_to(const void* node_ptr, ConstructLevel& destination, std::size_t index) {
        return move_to_impl(items, node_ptr, destination.items, &destination, index);
    }

} // namespace lotm::ini
