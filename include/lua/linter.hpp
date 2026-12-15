/**
 * @file include/lua/linter.hpp
 * @brief Static analyser and SAGE API linter for Lua 4.0 and extensible Lua dialects.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <lua/dialect.hpp>
#include <lua/options.hpp>

#include <string>
#include <string_view>
#include <vector>

namespace lotm::lua {

    /**
     * @brief Configurable options for static Lua linting and SAGE API analysis.
     */
    struct LuaLintOptions {
        bool allow_ini_comments{ false };
        LuaDialectId dialect{ DEFAULT_LUA_DIALECT };
        std::vector<std::string> allowed_globals{};
        bool check_unused_locals{ true };
        bool check_shadowed_locals{ true };
        bool check_unreachable_code{ true };
        bool check_sage_api{ true };
        bool check_unknown_globals{ false };

        [[nodiscard]] bool operator==(const LuaLintOptions&) const = default;
    };

    /**
     * @brief Runs lexical, structural, dialect-compatibility, and static SAGE API linting.
     */
    [[nodiscard]] std::vector<LuaDiagnostic> lint_lua(
        std::string_view source,
        const LuaLintOptions& options = {}
    );

} // namespace lotm::lua
