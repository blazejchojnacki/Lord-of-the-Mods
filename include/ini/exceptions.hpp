/**
 * @file include/ini/exceptions.hpp
 * @brief Domain-specific exception hierarchy for SAGE .ini and .inc configuration files.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <stdexcept>

namespace lotm::ini {

    /**
     * @brief Base exception for all lotm::ini operations.
     */
    class IniError : public std::runtime_error {
    public:
        using std::runtime_error::runtime_error;
    };

    /**
     * @brief Thrown on structural, syntax, metadata, or extension violations while parsing INI/INC files.
     */
    class IniParseError : public IniError {
    public:
        using IniError::IniError;
    };

    /**
     * @brief Thrown on filesystem open, stat, or memory-mapping failures for INI/INC files.
     */
    class IniIoError : public IniError {
    public:
        using IniError::IniError;
    };

    /**
     * @brief Thrown when an INI/INC file, #include target, nesting depth, or identifier violates security or SAGE bounds.
     */
    class IniSecurityError : public IniError {
    public:
        using IniError::IniError;
    };

    /**
     * @brief Thrown when a single-block lookup matches multiple ConstructLevel blocks.
     */
    class IniAmbiguousMatchError : public IniError {
    public:
        using IniError::IniError;
    };

} // namespace lotm::ini

