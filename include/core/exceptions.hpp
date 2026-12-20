/**
 * @file include/core/exceptions.hpp
 * @brief Shared domain-neutral exception hierarchy for lotm::core utilities.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <stdexcept>

namespace lotm::core {

    /**
     * @brief Base exception for shared lotm::core I/O, encoding, and bounds failures.
     */
    class CoreError : public std::runtime_error {
    public:
        using std::runtime_error::runtime_error;
    };

    /**
     * @brief Thrown when OS file open, stat, or memory-mapping operations fail.
     */
    class IoError : public CoreError {
    public:
        using CoreError::CoreError;
    };

    /**
     * @brief Thrown when a file or buffer exceeds a configured maximum byte size guard.
     */
    class FileSizeLimitError : public CoreError {
    public:
        using CoreError::CoreError;
    };

    /**
     * @brief Thrown when an identifier or block name exceeds legacy 32-bit SAGE buffer limits.
     */
    class BoundsError : public CoreError {
    public:
        using CoreError::CoreError;
    };

    /**
     * @brief Thrown when text cannot be encoded into the requested encoding or the codec is unsupported.
     */
    class EncodingError : public CoreError {
    public:
        using CoreError::CoreError;
    };

} // namespace lotm::core
