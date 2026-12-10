/**
 * @file include/core/sage_limits.hpp
 * @brief Legacy 32-bit SAGE engine buffer limits and bounds validation shared across text parsers.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <core/exceptions.hpp>

#include <cstddef>
#include <string>
#include <string_view>

namespace lotm::core {

    inline constexpr std::size_t MAX_TEXT_FILE_SIZE = 64ULL * 1024ULL * 1024ULL;

    // Legacy 32-bit SAGE Engine string buffer limits for AST builders
    inline constexpr std::size_t SAGE_MAX_BLOCK_NAME_LEN = 256;
    inline constexpr std::size_t SAGE_MAX_IDENTIFIER_LEN = 512;

    /**
     * @brief Validates string lengths against legacy SAGE engine buffer limits.
     * @throws BoundsError if bounds are exceeded.
     */
    inline void validate_sage_bounds(
        std::string_view name,
        std::string_view identifier = "",
        std::string_view class_token = ""
    ) {
        std::string_view clean_class = class_token;
        while (!clean_class.empty() && (clean_class.back() == '=' || clean_class.back() == ' ')) {
            clean_class.remove_suffix(1);
        }
        if (clean_class.size() > SAGE_MAX_BLOCK_NAME_LEN) {
            throw BoundsError("Security abort: Block class length (" + std::to_string(clean_class.size()) +
                ") exceeds SAGE engine limit (" + std::to_string(SAGE_MAX_BLOCK_NAME_LEN) + ")");
        }
        if (name.size() > SAGE_MAX_BLOCK_NAME_LEN) {
            throw BoundsError("Security abort: Block name length (" + std::to_string(name.size()) +
                ") exceeds SAGE engine limit (" + std::to_string(SAGE_MAX_BLOCK_NAME_LEN) + ")");
        }
        if (identifier.size() > SAGE_MAX_IDENTIFIER_LEN) {
            throw BoundsError("Security abort: Identifier length (" + std::to_string(identifier.size()) +
                ") exceeds SAGE engine limit (" + std::to_string(SAGE_MAX_IDENTIFIER_LEN) + ")");
        }
    }

} // namespace lotm::core
