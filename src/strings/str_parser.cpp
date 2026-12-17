/**
 * @file src/strings/str_parser.cpp
 * @brief Implementation of the flexible <Category>:<Identifier> SAGE .str localization parser.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <strings/str_parser.hpp>

#include <core/encoding.hpp>
#include <core/exceptions.hpp>
#include <core/mmap_file.hpp>
#include <core/path_utils.hpp>
#include <core/string_utils.hpp>
#include <core/text_utils.hpp>

#include <cstddef>
#include <filesystem>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace lotm::strings {

    namespace {

        using lotm::core::collapse_whitespace;
        using lotm::core::ends_with_ci;
        using lotm::core::find_comment_start;
        using lotm::core::for_each_line_view;
        using lotm::core::is_ascii_alpha;
        using lotm::core::is_ascii_digit;
        using lotm::core::is_ascii_space;
        using lotm::core::is_end_keyword;
        using lotm::core::join_views;
        using lotm::core::trim_view;
        using lotm::core::utf8_to_path;

        [[nodiscard]] constexpr bool is_category_start(char c) noexcept {
            return is_ascii_alpha(c) || c == '_';
        }

        [[nodiscard]] constexpr bool is_category_char(char c) noexcept {
            return is_ascii_alpha(c) || is_ascii_digit(c) || c == '_';
        }

        struct ParsedHeader {
            std::string_view category{};
            std::string_view identifier{};
            bool missing_identifier{ false };
        };

        /**
         * @brief Attempts to recognize a `<Category>:<Identifier>` header line.
         *
         * Rejects quoted strings, URL schemes (`://`), paths/assignments (`:`, `/`, `\`, `=`)
         * in the identifier tail, and multi-word unquoted prose while inside an active entry.
         */
        [[nodiscard]] std::optional<ParsedHeader> try_parse_header(
            std::string_view code_trimmed,
            bool inside_entry
        ) noexcept {
            if (code_trimmed.empty() || !is_category_start(code_trimmed.front())) {
                return std::nullopt;
            }

            std::size_t pos = 1;
            while (pos < code_trimmed.size() && is_category_char(code_trimmed[pos])) {
                ++pos;
            }
            const std::string_view category = code_trimmed.substr(0, pos);

            while (pos < code_trimmed.size() && is_ascii_space(code_trimmed[pos])) {
                ++pos;
            }
            if (pos >= code_trimmed.size() || code_trimmed[pos] != ':') {
                return std::nullopt;
            }

            // Exclude URL schemes such as "http://..." or "URL://..."
            if (pos + 2 < code_trimmed.size() &&
                code_trimmed[pos + 1] == '/' &&
                code_trimmed[pos + 2] == '/') {
                return std::nullopt;
            }

            const std::string_view rest = trim_view(code_trimmed.substr(pos + 1));
            for (const char c : rest) {
                if (c == '"' || c == ':' || c == '/' || c == '\\' || c == '=') {
                    return std::nullopt;
                }
                if (inside_entry && is_ascii_space(c)) {
                    return std::nullopt;
                }
            }

            return ParsedHeader{ category, rest, rest.empty() };
        }

        void split_whitespace_views(std::string_view sv, std::vector<std::string_view>& out) {
            out.clear();
            std::size_t pos = 0;
            const std::size_t len = sv.size();
            while (pos < len) {
                while (pos < len && is_ascii_space(sv[pos])) {
                    ++pos;
                }
                if (pos >= len) {
                    break;
                }
                const std::size_t start = pos;
                while (pos < len && !is_ascii_space(sv[pos])) {
                    ++pos;
                }
                out.push_back(sv.substr(start, pos - start));
            }
        }

        [[nodiscard]] StrDocument parse_utf8_view(
            std::string_view file_path,
            std::string_view content_view,
            bool strict,
            const lotm::core::SourceTextMetadata& source_meta
        ) {
            StrDocument doc;
            doc.name = std::string{ file_path };
            doc.source_encoding = std::string{ lotm::core::encoding_name(source_meta.encoding) };
            doc.source_line_ending = source_meta.line_ending;
            doc.has_bom = source_meta.has_bom;
            doc.has_trailing_newline = source_meta.has_trailing_newline;

            std::optional<StrEntry> active_entry = std::nullopt;
            std::string last_comment;
            std::size_t last_comment_start_line = 0;
            std::size_t last_comment_end_line = 0;
            std::vector<std::string_view> words_scratch;

            struct OrphanSpan {
                std::size_t start_line{ 0 };
                std::size_t end_line{ 0 };
                std::string first_line_text{};
            };
            std::optional<OrphanSpan> orphan_span = std::nullopt;

            auto flush_orphan_span = [&]() {
                if (!orphan_span.has_value()) {
                    return;
                }
                if (orphan_span->start_line == orphan_span->end_line) {
                    doc.errors.push_back(
                        "Unexpected statement outside entry at " + std::string{ file_path } + ":" +
                        std::to_string(orphan_span->start_line) + ": " + orphan_span->first_line_text
                    );
                }
                else {
                    doc.errors.push_back(
                        "Unexpected statement outside entry at " + std::string{ file_path } + ":" +
                        std::to_string(orphan_span->start_line) + "-" + std::to_string(orphan_span->end_line) +
                        " (starting with: " + orphan_span->first_line_text + ")"
                    );
                }
                orphan_span.reset();
                };

            for_each_line_view(content_view, [&](std::string_view raw_line, std::size_t line_num) {
                const std::size_t comment_idx = find_comment_start(raw_line);
                const std::string_view code_part = (comment_idx == std::string_view::npos)
                    ? raw_line
                    : raw_line.substr(0, comment_idx);
                const std::string inline_comment = (comment_idx == std::string_view::npos)
                    ? std::string{}
                : collapse_whitespace(raw_line.substr(comment_idx));

                const std::string_view code_trimmed = trim_view(code_part);

                if (code_trimmed.empty()) {
                    if (!inline_comment.empty()) {
                        if (last_comment.empty()) {
                            last_comment_start_line = line_num;
                        }
                        else {
                            last_comment.push_back('\n');
                        }
                        last_comment.append(inline_comment);
                        last_comment_end_line = line_num;
                    }
                    if (!last_comment.empty() && trim_view(raw_line).empty()) {
                        if (active_entry.has_value()) {
                            active_entry->items.emplace_back(
                                CommentNode{ std::move(last_comment), last_comment_start_line, last_comment_end_line }
                            );
                        }
                        else {
                            doc.entries.emplace_back(
                                CommentNode{ std::move(last_comment), last_comment_start_line, last_comment_end_line }
                            );
                        }
                        last_comment.clear();
                        last_comment_start_line = 0;
                        last_comment_end_line = 0;
                    }
                    return;
                }

                if (const auto header = try_parse_header(code_trimmed, active_entry.has_value())) {
                    flush_orphan_span();

                    if (active_entry.has_value()) {
                        const std::string active_id = active_entry->identifier.empty()
                            ? active_entry->category
                            : (active_entry->category + ":" + active_entry->identifier);
                        std::string err_msg = "Unclosed entry '" + active_id +
                            "' before starting new entry at " + std::string{ file_path } + ":" + std::to_string(line_num);
                        doc.errors.push_back(err_msg);
                        if (strict) {
                            throw StrParseError(err_msg);
                        }
                        doc.entries.emplace_back(std::move(*active_entry));
                        active_entry.reset();
                    }

                    std::string cat{ header->category };
                    std::string ident = collapse_whitespace(header->identifier);

                    if (header->missing_identifier) {
                        const std::string err_msg =
                            "Invalid .str entry header '" + std::string{ code_trimmed } +
                            "': missing identifier after ':' at " +
                            std::string{ file_path } + ":" + std::to_string(line_num);
                        doc.errors.push_back(err_msg);
                        if (strict) {
                            throw StrParseError(err_msg);
                        }
                    }

                    validate_str_bounds(cat, ident);

                    active_entry = StrEntry{
                        std::move(cat),
                        std::move(ident),
                        std::move(last_comment),
                        inline_comment,
                        std::string{ DEFAULT_END },
                        "",
                        {},
                        line_num,
                        0
                    };
                    last_comment.clear();
                    last_comment_start_line = 0;
                    last_comment_end_line = 0;
                    return;
                }

                if (!last_comment.empty()) {
                    if (active_entry.has_value()) {
                        active_entry->items.emplace_back(
                            CommentNode{ std::move(last_comment), last_comment_start_line, last_comment_end_line }
                        );
                    }
                    else {
                        doc.entries.emplace_back(
                            CommentNode{ std::move(last_comment), last_comment_start_line, last_comment_end_line }
                        );
                    }
                    last_comment.clear();
                    last_comment_start_line = 0;
                    last_comment_end_line = 0;
                }

                split_whitespace_views(code_trimmed, words_scratch);
                if (!words_scratch.empty() && is_end_keyword(words_scratch[0])) {
                    if (!active_entry.has_value()) {
                        if (orphan_span.has_value() && orphan_span->end_line > orphan_span->start_line) {
                            orphan_span->end_line = line_num;
                            flush_orphan_span();
                            doc.entries.emplace_back(
                                StatementNode{ join_views(words_scratch), inline_comment, line_num, line_num }
                            );
                            return;
                        }
                        flush_orphan_span();

                        std::string err_msg = "Unexpected closing keyword '" + std::string{ words_scratch[0] } +
                            "' outside entry at " + std::string{ file_path } + ":" + std::to_string(line_num) +
                            ": " + std::string{ trim_view(raw_line) };
                        doc.errors.push_back(err_msg);
                        if (strict) {
                            throw StrParseError(err_msg);
                        }
                        doc.entries.emplace_back(
                            StatementNode{ join_views(words_scratch), inline_comment, line_num, line_num }
                        );
                    }
                    else {
                        active_entry->end_token = join_views(words_scratch);
                        active_entry->end_comment = inline_comment;
                        active_entry->source_end_line = line_num;
                        doc.entries.emplace_back(std::move(*active_entry));
                        active_entry.reset();
                    }
                    return;
                }

                StatementNode stmt{ join_views(words_scratch), inline_comment, line_num, line_num };
                if (active_entry.has_value()) {
                    active_entry->items.emplace_back(std::move(stmt));
                }
                else {
                    if (strict) {
                        throw StrParseError(
                            "Unexpected statement outside entry at " + std::string{ file_path } + ":" +
                            std::to_string(line_num) + ": " + std::string{ trim_view(raw_line) }
                        );
                    }
                    if (!orphan_span.has_value()) {
                        orphan_span = OrphanSpan{
                            line_num,
                            line_num,
                            std::string{ trim_view(raw_line) }
                        };
                    }
                    else {
                        orphan_span->end_line = line_num;
                    }
                    doc.entries.emplace_back(std::move(stmt));
                }
                });

            flush_orphan_span();

            if (!last_comment.empty()) {
                if (active_entry.has_value()) {
                    active_entry->items.emplace_back(
                        CommentNode{ std::move(last_comment), last_comment_start_line, last_comment_end_line }
                    );
                }
                else {
                    doc.entries.emplace_back(
                        CommentNode{ std::move(last_comment), last_comment_start_line, last_comment_end_line }
                    );
                }
                last_comment.clear();
            }

            if (active_entry.has_value()) {
                const std::string active_id = active_entry->identifier.empty()
                    ? active_entry->category
                    : (active_entry->category + ":" + active_entry->identifier);
                std::string err_msg = "Unexpected EOF in " + std::string{ file_path } +
                    ": unclosed entry '" + active_id + "' remains.";
                doc.errors.push_back(err_msg);
                if (strict) {
                    throw StrParseError(err_msg);
                }
                doc.entries.emplace_back(std::move(*active_entry));
            }

            return doc;
        }

    } // namespace

    StrDocument StrParser::parse_file(
        std::string_view file_path,
        bool strict,
        std::optional<std::string_view> file_content,
        std::optional<std::size_t> max_bytes
    ) {
        if (!ends_with_ci(file_path, ".str")) {
            throw StrParseError("Invalid .str file path or extension: " + std::string{ file_path });
        }

        const std::size_t effective_max = max_bytes.value_or(MAX_STR_FILE_SIZE);
        if (effective_max > MAX_STR_FILE_SIZE) {
            throw std::invalid_argument(
                "max_bytes (" + std::to_string(effective_max) +
                ") exceeds MAX_STR_FILE_SIZE (" + std::to_string(MAX_STR_FILE_SIZE) + ")."
            );
        }

        std::optional<lotm::core::MMapFile> mmap;
        std::string_view raw_view;
        if (file_content.has_value()) {
            raw_view = *file_content;
        }
        else {
            const std::filesystem::path fs_path = utf8_to_path(file_path);
            if (!std::filesystem::is_regular_file(fs_path)) {
                throw StrIoError("Localization file not found: " + std::string{ file_path });
            }
            try {
                mmap.emplace(fs_path, effective_max);
            }
            catch (const lotm::core::FileSizeLimitError& err) {
                throw StrSecurityError(err.what());
            }
            catch (const lotm::core::IoError& err) {
                throw StrIoError(err.what());
            }
            raw_view = mmap->view();
        }

        std::string transcoded_buffer;
        std::string_view content_view;
        lotm::core::SourceTextMetadata source_meta{};
        try {
            content_view = lotm::core::prepare_utf8_view(
                raw_view, transcoded_buffer, effective_max, nullptr, &source_meta
            );
        }
        catch (const lotm::core::FileSizeLimitError& err) {
            throw StrSecurityError(err.what());
        }

        return parse_utf8_view(file_path, content_view, strict, source_meta);
    }

    StrDocument StrParser::parse_buffer(
        std::string_view file_path,
        std::span<const uint8_t> buffer,
        bool strict,
        std::optional<std::size_t> max_bytes
    ) {
        const std::string_view raw_view(
            buffer.empty() ? "" : reinterpret_cast<const char*>(buffer.data()),
            buffer.size()
        );
        return parse_file(file_path, strict, raw_view, max_bytes);
    }

    std::vector<std::string> scan_str_for_errors(std::string_view file_path) {
        try {
            StrDocument doc = StrParser::parse_file(file_path, false);
            return doc.errors;
        }
        catch (const std::exception& exc) {
            return { "Fatal error while processing " + std::string{ file_path } + ": " + exc.what() };
        }
    }

} // namespace lotm::strings
