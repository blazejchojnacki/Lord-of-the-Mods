/**
 * @file src/ini/repair.cpp
 * @brief Iterative non-destructive AST repair engine for SAGE .ini and .inc documents.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include "parser_utils.hpp"
#include "validation_rules.hpp"
#include "ini/parser.hpp"

#include <cstddef>
#include <string>
#include <variant>
#include <vector>

namespace lotm::ini {

    namespace {

        struct RepairFrame {
            StableVector<AstNode>* owner{ nullptr };
            std::size_t index{ 0 };
        };

    } // namespace

    std::vector<IniDiagnostic> ConstructFile::repair(bool unsafe) {
        std::vector<IniDiagnostic> applied;

        std::vector<RepairFrame> stack;
        stack.reserve(items.size() + 8);
        for (std::size_t i = items.size(); i > 0; --i) {
            stack.push_back(RepairFrame{ &items, i - 1 });
        }

        while (!stack.empty()) {
            const RepairFrame frame = stack.back();
            stack.pop_back();

            AstNode* node_ptr = &(*frame.owner)[frame.index];

            if (auto* stmt = std::get_if<StatementNode>(node_ptr)) {
                if (detail::is_stray_end_statement(*stmt)) {
                    const std::size_t line = stmt->source_line;
                    const std::string combined = detail::combine_text_and_comment(stmt->text, stmt->comment);
                    frame.owner->replace_at(
                        frame.index,
                        CommentNode{
                            "; [lotm] " + combined,
                            line,
                            line
                        }
                    );
                    applied.push_back(IniDiagnostic{
                        "Commented out stray closing keyword '" + combined + "'" +
                            detail::format_location_suffix(name, line),
                        DiagnosticSeverity::Error,
                        line,
                        1,
                        std::string{ DIAG_STRAY_END }
                    });
                }
                continue;
            }

            if (auto* script = std::get_if<ScriptNode>(node_ptr)) {
                if (script->end_token.empty()) {
                    script->end_token = "EndScript";
                    applied.push_back(IniDiagnostic{
                        "Closed unclosed BeginScript block with 'EndScript'" +
                            detail::format_location_suffix(name, script->source_line),
                        DiagnosticSeverity::Error,
                        script->source_line,
                        1,
                        std::string{ DIAG_UNCLOSED_BLOCK }
                    });
                }
                continue;
            }

            if (auto* lvl = std::get_if<ConstructLevel>(node_ptr)) {
                if (lvl->end_token.empty()) {
                    lvl->end_token = std::string{ DEFAULT_END };
                    applied.push_back(IniDiagnostic{
                        "Closed unclosed '" + lvl->delimiter + "' block with 'End'" +
                            detail::format_location_suffix(name, lvl->source_line),
                        DiagnosticSeverity::Error,
                        lvl->source_line,
                        1,
                        std::string{ DIAG_UNCLOSED_BLOCK }
                    });
                }

                // Unsafe excess-token pass runs before '=' normalization so shrinking a 0-arg header
                // does not trigger a spurious missing-'=' repair prior to clearing '='.
                if (unsafe) {
                    if (const auto expected = fixed_arity_count(lvl->expected_arity);
                        expected.has_value() && lvl->args.size() > *expected) {
                        std::string excess;
                        for (std::size_t i = *expected; i < lvl->args.size(); ++i) {
                            if (!excess.empty()) {
                                excess.push_back(' ');
                            }
                            excess.append(lvl->args[i]);
                        }

                        std::string moved_comment = "; " + excess;
                        if (!lvl->header_comment.empty()) {
                            moved_comment.push_back(' ');
                            moved_comment.append(lvl->header_comment);
                        }
                        lvl->header_comment = std::move(moved_comment);
                        lvl->args.resize(*expected);

                        if (*expected == 0 && lvl->property.empty() && lvl->has_equals) {
                            lvl->has_equals = false;
                        }

                        applied.push_back(IniDiagnostic{
                            "Moved excess header token(s) '" + excess + "' into comment for delimiter '" +
                                lvl->delimiter + "'" +
                                detail::format_location_suffix(name, lvl->source_line),
                            DiagnosticSeverity::Warning,
                            lvl->source_line,
                            1,
                            std::string{ DIAG_ARITY_MISMATCH }
                        });
                    }
                }

                const detail::EqualsIssue eq_issue = detail::check_equals_issue(
                    lvl->property,
                    lvl->expects_equals,
                    lvl->has_equals,
                    lvl->args.size()
                );
                if (eq_issue == detail::EqualsIssue::Missing) {
                    lvl->has_equals = true;
                    applied.push_back(IniDiagnostic{
                        "Added missing '=' for delimiter '" + lvl->delimiter + "'" +
                            detail::format_location_suffix(name, lvl->source_line),
                        DiagnosticSeverity::Warning,
                        lvl->source_line,
                        1,
                        std::string{ DIAG_MISSING_EQUALS }
                    });
                }
                else if (eq_issue == detail::EqualsIssue::Unexpected) {
                    lvl->has_equals = false;
                    applied.push_back(IniDiagnostic{
                        "Removed unexpected '=' for delimiter '" + lvl->delimiter + "'" +
                            detail::format_location_suffix(name, lvl->source_line),
                        DiagnosticSeverity::Warning,
                        lvl->source_line,
                        1,
                        std::string{ DIAG_UNEXPECTED_EQUALS }
                    });
                }

                for (std::size_t i = lvl->items.size(); i > 0; --i) {
                    stack.push_back(RepairFrame{ &lvl->items, i - 1 });
                }
            }
        }

        return applied;
    }

} // namespace lotm::ini
