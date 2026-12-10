/**
 * @file include/ini/schema_rules.hpp
 * @brief Delimiter rule types and compile-time/runtime compilation and matching helpers.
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
#include <optional>
#include <span>
#include <string>
#include <string_view>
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
     * @brief Expected argument count constraint for a block header delimiter rule.
     */
    enum class Arity : std::uint8_t {
        Zero,
        One,
        Two,
        Any
    };

    /**
     * @brief Returns the fixed argument count for bounded Arity values, or nullopt for Arity::Any.
     */
    [[nodiscard]] constexpr std::optional<std::size_t> fixed_arity_count(Arity arity) noexcept {
        switch (arity) {
        case Arity::Zero:
            return std::size_t{ 0 };
        case Arity::One:
            return std::size_t{ 1 };
        case Arity::Two:
            return std::size_t{ 2 };
        case Arity::Any:
            return std::nullopt;
        }
        return std::nullopt;
    }

    /**
     * @brief Checks whether `arg_count` satisfies an `Arity` constraint.
     */
    [[nodiscard]] constexpr bool matches_arity(Arity arity, std::size_t arg_count) noexcept {
        const auto expected = fixed_arity_count(arity);
        return !expected.has_value() || arg_count == *expected;
    }

    /**
     * @brief Returns a concise diagnostic label for an Arity expectation.
     */
    [[nodiscard]] constexpr std::string_view arity_label(Arity arity) noexcept {
        switch (arity) {
        case Arity::Zero:
            return "0";
        case Arity::One:
            return "1";
        case Arity::Two:
            return "2";
        case Arity::Any:
            return "any";
        }
        return "any";
    }

    /**
     * @brief Pre-tokenized delimiter rule isomorphic to a constexpr table entry.
     *
     * Trailing or infix '=' in a `ConstructClass` rule (e.g. "Draw = <arg> <arg>") and leading '=' in a
     * `StructuredValue` rule (e.g. "= FCurve") are treated as optional separator tokens during
     * matching, while `expects_equals` and `equals_after_word` record the canonical '=' position
     * for style warnings and `IniFormatOptions::enforce_equals`.
     * Trailing `<placeholder>` tokens encode header arity (`0`, `1`, `2`, or `<*>`/`<*list>`/`<flags*>` for `Any`),
     * while `raw` holds the zero-copy delimiter specification slice preceding any placeholders.
     */
    struct DelimiterRule {
        std::string_view raw{};
        std::string_view template_raw{};
        std::array<std::string_view, MAX_RULE_TOKENS> match_tokens{};
        std::size_t token_count{ 0 };
        std::size_t word_count{ 0 };
        std::size_t equals_after_word{ 0 };
        DelimiterKind kind{ DelimiterKind::ConstructClass };
        bool expects_equals{ false };
        Arity arity{ Arity::Zero };

        [[nodiscard]] constexpr std::span<const std::string_view> tokens() const noexcept {
            return std::span<const std::string_view>{match_tokens.data(), token_count};
        }

        [[nodiscard]] constexpr bool matches_arity(std::size_t arg_count) const noexcept {
            return lotm::ini::matches_arity(arity, arg_count);
        }

        [[nodiscard]] constexpr bool operator==(const DelimiterRule& other) const noexcept {
            if (kind != other.kind ||
                expects_equals != other.expects_equals ||
                arity != other.arity ||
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

        struct ParsedTemplateSpec {
            std::string_view delim_prefix{};
            Arity arity{ Arity::Zero };
            bool valid{ true };
        };

        /**
         * @brief Splits a delimiter template string into its delimiter prefix and compiled Arity.
         *
         * Placeholders must trail the delimiter keyword(s) and be enclosed in `<...>`:
         * - 0 placeholders -> `Arity::Zero`
         * - 1 placeholder (e.g. `"Object <arg>"`) -> `Arity::One`
         * - 2 placeholders (e.g. `"ChildObject <arg> <arg>"`) -> `Arity::Two`
         * - Any placeholder containing `*` (e.g. `"<*>"`, `"<*list>"`, `"<flags*>"`) -> `Arity::Any`
         */
        [[nodiscard]] constexpr ParsedTemplateSpec parse_template_spec(std::string_view spec) noexcept {
            ParsedTemplateSpec out{};
            const std::size_t len = spec.size();

            std::size_t first_lt = std::string_view::npos;
            for (std::size_t i = 0; i < len; ++i) {
                if (spec[i] == '>') {
                    out.valid = false;
                    return out;
                }
                if (spec[i] == '<') {
                    first_lt = i;
                    break;
                }
            }

            if (first_lt == std::string_view::npos) {
                out.delim_prefix = lotm::core::trim_view(spec);
                out.arity = Arity::Zero;
                out.valid = true;
                return out;
            }

            out.delim_prefix = lotm::core::trim_view(spec.substr(0, first_lt));

            std::size_t pos = first_lt;
            std::size_t placeholder_count = 0;
            bool saw_wildcard = false;

            while (pos < len) {
                while (pos < len && is_delim_space(spec[pos])) {
                    ++pos;
                }
                if (pos >= len) {
                    break;
                }
                if (spec[pos] != '<') {
                    out.valid = false;
                    return out;
                }

                ++pos;
                const std::size_t inner_start = pos;
                bool closed = false;
                while (pos < len) {
                    if (spec[pos] == '<') {
                        out.valid = false;
                        return out;
                    }
                    if (spec[pos] == '>') {
                        closed = true;
                        break;
                    }
                    ++pos;
                }
                if (!closed) {
                    out.valid = false;
                    return out;
                }

                const std::string_view inner = lotm::core::trim_view(spec.substr(inner_start, pos - inner_start));
                if (inner.empty()) {
                    out.valid = false;
                    return out;
                }
                if (inner.find('*') != std::string_view::npos) {
                    saw_wildcard = true;
                }
                ++placeholder_count;
                ++pos;
            }

            if (saw_wildcard) {
                out.arity = Arity::Any;
            }
            else if (placeholder_count == 1) {
                out.arity = Arity::One;
            }
            else if (placeholder_count == 2) {
                out.arity = Arity::Two;
            }
            else {
                out.valid = false;
            }
            return out;
        }

        /**
         * @brief Counts the total number of match tokens (`:` and words) in a delimiter specification prefix.
         */
        [[nodiscard]] constexpr std::size_t count_rule_tokens(std::string_view delim) noexcept {
            const std::string_view prefix = parse_template_spec(delim).delim_prefix;
            std::size_t count = 0;
            std::size_t pos = 0;
            const std::size_t len = prefix.size();
            while (pos < len) {
                while (pos < len && is_delim_space(prefix[pos])) {
                    ++pos;
                }
                if (pos >= len) {
                    break;
                }
                if (prefix[pos] == '=') {
                    ++pos;
                }
                else if (prefix[pos] == ':') {
                    ++count;
                    ++pos;
                }
                else {
                    while (pos < len && !is_delim_space(prefix[pos]) && prefix[pos] != '=' && prefix[pos] != ':') {
                        ++pos;
                    }
                    ++count;
                }
            }
            return count;
        }

    } // namespace detail

    /**
     * @brief Tokenizes a delimiter template string into a DelimiterRule at compile time or runtime without heap allocation.
     *
     * Note: For runtime usage, the backing memory of `delim` must outlive the returned DelimiterRule.
     */
    [[nodiscard]] constexpr DelimiterRule compile_delimiter_rule(std::string_view delim) noexcept {
        const detail::ParsedTemplateSpec parsed = detail::parse_template_spec(delim);
        const std::string_view prefix = parsed.delim_prefix;

        DelimiterRule rule{};
        rule.raw = prefix;
        rule.template_raw = delim;
        rule.arity = parsed.arity;

        std::size_t pos = 0;
        const std::size_t len = prefix.size();

        while (pos < len) {
            while (pos < len && detail::is_delim_space(prefix[pos])) {
                ++pos;
            }
            if (pos >= len) {
                break;
            }

            if (prefix[pos] == '=') {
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
            else if (prefix[pos] == ':') {
                if (rule.token_count < MAX_RULE_TOKENS) {
                    rule.match_tokens[rule.token_count++] = ":";
                }
                ++pos;
            }
            else {
                const std::size_t start = pos;
                while (pos < len && !detail::is_delim_space(prefix[pos]) && prefix[pos] != '=' && prefix[pos] != ':') {
                    ++pos;
                }
                if (rule.token_count < MAX_RULE_TOKENS) {
                    rule.match_tokens[rule.token_count++] = prefix.substr(start, pos - start);
                }
                ++rule.word_count;
            }
        }

        return rule;
    }

    /**
     * @brief Compiles, stably sorts, and first-character-buckets an array of delimiter template strings at compile time.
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
                if (!parse_template_spec(rule.template_raw).valid) {
                    return false;
                }
                if (rule.token_count == 0 || rule.word_count == 0) {
                    return false;
                }
                if (count_rule_tokens(rule.template_raw) > MAX_RULE_TOKENS) {
                    return false;
                }
                if (rule.raw.size() > MAX_DELIMITER_LEN) {
                    return false;
                }
            }
            return true;
        }

    } // namespace detail

} // namespace lotm::ini
