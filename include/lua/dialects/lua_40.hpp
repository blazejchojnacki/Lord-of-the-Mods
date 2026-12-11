/**
 * @file include/lua/dialects/lua_40.hpp
 * @brief Compile-time dialect profile for Lua 4.0 (4.0.1) embedded in EA SAGE (BFME / BFME2 / RotWK).
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <array>
#include <string_view>

namespace lotm::lua::dialects {

    inline constexpr std::array<std::string_view, 6> LUA_40_ALIASES = {
        "4.0",
        "4.0.1",
        "lua40",
        "bfme",
        "bfme2",
        "rotwk"
    };

    // All 19 reserved keywords in Lua 4.0 (`true` and `false` are NOT reserved keywords in Lua 4.0).
    inline constexpr std::array<std::string_view, 19> LUA_40_KEYWORDS = {
        "and",
        "break",
        "do",
        "else",
        "elseif",
        "end",
        "for",
        "function",
        "if",
        "in",
        "local",
        "nil",
        "not",
        "or",
        "repeat",
        "return",
        "then",
        "until",
        "while"
    };

} // namespace lotm::lua::dialects
