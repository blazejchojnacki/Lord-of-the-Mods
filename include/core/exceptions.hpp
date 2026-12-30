/**
 * @file include/core/exceptions.hpp
 * @brief Shared domain-neutral exception hierarchy for lotm::core utilities.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <cstdint>
#include <stdexcept>
#include <string>

namespace lotm::core {

    /**
     * @brief Base exception for shared lotm::core I/O, encoding, and bounds failures.
     */
    class CoreError : public std::runtime_error {
    public:
        using std::runtime_error::runtime_error;
    };

    /**
     * @brief Thrown when OS file open, stat, read, or memory-mapping operations fail.
     */
    class IoError : public CoreError {
    public:
        explicit IoError(
            const std::string& message,
            std::uint32_t win32_error = 0u,
            bool is_directory = false
        )
            : CoreError(message), win32_error_(win32_error), is_directory_(is_directory) {}

        explicit IoError(
            const char* message,
            std::uint32_t win32_error = 0u,
            bool is_directory = false
        )
            : CoreError(message), win32_error_(win32_error), is_directory_(is_directory) {}

        [[nodiscard]] std::uint32_t win32_error() const noexcept { return win32_error_; }
        [[nodiscard]] bool is_directory() const noexcept { return is_directory_; }

    private:
        std::uint32_t win32_error_{ 0u };
        bool is_directory_{ false };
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

    /**
     * @brief Thrown when a streaming file hash operation is cancelled via callback.
     */
    class HashCancelledError : public CoreError {
    public:
        using CoreError::CoreError;
    };

} // namespace lotm::core
