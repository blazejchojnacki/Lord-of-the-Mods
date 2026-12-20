/**
 * @file include/ini/parser.hpp
 * @brief Structural parser, iterative serializer, and chroot #include validator for SAGE .ini and .inc files.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <core/encoding.hpp>
#include <lua/dialect.hpp>
#include "ini/diagnostics.hpp"
#include "ini/lexer.hpp"
#include "ini/schema.hpp"
#include "ini/ast.hpp"

#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <initializer_list>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <variant>
#include <vector>

namespace lotm::ini {

    static_assert(
        MAX_DELIMITER_LEN == SAGE_MAX_BLOCK_NAME_LEN,
        "MAX_DELIMITER_LEN must stay synchronized with SAGE_MAX_BLOCK_NAME_LEN."
        );

    /**
     * @brief Iteratively serializes a sequence of non-owning node references without call-stack recursion.
     */
    [[nodiscard]] std::string serialize_iterative(
        std::span<const SerializableNodeRef> items,
        int start_level = 0,
        std::string_view file_type = ".ini",
        const IniFormatOptions& options = {},
        std::string_view source_name = "",
        std::vector<std::string>* warnings_out = nullptr
    );

    /**
     * @brief Recognizes the delimiter group and starting nesting depth of a SAGE .ini or .inc file.
     */
    [[nodiscard]] std::pair<std::optional<DelimiterGroup>, int> recognize_structure(
        std::string_view file_path,
        std::optional<std::string_view> file_content = std::nullopt
    );

    /**
     * @brief Validates and resolves a #include directive path strictly within the virtual root jail.
     *
     * @throws IniSecurityError If the resolved path escapes `virtual_root`.
     * @throws IniParseError If `virtual_root` is invalid or the include target does not exist.
     */
    [[nodiscard]] std::filesystem::path validate_include(
        const IncludeNode& node,
        const std::filesystem::path& current_file,
        const std::filesystem::path& virtual_root
    );

    /**
     * @brief Root AST representation of a fully parsed SAGE .ini or .inc configuration document.
     */
    class ConstructFile : public SequenceMixin<ConstructFile, AstNode> {
    public:
        std::string name{};
        std::string source_encoding{ "utf-8" };
        lotm::core::LineEnding source_line_ending{ lotm::core::LineEnding::Lf };
        bool has_bom{ false };
        bool has_trailing_newline{ true };
        std::vector<DelimiterGroup> delimiters{};
        std::optional<std::size_t> active_group{};
        int start_level{ 0 };
        bool strict{ false };
        std::optional<std::string> file_content{};

        StableVector<AstNode> items{};
        int current_level{ 0 };
        std::vector<std::string> errors{};
        std::vector<std::string> warnings{};

        ConstructFile() = default;

        explicit ConstructFile(
            std::string file_name,
            bool is_strict = false,
            std::optional<std::string> content = std::nullopt,
            std::optional<std::size_t> max_bytes = std::nullopt
        );

        explicit ConstructFile(
            std::string file_name,
            bool is_strict,
            std::span<const uint8_t> buffer,
            std::optional<std::size_t> max_bytes = std::nullopt
        );

        /**
         * @brief Returns a deep copy of this ConstructFile with clean transient parser state.
         */
        [[nodiscard]] ConstructFile clone() const {
            ConstructFile copy;
            copy.name = name;
            copy.source_encoding = source_encoding;
            copy.source_line_ending = source_line_ending;
            copy.has_bom = has_bom;
            copy.has_trailing_newline = has_trailing_newline;
            copy.delimiters = delimiters;
            copy.active_group = active_group;
            copy.start_level = start_level;
            copy.strict = strict;
            copy.file_content = file_content;
            copy.items = items;
            copy.current_level = current_level;
            copy.errors = errors;
            copy.warnings = warnings;
            return copy;
        }

        void construct(
            bool preserve_metadata = false,
            std::optional<std::size_t> max_bytes = std::nullopt
        );
        void construct_with_metadata(std::optional<std::size_t> max_bytes = std::nullopt);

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

        /**
         * @brief Validates whether moving `source_ptr` under `target_parent` (nullptr for file root)
         *        respects ownership, cycles, schema nesting, non-stackable optional wrappers,
         *        .inc start_level, ScriptNode depth, and MAX_INI_DEPTH.
         * @return `std::nullopt` if valid, or a human-readable rejection reason string.
         */
        [[nodiscard]] std::optional<std::string> validate_move(
            const void* source_ptr,
            const ConstructLevel* target_parent = nullptr,
            std::optional<std::size_t> target_index = std::nullopt
        ) const;

        [[nodiscard]] std::vector<IniDiagnostic> validate(
            bool validate_scripts = true,
            lotm::lua::LuaDialectId lua_dialect = lotm::lua::DEFAULT_LUA_DIALECT
        ) const;
        std::vector<IniDiagnostic> repair(bool unsafe = false);

        [[nodiscard]] std::string print(
            const IniFormatOptions& options = {},
            std::vector<std::string>* warnings_out = nullptr
        ) const;

        [[nodiscard]] lotm::core::EncodeResult to_bytes(
            const std::optional<IniFormatOptions>& options = std::nullopt,
            std::optional<std::string_view> encoding = std::nullopt,
            std::optional<lotm::core::LineEnding> line_ending = std::nullopt,
            bool strict_encoding = true,
            bool preserve_trailing_newline = true,
            std::vector<std::string>* warnings_out = nullptr
        ) const;

        [[nodiscard]] bool operator==(const ConstructFile& other) const noexcept {
            return name == other.name &&
                items == other.items;
        }

    private:
        using ContextPtr = std::variant<ConstructFile*, ConstructLevel*, ScriptNode*>;

        struct ContextFrame {
            ContextPtr node;
            std::size_t schema_level{ 0 };
        };

        std::vector<ContextFrame> context_stack_{};
        bool user_supplied_delimiters_{ false };

        struct PendingComment {
            std::string text{};
            std::size_t start_line{ 0 };
            std::size_t end_line{ 0 };

            [[nodiscard]] bool empty() const noexcept { return text.empty(); }
            void append(std::string_view line_comment, std::size_t line_num) {
                if (text.empty()) {
                    start_line = line_num;
                }
                else {
                    text.push_back('\n');
                }
                text.append(line_comment);
                end_line = line_num;
            }
            void clear() noexcept {
                text.clear();
                start_line = 0;
                end_line = 0;
            }
        };

        void construct_from_utf8_view(
            std::string_view content_view,
            bool preserve_metadata = false,
            const lotm::core::SourceTextMetadata& source_meta = {}
        );
        void append_to_active_context(AstNode node);
        void flush_pending_comment(PendingComment& pending_comment);

        template <typename NodeT>
        NodeT* push_context_node(NodeT&& node, std::size_t next_schema_level, PendingComment& pending_comment);

        void parse_line(std::string_view raw_line, std::size_t line_num, LexedLine& lex_scratch, PendingComment& pending_comment);
        void handle_empty_line(std::string_view raw_line, PendingComment& pending_comment);
        [[nodiscard]] bool handle_block_start(
            const LexedLine& lexed,
            std::size_t line_num,
            PendingComment& pending_comment
        );
        [[nodiscard]] bool handle_block_end(
            std::span<const std::string_view> words,
            std::size_t line_num,
            std::string_view raw_line,
            std::string_view inline_comment
        );
        [[nodiscard]] bool handle_directives(
            std::span<const std::string_view> words,
            std::span<const std::string_view> words_signs,
            std::string_view inline_comment,
            std::size_t line_num
        );
        void handle_statement(
            std::span<const std::string_view> words_signs,
            std::string_view inline_comment,
            std::size_t line_num
        );
    };

    /**
     * @brief Loads and normalizes a structured (.ini, .inc) or raw (.txt) file.
     */
    [[nodiscard]] std::pair<std::string, std::vector<DelimiterGroup>> load_file(
        std::string_view full_path
    );

    /**
     * @brief Parses a file in non-strict mode and returns any delimiter or level mismatch errors.
     */
    [[nodiscard]] std::vector<std::string> scan_file_for_errors(std::string_view file_path);

} // namespace lotm::ini
