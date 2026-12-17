/**
 * @file include/ini/ast.hpp
 * @brief AST node definitions, variants, formatting options, and iterative serialization frame structures for lotm::ini.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include "ini/exceptions.hpp"
#include "ini/schema_rules.hpp"

#include <lua/options.hpp>

#include <core/exceptions.hpp>
#include <core/sage_limits.hpp>
#include <core/stable_vector.hpp>
#include <core/string_utils.hpp>
#include <core/text_utils.hpp>

#include <algorithm>
#include <cstddef>
#include <initializer_list>
#include <optional>
#include <span>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>
#include <variant>
#include <vector>

namespace lotm::ini {

    using lotm::core::StableVector;
    using lotm::core::SequenceMixin;

    inline constexpr std::string_view LEVEL_INDENT = "    ";
    inline constexpr std::string_view DEFAULT_END = "End";
    inline constexpr std::size_t MAX_INI_DEPTH = 16;
    inline constexpr std::size_t MAX_INI_FILE_SIZE = lotm::core::MAX_TEXT_FILE_SIZE;

    using lotm::core::SAGE_MAX_BLOCK_NAME_LEN;
    using lotm::core::SAGE_MAX_IDENTIFIER_LEN;

    /**
     * @brief Configurable serialization rules for INI/INC AST printing and formatting.
     *
     * Default values guarantee 100% lossless roundtrip output matching original tokens.
     */
    struct IniFormatOptions {
        std::string indent{ LEVEL_INDENT };
        bool enforce_equals{ false };
        bool normalize_end_tokens{ false };
        bool normalize_header_spacing{ false };
        bool normalize_statement_equals{ false };
        bool normalize_comments{ false };
        bool coalesce_blank_lines{ false };
        bool format_scripts{ false };
        std::optional<lotm::lua::LuaFormatOptions> lua_options{ std::nullopt };
        bool preserve_trailing_newline{ false };

        /**
         * @brief Returns a preset enabling all INI/INC style normalization rules,
         *        including embedded BeginScript Lua formatting.
         */
        [[nodiscard]] static IniFormatOptions canonical(
            std::string indent_unit = std::string{ LEVEL_INDENT }
        ) {
            return IniFormatOptions{
                std::move(indent_unit),
                true,
                true,
                true,
                true,
                true,
                true,
                true,
                std::nullopt,
                false
            };
        }

        [[nodiscard]] bool operator==(const IniFormatOptions&) const = default;
    };

    /**
     * @brief Validates string lengths against legacy SAGE engine buffer limits,
     *        translating core BoundsError into IniSecurityError.
     * @throws IniSecurityError if bounds are exceeded.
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
            throw IniSecurityError(err.what());
        }
    }

    /**
     * @brief Checks ConstructLevel header fields against legacy 32-bit SAGE buffer limits without throwing.
     * @return An error message string if bounds are exceeded, or `std::nullopt` when valid.
     */
    [[nodiscard]] inline std::optional<std::string> check_construct_level_bounds_error(
        std::string_view property,
        std::string_view delimiter,
        std::span<const std::string> args
    ) {
        if (property.size() > SAGE_MAX_BLOCK_NAME_LEN) {
            return "Security abort: Block property length (" + std::to_string(property.size()) +
                ") exceeds SAGE engine limit (" + std::to_string(SAGE_MAX_BLOCK_NAME_LEN) + ")";
        }
        if (delimiter.size() > SAGE_MAX_BLOCK_NAME_LEN) {
            return "Security abort: Block delimiter length (" + std::to_string(delimiter.size()) +
                ") exceeds SAGE engine limit (" + std::to_string(SAGE_MAX_BLOCK_NAME_LEN) + ")";
        }
        if (property.empty() && !args.empty() && args[0].size() > SAGE_MAX_BLOCK_NAME_LEN) {
            return "Security abort: Block name length (" + std::to_string(args[0].size()) +
                ") exceeds SAGE engine limit (" + std::to_string(SAGE_MAX_BLOCK_NAME_LEN) + ")";
        }

        std::size_t joined_len = 0;
        for (std::size_t i = 0; i < args.size(); ++i) {
            if (args[i].size() > SAGE_MAX_IDENTIFIER_LEN) {
                return "Security abort: Block argument length (" + std::to_string(args[i].size()) +
                    ") exceeds SAGE engine limit (" + std::to_string(SAGE_MAX_IDENTIFIER_LEN) + ")";
            }
            if (i > 0) {
                ++joined_len;
            }
            joined_len += args[i].size();
            if (joined_len > SAGE_MAX_IDENTIFIER_LEN) {
                return "Security abort: Joined block arguments length (" + std::to_string(joined_len) +
                    ") exceeds SAGE engine limit (" + std::to_string(SAGE_MAX_IDENTIFIER_LEN) + ")";
            }
        }
        return std::nullopt;
    }

    /**
     * @brief Validates ConstructLevel header fields against legacy 32-bit SAGE buffer limits.
     * @throws IniSecurityError if property, delimiter, or header arguments exceed SAGE limits.
     */
    inline void validate_construct_level_bounds(
        std::string_view property,
        std::string_view delimiter,
        std::span<const std::string> args
    ) {
        if (const auto err = check_construct_level_bounds_error(property, delimiter, args)) {
            throw IniSecurityError(*err);
        }
    }

    /**
     * @brief Checks ScriptNode header fields against legacy 32-bit SAGE buffer limits without throwing.
     * @return An error message string if bounds are exceeded, or `std::nullopt` when valid.
     */
    [[nodiscard]] inline std::optional<std::string> check_script_bounds_error(
        std::string_view name,
        std::string_view identifier
    ) {
        if (name.size() <= SAGE_MAX_BLOCK_NAME_LEN && identifier.size() <= SAGE_MAX_IDENTIFIER_LEN) {
            return std::nullopt;
        }
        try {
            validate_sage_bounds(name, identifier);
        }
        catch (const IniSecurityError& err) {
            return std::string{ err.what() };
        }
        return std::nullopt;
    }

    /**
     * @brief Checks case-insensitively whether a token matches the SAGE block closing keyword ("End").
     */
    [[nodiscard]] constexpr bool is_ini_end(std::string_view token) noexcept {
        return lotm::core::is_end_keyword(token);
    }

    namespace detail {

        struct ParsedStatementView {
            std::string_view key{};
            std::string_view value{};
            std::size_t key_start{ 0 };
            std::size_t key_end{ 0 };
            std::size_t eq_pos{ std::string_view::npos };
            std::size_t value_start{ std::string_view::npos };
        };

        /**
         * @brief Zero-copy parser splitting a statement line into key, optional '=', and value slices.
         */
        [[nodiscard]] constexpr std::optional<ParsedStatementView> parse_statement_key_value(
            std::string_view text
        ) noexcept {
            std::size_t pos = 0;
            const std::size_t len = text.size();
            while (pos < len && lotm::core::is_ascii_space(text[pos])) {
                ++pos;
            }
            if (pos >= len) {
                return std::nullopt;
            }

            std::size_t k_end = pos;
            while (k_end < len && !lotm::core::is_ascii_space(text[k_end]) && text[k_end] != '=') {
                ++k_end;
            }

            ParsedStatementView parsed;
            parsed.key = text.substr(pos, k_end - pos);
            parsed.key_start = pos;
            parsed.key_end = k_end;

            std::size_t sep_pos = k_end;
            while (sep_pos < len && lotm::core::is_ascii_space(text[sep_pos])) {
                ++sep_pos;
            }

            if (sep_pos < len && text[sep_pos] == '=') {
                parsed.eq_pos = sep_pos;
                std::size_t v_start = sep_pos + 1;
                while (v_start < len && lotm::core::is_ascii_space(text[v_start])) {
                    ++v_start;
                }
                parsed.value_start = v_start;
                parsed.value = lotm::core::rstrip_view(text.substr(v_start));
            }
            else if (sep_pos < len) {
                parsed.value_start = sep_pos;
                parsed.value = lotm::core::rstrip_view(text.substr(sep_pos));
            }
            else {
                parsed.value_start = len;
                parsed.value = std::string_view{};
            }

            return parsed;
        }

    } // namespace detail

    /**
     * @brief Represents a standalone or block-internal comment.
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
     * @brief Represents a standard property assignment or value line.
     */
    struct StatementNode {
        std::string text{};
        std::string comment{};
        std::size_t source_line{ 0 };

        [[nodiscard]] StatementNode clone() const { return *this; }

        /**
         * @brief Mutates key and value in-place while preserving separator style when `has_equals` is omitted.
         * @throws std::invalid_argument If `key` is empty, contains whitespace/`=`/newlines, or `value` contains newlines.
         * @throws IniSecurityError If `key` exceeds SAGE_MAX_IDENTIFIER_LEN.
         */
        void set_key_value(
            std::string_view key,
            std::string_view value,
            std::optional<bool> has_equals = std::nullopt
        );

        [[nodiscard]] std::string_view key() const noexcept {
            if (const auto parsed = detail::parse_statement_key_value(text)) {
                return parsed->key;
            }
            return {};
        }

        [[nodiscard]] std::string_view value() const noexcept {
            if (const auto parsed = detail::parse_statement_key_value(text)) {
                return parsed->value;
            }
            return {};
        }

        [[nodiscard]] bool has_equals() const noexcept {
            if (const auto parsed = detail::parse_statement_key_value(text)) {
                return parsed->eq_pos != std::string_view::npos;
            }
            return false;
        }

        [[nodiscard]] bool operator==(const StatementNode& other) const noexcept {
            return text == other.text && comment == other.comment;
        }
    };

    /**
     * @brief Represents a #include preprocessor directive.
     */
    struct IncludeNode {
        std::string raw_path{};
        std::string comment{};
        std::size_t source_line{ 0 };

        [[nodiscard]] IncludeNode clone() const { return *this; }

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

        [[nodiscard]] bool operator==(const IncludeNode& other) const noexcept {
            return raw_path == other.raw_path && comment == other.comment;
        }
    };

    /**
     * @brief Represents a #define preprocessor macro directive.
     */
    struct DefineNode {
        std::string text{};
        std::string comment{};
        std::size_t source_line{ 0 };

        [[nodiscard]] DefineNode clone() const { return *this; }

        [[nodiscard]] bool operator==(const DefineNode& other) const noexcept {
            return text == other.text && comment == other.comment;
        }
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
        std::size_t source_line{ 0 };
        std::size_t source_end_line{ 0 };

        ScriptNode() = default;

        explicit ScriptNode(
            std::string n,
            std::string ident = "",
            std::string cmt = "",
            std::string hdr_cmt = "",
            std::string end_tok = "EndScript",
            std::string end_cmt = "",
            std::vector<std::string> cont = {},
            std::size_t src_line = 0,
            std::size_t src_end_line = 0
        )
            : name(std::move(n)),
            identifier(std::move(ident)),
            comment(std::move(cmt)),
            header_comment(std::move(hdr_cmt)),
            end_token(std::move(end_tok)),
            end_comment(std::move(end_cmt)),
            content(std::move(cont)),
            source_line(src_line),
            source_end_line(src_end_line) {
            validate_sage_bounds(name, identifier);
        }

        [[nodiscard]] ScriptNode clone() const { return *this; }

        /**
         * @brief Atomically validates 32-bit SAGE bounds and updates one or more ScriptNode fields in-place.
         * @throws IniSecurityError If the resulting name or identifier exceeds SAGE bounds (no fields modified).
         */
        void update(
            std::optional<std::string> new_name = std::nullopt,
            std::optional<std::string> new_identifier = std::nullopt,
            std::optional<std::string> new_comment = std::nullopt,
            std::optional<std::string> new_header_comment = std::nullopt,
            std::optional<std::string> new_end_token = std::nullopt,
            std::optional<std::string> new_end_comment = std::nullopt,
            std::optional<std::vector<std::string>> new_content = std::nullopt
        );

        [[nodiscard]] std::string print(
            int level = 0,
            std::string_view file_type = ".ini",
            const IniFormatOptions& options = {},
            std::string_view source_name = "",
            std::vector<std::string>* warnings_out = nullptr
        ) const;

        [[nodiscard]] bool operator==(const ScriptNode& other) const noexcept {
            return name == other.name &&
                identifier == other.identifier &&
                comment == other.comment &&
                header_comment == other.header_comment &&
                end_token == other.end_token &&
                end_comment == other.end_comment &&
                content == other.content;
        }
    };

    class ConstructFile;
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
        std::string property{};
        std::string delimiter{};
        bool has_equals{ false };
        std::vector<std::string> args{};
        std::string comment{};
        std::string header_comment{};
        std::string end_token{};
        std::string end_comment{};
        bool expects_equals{ false };
        Arity expected_arity{ Arity::Any };
        std::size_t source_line{ 0 };
        std::size_t source_end_line{ 0 };
        StableVector<AstNode> items{};

        ConstructLevel();
        explicit ConstructLevel(
            std::string delim,
            std::vector<std::string> block_args = {},
            std::string prop = {},
            bool eq = false,
            std::string cmt = {},
            std::string hdr_cmt = {},
            std::string end_tok = {},
            std::string end_cmt = {},
            bool exp_eq = false,
            Arity exp_arity = Arity::Any,
            std::size_t src_line = 0,
            std::size_t src_end_line = 0
        );
        ~ConstructLevel();

        ConstructLevel(const ConstructLevel&);
        ConstructLevel& operator=(const ConstructLevel&);
        ConstructLevel(ConstructLevel&&) noexcept;
        ConstructLevel& operator=(ConstructLevel&&) noexcept;

        [[nodiscard]] ConstructLevel clone() const { return *this; }

        /**
         * @brief Atomically validates 32-bit SAGE bounds and updates one or more ConstructLevel fields in-place.
         * @throws IniSecurityError If the resulting property, delimiter, or args exceed SAGE bounds (no fields modified).
         */
        void update(
            std::optional<std::string> new_delimiter = std::nullopt,
            std::optional<std::vector<std::string>> new_args = std::nullopt,
            std::optional<std::string> new_property = std::nullopt,
            std::optional<bool> new_has_equals = std::nullopt,
            std::optional<std::string> new_comment = std::nullopt,
            std::optional<std::string> new_header_comment = std::nullopt,
            std::optional<std::string> new_end_token = std::nullopt,
            std::optional<std::string> new_end_comment = std::nullopt,
            std::optional<bool> new_expects_equals = std::nullopt,
            std::optional<Arity> new_expected_arity = std::nullopt
        );

        [[nodiscard]] ConstructLevel* find_block(
            std::string_view target_delimiter,
            std::span<const std::string_view> args_patterns = {},
            std::optional<std::string_view> target_property = std::nullopt,
            bool recursive = false
        );

        [[nodiscard]] const ConstructLevel* find_block(
            std::string_view target_delimiter,
            std::span<const std::string_view> args_patterns = {},
            std::optional<std::string_view> target_property = std::nullopt,
            bool recursive = false
        ) const;

        [[nodiscard]] ConstructLevel* find_block(
            std::string_view target_delimiter,
            std::initializer_list<std::string_view> args_patterns,
            std::optional<std::string_view> target_property = std::nullopt,
            bool recursive = false
        ) {
            return find_block(
                target_delimiter,
                std::span<const std::string_view>{ args_patterns.begin(), args_patterns.size() },
                target_property,
                recursive
            );
        }

        [[nodiscard]] const ConstructLevel* find_block(
            std::string_view target_delimiter,
            std::initializer_list<std::string_view> args_patterns,
            std::optional<std::string_view> target_property = std::nullopt,
            bool recursive = false
        ) const {
            return find_block(
                target_delimiter,
                std::span<const std::string_view>{ args_patterns.begin(), args_patterns.size() },
                target_property,
                recursive
            );
        }

        [[nodiscard]] std::vector<ConstructLevel*> find_all(
            std::string_view target_delimiter,
            std::span<const std::string_view> args_patterns = {},
            std::optional<std::string_view> target_property = std::nullopt,
            bool recursive = false
        );

        [[nodiscard]] std::vector<const ConstructLevel*> find_all(
            std::string_view target_delimiter,
            std::span<const std::string_view> args_patterns = {},
            std::optional<std::string_view> target_property = std::nullopt,
            bool recursive = false
        ) const;

        [[nodiscard]] std::vector<ConstructLevel*> find_all(
            std::string_view target_delimiter,
            std::initializer_list<std::string_view> args_patterns,
            std::optional<std::string_view> target_property = std::nullopt,
            bool recursive = false
        ) {
            return find_all(
                target_delimiter,
                std::span<const std::string_view>{ args_patterns.begin(), args_patterns.size() },
                target_property,
                recursive
            );
        }

        [[nodiscard]] std::vector<const ConstructLevel*> find_all(
            std::string_view target_delimiter,
            std::initializer_list<std::string_view> args_patterns,
            std::optional<std::string_view> target_property = std::nullopt,
            bool recursive = false
        ) const {
            return find_all(
                target_delimiter,
                std::span<const std::string_view>{ args_patterns.begin(), args_patterns.size() },
                target_property,
                recursive
            );
        }

        [[nodiscard]] std::optional<std::string> get_value(std::string_view key) const;
        [[nodiscard]] std::vector<std::string> get_all_values(std::string_view key) const;
        void set_value(std::string_view key, std::string_view value);
        bool remove_value(std::string_view key, bool all_occurrences = false);

        bool remove(const CommentNode& target);
        bool remove(const StatementNode& target);
        bool remove(const IncludeNode& target);
        bool remove(const DefineNode& target);
        bool remove(const ScriptNode& target);
        bool remove(const ConstructLevel& target);
        std::size_t remove(std::span<const ConstructLevel* const> targets);
        std::size_t remove_by_ptrs(std::span<const void* const> targets);

        bool move_to(const void* node_ptr, ConstructFile& destination, std::size_t index);
        bool move_to(const void* node_ptr, ConstructLevel& destination, std::size_t index);

        [[nodiscard]] std::string print(
            int level = 0,
            std::string_view file_type = ".ini",
            const IniFormatOptions& options = {},
            std::string_view source_name = "",
            std::vector<std::string>* warnings_out = nullptr
        ) const;

        [[nodiscard]] bool operator==(const ConstructLevel& other) const {
            return property == other.property &&
                delimiter == other.delimiter &&
                has_equals == other.has_equals &&
                args == other.args &&
                comment == other.comment &&
                header_comment == other.header_comment &&
                end_token == other.end_token &&
                end_comment == other.end_comment &&
                items == other.items;
        }
    };

    inline ConstructLevel::ConstructLevel() = default;

    inline ConstructLevel::ConstructLevel(
        std::string delim,
        std::vector<std::string> block_args,
        std::string prop,
        bool eq,
        std::string cmt,
        std::string hdr_cmt,
        std::string end_tok,
        std::string end_cmt,
        bool exp_eq,
        Arity exp_arity,
        std::size_t src_line,
        std::size_t src_end_line
    )
        : property(std::move(prop)),
        delimiter(std::move(delim)),
        has_equals(eq),
        args(std::move(block_args)),
        comment(std::move(cmt)),
        header_comment(std::move(hdr_cmt)),
        end_token(std::move(end_tok)),
        end_comment(std::move(end_cmt)),
        expects_equals(exp_eq),
        expected_arity(exp_arity),
        source_line(src_line),
        source_end_line(src_end_line) {
        validate_construct_level_bounds(property, delimiter, args);
    }

    inline ConstructLevel::~ConstructLevel() = default;
    inline ConstructLevel::ConstructLevel(const ConstructLevel&) = default;
    inline ConstructLevel& ConstructLevel::operator=(const ConstructLevel&) = default;
    inline ConstructLevel::ConstructLevel(ConstructLevel&&) noexcept = default;
    inline ConstructLevel& ConstructLevel::operator=(ConstructLevel&&) noexcept = default;

    /**
     * @brief Non-owning pointer variant referencing any serializable INI/INC AST node without copying.
     */
    using SerializableNodeRef = std::variant<
        const CommentNode*,
        const StatementNode*,
        const IncludeNode*,
        const DefineNode*,
        const ScriptNode*,
        const ConstructLevel*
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

} // namespace lotm::ini
