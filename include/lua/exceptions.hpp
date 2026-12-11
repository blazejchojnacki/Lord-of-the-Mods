/**
 * @file include/lua/exceptions.hpp
 * @brief Domain-specific exception hierarchy for SAGE Lua scripts and embedded BeginScript blocks.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <stdexcept>

namespace lotm::lua {

    /**
     * @brief Base exception for all lotm::lua operations.
     */
    class LuaError : public std::runtime_error {
    public:
        using std::runtime_error::runtime_error;
    };

    /**
     * @brief Thrown on lexical, structural, dialect-compatibility, or extension errors in Lua scripts.
     */
    class LuaParseError : public LuaError {
    public:
        using LuaError::LuaError;
    };

    /**
     * @brief Thrown on filesystem open, stat, or memory-mapping failures for .lua files.
     */
    class LuaIoError : public LuaError {
    public:
        using LuaError::LuaError;
    };

    /**
     * @brief Thrown when a Lua script exceeds nesting depth or maximum file size limits.
     */
    class LuaSecurityError : public LuaError {
    public:
        using LuaError::LuaError;
    };

} // namespace lotm::lua

