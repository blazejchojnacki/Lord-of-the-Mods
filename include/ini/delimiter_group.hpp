/**
 * @file include/ini/delimiter_group.hpp
 * @brief Immutable DelimiterGroup handle and custom delimiter validation helpers for lotm::ini.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include "ini/schema_rules.hpp"

#include <core/string_utils.hpp>

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <optional>
#include <span>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace lotm::ini {

    inline constexpr std::size_t INI_DELIMITER_GROUP_COUNT = 31;
    extern const std::array<SchemaGroup, INI_DELIMITER_GROUP_COUNT> INI_DELIMITER_GROUPS;
    extern const std::array<std::string_view, INI_DELIMITER_GROUP_COUNT> INI_DELIMITER_GROUP_NAMES;

    /**
     * @brief Structured metadata for a schema delimiter rule permitted at a child nesting level.
     */
    struct ChildDelimiterSpec {
        std::string raw_token{};
        std::string delimiter{};
        bool expects_equals{ false };
        bool is_structured_value{ false };
        Arity arity{ Arity::Any };
        bool is_optional_wrapper{ false };

        [[nodiscard]] bool operator==(const ChildDelimiterSpec&) const = default;
    };

    namespace detail {

        /**
         * @brief Validates a user-supplied DelimiterGroup name before storing it.
         * @throws std::invalid_argument If containing newlines or exceeding MAX_DELIMITER_LEN.
         */
        inline void validate_group_name(std::string_view group_name) {
            for (const char c : group_name) {
                if (c == '\r' || c == '\n') {
                    throw std::invalid_argument("DelimiterGroup name cannot contain newline characters.");
                }
            }
            if (group_name.size() > MAX_DELIMITER_LEN) {
                throw std::invalid_argument(
                    "DelimiterGroup name length (" + std::to_string(group_name.size()) +
                    ") exceeds maximum allowed length (" + std::to_string(MAX_DELIMITER_LEN) + ")."
                );
            }
        }

        /**
         * @brief Validates a user-supplied delimiter specification before compiling it into a DelimiterGroup.
         * @throws std::invalid_argument If empty, malformed, containing newlines/comments, or exceeding token/length bounds.
         */
        inline void validate_delimiter_spec(std::string_view delim) {
            for (std::size_t i = 0; i < delim.size(); ++i) {
                const char c = delim[i];
                if (c == '\r' || c == '\n') {
                    throw std::invalid_argument("Delimiter specification cannot contain newline characters.");
                }
                if (c == ';' || (c == '/' && (i + 1) < delim.size() && delim[i + 1] == '/')) {
                    throw std::invalid_argument("Delimiter specification cannot contain comment markers.");
                }
            }

            const ParsedTemplateSpec parsed = parse_template_spec(delim);
            if (!parsed.valid) {
                throw std::invalid_argument(
                    "Invalid delimiter template placeholder syntax in '" + std::string{ delim } + "'."
                );
            }

            std::string_view clean = parsed.delim_prefix;
            while (!clean.empty() && (clean.back() == '=' || clean.back() == ' ')) {
                clean.remove_suffix(1);
            }
            while (!clean.empty() && (clean.front() == '=' || clean.front() == ' ')) {
                clean.remove_prefix(1);
            }
            if (clean.size() > MAX_DELIMITER_LEN) {
                throw std::invalid_argument(
                    "Delimiter specification length (" + std::to_string(clean.size()) +
                    ") exceeds maximum allowed length (" + std::to_string(MAX_DELIMITER_LEN) + ")."
                );
            }

            const std::size_t tok_count = count_rule_tokens(delim);
            if (tok_count == 0) {
                throw std::invalid_argument("Delimiter specification cannot be empty or contain only '='.");
            }
            if (tok_count > MAX_RULE_TOKENS) {
                throw std::invalid_argument(
                    "Delimiter specification token count (" + std::to_string(tok_count) +
                    ") exceeds MAX_RULE_TOKENS (" + std::to_string(MAX_RULE_TOKENS) + ")."
                );
            }
            if (compile_delimiter_rule(delim).word_count == 0) {
                throw std::invalid_argument("Delimiter specification must contain at least one keyword token.");
            }
        }

    } // namespace detail

    /**
     * @brief Identifies the backing storage origin of a DelimiterGroup.
     */
    enum class SchemaOrigin : std::uint8_t {
        Empty,
        BuiltinIni,
        Custom
    };

    /**
     * @brief Lightweight, immutable handle to a compiled schema group of delimiter levels.
     *
     * Built-in schema groups reference compile-time `.rodata` spans directly with zero heap allocations.
     * User-supplied groups prevalidate all specifications once and store them in an immutable,
     * SSO/move-safe shared backing buffer so `std::string_view` rule slices never dangle.
     */
    class DelimiterGroup {
    public:
        DelimiterGroup() noexcept = default;
        ~DelimiterGroup() = default;

        DelimiterGroup(const DelimiterGroup&) noexcept = default;
        DelimiterGroup& operator=(const DelimiterGroup&) noexcept = default;

        DelimiterGroup(DelimiterGroup&& other) noexcept
            : levels_(std::exchange(other.levels_, {})),
            owned_(std::move(other.owned_)),
            origin_(std::exchange(other.origin_, SchemaOrigin::Empty)),
            schema_index_(std::exchange(other.schema_index_, std::nullopt)),
            name_(std::exchange(other.name_, {})) {
        }

        DelimiterGroup& operator=(DelimiterGroup&& other) noexcept {
            if (this != &other) {
                levels_ = std::exchange(other.levels_, {});
                owned_ = std::move(other.owned_);
                origin_ = std::exchange(other.origin_, SchemaOrigin::Empty);
                schema_index_ = std::exchange(other.schema_index_, std::nullopt);
                name_ = std::exchange(other.name_, {});
            }
            return *this;
        }

        explicit DelimiterGroup(
            std::span<const std::vector<std::string>> raw_levels,
            std::span<const std::size_t> optional_level_indices = {},
            std::string_view group_name = {}
        ) {
            detail::validate_group_name(group_name);

            if (raw_levels.empty()) {
                if (!optional_level_indices.empty()) {
                    throw std::invalid_argument("Cannot specify optional_levels on an empty DelimiterGroup.");
                }
                if (!group_name.empty()) {
                    auto owned = std::make_shared<OwnedGroup>();
                    owned->name = std::string{ group_name };
                    name_ = owned->name;
                    owned_ = std::move(owned);
                }
                return;
            }

            std::vector<bool> is_optional(raw_levels.size(), false);
            for (const std::size_t opt_idx : optional_level_indices) {
                if (opt_idx >= raw_levels.size()) {
                    throw std::invalid_argument(
                        "Optional level index (" + std::to_string(opt_idx) +
                        ") out of range for DelimiterGroup with " + std::to_string(raw_levels.size()) + " level(s)."
                    );
                }
                if (opt_idx == 0) {
                    throw std::invalid_argument("Level 0 of a DelimiterGroup cannot be optional.");
                }
                if (opt_idx + 1 == raw_levels.size()) {
                    throw std::invalid_argument("The final level of a DelimiterGroup cannot be optional.");
                }
                is_optional[opt_idx] = true;
            }

            std::size_t total_chars = 0;
            for (const auto& level : raw_levels) {
                for (const auto& delim : level) {
                    detail::validate_delimiter_spec(delim);
                    total_chars += delim.size();
                }
            }

            auto owned = std::make_shared<OwnedGroup>();
            owned->name = std::string{ group_name };
            owned->text_buffer.reserve(total_chars);

            struct SliceRange {
                std::size_t offset{ 0 };
                std::size_t length{ 0 };
            };
            std::vector<std::vector<SliceRange>> level_slices;
            level_slices.reserve(raw_levels.size());

            for (const auto& level : raw_levels) {
                std::vector<SliceRange> slices;
                slices.reserve(level.size());
                for (const auto& delim : level) {
                    const std::size_t offset = owned->text_buffer.size();
                    owned->text_buffer.append(delim);
                    slices.push_back(SliceRange{ offset, delim.size() });
                }
                level_slices.push_back(std::move(slices));
            }

            const std::string_view buf_view{ owned->text_buffer };
            owned->compiled_levels.reserve(level_slices.size());
            for (const auto& slices : level_slices) {
                std::vector<DelimiterRule> level_rules;
                level_rules.reserve(slices.size());
                for (const auto& slice : slices) {
                    level_rules.push_back(compile_delimiter_rule(buf_view.substr(slice.offset, slice.length)));
                }
                std::ranges::stable_sort(level_rules, detail::rule_precedes);
                owned->compiled_levels.push_back(std::move(level_rules));
            }

            owned->level_indices.resize(owned->compiled_levels.size());
            owned->level_spans.reserve(owned->compiled_levels.size());
            for (std::size_t i = 0; i < owned->compiled_levels.size(); ++i) {
                const auto& compiled_level = owned->compiled_levels[i];
                auto& idx = owned->level_indices[i];
                idx.bucket_indices.resize(compiled_level.size());
                detail::build_rule_buckets(
                    compiled_level,
                    idx.cc_offsets,
                    idx.sv_offsets,
                    idx.bucket_indices,
                    idx.cc_count,
                    idx.sv_count
                );
                owned->level_spans.emplace_back(
                    std::span<const DelimiterRule>{ compiled_level.data(), compiled_level.size() },
                    idx.cc_offsets.data(),
                    idx.sv_offsets.data(),
                    idx.bucket_indices.data(),
                    idx.sv_count,
                    is_optional[i]
                );
            }

            name_ = owned->name;
            levels_ = owned->level_spans;
            owned_ = std::move(owned);
            origin_ = SchemaOrigin::Custom;
        }

        explicit DelimiterGroup(
            const std::vector<std::vector<std::string>>& raw_levels,
            const std::vector<std::size_t>& optional_level_indices = {},
            std::string_view group_name = {}
        )
            : DelimiterGroup(
                std::span<const std::vector<std::string>>{ raw_levels },
                std::span<const std::size_t>{ optional_level_indices },
                group_name
            ) {
        }

        [[nodiscard]] static DelimiterGroup from_builtin(std::size_t group_index) {
            if (group_index >= INI_DELIMITER_GROUPS.size()) {
                throw std::out_of_range(
                    "Built-in delimiter group index (" + std::to_string(group_index) +
                    ") out of range (builtin_count=" + std::to_string(INI_DELIMITER_GROUPS.size()) + ")."
                );
            }
            return from_builtin_unchecked(group_index);
        }

        [[nodiscard]] static DelimiterGroup from_builtin_unchecked(std::size_t group_index) noexcept {
            return DelimiterGroup{
                INI_DELIMITER_GROUPS[group_index],
                SchemaOrigin::BuiltinIni,
                INI_DELIMITER_GROUP_NAMES[group_index],
                group_index
            };
        }

        [[nodiscard]] static constexpr std::size_t builtin_count() noexcept {
            return INI_DELIMITER_GROUP_COUNT;
        }

        [[nodiscard]] std::span<const SchemaLevel> levels() const noexcept { return levels_; }
        [[nodiscard]] std::size_t size() const noexcept { return levels_.size(); }
        [[nodiscard]] bool empty() const noexcept { return levels_.empty(); }
        [[nodiscard]] SchemaLevel operator[](std::size_t level) const noexcept { return levels_[level]; }

        [[nodiscard]] bool is_optional_level(std::size_t schema_idx) const noexcept {
            return schema_idx < levels_.size() && levels_[schema_idx].optional;
        }

        [[nodiscard]] std::vector<std::size_t> optional_levels() const {
            std::vector<std::size_t> out;
            for (std::size_t i = 0; i < levels_.size(); ++i) {
                if (levels_[i].optional) {
                    out.push_back(i);
                }
            }
            return out;
        }

        /**
         * @brief Counts mandatory (non-optional) levels strictly preceding `schema_idx`.
         */
        [[nodiscard]] int mandatory_depth_of(std::size_t schema_idx) const noexcept {
            const std::size_t bound = std::min(schema_idx, levels_.size());
            int depth = 0;
            for (std::size_t i = 0; i < bound; ++i) {
                if (!levels_[i].optional) {
                    ++depth;
                }
            }
            return depth;
        }

        /**
         * @brief Returns the smallest schema level index whose `mandatory_depth_of(i) == logical_depth`,
         *        or `size()` if no level maps to `logical_depth`.
         */
        [[nodiscard]] std::size_t first_schema_index_for_depth(int logical_depth) const noexcept {
            if (logical_depth < 0) {
                return levels_.size();
            }
            int depth = 0;
            for (std::size_t i = 0; i < levels_.size(); ++i) {
                if (depth == logical_depth) {
                    return i;
                }
                if (!levels_[i].optional) {
                    ++depth;
                }
            }
            return levels_.size();
        }

        /**
         * @brief Returns true if `child_delimiter` can appear directly inside `parent_delimiter`
         *        under this schema group's level progression (including optional fallthrough).
         */
        [[nodiscard]] bool can_nest(
            std::string_view parent_delimiter,
            std::string_view child_delimiter,
            std::optional<std::size_t> level = std::nullopt
        ) const noexcept {
            if (!detail::parse_template_spec(parent_delimiter).valid ||
                !detail::parse_template_spec(child_delimiter).valid ||
                detail::count_rule_tokens(parent_delimiter) > MAX_RULE_TOKENS ||
                detail::count_rule_tokens(child_delimiter) > MAX_RULE_TOKENS) {
                return false;
            }
            const DelimiterRule parent_q = compile_delimiter_rule(parent_delimiter);
            const DelimiterRule child_q = compile_delimiter_rule(child_delimiter);
            if (parent_q.token_count == 0 || child_q.token_count == 0 || levels_.empty()) {
                return false;
            }

            if (level.has_value()) {
                if (*level >= levels_.size()) {
                    return false;
                }
                return level_matches_query(*level, parent_q) &&
                    reachable_from_matches_query(*level + 1, child_q);
            }

            for (std::size_t p = 0; p < levels_.size(); ++p) {
                if (level_matches_query(p, parent_q) &&
                    reachable_from_matches_query(p + 1, child_q)) {
                    return true;
                }
            }
            return false;
        }

        /**
         * @brief Returns raw schema delimiter strings permitted directly inside `parent_delimiter`
         *        (or at `level`, defaulting to L0 when `parent_delimiter` is omitted).
         */
        [[nodiscard]] std::vector<std::string> allowed_children(
            std::optional<std::string_view> parent_delimiter = std::nullopt,
            std::optional<std::size_t> level = std::nullopt
        ) const {
            std::vector<std::string> out;
            if (levels_.empty()) {
                return out;
            }

            if (!parent_delimiter.has_value()) {
                append_reachable_from(level.value_or(0), out);
                return out;
            }

            if (!detail::parse_template_spec(*parent_delimiter).valid ||
                detail::count_rule_tokens(*parent_delimiter) > MAX_RULE_TOKENS) {
                return out;
            }
            const DelimiterRule parent_q = compile_delimiter_rule(*parent_delimiter);
            if (parent_q.token_count == 0) {
                return out;
            }

            if (level.has_value()) {
                if (*level < levels_.size() && level_matches_query(*level, parent_q)) {
                    append_reachable_from(*level + 1, out);
                }
                return out;
            }

            for (std::size_t p = 0; p < levels_.size(); ++p) {
                if (level_matches_query(p, parent_q)) {
                    append_reachable_from(p + 1, out);
                }
            }
            return out;
        }

        /**
         * @brief Returns structured child delimiter specifications permitted directly inside
         *        `parent_delimiter` (or at `level`, defaulting to L0 when `parent_delimiter` is omitted).
         */
        [[nodiscard]] std::vector<ChildDelimiterSpec> allowed_child_specs(
            std::optional<std::string_view> parent_delimiter = std::nullopt,
            std::optional<std::size_t> level = std::nullopt
        ) const {
            std::vector<ChildDelimiterSpec> out;
            if (levels_.empty()) {
                return out;
            }

            if (!parent_delimiter.has_value()) {
                append_reachable_specs_from(level.value_or(0), out);
                return out;
            }

            if (!detail::parse_template_spec(*parent_delimiter).valid ||
                detail::count_rule_tokens(*parent_delimiter) > MAX_RULE_TOKENS) {
                return out;
            }
            const DelimiterRule parent_q = compile_delimiter_rule(*parent_delimiter);
            if (parent_q.token_count == 0) {
                return out;
            }

            if (level.has_value()) {
                if (*level < levels_.size() && level_matches_query(*level, parent_q)) {
                    append_reachable_specs_from(*level + 1, out);
                }
                return out;
            }

            for (std::size_t p = 0; p < levels_.size(); ++p) {
                if (level_matches_query(p, parent_q)) {
                    append_reachable_specs_from(p + 1, out);
                }
            }
            return out;
        }

        /**
         * @brief Finds the schema level index matching `delimiter_spec` starting at `start_idx`
         *        with optional wrapper fallthrough, or `std::nullopt` if no reachable level matches.
         *
         * When `required_kind` is provided, `delimiter_spec` must be a bare delimiter keyword (no leading `=`)
         * and matched rules must have exact `rule.kind == *required_kind`.
         */
        [[nodiscard]] std::optional<std::size_t> match_level_with_fallthrough(
            std::size_t start_idx,
            std::string_view delimiter_spec,
            std::optional<DelimiterKind> required_kind = std::nullopt
        ) const noexcept {
            if (start_idx >= levels_.size() ||
                !detail::parse_template_spec(delimiter_spec).valid ||
                detail::count_rule_tokens(delimiter_spec) > MAX_RULE_TOKENS) {
                return std::nullopt;
            }
            const DelimiterRule query = compile_delimiter_rule(delimiter_spec);
            if (query.token_count == 0) {
                return std::nullopt;
            }
            if (required_kind.has_value() && query.kind != DelimiterKind::ConstructClass) {
                return std::nullopt;
            }
            return find_reachable_from(start_idx, query, required_kind);
        }

        [[nodiscard]] SchemaOrigin origin() const noexcept { return origin_; }
        [[nodiscard]] std::string_view name() const noexcept { return name_; }
        [[nodiscard]] bool is_static() const noexcept { return origin_ == SchemaOrigin::BuiltinIni; }
        [[nodiscard]] std::optional<std::size_t> schema_index() const noexcept { return schema_index_; }

        [[nodiscard]] std::vector<std::vector<std::string>> to_strings() const {
            std::vector<std::vector<std::string>> out;
            out.reserve(levels_.size());
            for (const auto& level : levels_) {
                std::vector<std::string> level_strs;
                level_strs.reserve(level.size());
                for (const auto& rule : level.rules) {
                    level_strs.emplace_back(rule.raw);
                }
                out.push_back(std::move(level_strs));
            }
            return out;
        }

        [[nodiscard]] bool operator==(const DelimiterGroup& other) const noexcept {
            if (levels_.data() == other.levels_.data() && levels_.size() == other.levels_.size()) {
                return true;
            }
            if (levels_.size() != other.levels_.size()) {
                return false;
            }
            for (std::size_t i = 0; i < levels_.size(); ++i) {
                if (levels_[i].optional != other.levels_[i].optional ||
                    levels_[i].size() != other.levels_[i].size()) {
                    return false;
                }
                for (std::size_t j = 0; j < levels_[i].size(); ++j) {
                    if (!(levels_[i][j] == other.levels_[i][j])) {
                        return false;
                    }
                }
            }
            return true;
        }

    private:
        struct OwnedLevelIndex {
            std::array<std::uint32_t, RULE_BUCKET_COUNT + 1> cc_offsets{};
            std::array<std::uint32_t, RULE_BUCKET_COUNT + 1> sv_offsets{};
            std::vector<std::uint32_t> bucket_indices{};
            std::uint32_t cc_count{ 0 };
            std::uint32_t sv_count{ 0 };
        };

        struct OwnedGroup {
            std::string name{};
            std::string text_buffer{};
            std::vector<std::vector<DelimiterRule>> compiled_levels{};
            std::vector<OwnedLevelIndex> level_indices{};
            std::vector<SchemaLevel> level_spans{};
        };

        DelimiterGroup(
            SchemaGroup static_levels,
            SchemaOrigin origin,
            std::string_view static_name,
            std::optional<std::size_t> index = std::nullopt
        ) noexcept
            : levels_(static_levels),
            origin_(origin),
            schema_index_(index),
            name_(static_name) {
        }

        [[nodiscard]] static constexpr bool rule_matches_query(
            const DelimiterRule& rule,
            const DelimiterRule& query,
            std::optional<DelimiterKind> required_kind = std::nullopt
        ) noexcept {
            if (rule.token_count != query.token_count || rule.token_count == 0) {
                return false;
            }
            if (required_kind.has_value()) {
                if (rule.kind != *required_kind) {
                    return false;
                }
            }
            else if (query.kind == DelimiterKind::StructuredValue &&
                rule.kind != DelimiterKind::StructuredValue) {
                return false;
            }
            for (std::size_t i = 0; i < rule.token_count; ++i) {
                if (!detail::iequals_ascii(rule.match_tokens[i], query.match_tokens[i])) {
                    return false;
                }
            }
            return true;
        }

        [[nodiscard]] bool level_matches_query(
            std::size_t schema_idx,
            const DelimiterRule& query,
            std::optional<DelimiterKind> required_kind = std::nullopt
        ) const noexcept {
            if (schema_idx >= levels_.size()) {
                return false;
            }
            for (const auto& rule : levels_[schema_idx].rules) {
                if (rule_matches_query(rule, query, required_kind)) {
                    return true;
                }
            }
            return false;
        }

        [[nodiscard]] std::optional<std::size_t> find_reachable_from(
            std::size_t start_idx,
            const DelimiterRule& query,
            std::optional<DelimiterKind> required_kind = std::nullopt
        ) const noexcept {
            std::size_t idx = start_idx;
            while (idx < levels_.size()) {
                if (level_matches_query(idx, query, required_kind)) {
                    return idx;
                }
                if (!levels_[idx].optional) {
                    break;
                }
                ++idx;
            }
            return std::nullopt;
        }

        [[nodiscard]] bool reachable_from_matches_query(
            std::size_t start_idx,
            const DelimiterRule& query
        ) const noexcept {
            return find_reachable_from(start_idx, query).has_value();
        }

        void append_reachable_from(
            std::size_t start_idx,
            std::vector<std::string>& out
        ) const {
            std::size_t idx = start_idx;
            while (idx < levels_.size()) {
                for (const auto& rule : levels_[idx].rules) {
                    if (std::ranges::find(out, rule.raw) == out.end()) {
                        out.emplace_back(rule.raw);
                    }
                }
                if (!levels_[idx].optional) {
                    break;
                }
                ++idx;
            }
        }

        void append_reachable_specs_from(
            std::size_t start_idx,
            std::vector<ChildDelimiterSpec>& out
        ) const {
            std::size_t idx = start_idx;
            while (idx < levels_.size()) {
                const bool is_opt = levels_[idx].optional;
                for (const auto& rule : levels_[idx].rules) {
                    const bool already_present = std::ranges::any_of(
                        out,
                        [&](const ChildDelimiterSpec& existing) { return existing.raw_token == rule.raw; }
                    );
                    if (already_present) {
                        continue;
                    }
                    std::string delim;
                    for (std::size_t t = 0; t < rule.token_count; ++t) {
                        if (t > 0) {
                            delim.push_back(' ');
                        }
                        delim.append(rule.match_tokens[t]);
                    }
                    out.push_back(ChildDelimiterSpec{
                        std::string{ rule.raw },
                        std::move(delim),
                        rule.expects_equals,
                        rule.kind == DelimiterKind::StructuredValue,
                        rule.arity,
                        is_opt
                    });
                }
                if (!is_opt) {
                    break;
                }
                ++idx;
            }
        }

        SchemaGroup levels_{};
        std::shared_ptr<const OwnedGroup> owned_{};
        SchemaOrigin origin_{ SchemaOrigin::Empty };
        std::optional<std::size_t> schema_index_{ std::nullopt };
        std::string_view name_{};
    };

} // namespace lotm::ini
