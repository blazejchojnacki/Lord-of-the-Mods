/**
 * @file include/strings/str_ast.hpp
 * @brief AST node definitions, StrFormatOptions, and query/mutation contracts for lotm::strings.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <core/encoding.hpp>
#include <core/exceptions.hpp>
#include <core/sage_limits.hpp>
#include <core/stable_vector.hpp>
#include <strings/exceptions.hpp>

#include <cstddef>
#include <cstdint>
#include <map>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <variant>
#include <vector>

namespace lotm::strings {

    using lotm::core::StableVector;
    using lotm::core::SequenceMixin;

    inline constexpr std::string_view LEVEL_INDENT = "    ";
    inline constexpr std::string_view DEFAULT_END = "End";
    inline constexpr std::size_t MAX_STR_FILE_SIZE = lotm::core::MAX_TEXT_FILE_SIZE;

    using lotm::core::SAGE_MAX_BLOCK_NAME_LEN;
    using lotm::core::SAGE_MAX_IDENTIFIER_LEN;

    /**
     * @brief Validates category and identifier lengths against legacy 32-bit SAGE limits.
     * @throws StrSecurityError if bounds are exceeded.
     */
    inline void validate_str_bounds(
        std::string_view category,
        std::string_view identifier = ""
    ) {
        try {
            lotm::core::validate_sage_bounds(category, identifier);
        }
        catch (const lotm::core::BoundsError& err) {
            throw StrSecurityError(err.what());
        }
    }

    /**
     * @brief Configurable serialization rules for SAGE .str localization files.
     *
     * Default values guarantee 100% lossless roundtrip output matching original tokens.
     */
    struct StrFormatOptions {
        std::string indent{ LEVEL_INDENT };
        bool normalize_end_tokens{ false };
        bool normalize_header_spacing{ false };
        bool normalize_comments{ false };
        bool coalesce_blank_lines{ false };
        bool preserve_trailing_newline{ false };

        /**
         * @brief Returns a preset enabling all .str style normalization rules.
         */
        [[nodiscard]] static StrFormatOptions canonical(
            std::string indent_unit = std::string{ LEVEL_INDENT }
        ) {
            return StrFormatOptions{
                std::move(indent_unit),
                true,
                true,
                true,
                true,
                false
            };
        }

        [[nodiscard]] bool operator==(const StrFormatOptions&) const = default;
    };

    /**
     * @brief Severity level for a .str document validation diagnostic.
     */
    enum class DiagnosticSeverity : std::uint8_t {
        Error,
        Warning
    };

    /**
     * @brief Returns the canonical lowercase label for a DiagnosticSeverity value.
     */
    [[nodiscard]] constexpr std::string_view diagnostic_severity_label(DiagnosticSeverity severity) noexcept {
        return severity == DiagnosticSeverity::Warning ? "warning" : "error";
    }

    /**
     * @brief Structured AST validation diagnostic for a SAGE .str localization document.
     */
    struct StrDiagnostic {
        std::string message{};
        DiagnosticSeverity severity{ DiagnosticSeverity::Error };
        std::size_t line{ 0 };
        std::size_t column{ 0 };
        std::string code{};

        [[nodiscard]] bool operator==(const StrDiagnostic&) const = default;
    };

    /**
     * @brief Represents a standalone or entry-internal comment inside a .str document.
     */
    struct CommentNode {
        std::string text{};
        std::size_t source_line{ 0 };
        std::size_t source_end_line{ 0 };

        [[nodiscard]] CommentNode clone() const { return *this; }

        [[nodiscard]] bool operator==(const CommentNode& other) const noexcept {
            return text == other.text;
        }
    };

    /**
     * @brief Represents a localized text line or orphaned statement inside a .str document.
     */
    struct StatementNode {
        std::string text{};
        std::string comment{};
        std::size_t source_line{ 0 };
        std::size_t source_end_line{ 0 };

        [[nodiscard]] StatementNode clone() const { return *this; }

        [[nodiscard]] bool operator==(const StatementNode& other) const noexcept {
            return text == other.text && comment == other.comment;
        }
    };

    /**
     * @brief Child node variant allowed inside a localized .str entry.
     */
    using StrChildNode = std::variant<CommentNode, StatementNode>;

    /**
     * @brief Represents a single localized string entry inside a SAGE .str file.
     */
    struct StrEntry : SequenceMixin<StrEntry, StrChildNode> {
        std::string category{};
        std::string identifier{};
        std::string comment{};
        std::string header_comment{};
        std::string end_token{ DEFAULT_END };
        std::string end_comment{};
        StableVector<StrChildNode> items{};
        std::size_t source_line{ 0 };
        std::size_t source_end_line{ 0 };

        StrEntry() = default;

        explicit StrEntry(
            std::string cat,
            std::string ident,
            std::string cmt = "",
            std::string hdr_cmt = "",
            std::string end_tok = "End",
            std::string end_cmt = "",
            StableVector<StrChildNode> itms = {},
            std::size_t src_line = 0,
            std::size_t src_end_line = 0
        )
            : category(std::move(cat)),
            identifier(std::move(ident)),
            comment(std::move(cmt)),
            header_comment(std::move(hdr_cmt)),
            end_token(std::move(end_tok)),
            end_comment(std::move(end_cmt)),
            items(std::move(itms)),
            source_line(src_line),
            source_end_line(src_end_line) {
            validate_str_bounds(category, identifier);
        }

        [[nodiscard]] StrEntry clone() const { return *this; }

        /**
         * @brief Atomically validates 32-bit SAGE bounds and updates one or more StrEntry fields in-place.
         * @throws StrSecurityError If the resulting category or identifier exceeds SAGE bounds (no fields modified).
         */
        void update(
            std::optional<std::string> new_category = std::nullopt,
            std::optional<std::string> new_identifier = std::nullopt,
            std::optional<std::string> new_comment = std::nullopt,
            std::optional<std::string> new_header_comment = std::nullopt,
            std::optional<std::string> new_end_token = std::nullopt,
            std::optional<std::string> new_end_comment = std::nullopt
        );

        [[nodiscard]] std::optional<std::string> get_text() const;
        void set_text(std::string_view text);

        [[nodiscard]] std::string print(const StrFormatOptions& options = {}) const;

        [[nodiscard]] bool operator==(const StrEntry& other) const noexcept {
            return category == other.category &&
                identifier == other.identifier &&
                comment == other.comment &&
                header_comment == other.header_comment &&
                end_token == other.end_token &&
                end_comment == other.end_comment &&
                items == other.items;
        }
    };

    /**
     * @brief Top-level entry variant for SAGE .str localization documents.
     */
    using StrDocEntry = std::variant<StrEntry, CommentNode, StatementNode>;

    /**
     * @brief Flat AST representation for SAGE .str localization files.
     */
    struct StrDocument : SequenceMixin<StrDocument, StrDocEntry> {
        std::string name{};
        std::string source_encoding{ "utf-8" };
        lotm::core::LineEnding source_line_ending{ lotm::core::LineEnding::Lf };
        bool has_bom{ false };
        bool has_trailing_newline{ true };
        StableVector<StrDocEntry> entries{};
        std::vector<std::string> errors{};

        StrDocument() = default;

        explicit StrDocument(
            std::string doc_name,
            StableVector<StrDocEntry> doc_entries = {},
            std::vector<std::string> doc_errors = {}
        )
            : name(std::move(doc_name)),
            entries(std::move(doc_entries)),
            errors(std::move(doc_errors)) {
        }

        [[nodiscard]] StrDocument clone() const { return *this; }

        /**
         * @brief Finds the unique StrEntry matching `category_or_key` (and optional `identifier`),
         *        supporting case-insensitive '*' and '?' wildcards.
         * @throws StrAmbiguousMatchError if two or more entries match.
         */
        [[nodiscard]] StrEntry* find_entry(
            std::string_view category_or_key,
            std::optional<std::string_view> identifier = std::nullopt
        );

        [[nodiscard]] const StrEntry* find_entry(
            std::string_view category_or_key,
            std::optional<std::string_view> identifier = std::nullopt
        ) const;

        /**
         * @brief Finds all StrEntry blocks matching `category_or_key` (and optional `identifier`),
         *        supporting case-insensitive '*' and '?' wildcards.
         */
        [[nodiscard]] std::vector<StrEntry*> find_all(
            std::string_view category_or_key,
            std::optional<std::string_view> identifier = std::nullopt
        );

        [[nodiscard]] std::vector<const StrEntry*> find_all(
            std::string_view category_or_key,
            std::optional<std::string_view> identifier = std::nullopt
        ) const;

        /**
         * @brief Returns the unquoted text of the last matching StrEntry (SAGE last-wins precedence).
         */
        [[nodiscard]] std::optional<std::string> get_text(std::string_view key) const;

        /**
         * @brief Updates the last matching StrEntry in-place or appends a new StrEntry.
         */
        void set_text(std::string_view key, std::string_view text);

        /**
         * @brief Removes a single top-level node matching exact C++ pointer identity.
         */
        bool remove(const StrEntry& target);
        bool remove(const CommentNode& target);
        bool remove(const StatementNode& target);

        /**
         * @brief Removes all matching StrEntry pointers by exact C++ pointer identity.
         * @return Number of entries removed.
         */
        std::size_t remove(std::span<const StrEntry* const> targets);

        /**
         * @brief Removes all top-level nodes whose active variant address matches any pointer in `targets`.
         * @return Number of nodes removed.
         */
        std::size_t remove_by_ptrs(std::span<const void* const> targets);

        [[nodiscard]] std::vector<StrDiagnostic> validate() const;

        /**
         * @brief Finds duplicate case-insensitive localization keys and returns their 0-based indices
         *        into `entries`, keyed by lowercase canonical `'category:identifier'`.
         */
        [[nodiscard]] std::map<std::string, std::vector<std::size_t>> find_duplicates() const;

        [[nodiscard]] std::string print(const StrFormatOptions& options = {}) const;

        [[nodiscard]] lotm::core::EncodeResult to_bytes(
            const std::optional<StrFormatOptions>& options = std::nullopt,
            std::optional<std::string_view> encoding = std::nullopt,
            std::optional<lotm::core::LineEnding> line_ending = std::nullopt,
            bool strict_encoding = true,
            bool preserve_trailing_newline = true
        ) const;

        [[nodiscard]] bool operator==(const StrDocument& other) const {
            return name == other.name &&
                entries == other.entries &&
                errors == other.errors;
        }
    };

} // namespace lotm::strings
