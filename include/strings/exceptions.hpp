/**
 * @file include/strings/exceptions.hpp
 * @brief Domain-specific exception hierarchy for SAGE .str localization files.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <stdexcept>

namespace lotm::strings {

    /**
     * @brief Base exception for all lotm::strings operations.
     */
    class StrError : public std::runtime_error {
    public:
        using std::runtime_error::runtime_error;
    };

    /**
     * @brief Thrown on structural or syntax violations while parsing .str localization files.
     */
    class StrParseError : public StrError {
    public:
        using StrError::StrError;
    };

    /**
     * @brief Thrown on filesystem open, stat, or memory-mapping failures for .str files.
     */
    class StrIoError : public StrError {
    public:
        using StrError::StrError;
    };

    /**
     * @brief Thrown when a .str file or identifier exceeds security or 32-bit SAGE buffer limits.
     */
    class StrSecurityError : public StrError {
    public:
        using StrError::StrError;
    };

    /**
     * @brief Thrown when a single-entry lookup matches multiple .str entries.
     */
    class StrAmbiguousMatchError : public StrError {
    public:
        using StrError::StrError;
    };

} // namespace lotm::strings
