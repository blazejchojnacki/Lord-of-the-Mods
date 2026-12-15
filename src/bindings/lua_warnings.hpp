/**
 * @file src/bindings/lua_warnings.hpp
 * @brief Shared STABLE_ABI (abi3) LuaScriptWarning class registry and post-GIL warning emitter.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <nanobind/nanobind.h>
#include <lua/dialect.hpp>

#include <string>
#include <string_view>
#include <vector>

namespace lotm::python {

    /**
     * @brief Returns the cached Python `LuaScriptWarning` (UserWarning subclass) type object.
     *
     * Must only be called while the Python GIL is held.
     */
    [[nodiscard]] inline PyObject* get_or_create_lua_script_warning() {
        static PyObject* warning_cls = nullptr;
        if (warning_cls == nullptr) {
            warning_cls = PyErr_NewException(
                "lotm._core.lua.LuaScriptWarning",
                PyExc_UserWarning,
                nullptr
            );
            if (warning_cls == nullptr) {
                throw nanobind::python_error();
            }
        }
        return warning_cls;
    }

    /**
     * @brief Emits collected native Lua formatting warnings via `PyErr_WarnEx` after GIL reacquisition.
     *
     * Immediately propagates `nanobind::python_error` if warnings are configured as errors
     * (e.g. `warnings.simplefilter("error", LuaScriptWarning)`).
     */
    inline void emit_lua_warnings(const std::vector<std::string>& warnings, Py_ssize_t stacklevel = 1) {
        if (warnings.empty()) {
            return;
        }
        PyObject* warning_cls = get_or_create_lua_script_warning();
        for (const std::string& msg : warnings) {
            if (PyErr_WarnEx(warning_cls, msg.c_str(), stacklevel) < 0) {
                throw nanobind::python_error();
            }
        }
    }

    /**
     * @brief Resolves a Python `LuaDialect` enum value or version string into `lotm::lua::LuaDialectId`.
     */
    [[nodiscard]] inline lotm::lua::LuaDialectId resolve_py_lua_dialect(nanobind::handle obj) {
        if (obj.is_none()) {
            return lotm::lua::DEFAULT_LUA_DIALECT;
        }
        if (nanobind::isinstance<lotm::lua::LuaDialectId>(obj)) {
            return nanobind::cast<lotm::lua::LuaDialectId>(obj);
        }
        if (nanobind::isinstance<nanobind::str>(obj)) {
            const std::string ver = nanobind::cast<std::string>(obj);
            return lotm::lua::require_dialect_id(ver);
        }
        throw nanobind::type_error("Expected a LuaDialect enum value or version string (e.g. '4.0').");
    }

} // namespace lotm::python

