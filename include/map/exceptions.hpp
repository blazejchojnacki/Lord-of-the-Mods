/**
 * @file include/map/exceptions.hpp
 * @brief Domain-specific exception hierarchy for EA SAGE .map files.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <stdexcept>

namespace lotm::map {

    class MapError : public std::runtime_error {
    public:
        using std::runtime_error::runtime_error;
    };

    class MapParseError : public MapError {
    public:
        using MapError::MapError;
    };

    class MapIoError : public MapError {
    public:
        using MapError::MapError;
    };

    class MapSecurityError : public MapError {
    public:
        using MapError::MapError;
    };

    class MapValidationError : public MapError {
    public:
        using MapError::MapError;
    };

} // namespace lotm::map
