/**
 * @file src/ini/diagnostics.cpp
 * @brief Iterative post-mutation AST validator for SAGE .ini and .inc documents.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include "validation_rules.hpp"
#include "ini/parser.hpp"
#include <lua/ast.hpp>

#include <algorithm>
#include <cstddef>
#include <optional>
#include <string>
#include <variant>
#include <vector>

namespace lotm::ini {

    namespace {

        struct ValidationFrame {
            const AstNode* node{ nullptr };
            int depth{ 0 };
            bool is_root{ false };
            const DelimiterGroup* group{ nullptr };
            std::optional<std::size_t> parent_schema_idx{};
        };

    } // namespace

    std::vector<IniDiagnostic> ConstructFile::validate(
        bool validate_scripts,
        lotm::lua::LuaDialectId lua_dialect
    ) const {
        std::vector<IniDiagnostic> diagnostics;
        const int base_depth = std::clamp(start_level, 0, static_cast<int>(MAX_INI_DEPTH));

        std::vector<ValidationFrame> stack;
        stack.reserve(items.size() + 8);
        for (std::size_t i = items.size(); i > 0; --i) {
            stack.push_back(ValidationFrame{
                &items[i - 1],
                base_depth,
                true,
                nullptr,
                std::nullopt
                });
        }

        while (!stack.empty()) {
            const ValidationFrame frame = stack.back();
            stack.pop_back();

            std::visit([&](const auto& node) {
                using NodeT = std::decay_t<decltype(node)>;

                if constexpr (std::is_same_v<NodeT, StatementNode>) {
                    if (detail::is_stray_end_statement(node)) {
                        diagnostics.push_back(IniDiagnostic{
                            "Stray closing keyword '" + node.text + "'" +
                                detail::format_location_suffix(name, node.source_line),
                            DiagnosticSeverity::Error,
                            node.source_line,
                            1,
                            std::string{ DIAG_STRAY_END }
                            });
                    }
                }
                else if constexpr (std::is_same_v<NodeT, ScriptNode>) {
                    if (node.end_token.empty()) {
                        diagnostics.push_back(IniDiagnostic{
                            "Unclosed BeginScript block" +
                                detail::format_location_suffix(name, node.source_line),
                            DiagnosticSeverity::Error,
                            node.source_line,
                            1,
                            std::string{ DIAG_UNCLOSED_BLOCK }
                            });
                    }
                    if (detail::is_depth_exceeded(frame.depth)) {
                        diagnostics.push_back(IniDiagnostic{
                            detail::format_depth_exceeded_error(name),
                            DiagnosticSeverity::Error,
                            node.source_line,
                            1,
                            std::string{ DIAG_DEPTH_EXCEEDED }
                            });
                    }
                    if (const auto bounds_err = check_script_bounds_error(node.name, node.identifier)) {
                        diagnostics.push_back(IniDiagnostic{
                            *bounds_err,
                            DiagnosticSeverity::Error,
                            node.source_line,
                            1,
                            std::string{ DIAG_BOUNDS_EXCEEDED }
                            });
                    }
                    if (validate_scripts && !node.content.empty()) {
                        std::size_t total_bytes = 0;
                        bool exceeds_limit = false;
                        for (const std::string& line : node.content) {
                            if (line.size() > lotm::lua::MAX_LUA_SCRIPT_SIZE - total_bytes) {
                                exceeds_limit = true;
                                break;
                            }
                            total_bytes += line.size();
                            if (1 > lotm::lua::MAX_LUA_SCRIPT_SIZE - total_bytes) {
                                exceeds_limit = true;
                                break;
                            }
                            ++total_bytes;
                        }
                        if (exceeds_limit) {
                            const std::size_t file_line = (node.source_line > 0) ? (node.source_line + 1) : 1;
                            std::string msg;
                            if (!name.empty()) {
                                msg.append(name);
                                msg.push_back(' ');
                            }
                            msg.append("(BeginScript line 1): Security abort: Lua script size exceeds maximum limit (");
                            msg.append(std::to_string(lotm::lua::MAX_LUA_SCRIPT_SIZE));
                            msg.append(" bytes)");
                            diagnostics.push_back(IniDiagnostic{
                                std::move(msg),
                                DiagnosticSeverity::Error,
                                file_line,
                                1,
                                std::string{ DIAG_LUA_PREFIX } + std::string{ lotm::lua::DIAG_SIZE_EXCEEDED }
                                });
                        }
                        else {
                            std::string script_source;
                            script_source.reserve(total_bytes);
                            for (const std::string& line : node.content) {
                                script_source.append(line);
                                script_source.push_back('\n');
                            }
                            const auto lua_diags = lotm::lua::validate_lua(script_source, true, lua_dialect);
                            for (const auto& ld : lua_diags) {
                                const DiagnosticSeverity mapped_sev =
                                    (ld.severity == lotm::lua::DiagnosticSeverity::Error)
                                    ? DiagnosticSeverity::Error
                                    : DiagnosticSeverity::Warning;
                                const std::size_t file_line = (node.source_line > 0)
                                    ? (node.source_line + ld.line)
                                    : ld.line;
                                std::string msg;
                                if (!name.empty()) {
                                    msg.append(name);
                                    msg.push_back(' ');
                                }
                                msg.append("(BeginScript line ");
                                msg.append(std::to_string(ld.line));
                                msg.append("): ");
                                msg.append(ld.message);
                                diagnostics.push_back(IniDiagnostic{
                                    std::move(msg),
                                    mapped_sev,
                                    file_line,
                                    ld.column,
                                    std::string{ DIAG_LUA_PREFIX } + ld.code
                                    });
                            }
                        }
                    }
                }
                else if constexpr (std::is_same_v<NodeT, ConstructLevel>) {
                    if (node.end_token.empty()) {
                        diagnostics.push_back(IniDiagnostic{
                            "Unclosed '" + node.delimiter + "' block" +
                                detail::format_location_suffix(name, node.source_line),
                            DiagnosticSeverity::Error,
                            node.source_line,
                            1,
                            std::string{ DIAG_UNCLOSED_BLOCK }
                            });
                    }
                    if (detail::is_depth_exceeded(frame.depth)) {
                        diagnostics.push_back(IniDiagnostic{
                            detail::format_depth_exceeded_error(name),
                            DiagnosticSeverity::Error,
                            node.source_line,
                            1,
                            std::string{ DIAG_DEPTH_EXCEEDED }
                            });
                    }
                    if (const auto bounds_err = check_construct_level_bounds_error(
                        node.property, node.delimiter, node.args
                    )) {
                        diagnostics.push_back(IniDiagnostic{
                            *bounds_err,
                            DiagnosticSeverity::Error,
                            node.source_line,
                            1,
                            std::string{ DIAG_BOUNDS_EXCEEDED }
                            });
                    }

                    const DelimiterGroup* matched_group = nullptr;
                    std::optional<std::size_t> matched_schema_idx = std::nullopt;

                    if (!delimiters.empty()) {
                        const DelimiterKind required_kind = node.property.empty()
                            ? DelimiterKind::ConstructClass
                            : DelimiterKind::StructuredValue;

                        if (frame.is_root) {
                            for (const auto& candidate : delimiters) {
                                const std::size_t root_idx = candidate.first_schema_index_for_depth(base_depth);
                                if (const auto hit = candidate.match_level_with_fallthrough(
                                    root_idx, node.delimiter, required_kind
                                )) {
                                    matched_group = &candidate;
                                    matched_schema_idx = *hit;
                                    break;
                                }
                            }
                            if (matched_group == nullptr) {
                                diagnostics.push_back(IniDiagnostic{
                                    "Invalid root block '" + node.delimiter + "' for active schema(s)" +
                                        detail::format_location_suffix(name, node.source_line),
                                    DiagnosticSeverity::Error,
                                    node.source_line,
                                    1,
                                    std::string{ DIAG_INVALID_NESTING }
                                    });
                            }
                        }
                        else if (frame.group != nullptr && frame.parent_schema_idx.has_value()) {
                            if (const auto hit = frame.group->match_level_with_fallthrough(
                                *frame.parent_schema_idx + 1, node.delimiter, required_kind
                            )) {
                                matched_group = frame.group;
                                matched_schema_idx = *hit;
                            }
                            else {
                                const std::string_view schema_label = frame.group->name().empty()
                                    ? std::string_view{ "<custom>" }
                                : frame.group->name();
                                diagnostics.push_back(IniDiagnostic{
                                    "Invalid nested block '" + node.delimiter + "' inside schema '" +
                                        std::string{ schema_label } + "'" +
                                        detail::format_location_suffix(name, node.source_line),
                                    DiagnosticSeverity::Error,
                                    node.source_line,
                                    1,
                                    std::string{ DIAG_INVALID_NESTING }
                                    });
                            }
                        }
                    }

                    const detail::EqualsIssue eq_issue = detail::check_equals_issue(
                        node.property,
                        node.expects_equals,
                        node.has_equals,
                        node.args.size()
                    );
                    if (eq_issue == detail::EqualsIssue::Missing) {
                        diagnostics.push_back(IniDiagnostic{
                            detail::format_equals_warning(
                                eq_issue, node.property, node.delimiter, name, node.source_line
                            ),
                            DiagnosticSeverity::Warning,
                            node.source_line,
                            1,
                            std::string{ DIAG_MISSING_EQUALS }
                            });
                    }
                    else if (eq_issue == detail::EqualsIssue::Unexpected) {
                        diagnostics.push_back(IniDiagnostic{
                            detail::format_equals_warning(
                                eq_issue, node.property, node.delimiter, name, node.source_line
                            ),
                            DiagnosticSeverity::Warning,
                            node.source_line,
                            1,
                            std::string{ DIAG_UNEXPECTED_EQUALS }
                            });
                    }

                    if (!matches_arity(node.expected_arity, node.args.size())) {
                        diagnostics.push_back(IniDiagnostic{
                            detail::format_arity_warning(
                                node.delimiter, node.expected_arity, node.args.size(), name, node.source_line
                            ),
                            DiagnosticSeverity::Warning,
                            node.source_line,
                            1,
                            std::string{ DIAG_ARITY_MISMATCH }
                            });
                    }

                    for (std::size_t i = node.items.size(); i > 0; --i) {
                        stack.push_back(ValidationFrame{
                            &node.items[i - 1],
                            frame.depth + 1,
                            false,
                            matched_group,
                            matched_schema_idx
                            });
                    }
                }
                }, *frame.node);
        }

        return diagnostics;
    }

    std::optional<std::string> ConstructFile::validate_move(
        const void* source_ptr,
        const ConstructLevel* target_parent,
        std::optional<std::size_t> /*target_index*/
    ) const {
        if (source_ptr == nullptr) {
            return std::string{ "Source node cannot be null." };
        }

        const int base_depth = std::max(0, start_level);

        struct LocateFrame {
            const AstNode* node{ nullptr };
            int depth{ 0 };
            bool is_root{ false };
            const DelimiterGroup* group{ nullptr };
            std::optional<std::size_t> parent_schema_idx{ std::nullopt };
        };

        const AstNode* located_source = nullptr;
        bool found_target = (target_parent == nullptr);
        int target_depth = base_depth - 1;
        const DelimiterGroup* target_group = nullptr;
        std::optional<std::size_t> target_schema_idx = std::nullopt;

        std::vector<LocateFrame> stack;
        stack.reserve(items.size());
        for (std::size_t i = items.size(); i > 0; --i) {
            stack.push_back(LocateFrame{ &items[i - 1], base_depth, true, nullptr, std::nullopt });
        }

        while (!stack.empty()) {
            const LocateFrame frame = stack.back();
            stack.pop_back();

            const void* active_ptr = std::visit(
                [](const auto& concrete) -> const void* { return static_cast<const void*>(&concrete); },
                *frame.node
            );
            if (active_ptr == source_ptr) {
                located_source = frame.node;
            }

            if (const auto* lvl = std::get_if<ConstructLevel>(frame.node)) {
                const DelimiterGroup* matched_group = nullptr;
                std::optional<std::size_t> matched_schema_idx = std::nullopt;

                if (!delimiters.empty()) {
                    const DelimiterKind required_kind = lvl->property.empty()
                        ? DelimiterKind::ConstructClass
                        : DelimiterKind::StructuredValue;

                    if (frame.is_root) {
                        for (const auto& candidate : delimiters) {
                            const std::size_t root_idx = candidate.first_schema_index_for_depth(base_depth);
                            if (const auto hit = candidate.match_level_with_fallthrough(
                                root_idx, lvl->delimiter, required_kind
                            )) {
                                matched_group = &candidate;
                                matched_schema_idx = *hit;
                                break;
                            }
                        }
                    }
                    else if (frame.group != nullptr && frame.parent_schema_idx.has_value()) {
                        if (const auto hit = frame.group->match_level_with_fallthrough(
                            *frame.parent_schema_idx + 1, lvl->delimiter, required_kind
                        )) {
                            matched_group = frame.group;
                            matched_schema_idx = *hit;
                        }
                    }
                }

                if (target_parent != nullptr && lvl == target_parent) {
                    found_target = true;
                    target_depth = frame.depth;
                    target_group = matched_group;
                    target_schema_idx = matched_schema_idx;
                }

                for (std::size_t i = lvl->items.size(); i > 0; --i) {
                    stack.push_back(LocateFrame{
                        &lvl->items[i - 1],
                        frame.depth + 1,
                        false,
                        matched_group,
                        matched_schema_idx
                        });
                }
            }
        }

        if (located_source == nullptr) {
            return std::string{ "Source node does not belong to this ConstructFile." };
        }
        if (!found_target) {
            return std::string{ "Target parent does not belong to this ConstructFile." };
        }

        const int target_child_depth = (target_parent == nullptr) ? base_depth : (target_depth + 1);

        if (std::holds_alternative<ScriptNode>(*located_source)) {
            if (detail::is_depth_exceeded(target_child_depth)) {
                return detail::format_depth_exceeded_error(name);
            }
            return std::nullopt;
        }

        const auto* src_lvl = std::get_if<ConstructLevel>(located_source);
        if (src_lvl == nullptr) {
            return std::nullopt;
        }

        // Cycle rejection: cannot move a ConstructLevel into itself or any of its descendants
        if (target_parent != nullptr) {
            std::vector<const ConstructLevel*> cycle_stack{ src_lvl };
            while (!cycle_stack.empty()) {
                const ConstructLevel* cur = cycle_stack.back();
                cycle_stack.pop_back();
                if (cur == target_parent) {
                    return std::string{ "Cannot move a ConstructLevel into itself or one of its descendants." };
                }
                for (const auto& item : cur->items) {
                    if (const auto* child = std::get_if<ConstructLevel>(&item)) {
                        cycle_stack.push_back(child);
                    }
                }
            }
        }

        struct MoveCheckFrame {
            const ConstructLevel* level{ nullptr };
            int depth{ 0 };
            bool is_root{ false };
            const DelimiterGroup* group{ nullptr };
            std::optional<std::size_t> parent_schema_idx{ std::nullopt };
        };

        std::vector<MoveCheckFrame> check_stack;
        check_stack.push_back(MoveCheckFrame{
            src_lvl,
            target_child_depth,
            target_parent == nullptr,
            target_group,
            target_schema_idx
            });

        while (!check_stack.empty()) {
            const MoveCheckFrame frame = check_stack.back();
            check_stack.pop_back();

            if (detail::is_depth_exceeded(frame.depth)) {
                return detail::format_depth_exceeded_error(name);
            }

            const DelimiterGroup* matched_group = nullptr;
            std::optional<std::size_t> matched_schema_idx = std::nullopt;

            if (!delimiters.empty()) {
                const DelimiterKind required_kind = frame.level->property.empty()
                    ? DelimiterKind::ConstructClass
                    : DelimiterKind::StructuredValue;

                if (frame.is_root) {
                    for (const auto& candidate : delimiters) {
                        const std::size_t root_idx = candidate.first_schema_index_for_depth(base_depth);
                        if (const auto hit = candidate.match_level_with_fallthrough(
                            root_idx, frame.level->delimiter, required_kind
                        )) {
                            matched_group = &candidate;
                            matched_schema_idx = *hit;
                            break;
                        }
                    }
                    if (matched_group == nullptr) {
                        return "Block '" + frame.level->delimiter +
                            "' is not allowed at root level (start_level=" +
                            std::to_string(base_depth) + ") under the active schema.";
                    }
                }
                else if (frame.group != nullptr && frame.parent_schema_idx.has_value()) {
                    if (const auto hit = frame.group->match_level_with_fallthrough(
                        *frame.parent_schema_idx + 1, frame.level->delimiter, required_kind
                    )) {
                        matched_group = frame.group;
                        matched_schema_idx = *hit;
                    }
                    else {
                        if (frame.group->is_optional_level(*frame.parent_schema_idx) &&
                            frame.group->match_level_with_fallthrough(
                                *frame.parent_schema_idx, frame.level->delimiter, required_kind
                            ) == *frame.parent_schema_idx) {
                            return "Cannot stack optional wrapper '" + frame.level->delimiter +
                                "' inside another optional wrapper.";
                        }
                        const std::string_view schema_label = frame.group->name().empty()
                            ? std::string_view{ "<custom>" }
                        : frame.group->name();
                        return "Block '" + frame.level->delimiter +
                            "' cannot be nested under schema '" + std::string{ schema_label } + "'.";
                    }
                }
                else {
                    return "Target parent block is not valid under the active schema.";
                }
            }

            for (std::size_t i = frame.level->items.size(); i > 0; --i) {
                const AstNode& child = frame.level->items[i - 1];
                if (std::holds_alternative<ScriptNode>(child)) {
                    if (detail::is_depth_exceeded(frame.depth + 1)) {
                        return detail::format_depth_exceeded_error(name);
                    }
                }
                else if (const auto* child_lvl = std::get_if<ConstructLevel>(&child)) {
                    check_stack.push_back(MoveCheckFrame{
                        child_lvl,
                        frame.depth + 1,
                        false,
                        matched_group,
                        matched_schema_idx
                        });
                }
            }
        }

        return std::nullopt;
    }

} // namespace lotm::ini
