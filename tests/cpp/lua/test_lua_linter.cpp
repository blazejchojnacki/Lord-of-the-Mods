/**
 * @file tests/cpp/lua/test_lua_linter.cpp
 * @brief Unit tests for the SAGE API registry and static Lua linter (arity, types, scopes, reachability).
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>

#include <lua/linter.hpp>
#include <lua/sage_api.hpp>

#include <algorithm>
#include <string>
#include <string_view>
#include <vector>

using namespace lotm::lua;

namespace {

    [[nodiscard]] std::size_t count_code(const std::vector<LuaDiagnostic>& diags, std::string_view code) {
        return static_cast<std::size_t>(std::ranges::count_if(
            diags, [&](const LuaDiagnostic& d) { return d.code == code; }
        ));
    }

} // namespace

TEST_CASE("SAGE API compile-time registry lookups", "[lua][sage_api]") {
    const auto funcs = sage_api_functions();
    REQUIRE(funcs.size() == 25);

    const SageApiSpec* prev_anim = find_sage_api_function("CurDrawablePrevAnimationState");
    REQUIRE(prev_anim != nullptr);
    REQUIRE(prev_anim->min_args == 0);
    REQUIRE(prev_anim->max_args == 0);
    REQUIRE_FALSE(prev_anim->requires_string_arg);

    const SageApiSpec* grant = find_sage_api_function("ObjectGrantUpgrade");
    REQUIRE(grant != nullptr);
    REQUIRE(grant->min_args == 2);
    REQUIRE(grant->max_args == 2);
    REQUIRE(grant->primary_param_index == 1);
    REQUIRE(grant->requires_string_arg);

    const SageApiSpec* exec_action = find_sage_api_function("ExecuteAction");
    REQUIRE(exec_action != nullptr);
    REQUIRE(exec_action->min_args == 1);
    REQUIRE(exec_action->max_args == SAGE_API_VARIADIC);

    REQUIRE(find_sage_api_function("NonExistentSageFunc") == nullptr);
    REQUIRE(find_sage_api_function("executeaction") == nullptr);
}

TEST_CASE("Lua linter checks SAGE API arity and primary argument types", "[lua][linter][sage_api]") {
    SECTION("Arity checks for fixed-arg and variadic SAGE hooks") {
        const std::string src =
            "CurDrawablePrevAnimationState(\"unexpected\")\n"
            "CurDrawableSetTransitionAnimState()\n"
            "CurDrawableSetTransitionAnimState(\"A\", \"B\")\n"
            "ObjectGrantUpgrade(self)\n"
            "ExecuteAction()\n"
            "ExecuteAction(\"SET_FLAG\", \"FlagName\", 1)\n"
            "CustomUserFunc(1, 2, 3)\n";

        const auto diags = lint_lua(src);
        REQUIRE(count_code(diags, DIAG_SAGE_API_ARITY) == 5);
        for (const auto& d : diags) {
            if (d.code == DIAG_SAGE_API_ARITY) {
                REQUIRE(d.severity == DiagnosticSeverity::Warning);
            }
        }
    }

    SECTION("Argument type checks flag numeric/nil literals and allow strings, variables, and expressions") {
        const std::string src =
            "local state_var = \"TRANS_IDLE\"\n"
            "CurDrawableSetTransitionAnimState(123)\n"
            "CurDrawableShowSubObject(nil)\n"
            "ObjectGrantUpgrade(get_obj(), 42)\n"
            "ObjectHideSubObjectPermanently(self, 99, 1)\n"
            "CurDrawableSetTransitionAnimState(\"TRANS_OK\")\n"
            "CurDrawableSetTransitionAnimState(state_var)\n"
            "CurDrawableSetTransitionAnimState(state_var .. \"_SFX\")\n"
            "CurDrawableSetTransitionAnimState(get_state())\n"
            "CurDrawableShowSubObject \"SWORD\"\n"
            "CurDrawableShowSubObject { \"AXE\" }\n"
            "foo(123)\n";

        const auto diags = lint_lua(src);
        REQUIRE(count_code(diags, DIAG_SAGE_API_ARITY) == 0);
        REQUIRE(count_code(diags, DIAG_SAGE_API_ARG_TYPE) == 4);
    }
}

TEST_CASE("Lua linter tracks unused locals, shadowed locals, and repeat-until scopes", "[lua][linter][scopes]") {
    SECTION("Unused variables, parameters, and loop indices with ignored-name exemptions") {
        const std::string src =
            "local unused_var = 1\n"
            "local _ = 2\n"
            "local _ignored = 3\n"
            "local self = 4\n"
            "local arg = 5\n"
            "local used_var = 6\n"
            "local key_only = 7\n"
            "local field_only = 8\n"
            "local t = { key_only = used_var }\n"
            "print(t.field_only)\n"
            "local unused_fn = function(used_p, unused_p, _skip)\n"
            "    return used_p\n"
            "end\n"
            "for i = 1, 10 do\n"
            "    print(1)\n"
            "end\n"
            "for k, v in t do\n"
            "    print(v)\n"
            "end\n";

        const auto diags = lint_lua(src);
        // Unused: unused_var, key_only, field_only, unused_fn, unused_p, i, k = 7
        REQUIRE(count_code(diags, DIAG_UNUSED_LOCAL) == 7);
    }

    SECTION("Shadowing initializer reads outer local before binding inner local") {
        const std::string src =
            "local x = 10\n"
            "do\n"
            "    local x = x + 1\n"
            "    print(x)\n"
            "end\n";

        const auto diags = lint_lua(src);
        REQUIRE(count_code(diags, DIAG_UNUSED_LOCAL) == 0);
        REQUIRE(count_code(diags, DIAG_SHADOWED_LOCAL) == 1);
    }

    SECTION("Callbacks inside grouping expressions maintain scope, unused-local, and reachability tracking") {
        const std::string src =
            "register(function(x, unused_cb_p)\n"
            "    for i = 1, 10 do\n"
            "        print(i)\n"
            "    end\n"
            "    repeat\n"
            "        local a = f()\n"
            "    until a\n"
            "    return x\n"
            "    print(\"dead\")\n"
            "end)\n";

        const auto diags = lint_lua(src);
        REQUIRE(count_code(diags, DIAG_UNUSED_LOCAL) == 1);
        REQUIRE(count_code(diags, DIAG_UNREACHABLE_CODE) == 1);
    }

    SECTION("Dotted function definitions mark receiver local as used") {
        const std::string src =
            "local Module = {}\n"
            "function Module.init(a, ...)\n"
            "    return a\n"
            "end\n";

        const auto diags = lint_lua(src);
        REQUIRE(count_code(diags, DIAG_UNUSED_LOCAL) == 0);
    }

    SECTION("repeat ... until condition marks loop-body locals as used") {
        const std::string src =
            "repeat\n"
            "    local x = 1\n"
            "    local y = 2\n"
            "until x > 5 or\n"
            "    y > 10\n"
            "print(1)\n"
            "local z\n"
            "z = 3\n"
            "print(z)\n"
            "if true then\n"
            "    repeat\n"
            "        local q = 1\n"
            "    until q == 1;\n"
            "end\n";

        const auto diags = lint_lua(src);
        REQUIRE(count_code(diags, DIAG_UNUSED_LOCAL) == 0);
    }

    SECTION("Shadowed locals across nested blocks and functions") {
        const std::string src =
            "local x = 1\n"
            "local _ = 1\n"
            "if x == 1 then\n"
            "    local x = 2\n"
            "    local _ = 2\n"
            "    print(x)\n"
            "elseif x == 2 then\n"
            "    local x = 3\n"
            "    print(x)\n"
            "else\n"
            "    local x = 4\n"
            "    print(x)\n"
            "end\n"
            "do\n"
            "    local x = 5\n"
            "    print(x)\n"
            "end\n";

        const auto diags = lint_lua(src);
        REQUIRE(count_code(diags, DIAG_SHADOWED_LOCAL) == 4);
        REQUIRE(count_code(diags, DIAG_UNUSED_LOCAL) == 0);
    }
}

TEST_CASE("Lua linter detects unreachable code without false positives", "[lua][linter][reachability]") {
    SECTION("Code after return or break in same block is reported once per block") {
        const std::string src =
            "function f(a)\n"
            "    if a == 1 then\n"
            "        return 1\n"
            "        local dead1 = 2\n"
            "        local dead2 = 3\n"
            "    elseif a == 2 then\n"
            "        return 2\n"
            "        step()\n"
            "    else\n"
            "        return 3;\n"
            "        print(\"also dead\")\n"
            "    end\n"
            "end\n"
            "while a do\n"
            "    break\n"
            "    step()\n"
            "end\n";

        const auto diags = lint_lua(src);
        REQUIRE(count_code(diags, DIAG_UNREACHABLE_CODE) == 4);
    }

    SECTION("Multi-line return expressions and sibling branches are not flagged") {
        const std::string src =
            "function g(a, b)\n"
            "    if a == 1 then\n"
            "        return a +\n"
            "            b\n"
            "    elseif a == 2 then\n"
            "        return a,\n"
            "            b\n"
            "    elseif a == 3 then\n"
            "        return a and\n"
            "            b\n"
            "    else\n"
            "        return (\n"
            "            a + b\n"
            "        )\n"
            "    end\n"
            "end\n"
            "function h()\n"
            "    return;\n"
            "end\n";

        const auto diags = lint_lua(src);
        REQUIRE(count_code(diags, DIAG_UNREACHABLE_CODE) == 0);
    }

    SECTION("Malformed function headers in linter do not crash") {
        const auto d1 = lint_lua("function bad(a 123) end");
        const auto d2 = lint_lua("function bad2(a, b");
        const auto d3 = lint_lua("function bad3 end");
        REQUIRE_FALSE(d2.empty());
        (void)d1;
        (void)d3;
    }
}

TEST_CASE("LuaLintOptions toggles and security-limit resilience", "[lua][linter][options][security]") {
    SECTION("Individual lint passes can be disabled via LuaLintOptions") {
        const std::string src =
            "local x = 1\n"
            "CurDrawablePrevAnimationState(1)\n"
            "function f()\n"
            "    local x = 2\n"
            "    return 1\n"
            "    print(x)\n"
            "end\n";

        LuaLintOptions opts;
        REQUIRE(opts == LuaLintOptions{});
        opts.check_sage_api = false;
        opts.check_unused_locals = false;
        opts.check_shadowed_locals = false;
        opts.check_unreachable_code = false;
        REQUIRE(opts != LuaLintOptions{});

        const auto diags = lint_lua(src, opts);
        REQUIRE(diags.empty());

        LuaLintOptions only_sage;
        only_sage.check_unused_locals = false;
        only_sage.check_shadowed_locals = false;
        only_sage.check_unreachable_code = false;
        const auto sage_diags = lint_lua(src, only_sage);
        REQUIRE(count_code(sage_diags, DIAG_SAGE_API_ARITY) == 1);
        REQUIRE(count_code(sage_diags, DIAG_UNUSED_LOCAL) == 0);
        REQUIRE(count_code(sage_diags, DIAG_SHADOWED_LOCAL) == 0);
        REQUIRE(count_code(sage_diags, DIAG_UNREACHABLE_CODE) == 0);
    }

    SECTION("Depth-exceeded and oversized inputs return diagnostics cleanly without throwing") {
        std::string deep;
        for (std::size_t i = 0; i <= MAX_LUA_DEPTH; ++i) {
            deep += "if x then\n";
        }
        for (std::size_t i = 0; i <= MAX_LUA_DEPTH; ++i) {
            deep += "end\n";
        }
        const auto deep_diags = lint_lua(deep);
        REQUIRE(count_code(deep_diags, DIAG_DEPTH_EXCEEDED) >= 1);

        const std::string oversized(MAX_LUA_SCRIPT_SIZE + 1, ' ');
        const auto over_diags = lint_lua(oversized);
        REQUIRE(over_diags.size() == 1);
        REQUIRE(over_diags[0].code == DIAG_SIZE_EXCEEDED);
    }

    SECTION("check_unknown_globals flags unknown globals while allowing builtins, SAGE hooks, file defs, and allowlist") {
        const std::string src =
            "AssignedGlobal = 1\n"
            "function DefinedFunc()\n"
            "    return AssignedGlobal\n"
            "end\n"
            "local helper = function(x)\n"
            "    local y = x + 1\n"
            "    return y\n"
            "end\n"
            "local cfg = { MysteryGlobal = 1 }\n"
            "local ok = print(tostring(DefinedFunc()), helper(cfg.MysteryGlobal))\n"
            "CurDrawablePrevAnimationState()\n"
            "ModHelper(ok)\n"
            "MysteryGlobal()\n";

        LuaLintOptions opts;
        opts.check_unknown_globals = true;
        opts.allowed_globals = { "ModHelper" };

        const auto diags = lint_lua(src, opts);
        REQUIRE(count_code(diags, DIAG_UNUSED_LOCAL) == 0);
        REQUIRE(count_code(diags, DIAG_UNKNOWN_GLOBAL) == 1);
        REQUIRE(diags.back().code == DIAG_UNKNOWN_GLOBAL);
        REQUIRE(diags.back().message.find("MysteryGlobal") != std::string::npos);
    }
}
