/**
 * @file src/strings/str_serializer.cpp
 * @brief Implementation of lossless and formatted serialization for SAGE .str localization documents.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <strings/str_ast.hpp>

#include <core/text_utils.hpp>

#include <string>
#include <string_view>
#include <type_traits>
#include <variant>

namespace lotm::strings {

    namespace {

        using lotm::core::append_indented_text;
        using lotm::core::collapse_triple_newlines;
        using lotm::core::collapse_whitespace;
        using lotm::core::combine_text_and_comment;
        using lotm::core::format_comment_block;
        using lotm::core::format_single_comment;
        using lotm::core::is_end_keyword;

        [[nodiscard]] std::string format_header_part(std::string_view part, bool normalize_spacing) {
            if (!normalize_spacing || part.empty()) {
                return std::string{ part };
            }
            return collapse_whitespace(part);
        }

        void serialize_str_entry(
            std::string& output,
            const StrEntry& entry,
            const StrFormatOptions& options
        ) {
            const std::string_view indent_unit = options.indent;

            if (!entry.comment.empty()) {
                const std::string lead_cmt = format_comment_block(
                    entry.comment, options.normalize_comments
                );
                append_indented_text(output, lead_cmt, 0, indent_unit);
            }

            const std::string cat_part = format_header_part(
                entry.category, options.normalize_header_spacing
            );
            const std::string id_part = format_header_part(
                entry.identifier, options.normalize_header_spacing
            );
            const std::string header = !id_part.empty()
                ? (cat_part + ":" + id_part)
                : cat_part;
            const std::string hdr_cmt = format_single_comment(
                entry.header_comment, options.normalize_comments
            );
            const std::string header_line = combine_text_and_comment(header, hdr_cmt);
            output.append(header_line);
            output.push_back('\n');

            for (const auto& child : entry.items) {
                std::visit([&](const auto& concrete) {
                    using NodeT = std::decay_t<decltype(concrete)>;
                    if constexpr (std::is_same_v<NodeT, CommentNode>) {
                        const std::string cmt_text = format_comment_block(
                            concrete.text, options.normalize_comments
                        );
                        append_indented_text(output, cmt_text, 1, indent_unit);
                    }
                    else if constexpr (std::is_same_v<NodeT, StatementNode>) {
                        const std::string stmt_cmt = format_single_comment(
                            concrete.comment, options.normalize_comments
                        );
                        append_indented_text(
                            output,
                            combine_text_and_comment(concrete.text, stmt_cmt),
                            1,
                            indent_unit
                        );
                    }
                    }, child);
            }

            if (!entry.end_token.empty()) {
                const std::string end_tok = (options.normalize_end_tokens && is_end_keyword(entry.end_token))
                    ? std::string{ DEFAULT_END }
                : entry.end_token;
                const std::string end_cmt = format_single_comment(
                    entry.end_comment, options.normalize_comments
                );
                const std::string end_line = combine_text_and_comment(end_tok, end_cmt);
                output.append(end_line);
                output.push_back('\n');
            }
        }

    } // namespace

    std::string StrEntry::print(const StrFormatOptions& options) const {
        std::string output;
        serialize_str_entry(output, *this, options);
        if (options.coalesce_blank_lines) {
            return collapse_triple_newlines(output);
        }
        return output;
    }

    std::string StrDocument::print(const StrFormatOptions& options) const {
        std::string output;
        const std::string_view indent_unit = options.indent;

        const std::size_t entry_count = entries.size();
        for (std::size_t idx = 0; idx < entry_count; ++idx) {
            const auto& entry = entries[idx];
            std::visit([&](const auto& concrete) {
                using NodeT = std::decay_t<decltype(concrete)>;
                if constexpr (std::is_same_v<NodeT, StrEntry>) {
                    serialize_str_entry(output, concrete, options);
                }
                else if constexpr (std::is_same_v<NodeT, CommentNode>) {
                    const std::string cmt_text = format_comment_block(
                        concrete.text, options.normalize_comments
                    );
                    append_indented_text(output, cmt_text, 0, indent_unit);
                }
                else if constexpr (std::is_same_v<NodeT, StatementNode>) {
                    const std::string stmt_cmt = format_single_comment(
                        concrete.comment, options.normalize_comments
                    );
                    append_indented_text(
                        output,
                        combine_text_and_comment(concrete.text, stmt_cmt),
                        0,
                        indent_unit
                    );
                }
                }, entry);
            const bool is_last = (idx + 1 == entry_count);
            if (!(options.preserve_trailing_newline && is_last)) {
                output.push_back('\n');
            }
        }

        if (options.coalesce_blank_lines) {
            output = collapse_triple_newlines(output);
        }
        if (options.preserve_trailing_newline && !has_trailing_newline && output.ends_with('\n')) {
            output.pop_back();
        }
        return output;
    }

    lotm::core::EncodeResult StrDocument::to_bytes(
        const std::optional<StrFormatOptions>& options,
        std::optional<std::string_view> encoding,
        std::optional<lotm::core::LineEnding> line_ending,
        bool strict_encoding,
        bool preserve_trailing_newline
    ) const {
        StrFormatOptions opts = options.value_or(StrFormatOptions{});
        opts.preserve_trailing_newline = preserve_trailing_newline;
        const std::string rendered = print(opts);

        lotm::core::SourceTextMetadata meta{};
        meta.encoding = lotm::core::parse_encoding_name(source_encoding).value_or(lotm::core::TextEncoding::Utf8);
        meta.line_ending = source_line_ending;
        meta.has_bom = has_bom;
        meta.has_trailing_newline = has_trailing_newline;

        return lotm::core::encode_text(
            rendered,
            meta,
            encoding,
            line_ending,
            strict_encoding,
            name
        );
    }

} // namespace lotm::strings
