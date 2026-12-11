/**
 * @file include/lua/dialect.hpp
 * @brief Extensible compile-time Lua dialect registry defaulting to EA SAGE Lua 4.0 (BFME2 / RotWK).
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <lua/dialects/lua_40.hpp>
#include <lua/exceptions.hpp>

#include <core/string_utils.hpp>

#include <array>
#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <string_view>

namespace lotm::lua {

    /**
     * @brief Identifies a registered Lua language dialect profile.
     *
     * New versions (e.g. Lua 3.x or Lua 5.0/5.1) can be added by creating a profile header
     * under include/lua/dialects/, appending an enum value here, and registering its profile
     * in REGISTERED_DIALECTS below.
     */
    enum class LuaDialectId : std::uint8_t {
        Lua40 = 0
    };

    inline constexpr LuaDialectId DEFAULT_LUA_DIALECT = LuaDialectId::Lua40;

    /**
     * @brief Data-driven feature specification for a Lua language version.
     */
    struct LuaDialectProfile {
        LuaDialectId id{ DEFAULT_LUA_DIALECT };
        std::string_view version{};
        std::string_view display_name{};
        std::span<const std::string_view> aliases{};
        std::span<const std::string_view> keywords{};

        bool supports_block_comments{ false };      // --[[...]] (Lua 5.0+)
        bool supports_nested_long_strings{ true };  // [[ ... [[ ... ]] ... ]] (Lua 4.0)
        bool supports_eq_long_brackets{ false };    // [=[...]=] (Lua 5.1+)
        bool supports_length_operator{ false };     // #t (Lua 5.1+)
        bool supports_modulo_operator{ false };     // binary a % b (Lua 5.1+)
        bool supports_upvalue_percent{ true };      // unary %ident (Lua 4.0)
        bool supports_vararg_param{ true };         // function f(a, ...) (Lua 4.0+)
        bool supports_vararg_expr{ false };         // ... expression in body (Lua 5.1+)
        bool supports_table_for{ true };            // for k, v in tbl do (Lua 4.0)
        bool supports_generic_for{ false };         // for k, v in pairs(t) / 3+ vars (Lua 5.0+)
        bool supports_local_function{ false };      // local function f() (Lua 5.0+)
        bool supports_hex_literals{ false };        // 0xFF (Lua 5.1+)
        bool supports_floor_div{ false };           // a // b (Lua 5.3+)
        bool supports_goto{ false };                // goto / ::label:: (Lua 5.2+)
        bool supports_boolean_keywords{ false };    // true / false reserved (Lua 5.0+)
    };

    inline constexpr LuaDialectProfile LUA_40_PROFILE{
        LuaDialectId::Lua40,
        "4.0",
        "Lua 4.0 (EA SAGE / BFME2 / RotWK)",
        dialects::LUA_40_ALIASES,
        dialects::LUA_40_KEYWORDS,
        false, // supports_block_comments
        true,  // supports_nested_long_strings
        false, // supports_eq_long_brackets
        false, // supports_length_operator
        false, // supports_modulo_operator
        true,  // supports_upvalue_percent
        true,  // supports_vararg_param
        false, // supports_vararg_expr
        true,  // supports_table_for
        false, // supports_generic_for
        false, // supports_local_function
        false, // supports_hex_literals
        false, // supports_floor_div
        false, // supports_goto
        false  // supports_boolean_keywords
    };

    inline constexpr std::array<const LuaDialectProfile*, 1> REGISTERED_DIALECTS = {
        &LUA_40_PROFILE
    };

    /**
     * @brief Returns all registered compile-time Lua dialect profiles.
     */
    [[nodiscard]] constexpr std::span<const LuaDialectProfile* const> registered_dialects() noexcept {
        return REGISTERED_DIALECTS;
    }

    /**
     * @brief Returns the compile-time profile for the given dialect identifier.
     */
    [[nodiscard]] constexpr const LuaDialectProfile& get_dialect_profile(LuaDialectId id) noexcept {
        for (const LuaDialectProfile* profile : REGISTERED_DIALECTS) {
            if (profile->id == id) {
                return *profile;
            }
        }
        return LUA_40_PROFILE;
    }

    /**
     * @brief Resolves a case-insensitive version string or alias to a registered LuaDialectId.
     */
    [[nodiscard]] inline std::optional<LuaDialectId> parse_dialect_id(std::string_view name) noexcept {
        const std::string_view trimmed = lotm::core::trim_view(name);
        if (trimmed.empty()) {
            return std::nullopt;
        }
        for (const LuaDialectProfile* profile : REGISTERED_DIALECTS) {
            if (lotm::core::iequals_ascii(trimmed, profile->version)) {
                return profile->id;
            }
            for (const std::string_view alias : profile->aliases) {
                if (lotm::core::iequals_ascii(trimmed, alias)) {
                    return profile->id;
                }
            }
        }
        return std::nullopt;
    }

    /**
     * @brief Resolves a version string or alias to a LuaDialectId, throwing LuaParseError if unknown.
     */
    [[nodiscard]] inline LuaDialectId require_dialect_id(std::string_view name) {
        if (const auto parsed = parse_dialect_id(name)) {
            return *parsed;
        }
        std::string supported;
        for (std::size_t i = 0; i < REGISTERED_DIALECTS.size(); ++i) {
            if (i > 0) {
                supported.append(", ");
            }
            supported.append(REGISTERED_DIALECTS[i]->version);
        }
        throw LuaParseError(
            "Unsupported Lua version/dialect '" + std::string{ name } +
            "'. Supported versions: " + supported
        );
    }

    /**
     * @brief Checks whether `word` is a reserved keyword in the given Lua dialect (case-sensitive).
     */
    [[nodiscard]] constexpr bool is_dialect_keyword(
        const LuaDialectProfile& profile,
        std::string_view word
    ) noexcept {
        for (const std::string_view kw : profile.keywords) {
            if (kw == word) {
                return true;
            }
        }
        return false;
    }

} // namespace lotm::lua
