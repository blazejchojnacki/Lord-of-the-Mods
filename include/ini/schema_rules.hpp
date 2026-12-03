/**
 * @file include/ini/schema_rules.hpp
 * @brief Delimiter rule types, compile-time/runtime compilation and matching helpers, and DelimiterGroup handle.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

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

    inline constexpr std::size_t MAX_RULE_TOKENS = 8;
    inline constexpr std::size_t MAX_DELIMITER_LEN = 256;
    inline constexpr std::size_t RULE_BUCKET_COUNT = 27; // 0..25: ASCII 'a'..'z', 26: non-alpha

    /**
     * @brief Classifies whether a delimiter rule matches the opening class keyword(s)
     *        or a structured RHS delimiter token after an arbitrary key.
     */
    enum class DelimiterKind : std::uint8_t {
        ConstructClass,   ///< Matches `<delimiter> [=] <value...>`, e.g. "Object", "Draw ="
        StructuredValue   ///< Matches `<key> [=] <delimiter> [<arg...>]`, e.g. "= FCurve", "= OVERRIDE"
    };

    /**
     * @brief Pre-tokenized delimiter rule isomorphic to a constexpr table entry.
     *
     * Trailing or infix '=' in a `ConstructClass` rule (e.g. "Draw =") and leading '=' in a
     * `StructuredValue` rule (e.g. "= FCurve") are treated as optional separator tokens during
     * matching, while `expects_equals` and `equals_after_word` record the canonical '=' position
     * for style warnings and `FormatOptions::enforce_equals`.
     */
    struct DelimiterRule {
        std::string_view raw{};
        std::array<std::string_view, MAX_RULE_TOKENS> match_tokens{};
        std::size_t token_count{ 0 };
        std::size_t word_count{ 0 };
        std::size_t equals_after_word{ 0 };
        DelimiterKind kind{ DelimiterKind::ConstructClass };
        bool expects_equals{ false };

        [[nodiscard]] constexpr std::span<const std::string_view> tokens() const noexcept {
            return std::span<const std::string_view>{match_tokens.data(), token_count};
        }

        [[nodiscard]] constexpr bool operator==(const DelimiterRule& other) const noexcept {
            if (kind != other.kind ||
                expects_equals != other.expects_equals ||
                equals_after_word != other.equals_after_word ||
                token_count != other.token_count ||
                word_count != other.word_count ||
                raw != other.raw) {
                return false;
            }
            for (std::size_t i = 0; i < token_count; ++i) {
                if (match_tokens[i] != other.match_tokens[i]) {
                    return false;
                }
            }
            return true;
        }
    };

    /**
     * @brief Compile-time compiled level combining ordered rules with 27-bucket first-character indices.
     *
     * Preserves `rules` sorted by rule kind (`ConstructClass` before `StructuredValue`) and descending
     * token count while providing O(1) first-character bucket slices for fast lookup.
     */
    template <std::size_t N>
    struct CompiledRuleLevel {
        std::array<DelimiterRule, N> rules{};
        std::array<std::uint32_t, RULE_BUCKET_COUNT + 1> cc_offsets{};
        std::array<std::uint32_t, RULE_BUCKET_COUNT + 1> sv_offsets{};
        std::array<std::uint32_t, N> bucket_indices{};
        std::uint32_t cc_count{ 0 };
        std::uint32_t sv_count{ 0 };

        [[nodiscard]] constexpr std::size_t size() const noexcept { return N; }
        [[nodiscard]] constexpr bool empty() const noexcept { return N == 0; }
        [[nodiscard]] constexpr const DelimiterRule& operator[](std::size_t idx) const noexcept { return rules[idx]; }
        [[nodiscard]] constexpr auto begin() const noexcept { return rules.begin(); }
        [[nodiscard]] constexpr auto end() const noexcept { return rules.end(); }
        [[nodiscard]] constexpr const DelimiterRule* data() const noexcept { return rules.data(); }
        [[nodiscard]] constexpr operator std::span<const DelimiterRule>() const noexcept { return rules; }
    };

    /**
     * @brief Single schema nesting level pairing compiled rules, optional bucket indices, and an optional-wrapper flag.
     *
     * When `optional` is true, unmatched lines at this level fall through to the next schema
     * level, while matching a rule advances children to `schema_level + 1` (preventing stacking).
     */
    struct SchemaLevel {
        std::span<const DelimiterRule> rules{};
        const std::uint32_t* cc_offsets{ nullptr };
        const std::uint32_t* sv_offsets{ nullptr };
        const std::uint32_t* bucket_indices{ nullptr };
        std::uint32_t sv_count{ 0 };
        bool optional{ false };

        constexpr SchemaLevel() noexcept = default;

        constexpr SchemaLevel(std::span<const DelimiterRule> r, bool opt = false) noexcept
            : rules(r), optional(opt) {
        }

        constexpr SchemaLevel(
            std::span<const DelimiterRule> r,
            const std::uint32_t* cc_off,
            const std::uint32_t* sv_off,
            const std::uint32_t* indices,
            std::uint32_t sv_cnt,
            bool opt = false
        ) noexcept
            : rules(r),
            cc_offsets(cc_off),
            sv_offsets(sv_off),
            bucket_indices(indices),
            sv_count(sv_cnt),
            optional(opt) {
        }

        template <std::size_t N>
        explicit constexpr SchemaLevel(const std::array<DelimiterRule, N>& arr, bool opt = false) noexcept
            : rules(arr), optional(opt) {
        }

        template <std::size_t N>
        constexpr SchemaLevel(const CompiledRuleLevel<N>& compiled, bool opt = false) noexcept
            : rules(compiled.rules),
            cc_offsets(compiled.cc_offsets.data()),
            sv_offsets(compiled.sv_offsets.data()),
            bucket_indices(compiled.bucket_indices.data()),
            sv_count(compiled.sv_count),
            optional(opt) {
        }

        [[nodiscard]] constexpr bool is_indexed() const noexcept {
            return cc_offsets != nullptr && sv_offsets != nullptr && bucket_indices != nullptr;
        }

        [[nodiscard]] constexpr operator std::span<const DelimiterRule>() const noexcept {
            return rules;
        }

        [[nodiscard]] constexpr std::size_t size() const noexcept { return rules.size(); }
        [[nodiscard]] constexpr bool empty() const noexcept { return rules.empty(); }
        [[nodiscard]] constexpr const DelimiterRule& operator[](std::size_t idx) const noexcept { return rules[idx]; }
        [[nodiscard]] constexpr auto begin() const noexcept { return rules.begin(); }
        [[nodiscard]] constexpr auto end() const noexcept { return rules.end(); }
        [[nodiscard]] constexpr const DelimiterRule* data() const noexcept { return rules.data(); }
    };

    using SchemaGroup = std::span<const SchemaLevel>;

    inline constexpr std::size_t INI_DELIMITER_GROUP_COUNT = 31;
    extern const std::array<SchemaGroup, INI_DELIMITER_GROUP_COUNT> INI_DELIMITER_GROUPS;
    extern const std::array<std::string_view, INI_DELIMITER_GROUP_COUNT> INI_DELIMITER_GROUP_NAMES;
    extern const std::array<SchemaLevel, 1> STR_DELIMITER_GROUP;
    extern const std::string_view STR_DELIMITER_GROUP_NAME;

    namespace detail {

        using lotm::core::iequals_ascii;

        [[nodiscard]] constexpr bool is_delim_space(char c) noexcept {
            return lotm::core::is_ascii_space(c);
        }

        /**
         * @brief Maps a token's leading byte to a case-insensitive bucket index (0..25 for 'a'..'z', 26 otherwise).
         */
        [[nodiscard]] constexpr std::size_t first_char_bucket(std::string_view token) noexcept {
            if (token.empty()) {
                return RULE_BUCKET_COUNT - 1;
            }
            const char lc = lotm::core::to_lower_ascii_char(token[0]);
            if (lc >= 'a' && lc <= 'z') {
                return static_cast<std::size_t>(lc - 'a');
            }
            return RULE_BUCKET_COUNT - 1;
        }

        /**
         * @brief Validates whether the leading token of a line can act as the `<key>`
         *        of a `StructuredValue` delimiter (`<key> [=] <delimiter>`).
         */
        [[nodiscard]] constexpr bool is_valid_structured_key(std::string_view key) noexcept {
            if (key.empty() || key == "=" || key == ":") {
                return false;
            }
            const char first = key.front();
            if (first == '#' || first == '"' || first == ';' ||
                (first == '/' && key.size() >= 2 && key[1] == '/')) {
                return false;
            }
            if (iequals_ascii(key, "end") ||
                iequals_ascii(key, "beginscript") ||
                iequals_ascii(key, "endscript")) {
                return false;
            }
            return true;
        }

        /**
         * @brief Strict weak ordering prioritizing `ConstructClass` rules over `StructuredValue`
         *        rules, and descending matched token count within each kind.
         */
        [[nodiscard]] constexpr bool rule_precedes(
            const DelimiterRule& a,
            const DelimiterRule& b
        ) noexcept {
            if (a.kind != b.kind) {
                return a.kind == DelimiterKind::ConstructClass;
            }
            return a.token_count > b.token_count;
        }

        /**
         * @brief Populates first-character bucket offsets and rule index slices for a sorted rule span.
         */
        constexpr void build_rule_buckets(
            std::span<const DelimiterRule> rules,
            std::array<std::uint32_t, RULE_BUCKET_COUNT + 1>& cc_offsets,
            std::array<std::uint32_t, RULE_BUCKET_COUNT + 1>& sv_offsets,
            std::span<std::uint32_t> bucket_indices,
            std::uint32_t& cc_count,
            std::uint32_t& sv_count
        ) noexcept {
            std::array<std::uint32_t, RULE_BUCKET_COUNT> cc_counts{};
            std::array<std::uint32_t, RULE_BUCKET_COUNT> sv_counts{};
            cc_count = 0;
            sv_count = 0;

            for (const auto& rule : rules) {
                if (rule.token_count == 0) {
                    continue;
                }
                const std::size_t bucket = first_char_bucket(rule.match_tokens[0]);
                if (rule.kind == DelimiterKind::ConstructClass) {
                    ++cc_counts[bucket];
                    ++cc_count;
                }
                else {
                    ++sv_counts[bucket];
                    ++sv_count;
                }
            }

            std::uint32_t running = 0;
            for (std::size_t b = 0; b < RULE_BUCKET_COUNT; ++b) {
                cc_offsets[b] = running;
                running += cc_counts[b];
            }
            cc_offsets[RULE_BUCKET_COUNT] = running;

            for (std::size_t b = 0; b < RULE_BUCKET_COUNT; ++b) {
                sv_offsets[b] = running;
                running += sv_counts[b];
            }
            sv_offsets[RULE_BUCKET_COUNT] = running;

            auto cc_cursor = cc_offsets;
            auto sv_cursor = sv_offsets;
            for (std::size_t i = 0; i < rules.size(); ++i) {
                const auto& rule = rules[i];
                if (rule.token_count == 0) {
                    continue;
                }
                const std::size_t bucket = first_char_bucket(rule.match_tokens[0]);
                if (rule.kind == DelimiterKind::ConstructClass) {
                    bucket_indices[cc_cursor[bucket]++] = static_cast<std::uint32_t>(i);
                }
                else {
                    bucket_indices[sv_cursor[bucket]++] = static_cast<std::uint32_t>(i);
                }
            }
        }

        /**
         * @brief Matches a single pre-compiled rule starting at `start_line_idx`, skipping optional infix '=' tokens.
         */
        [[nodiscard]] constexpr bool match_single_rule(
            std::span<const std::string_view> line_tokens,
            const DelimiterRule& rule,
            std::size_t start_line_idx
        ) noexcept {
            const std::size_t k = rule.token_count;
            const std::size_t token_count = line_tokens.size();
            if (k == 0 || start_line_idx >= token_count || (token_count - start_line_idx) < k) {
                return false;
            }

            std::size_t line_idx = start_line_idx;
            std::size_t rule_idx = 0;
            while (rule_idx < k && line_idx < token_count) {
                if (rule_idx > 0 && line_tokens[line_idx] == "=") {
                    ++line_idx;
                    continue;
                }
                if (!iequals_ascii(line_tokens[line_idx], rule.match_tokens[rule_idx])) {
                    return false;
                }
                ++rule_idx;
                ++line_idx;
            }
            return rule_idx == k;
        }

        /**
         * @brief Counts the total number of match tokens (`:` and words) in a delimiter specification.
         */
        [[nodiscard]] constexpr std::size_t count_rule_tokens(std::string_view delim) noexcept {
            std::size_t count = 0;
            std::size_t pos = 0;
            const std::size_t len = delim.size();
            while (pos < len) {
                while (pos < len && is_delim_space(delim[pos])) {
                    ++pos;
                }
                if (pos >= len) {
                    break;
                }
                if (delim[pos] == '=') {
                    ++pos;
                }
                else if (delim[pos] == ':') {
                    ++count;
                    ++pos;
                }
                else {
                    while (pos < len && !is_delim_space(delim[pos]) && delim[pos] != '=' && delim[pos] != ':') {
                        ++pos;
                    }
                    ++count;
                }
            }
            return count;
        }

    } // namespace detail

    /**
     * @brief Tokenizes a raw delimiter specification into a DelimiterRule at compile time or runtime without heap allocation.
     *
     * Note: For runtime usage, the backing memory of `delim` must outlive the returned DelimiterRule.
     */
    [[nodiscard]] constexpr DelimiterRule compile_delimiter_rule(std::string_view delim) noexcept {
        DelimiterRule rule{};
        rule.raw = delim;

        std::size_t pos = 0;
        const std::size_t len = delim.size();

        while (pos < len) {
            while (pos < len && detail::is_delim_space(delim[pos])) {
                ++pos;
            }
            if (pos >= len) {
                break;
            }

            if (delim[pos] == '=') {
                if (rule.token_count == 0 && !rule.expects_equals) {
                    rule.kind = DelimiterKind::StructuredValue;
                    rule.expects_equals = true;
                    rule.equals_after_word = 1;
                }
                else if (!rule.expects_equals) {
                    rule.expects_equals = true;
                    rule.equals_after_word = rule.word_count;
                }
                ++pos;
            }
            else if (delim[pos] == ':') {
                if (rule.token_count < MAX_RULE_TOKENS) {
                    rule.match_tokens[rule.token_count++] = ":";
                }
                ++pos;
            }
            else {
                const std::size_t start = pos;
                while (pos < len && !detail::is_delim_space(delim[pos]) && delim[pos] != '=' && delim[pos] != ':') {
                    ++pos;
                }
                if (rule.token_count < MAX_RULE_TOKENS) {
                    rule.match_tokens[rule.token_count++] = delim.substr(start, pos - start);
                }
                ++rule.word_count;
            }
        }

        return rule;
    }

    /**
     * @brief Compiles, stably sorts, and first-character-buckets an array of raw delimiter strings at compile time.
     */
    template <std::size_t N>
    [[nodiscard]] constexpr CompiledRuleLevel<N> compile_static_rules(
        const std::array<std::string_view, N>& raw_delims
    ) noexcept {
        CompiledRuleLevel<N> level{};
        for (std::size_t i = 0; i < N; ++i) {
            level.rules[i] = compile_delimiter_rule(raw_delims[i]);
        }
        for (std::size_t i = 1; i < N; ++i) {
            const DelimiterRule key = level.rules[i];
            std::size_t j = i;
            while (j > 0 && detail::rule_precedes(key, level.rules[j - 1])) {
                level.rules[j] = level.rules[j - 1];
                --j;
            }
            level.rules[j] = key;
        }
        detail::build_rule_buckets(
            level.rules,
            level.cc_offsets,
            level.sv_offsets,
            level.bucket_indices,
            level.cc_count,
            level.sv_count
        );
        return level;
    }

    /**
     * @brief Compiles and stably sorts a dynamic list of delimiter strings by rule kind and descending token count.
     *
     * Note: The strings in `delimiter_list` must outlive the returned vector of `DelimiterRule` objects.
     */
    [[nodiscard]] inline std::vector<DelimiterRule> compile_delimiter_rules(
        std::span<const std::string> delimiter_list
    ) {
        std::vector<DelimiterRule> rules;
        rules.reserve(delimiter_list.size());
        for (const auto& delim : delimiter_list) {
            const auto rule = compile_delimiter_rule(delim);
            if (rule.token_count > 0) {
                rules.push_back(rule);
            }
        }
        std::ranges::stable_sort(rules, detail::rule_precedes);
        return rules;
    }

    /**
     * @brief Matches a tokenized line against a raw span of pre-compiled delimiter rules without allocation.
     *
     * Optional '=' separators in the input line are skipped during token comparison so both
     * `ConstructClass` and `StructuredValue` rules match with or without '=' present.
     */
    [[nodiscard]] constexpr const DelimiterRule* match_delimiter_rule(
        std::span<const std::string_view> line_tokens,
        std::span<const DelimiterRule> rules
    ) noexcept {
        const std::size_t token_count = line_tokens.size();
        if (token_count == 0) {
            return nullptr;
        }

        const bool valid_structured_key = detail::is_valid_structured_key(line_tokens[0]);
        std::size_t sv_start = 1;
        if (valid_structured_key && token_count >= 2 && line_tokens[1] == "=") {
            sv_start = 2;
        }

        for (const auto& rule : rules) {
            if (rule.kind == DelimiterKind::StructuredValue) {
                if (!valid_structured_key) {
                    continue;
                }
                if (detail::match_single_rule(line_tokens, rule, sv_start)) {
                    return &rule;
                }
            }
            else if (detail::match_single_rule(line_tokens, rule, 0)) {
                return &rule;
            }
        }
        return nullptr;
    }

    /**
     * @brief Matches a tokenized line against a SchemaLevel using O(1) first-character bucketing when indexed.
     *
     * Evaluates `ConstructClass` rules matching `line_tokens[0]` before `StructuredValue` rules
     * matching the RHS delimiter token, preserving exact rule precedence.
     */
    [[nodiscard]] constexpr const DelimiterRule* match_delimiter_rule(
        std::span<const std::string_view> line_tokens,
        const SchemaLevel& level
    ) noexcept {
        if (line_tokens.empty() || level.rules.empty()) {
            return nullptr;
        }
        if (!level.is_indexed()) {
            return match_delimiter_rule(line_tokens, level.rules);
        }

        const std::size_t cc_bucket = detail::first_char_bucket(line_tokens[0]);
        const std::uint32_t cc_begin = level.cc_offsets[cc_bucket];
        const std::uint32_t cc_end = level.cc_offsets[cc_bucket + 1];
        for (std::uint32_t i = cc_begin; i < cc_end; ++i) {
            const DelimiterRule& rule = level.rules[level.bucket_indices[i]];
            if (detail::match_single_rule(line_tokens, rule, 0)) {
                return &rule;
            }
        }

        if (level.sv_count == 0 || !detail::is_valid_structured_key(line_tokens[0])) {
            return nullptr;
        }

        std::size_t sv_start = 1;
        if (sv_start < line_tokens.size() && line_tokens[sv_start] == "=") {
            ++sv_start;
        }
        if (sv_start >= line_tokens.size()) {
            return nullptr;
        }

        const std::size_t sv_bucket = detail::first_char_bucket(line_tokens[sv_start]);
        const std::uint32_t sv_begin = level.sv_offsets[sv_bucket];
        const std::uint32_t sv_end = level.sv_offsets[sv_bucket + 1];
        for (std::uint32_t i = sv_begin; i < sv_end; ++i) {
            const DelimiterRule& rule = level.rules[level.bucket_indices[i]];
            if (detail::match_single_rule(line_tokens, rule, sv_start)) {
                return &rule;
            }
        }
        return nullptr;
    }

    /**
     * @brief Matches a tokenized line against a compile-time CompiledRuleLevel using O(1) first-character bucketing.
     */
    template <std::size_t N>
    [[nodiscard]] constexpr const DelimiterRule* match_delimiter_rule(
        std::span<const std::string_view> line_tokens,
        const CompiledRuleLevel<N>& level
    ) noexcept {
        return match_delimiter_rule(line_tokens, SchemaLevel{ level });
    }

    namespace detail {

        [[nodiscard]] constexpr bool validate_static_level(SchemaLevel level) noexcept {
            for (const auto& rule : level.rules) {
                if (rule.token_count == 0 || rule.word_count == 0) {
                    return false;
                }
                if (count_rule_tokens(rule.raw) > MAX_RULE_TOKENS) {
                    return false;
                }
                if (rule.raw.size() > MAX_DELIMITER_LEN) {
                    return false;
                }
            }
            return true;
        }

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

            std::string_view clean = lotm::core::trim_view(delim);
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
        BuiltinStr,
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

        [[nodiscard]] static DelimiterGroup from_str_schema() noexcept {
            return DelimiterGroup{
                STR_DELIMITER_GROUP,
                SchemaOrigin::BuiltinStr,
                STR_DELIMITER_GROUP_NAME,
                std::nullopt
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

        [[nodiscard]] SchemaOrigin origin() const noexcept { return origin_; }
        [[nodiscard]] std::string_view name() const noexcept { return name_; }
        [[nodiscard]] bool is_static() const noexcept {
            return origin_ == SchemaOrigin::BuiltinIni || origin_ == SchemaOrigin::BuiltinStr;
        }
        [[nodiscard]] bool is_str_schema() const noexcept { return origin_ == SchemaOrigin::BuiltinStr; }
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

        SchemaGroup levels_{};
        std::shared_ptr<const OwnedGroup> owned_{};
        SchemaOrigin origin_{ SchemaOrigin::Empty };
        std::optional<std::size_t> schema_index_{ std::nullopt };
        std::string_view name_{};
    };

} // namespace lotm::ini
