/**
 * @file include/strings/str_parser.hpp
 * @brief Dedicated flexible <Category>:<Identifier> parser for SAGE .str localization files.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <strings/str_ast.hpp>

#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace lotm::strings {

    /**
     * @brief Dedicated single-level parser for SAGE .str localization files accepting
     *        any valid `<Category>:<Identifier>` header syntax.
     */
    class StrParser {
    public:
        [[nodiscard]] static StrDocument parse_file(
            std::string_view file_path,
            bool strict = false,
            std::optional<std::string_view> file_content = std::nullopt,
            std::optional<std::size_t> max_bytes = std::nullopt
        );

        [[nodiscard]] static StrDocument parse_buffer(
            std::string_view file_path,
            std::span<const uint8_t> buffer,
            bool strict = false,
            std::optional<std::size_t> max_bytes = std::nullopt
        );
    };

    /**
     * @brief Parses a .str file in non-strict mode and returns any structural or fatal diagnostics.
     */
    [[nodiscard]] std::vector<std::string> scan_str_for_errors(std::string_view file_path);

} // namespace lotm::strings
