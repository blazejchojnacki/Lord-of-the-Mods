/**
 * @file src/ini/file_io.cpp
 * @brief Implementation of INI string joining helpers and structured file loading for lotm::ini.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include "parser_utils.hpp"
#include "ini/parser.hpp"
#include <core/path_utils.hpp>

#include <filesystem>
#include <string>
#include <string_view>
#include <utility>

namespace lotm::ini {
    namespace detail {

        std::string join_views(std::span<const std::string_view> tokens, std::string_view sep) {
            if (tokens.empty()) {
                return {};
            }
            std::size_t total_len = sep.size() * (tokens.size() - 1);
            for (const auto tok : tokens) {
                total_len += tok.size();
            }
            std::string result;
            result.reserve(total_len);
            for (std::size_t i = 0; i < tokens.size(); ++i) {
                if (i > 0) {
                    result.append(sep);
                }
                result.append(tokens[i]);
            }
            return result;
        }

        std::string combine_text_and_comment(std::string_view text, std::string_view comment) {
            if (!text.empty() && !comment.empty()) {
                std::string combined;
                combined.reserve(text.size() + 1 + comment.size());
                combined.append(text);
                combined.push_back(' ');
                combined.append(comment);
                return combined;
            }
            if (!text.empty()) {
                return std::string{ text };
            }
            return std::string{ comment };
        }

    } // namespace detail

    namespace {
        [[nodiscard]] std::string read_normalized_utf8_file(const std::filesystem::path& path) {
            detail::MMapFile mmap{ path };
            std::string transcoded;
            const std::string_view utf8_view = detail::prepare_utf8_view(mmap.view(), transcoded);
            if (!transcoded.empty()) {
                return transcoded;
            }
            return std::string{ utf8_view };
        }
    } // namespace

    std::pair<std::string, std::vector<DelimiterGroup>> load_file(std::string_view full_path) {
        if (full_path.empty()) {
            throw IniParseError("empty path.");
        }
        const std::filesystem::path fs_path = lotm::core::utf8_to_path(full_path);
        if (!std::filesystem::is_regular_file(fs_path)) {
            throw IniParseError("wrong path: " + std::string{ full_path });
        }

        if (detail::is_supported_config_ext(full_path)) {
            ConstructFile file_object{ std::string{ full_path }, false };
            std::string printed = file_object.print();
            if (printed.empty()) {
                return { read_normalized_utf8_file(fs_path),{} };
            }
            return { std::move(printed), std::move(file_object.delimiters) };
        }

        if (detail::ends_with_ci(full_path, ".txt")) {
            return { read_normalized_utf8_file(fs_path),{} };
        }

        throw IniParseError("wrong path or unsupported file type: " + std::string{ full_path });
    }

} // namespace lotm::ini
