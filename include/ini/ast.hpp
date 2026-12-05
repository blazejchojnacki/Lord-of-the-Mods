/**
 * @file include/ini/ast.hpp
 * @brief AST node definitions, variants, formatting options, and iterative serialization frame structures for lotm::ini.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <core/exceptions.hpp>
#include <core/sage_limits.hpp>
#include <core/stable_vector.hpp>
#include <core/string_utils.hpp>

#include <algorithm>
#include <cstddef>
#include <optional>
#include <stdexcept>
#include <string>
#include <string_view>
#include <type_traits>
#include <utility>
#include <variant>
#include <vector>

namespace lotm::ini {

    /**
     * @brief Domain-specific exception thrown on structural INI/INC/STR parsing or security violations.
     */
    class IniParseError : public std::runtime_error {
    public:
        using std::runtime_error::runtime_error;
    };

    using lotm::core::StableVector;
    using lotm::core::SequenceMixin;

    inline constexpr std::string_view LEVEL_INDENT = "    ";
    inline constexpr std::string_view DEFAULT_END = "End";
    inline constexpr std::size_t MAX_INI_DEPTH = 16;
    inline constexpr std::size_t MAX_INI_FILE_SIZE = lotm::core::MAX_TEXT_FILE_SIZE;

    using lotm::core::SAGE_MAX_BLOCK_NAME_LEN;
    using lotm::core::SAGE_MAX_IDENTIFIER_LEN;

    /**
     * @brief Configurable serialization rules for AST printing and formatting.
     *
     * Default values guarantee 100% lossless roundtrip output matching original tokens.
     */
    struct FormatOptions {
        std::string indent{ LEVEL_INDENT };
        bool enforce_equals{ false };
        bool normalize_end_tokens{ false };
        bool normalize_header_spacing{ false };
        bool normalize_statement_equals{ false };
        bool normalize_comments{ false };
        bool coalesce_blank_lines{ false };

        [[nodiscard]] bool operator==(const FormatOptions&) const = default;
    };

    /**
     * @brief Validates string lengths against legacy SAGE engine buffer limits,
     *        translating core BoundsError into IniParseError.
     * @throws IniParseError if bounds are exceeded.
     */
    inline void validate_sage_bounds(
        std::string_view name,
        std::string_view identifier = "",
        std::string_view class_token = ""
    ) {
        try {
            lotm::core::validate_sage_bounds(name, identifier, class_token);
        }
        catch (const lotm::core::BoundsError& err) {
            throw IniParseError(err.what());
        }
    }

    /**
     * @brief Checks case-insensitively whether a token matches the SAGE block closing keyword ("End").
     */
    [[nodiscard]] constexpr bool is_ini_end(std::string_view token) noexcept {
        return lotm::core::iequals_ascii(token, "end");
    }

    /**
     * @brief Represents a standalone or block-internal comment.
     */
    struct CommentNode {
        std::string text{};

        [[nodiscard]] bool operator==(const CommentNode&) const = default;
    };

    /**
     * @brief Represents a standard property assignment or value line.
     */
    struct StatementNode {
        std::string text{};
        std::string comment{};

        [[nodiscard]] bool operator==(const StatementNode&) const = default;
    };

    /**
     * @brief Represents a #include preprocessor directive.
     */
    struct IncludeNode {
        std::string raw_path{};
        std::string comment{};

        /**
         * @brief Returns normalized path with surrounding whitespace/quotes stripped and forward slashes.
         */
        [[nodiscard]] std::string clean_path() const {
            constexpr std::string_view strip_chars = " \t\"'";
            std::string_view view{ raw_path };

            const auto first = view.find_first_not_of(strip_chars);
            if (first == std::string_view::npos) {
                return {};
            }
            const auto last = view.find_last_not_of(strip_chars);
            view = view.substr(first, last - first + 1);

            std::string normalized{ view };
            std::ranges::replace(normalized, '\\', '/');
            return normalized;
        }

        [[nodiscard]] bool operator==(const IncludeNode&) const = default;
    };

    /**
     * @brief Represents a #define preprocessor macro directive.
     */
    struct DefineNode {
        std::string text{};
        std::string comment{};

        [[nodiscard]] bool operator==(const DefineNode&) const = default;
    };

    /**
     * @brief Represents an opaque embedded script block (BeginScript ... EndScript).
     */
    struct ScriptNode {
        std::string name{ "BeginScript" };
        std::string identifier{};
        std::string comment{};
        std::string header_comment{};
        std::string end_token{ "EndScript" };
        std::string end_comment{};
        std::vector<std::string> content{};

        ScriptNode() = default;

        explicit ScriptNode(
            std::string n,
            std::string ident = "",
            std::string cmt = "",
            std::string hdr_cmt = "",
            std::string end_tok = "EndScript",
            std::string end_cmt = "",
            std::vector<std::string> cont = {}
        )
            : name(std::move(n)),
            identifier(std::move(ident)),
            comment(std::move(cmt)),
            header_comment(std::move(hdr_cmt)),
            end_token(std::move(end_tok)),
            end_comment(std::move(end_cmt)),
            content(std::move(cont)) {
            validate_sage_bounds(name, identifier);
        }

        [[nodiscard]] std::string print(
            int level = 0,
            std::string_view file_type = ".ini",
            const FormatOptions& options = {}
        ) const;

        [[nodiscard]] bool operator==(const ScriptNode&) const = default;
    };

    struct ConstructLevel;

    /**
     * @brief Polymorphic value variant representing any node within an INI/INC hierarchy.
     */
    using AstNode = std::variant<
        CommentNode,
        StatementNode,
        IncludeNode,
        DefineNode,
        ScriptNode,
        ConstructLevel
    >;

    /**
     * @brief Represents an inner block or defined object within a parsed SAGE configuration file.
     */
    struct ConstructLevel : SequenceMixin<ConstructLevel, AstNode> {
        std::string _class;
        std::string name;
        std::string identifier;
        std::string comment;
        std::string header_comment;
        std::string end_token;
        std::string end_comment;
        std::string canonical_class{};
        bool missing_equals{ false };
        StableVector<AstNode> items;

        ConstructLevel();
        explicit ConstructLevel(
            std::string cls,
            std::string blk_name = {},
            std::string ident = {},
            std::string cmt = {},
            std::string hdr_cmt = {},
            std::string end_tok = {},
            std::string end_cmt = {},
            std::string canon_cls = {},
            bool no_eq = false
        );
        ~ConstructLevel();

        ConstructLevel(const ConstructLevel&);
        ConstructLevel& operator=(const ConstructLevel&);
        ConstructLevel(ConstructLevel&&) noexcept;
        ConstructLevel& operator=(ConstructLevel&&) noexcept;

        [[nodiscard]] ConstructLevel* find_block(
            std::string_view block_class,
            std::optional<std::string_view> block_name = std::nullopt,
            std::optional<std::string_view> block_identifier = std::nullopt,
            bool recursive = false
        );

        [[nodiscard]] const ConstructLevel* find_block(
            std::string_view block_class,
            std::optional<std::string_view> block_name = std::nullopt,
            std::optional<std::string_view> block_identifier = std::nullopt,
            bool recursive = false
        ) const;

        [[nodiscard]] std::vector<ConstructLevel*> find_all(
            std::string_view block_class,
            std::optional<std::string_view> block_name = std::nullopt,
            std::optional<std::string_view> block_identifier = std::nullopt,
            bool recursive = false
        );

        [[nodiscard]] std::vector<const ConstructLevel*> find_all(
            std::string_view block_class,
            std::optional<std::string_view> block_name = std::nullopt,
            std::optional<std::string_view> block_identifier = std::nullopt,
            bool recursive = false
        ) const;

        [[nodiscard]] std::optional<std::string> get_value(std::string_view key) const;
        [[nodiscard]] std::vector<std::string> get_all_values(std::string_view key) const;
        void set_value(std::string_view key, std::string_view value);
        bool remove_value(std::string_view key, bool all_occurrences = false);
        bool remove_block(
            std::string_view block_class,
            std::optional<std::string_view> block_name = std::nullopt,
            std::optional<std::string_view> block_identifier = std::nullopt
        );

        [[nodiscard]] std::string print(
            int level = 0,
            std::string_view file_type = ".ini",
            const FormatOptions& options = {}
        ) const;

        [[nodiscard]] bool operator==(const ConstructLevel& other) const {
            return _class == other._class &&
                name == other.name &&
                identifier == other.identifier &&
                comment == other.comment &&
                header_comment == other.header_comment &&
                end_token == other.end_token &&
                end_comment == other.end_comment &&
                items == other.items;
        }
    };

    inline ConstructLevel::ConstructLevel() = default;

    inline ConstructLevel::ConstructLevel(
        std::string cls,
        std::string blk_name,
        std::string ident,
        std::string cmt,
        std::string hdr_cmt,
        std::string end_tok,
        std::string end_cmt,
        std::string canon_cls,
        bool no_eq
    )
        : _class(std::move(cls)),
        name(std::move(blk_name)),
        identifier(std::move(ident)),
        comment(std::move(cmt)),
        header_comment(std::move(hdr_cmt)),
        end_token(std::move(end_tok)),
        end_comment(std::move(end_cmt)),
        canonical_class(std::move(canon_cls)),
        missing_equals(no_eq) {
        validate_sage_bounds(name, identifier, _class);
    }

    inline ConstructLevel::~ConstructLevel() = default;
    inline ConstructLevel::ConstructLevel(const ConstructLevel&) = default;
    inline ConstructLevel& ConstructLevel::operator=(const ConstructLevel&) = default;
    inline ConstructLevel::ConstructLevel(ConstructLevel&&) noexcept = default;
    inline ConstructLevel& ConstructLevel::operator=(ConstructLevel&&) noexcept = default;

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
        std::string end_token{ "End" };
        std::string end_comment{};
        StableVector<StrChildNode> items{};

        StrEntry() = default;

        explicit StrEntry(
            std::string cat,
            std::string ident,
            std::string cmt = "",
            std::string hdr_cmt = "",
            std::string end_tok = "End",
            std::string end_cmt = "",
            StableVector<StrChildNode> itms = {}
        )
            : category(std::move(cat)),
            identifier(std::move(ident)),
            comment(std::move(cmt)),
            header_comment(std::move(hdr_cmt)),
            end_token(std::move(end_tok)),
            end_comment(std::move(end_cmt)),
            items(std::move(itms)) {
            validate_sage_bounds(category, identifier);
        }

        [[nodiscard]] std::optional<std::string> get_text() const;
        void set_text(std::string_view text);

        [[nodiscard]] std::string print(const FormatOptions& options = {}) const;

        [[nodiscard]] bool operator==(const StrEntry&) const = default;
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

        [[nodiscard]] std::optional<std::string> get_text(std::string_view key) const;
        void set_text(std::string_view key, std::string_view text);

        [[nodiscard]] StrEntry* find_entry(
            std::string_view category_or_key,
            std::optional<std::string_view> identifier = std::nullopt
        );

        [[nodiscard]] const StrEntry* find_entry(
            std::string_view category_or_key,
            std::optional<std::string_view> identifier = std::nullopt
        ) const;

        [[nodiscard]] std::vector<StrEntry*> find_all(
            std::string_view category,
            std::optional<std::string_view> identifier = std::nullopt
        );

        [[nodiscard]] std::vector<const StrEntry*> find_all(
            std::string_view category,
            std::optional<std::string_view> identifier = std::nullopt
        ) const;

        bool remove_entry(
            std::string_view category_or_key,
            std::optional<std::string_view> identifier = std::nullopt,
            bool all_occurrences = false
        );

        [[nodiscard]] std::string print(const FormatOptions& options = {}) const;

        [[nodiscard]] bool operator==(const StrDocument&) const = default;
    };

    /**
     * @brief Top-level item variant stored in ConstructFile (supports both INI/INC AST nodes and STR entries).
     */
    using RootItem = std::variant<AstNode, StrEntry>;

    /**
     * @brief Non-owning pointer variant referencing any serializable AST node without copying.
     */
    using SerializableNodeRef = std::variant<
        const CommentNode*,
        const StatementNode*,
        const IncludeNode*,
        const DefineNode*,
        const ScriptNode*,
        const ConstructLevel*,
        const StrEntry*
    >;

    /**
     * @brief Explicit stack frame used by the iterative AST serializer to avoid call-stack recursion.
     */
    struct SerializationFrame {
        SerializableNodeRef node;
        int level{ 0 };
        bool is_closing{ false };
    };

    /**
     * @brief Converts an AstNode reference into a non-owning SerializableNodeRef.
     */
    [[nodiscard]] inline SerializableNodeRef to_serializable_ref(const AstNode& node) noexcept {
        return std::visit([](const auto& concrete) -> SerializableNodeRef {
            return &concrete;
            }, node);
    }

    /**
     * @brief Converts a StrChildNode reference into a non-owning SerializableNodeRef.
     */
    [[nodiscard]] inline SerializableNodeRef to_serializable_ref(const StrChildNode& node) noexcept {
        return std::visit([](const auto& concrete) -> SerializableNodeRef {
            return &concrete;
            }, node);
    }

    /**
     * @brief Converts a StrDocEntry reference into a non-owning SerializableNodeRef.
     */
    [[nodiscard]] inline SerializableNodeRef to_serializable_ref(const StrDocEntry& node) noexcept {
        return std::visit([](const auto& concrete) -> SerializableNodeRef {
            return &concrete;
            }, node);
    }

    /**
     * @brief Converts a RootItem reference into a non-owning SerializableNodeRef.
     */
    [[nodiscard]] inline SerializableNodeRef to_serializable_ref(const RootItem& item) noexcept {
        return std::visit([](const auto& concrete) -> SerializableNodeRef {
            using T = std::decay_t<decltype(concrete)>;
            if constexpr (std::is_same_v<T, AstNode>) {
                return to_serializable_ref(concrete);
            }
            else {
                return &concrete;
            }
            }, item);
    }

} // namespace lotm::ini
