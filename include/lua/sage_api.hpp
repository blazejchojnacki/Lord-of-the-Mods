/**
 * @file include/lua/sage_api.hpp
 * @brief Compile-time .rodata registry of known SAGE engine (BFME / BFME2 / RotWK) Lua hooks and Lua 4.0 builtins.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <optional>
#include <span>
#include <string_view>

namespace lotm::lua {

    inline constexpr std::size_t SAGE_API_VARIADIC = (std::numeric_limits<std::size_t>::max)();

    /**
     * @brief Semantic category for a SAGE Lua hook's primary string argument.
     */
    enum class SageApiParamKind : std::uint8_t {
        Any = 0,
        AnimState,
        TransitionState,
        SubObject,
        Upgrade,
        AudioEvent,
        ModelCondition,
        ObjectStatus,
        SpecialPower,
        WeaponName,
        ScriptAction,
        ScriptCondition,
        StringLiteral
    };

    /**
     * @brief Compile-time arity and argument-kind specification for a SAGE engine Lua function.
     */
    struct SageApiSpec {
        std::string_view name{};
        std::size_t min_args{ 0 };
        std::size_t max_args{ SAGE_API_VARIADIC };
        SageApiParamKind primary_param_kind{ SageApiParamKind::Any };
        std::size_t primary_param_index{ 0 };
        bool requires_string_arg{ false };
    };

    // Known EA SAGE engine hooks used across BFME / BFME2 / RotWK BeginScript blocks and data/scripts/*.lua.
    inline constexpr std::array<SageApiSpec, 25> SAGE_API_FUNCTIONS = {{
        { "CurDrawablePrevAnimationState", 0, 0, SageApiParamKind::AnimState, 0, false },
        { "CurDrawableSetTransitionAnimState", 1, 1, SageApiParamKind::TransitionState, 0, true },
        { "CurDrawableShowSubObject", 1, 1, SageApiParamKind::SubObject, 0, true },
        { "CurDrawableShowSubObjectPermanently", 1, 1, SageApiParamKind::SubObject, 0, true },
        { "CurDrawableHideSubObject", 1, 1, SageApiParamKind::SubObject, 0, true },
        { "CurDrawableHideSubObjectPermanently", 1, 1, SageApiParamKind::SubObject, 0, true },
        { "CurDrawablePlaySound", 1, 1, SageApiParamKind::AudioEvent, 0, true },
        { "CurDrawableAllowToContinue", 0, 0, SageApiParamKind::Any, 0, false },
        { "CurDrawableModelcondition", 1, 1, SageApiParamKind::ModelCondition, 0, true },
        { "CurDrawablePrevAnimationStateName", 0, 0, SageApiParamKind::AnimState, 0, false },
        { "ObjectGrantUpgrade", 2, 2, SageApiParamKind::Upgrade, 1, true },
        { "ObjectRemoveUpgrade", 2, 2, SageApiParamKind::Upgrade, 1, true },
        { "ObjectHasUpgrade", 2, 2, SageApiParamKind::Upgrade, 1, true },
        { "ObjectTestModelCondition", 2, 2, SageApiParamKind::ModelCondition, 1, true },
        { "ObjectPlaySound", 2, 2, SageApiParamKind::AudioEvent, 1, true },
        { "ObjectHideSubObjectPermanently", 3, 3, SageApiParamKind::SubObject, 1, true },
        { "ObjectShowSubObjectPermanently", 3, 3, SageApiParamKind::SubObject, 1, true },
        { "ObjectSetObjectStatus", 2, 2, SageApiParamKind::ObjectStatus, 1, true },
        { "ObjectTestObjectStatus", 2, 2, SageApiParamKind::ObjectStatus, 1, true },
        { "ObjectDoSpecialPower", 2, 2, SageApiParamKind::SpecialPower, 1, true },
        { "ObjectCreateAndFireTempWeapon", 2, 2, SageApiParamKind::WeaponName, 1, true },
        { "ObjectChangeAllegianceFromNonPlayablePlayer", 2, 2, SageApiParamKind::Any, 0, false },
        { "ExecuteAction", 1, SAGE_API_VARIADIC, SageApiParamKind::ScriptAction, 0, true },
        { "EvaluateCondition", 1, SAGE_API_VARIADIC, SageApiParamKind::ScriptCondition, 0, true },
        { "GetRandomNumber", 0, 0, SageApiParamKind::Any, 0, false }
    }};

    /**
     * @brief Returns a non-owning view over the compile-time SAGE Lua API registry.
     */
    [[nodiscard]] constexpr std::span<const SageApiSpec> sage_api_functions() noexcept {
        return SAGE_API_FUNCTIONS;
    }

    /**
     * @brief Looks up a SAGE engine Lua function specification by exact case-sensitive name.
     */
    [[nodiscard]] constexpr const SageApiSpec* find_sage_api_function(std::string_view name) noexcept {
        for (const auto& spec : SAGE_API_FUNCTIONS) {
            if (spec.name == name) {
                return &spec;
            }
        }
        return nullptr;
    }

} // namespace lotm::lua
